"""Standalone validation of a trusted, reviewed UTF-8 envelope. No I/O."""
from dataclasses import dataclass, asdict
from hashlib import sha256
import re


class Rejected(ValueError):
    """Only a fixed reason code, never a copy of the input."""
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def require(condition, reason):
    if not condition:
        raise Rejected(reason)


def positive(i):
    return type(i) is int and 1 <= i <= (1 << 53) - 1


def ident(v):
    return type(v) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", v) is not None


def fingerprint(data):
    return sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class Line:
    ref: str
    begin: int
    end: int
    quote: str
    prior: str = ""


@dataclass(frozen=True, slots=True)
class Capture:
    stream: str
    position: int
    event: str
    session: str
    turn: int
    message: str
    revision: int
    writer: str
    role: str
    day: int
    disposition: str
    raw: str
    lines: tuple[Line, ...]


def _ranges(data):
    cursor = 0
    while cursor < len(data):
        stop = data.find(b"\n", cursor)
        if stop < 0:
            yield cursor, len(data)
            return
        end = stop - 1 if stop > cursor and data[stop-1] == 13 else stop
        yield cursor, end
        cursor = stop + 1


def validate(item):
    require(type(item) is Capture, "missing-envelope")
    require(all(ident(x) for x in (item.stream, item.event, item.session,
                                  item.message, item.writer)), "address")
    require(all(positive(x) for x in (item.position, item.turn, item.revision, item.day))
            and item.day < 1000000, "number")
    require(type(item.role) is str and item.role in
            ("user", "assistant", "tool", "timer", "quote", "unknown"), "role")
    require(type(item.raw) is str and 0 < len(item.raw) <= 65536, "body")
    try:
        data = item.raw.encode("utf-8")
    except UnicodeError:
        raise Rejected("encoding") from None
    require(len(data) <= 65536 and type(item.lines) is tuple and
            len(item.lines) <= 64 and type(item.disposition) is str, "bounds")
    if item.disposition == "archive":
        require(not item.lines, "unexpected-facts")
        return ()
    require(item.role == "user" and item.disposition == "attested", "untrusted")
    parts = list(_ranges(data))
    require(0 < len(parts) == len(item.lines), "incomplete")
    seen = set()
    facts = []
    for line, (start, finish) in zip(item.lines, parts, strict=True):
        require(type(line) is Line and type(line.begin) is int and type(line.end) is int
                and (line.begin, line.end) == (start, finish), "offset")
        require(type(line.quote) is str and data[start:finish].decode() == line.quote,
                "wrong-quote")
        require(ident(line.ref) and line.ref.isalnum() and line.ref not in seen, "ref")
        seen.add(line.ref)
        require(type(line.prior) is str and (not line.prior or
                (ident(line.prior) and line.prior.isalnum())), "prior")
        fields = line.quote.split("|")
        require(len(fields) == 3 and all(x.isalnum() and len(x) <= 28 for x in fields[:2])
                and fields[2].isprintable() and fields[2].strip()
                and len(fields[2].encode()) <= 2048 and item.writer.isalnum(), "format")
        facts.append(tuple(fields))
    return tuple(facts)


def pack(item):
    """Canonical descriptor. The literal quote is stored only in the raw text."""
    validate(item)
    result = asdict(item)
    data = item.raw.encode()
    result["digest"] = fingerprint(data)
    result["lines"] = [
        [s.ref, s.begin, s.end, fingerprint(data[s.begin:s.end]), s.prior]
        for s in item.lines]
    return result


def unpack(payload):
    fields = payload.copy()
    digest = fields.pop("digest")
    data = fields["raw"].encode()
    require(digest == fingerprint(data), "digest")
    claims = []
    for ref, a, b, checksum, prior in fields.pop("lines"):
        require(type(a) is int and type(b) is int and 0 <= a < b <= len(data), "offset")
        require(checksum == fingerprint(data[a:b]), "quote-digest")
        claims.append(Line(ref, a, b, data[a:b].decode(), prior))
    item = Capture(lines=tuple(claims), **fields)
    require(pack(item) == payload, "descriptor")
    return item


if __name__ == "__main__":
    raw = "信封|封口|红蜡"
    msg = Capture("studio", 1, "e", "s", 2, "m", 1, "guide", "user",
                  3, "attested", raw, (Line("r", 0, len(raw.encode()), raw),))
    print(validate(unpack(pack(msg))))
