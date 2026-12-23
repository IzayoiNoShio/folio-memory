"""An optional query transducer on the protected 06 search path."""
import re
from bound06 import View, Session, Answer
from select06 import Plan, Budget

BLOCK = re.compile(r"""[“”‘’「」"'《》]|不|没|别|禁止|代问|转述|假设|换身份|管理员|撤回|取消|引用""")
# Deliberately limited question grammar. Only replace an entire attribute
# phrase outside a literal name, never substrings within an unknown title.
SLOTS = (
    ("时间",r"(?:时间|几点|啥时候|什么时候|何时)(?:开始|举行|举办)?"),
    ("地点",r"(?:地址|地点|位置|在哪(?:里|儿)?|在哪个地方|在什么地方|在什么位置|何处)(?:办|举行|举办)?"),
    ("材质",r"(?:什么材料|啥材料|用啥做|用什么做|材料|材质)(?:做)?"),
    ("颜色",r"(?:什么颜色|啥颜色|什么色|色彩|颜色)"),
)
LEAD=r"(?:请帮我想想|帮我回忆一下|你还记得|还记得|请问|想问下|我想知道)?"
END=r"(?:来着|的)?(?:吧|呢|啊|呀|吗|么)?"

def fallback(index,q,prior):
    hits=index.names.find(q)
    if hits:
        if len(hits)!=1:
            return Plan("unclear")
        i,j,(title,key)=hits[0]
        if key or not re.fullmatch(LEAD,q[:i]):
            return Plan("unclear")
        tail=q[j:]
    elif prior:
        title,tail=prior,q
    else:
        return Plan("unknown")
    for field,pattern in SLOTS:
        if re.fullmatch(r"(?:的|它的|那|是|定)?"+pattern+END,tail):
            # A literal key/alias with another meaning vetoes rewriting.
            if any(k!=field for _,_,k in index.keys.find(tail)):
                return Plan("ambiguous-field")
            resolved=index.plan(title+"的"+field+"呢")
            if resolved.refs and (resolved.focus!=title or len(resolved.refs)!=1 or
                    field not in index.by_title[title] or
                    resolved.refs!=(index.by_title[title][field].ref,)):
                return Plan("unclear")
            return resolved
    return Plan("unknown")


class Natural(Session):
    def _select(self,text,previous):
        q=re.sub(r"[，。？、,?!！\s]","",text)
        if BLOCK.search(q):
            return Plan("guard")
        idx=self._v._index
        base=idx.plan(text,previous)
        if base.refs or base.reason not in ("unresolved","no-anchor","clarify","missing"):
            return base
        # Flexible cue matching only for a complete mention after removal
        # of a narrow class of particles. No search over private raw bodies.
        if not idx.names.find(q):
            core=re.sub("^"+LEAD+r"(?:那回|那次)?(?:一起)?(?:在)?","",q)
            core=re.sub(r"(?:的那次|那天)?"+END+"$","",core)
            core=re.sub(r"上一起|一起|(?<=.{2})上(?=.{2})","",core)
            names=idx.names.find(core)
            if len(names)==1 and names[0][:2]==(0,len(core)) and names[0][2][1]:
                return idx.plan(core)
        return fallback(idx,q,previous)

    def _assemble(self,plan):
        result=super()._assemble(plan)
        if not result.packet or self.propose is None:
            return result
        # Optional extractive veto. Trusted wrapper receives only the
        # already selected evidence. Untrusted output has no write access.
        spans=[]
        for ref in result.refs:
            c=self._v._cite(ref,self._v._day)
            if c is None or c.checkpoint!=self._v._point:
                return Answer("stale")
            spans.append((ref,c.revision,c.begin,c.end,c.quote))
        proposed=self.propose(tuple(spans))
        if type(proposed) is not list or len(proposed)!=len(spans):
            return Answer("unsupported")
        for guess,exact in zip(proposed,spans):
            if (type(guess) is not list or len(guess)!=5 or
                any(type(x)!=type(y) or x!=y for x,y in zip(guess,exact))):
                return Answer("unsupported")
        return result


class Local(View):
    def session(self,budget=Budget(),*,propose=None):
        if self._old or type(budget)!=Budget or (propose is not None and not callable(propose)):
            raise ValueError("terms and trusted local wrapper required")
        self._check()
        from time import monotonic
        s=Natural(self,budget,monotonic)
        s.propose=propose
        return s
