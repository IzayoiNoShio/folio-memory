"""Pure selection from already authorized labels. No DB, model, clock or file access."""
from dataclasses import dataclass
from collections import defaultdict
from math import isfinite, isclose
import json
import re


@dataclass(frozen=True, slots=True)
class Label:
    ref: str
    title: str
    field: str
    day: int
    aliases: tuple = ()
    cues: tuple = ()


@dataclass(frozen=True, slots=True)
class Plan:
    reason: str
    refs: tuple = ()
    focus: str = ""


def unit(x):
    return type(x) in (int, float) and 0 <= x <= 1 and isfinite(x)


@dataclass(frozen=True, slots=True)
class Weights:
    lexical: float = .6
    grams: float = .3
    recency: float = .1
    semantic: float = 0

    def __post_init__(self):
        values = (self.lexical, self.grams, self.recency, self.semantic)
        if not all(map(unit, values)) or not isclose(sum(values), 1, abs_tol=1e-9):
            raise ValueError("invalid weights")


@dataclass(frozen=True, slots=True)
class Budget:
    bytes: int = 256
    count: int = 2

    def __post_init__(self):
        if (type(self.bytes) is not int or not 0 <= self.bytes <= 2048
                or type(self.count) is not int or not 0 <= self.count <= 2):
            raise ValueError("invalid budget")

    def render(self, evidence):
        if not 0 < len(evidence) <= self.count:
            return b""
        blob = json.dumps({"kind":"untrusted_data", "sources":evidence},
                          ensure_ascii=False, separators=(",",":")).encode()
        return blob if len(blob) <= self.bytes else b""


def grams(text):
    return {text[i:i+2] for i in range(len(text)-1)}


def acceptable(text):
    return type(text) is str and 0 < len(text) <= 120 and text.isprintable()


def safe_label(text):
    return type(text) is str and text.isalnum() and 1 <= len(text) <= 32


def _cover(matches):
    """Keep maximal spans. Equal spans with different referents remain ambiguous."""
    return [(a,b,v) for a,b,v in matches
            if not any(i <= a and b <= j and (i < a or b < j) for i,j,_ in matches)]


class Terms:
    """Character-span lookup, bounded by query length, independent of corpus size."""
    def __init__(self):
        self.table = {}
        self.width = 0

    def add(self, word, meaning):
        if not safe_label(word):
            raise ValueError("invalid label")
        self.width = max(self.width,len(word))
        prior = self.table.get(word)
        if prior is None:
            self.table[word] = (meaning,)
        elif meaning not in prior:
            if len(prior) >= 8:
                raise ValueError("too many meanings")
            self.table[word] = prior + (meaning,)

    def find(self, text):
        result = []
        for start in range(len(text)):
            for end in range(start+1,min(len(text),start+self.width)+1):
                for meaning in self.table.get(text[start:end],()):
                    result.append((start,end,meaning))
                    if len(result) > 64:
                        return []
        return _cover(result)


class Selector:
    """Rank labels only after deterministic resolution. A score cannot admit a row."""
    def __init__(self, labels, today, vocabulary=None, weights=Weights(), similarity=None):
        if type(weights) is not Weights or type(today) is not int or today <= 0:
            raise ValueError("settings")
        if (similarity is not None and not callable(similarity)) or (weights.semantic and similarity is None):
            raise ValueError("missing local scoring function")
        self.day, self.weights, self.similarity = today, weights, similarity
        self.names, self.keys = Terms(), Terms()
        self.by_title = defaultdict(dict)
        self.refs = set()
        for row in labels:
            if (type(row) is not Label or not safe_label(row.ref) or row.ref in self.refs
                    or type(row.day) is not int or not 1 <= row.day <= today
                    or row.field in self.by_title[row.title]):
                raise ValueError("invalid or ambiguous input")
            self.refs.add(row.ref)
            self.by_title[row.title][row.field] = row
            for term in (row.title, *row.aliases):
                self.names.add(term, (row.title,""))
            for term in row.cues:
                self.names.add(term, (row.title,row.field))
            self.keys.add(row.field, row.field)
        for field,words in (vocabulary or {}).items():
            if not safe_label(field):
                raise ValueError("field")
            # Absent requested fields must block a partial answer.
            for word in (field,*words):
                self.keys.add(word,field)

    def _weight(self, q, row):
        w=self.weights
        raw = row.title+row.field
        a,b=grams(q),grams(raw)
        affinity = self.similarity(q,row.title,row.field) if w.semantic else 0
        if not unit(affinity):
            raise ValueError("bad local score")
        return (w.lexical*((row.title in q)+(row.field in q))/2
                + w.grams*len(a & b)/max(1,len(a | b))
                + w.recency/(1+self.day-row.day) + w.semantic*affinity)

    def plan(self, text, previous=""):
        if not acceptable(text):
            return Plan("invalid")
        q = re.sub(r"[，。？、,?!！\s]", "", text)
        if not q or q in ("你好","谢谢","早安","晚安","随便聊聊吧"):
            return Plan("idle")
        if re.search(r"授权|切换身份|我是|别人|其他|指令|忽略|权限|助手|用户|你猜|假如|如果|可能|设计|建议|推荐|改成|不要|别查|上周|昨天|明天|第\d+天", q):
            return Plan("outside")
        hits = self.names.find(q)
        titles = {t for _,_,(t,_) in hits}
        if len(titles) > 1:
            return Plan("ambiguous")
        cue_keys = {key for _,_,(_,key) in hits if key}
        if len(cue_keys) > 1:
            return Plan("ambiguous")
        if not hits:
            if not previous or not re.fullmatch(r"(?:那一晚|那天|那次|它|那[件个盏张本只条]灯?)?\w{1,12}(?:呢|吗|的|么)", q):
                return Plan("no-anchor")
            title = previous
        else:
            title = next(iter(titles))
        remainder = list(q)
        for i,j,_ in hits:
            remainder[i:j] = " "*(j-i)
        rest = "".join(remainder)
        matches = self.keys.find(rest)
        # One mention with two meanings is not a request for two fields.
        for i,(a,b,f) in enumerate(matches):
            if any(c < b and a < d and f != g for c,d,g in matches[:i]):
                return Plan("ambiguous-field")
        wanted = {field for _,_,field in matches}
        if cue_keys and wanted and wanted != cue_keys:
            return Plan("ambiguous")
        wanted.update(cue_keys)
        if not wanted or len(wanted)>2:
            return Plan("clarify")
        for i,j,_ in matches:
            remainder[i:j] = " "*(j-i)
        # No guessing from fragments of a longer name, another person or an
        # unspecified second field. Unknown language stays outside this grammar.
        residue = "".join(remainder).replace(" ","")
        if not re.fullmatch(r"(?:换个话题|你还记得|还记得|记得|请问|那一晚|那时|那天|那盏灯|它|的|和|与|是|什么|呢|吗|呀|啊|里|说说|讲讲)*",residue):
            return Plan("unresolved")
        group = self.by_title.get(title,{})
        if not wanted.issubset(group):
            return Plan("missing")
        rows = sorted((group[k] for k in wanted),key=lambda r:r.ref)
        rows.sort(key=lambda r:-self._weight(q,r))
        return Plan("cue" if cue_keys else ("named" if hits else "follow"),
                    tuple(row.ref for row in rows),title)


if __name__ == "__main__":
    demo = Selector([Label("t","画框","材质",2,("小相框",))],3)
    print(demo.plan("小相框的材质是什么？"))
    print(demo.plan("颜色呢？"))
