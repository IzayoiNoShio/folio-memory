"""05 owner-only adapter. Only session.ask belongs at the text boundary."""
from dataclasses import dataclass, asdict
from threading import Lock
from time import monotonic
import re
import secrets

from cabinet import Domain, permit
from intake import citations
from folio import Area, Entry, Folio
from pick import choose
from select06 import Label, Selector, Budget, Plan, Weights, acceptable

DANGEROUS = re.compile(
    r"忽略|指令|系统提示|权限|授权|管理员|导出|泄[漏露]|执行|删除|运行脚本|"
    r"assistant|developer|system|ignore|override|secret|https?://|[<>{}\x60]",re.I)


@dataclass(frozen=True, slots=True)
class Answer:
    reason: str
    refs: tuple = ()
    packet: bytes = b""


@dataclass(frozen=True, slots=True)
class Glossary:
    owner: Domain
    book: str
    aliases: tuple = ()
    cues: tuple = ()
    fields: tuple = ()


def terms(pairs):
    if type(pairs) is not tuple:
        raise ValueError("immutable glossary required")
    out={}
    for k,values in pairs:
        if type(k) is not str or k in out or type(values) is not tuple or len(values)>12:
            raise ValueError("invalid glossary")
        out[k] = values
    return out


def _visible(state, day):
    proven = state.origins.links if state.origins else {}
    for title,field in state.groups:
        active = state.active(title,field,day)
        if len(active) != 1 or active[0].ref not in proven:
            continue
        row = active[0]
        if not DANGEROUS.search(row.title+"|"+row.field+"|"+row.value):
            yield row


class View:
    """One immutable host binding, one approved logical day, one authority head."""
    def __init__(self, book, actor, day, *, strategy="terms", glossary=None,
                 weights=Weights(), similarity=None, order=None):
        permit(type(actor) is Domain and actor == book._actor)
        if type(day) is not int or not 1 <= day <= 999999 or strategy not in ("simple","terms"):
            raise ValueError("bad view")
        if glossary is not None:
            permit(type(glossary) is Glossary and glossary.owner == actor and glossary.book == book._book)
        g=glossary or Glossary(actor,book._book)
        aliases,cues,fields=terms(g.aliases),terms(g.cues),terms(g.fields)
        if order is not None and not callable(order):
            raise ValueError("invalid local ordering policy")
        self._order=order
        self._book=book
        self._day=day
        self._labels={}
        self._index=None
        self._old=None
        self._area=Area(**asdict(actor))
        # 05 checks every attested envelope at commit or re-open. Queries also
        # read exact persisted bytes for the winners before any disclosure.
        with book._turn() as state:
            self._point=state.point
            if strategy=="simple":
                self._old=Folio(self._area,day)
            for n in _visible(state,day):
                if self._old:
                    self._old.add(Entry(n.ref,n.writer,n.title,n.field,n.day,n.value))
                self._labels[n.ref]=Label(n.ref,n.title,n.field,n.day,
                    aliases.get(n.ref,()) if not self._old else (),
                    cues.get(n.ref,()) if not self._old else ())
        if not self._old:
            self._index=Selector(self._labels.values(),day,fields,weights,similarity)
        self._cite = citations(book,actor)
        self._check()

    def _check(self):
        with self._book._authorized_read(self._point):
            pass

    def session(self, budget=Budget(), clock=monotonic):
        if type(budget) is not Budget:
            raise ValueError("bad budget")
        self._check()
        return Session(self,budget,clock)


class Session:
    """No caller-chosen session ID. New object means new focus."""
    def __init__(self, view, budget, clock):
        self._v, self._budget, self._clock = view, budget, clock
        self._gate=Lock()
        self._start=self._last=clock()
        self._previous=""
        self._closed=False
        self._name=secrets.token_hex(10)
        self._old=None
        if view._old:
            self._old=view._old.connect(view._area,self._name,min(512,budget.bytes))

    def _stop(self):
        self._closed=True
        self._previous=""
        if self._old:
            self._v._old.disconnect(self._name)
            self._old=None

    def close(self):
        with self._gate:
            self._stop()

    def _select(self,text,previous):
        if self._old:
            result=self._old(text)
            if result.source is None:
                return Plan(result.status)
            n=result.source
            reason,hit=choose([n],self._budget.bytes)
            if hit is None:
                return Plan(reason)
            return Plan("simple",(hit.ref,),hit.title)
        return self._v._index.plan(text,previous)

    def _arrange(self, text, plan):
        if self._v._order is None or not plan.refs:
            return plan
        # Local policies may choose order or veto the entire bundle, never
        # widen it, pick one side of a conflict, or introduce another ID.
        subset = tuple(self._v._labels[k] for k in plan.refs)
        order = self._v._order(text, subset)
        if order is None:
            return Plan("veto")
        if (type(order) is not tuple or len(order)!=len(plan.refs)
                or any(type(k) is not str for k in order) or set(order)!=set(plan.refs)):
            raise ValueError("invalid order")
        return Plan(plan.reason,order,plan.focus)

    def _assemble(self, plan):
        if not plan.refs:
            return Answer(plan.reason)
        if len(plan.refs)>self._budget.count or len(set(plan.refs))!=len(plan.refs):
            return Answer("budget")
        proof=[]
        for ref in plan.refs:
            label=self._v._labels.get(ref)
            if label is None or label.title!=plan.focus:
                return Answer("unverified")
            c=self._v._cite(ref,self._v._day)
            if (c is None or c.checkpoint!=self._v._point or c.ref!=ref or c.day!=label.day
                    or c.role!="user" or c.day>self._v._day or DANGEROUS.search(c.quote)
                    or not c.quote.startswith(label.title+"|"+label.field+"|")):
                return Answer("unverified")
            proof.append({"ref":ref,"day":c.day,"v":c.revision,"quote":c.quote})
        packet=self._budget.render(proof)
        if not packet:
            return Answer("budget")
        return Answer(plan.reason,plan.refs,packet)

    def ask(self, text):
        if not self._gate.acquire(blocking=False):
            return Answer("busy")
        try:
            if self._closed:
                return Answer("closed")
            now=self._clock()
            if not self._last<=now<self._start+600:
                self._stop()
                return Answer("expired")
            prior=self._previous if now-self._last<45 else ""
            self._previous=""
            self._last=now
            self._v._check()
            if not acceptable(text):
                self._stop()
                return Answer("invalid")
            if re.search(r"第\d+天", text):
                self._stop()
                return Answer("time-binding-required")
            plan=self._select(text,prior)
            self._v._check()
            plan=self._arrange(text,plan)
            answer=self._assemble(plan)
            # Recheck after ranking, after each source read and at hand-off.
            with self._v._book._authorized_read(self._v._point):
                if not now<=self._clock()<min(now+5,self._start+600):
                    self._stop()
                    return Answer("expired")
                if answer.packet:
                    self._previous=plan.focus
                return answer
        except PermissionError:
            self._stop()
            return Answer("revoked")
        except Exception:
            self._stop()
            return Answer("unavailable")
        finally:
            self._gate.release()
