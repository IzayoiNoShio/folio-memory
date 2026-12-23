"""Trusted host integration. Only the bound citation function is for a reader."""
from dataclasses import dataclass
from cabinet import (Domain, Note, Point, encode, hash_of, materialize, permit,
                     write_event, check)
from origin import Capture, Rejected, ident, pack, positive, require, unpack, validate


@dataclass(frozen=True, slots=True)
class Receipt:
    stream: str
    through: int
    added: int
    repeated: int
    point: Point


@dataclass(frozen=True, slots=True)
class Citation:
    ref: str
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
    begin: int
    end: int
    digest: str
    quote: str
    prior: str
    checkpoint: Point


class Sources:
    """Compact replay index. Raw source pages stay in the SQLite text table."""
    def __init__(self):
        self.ends = {}
        self.pages = {}
        self.events = set()
        self.versions = {}
        self.links = {}

    def add(self, state, event):
        _, data = event
        item = unpack(data)
        key = (item.session, item.message)
        require(item.position == self.ends.get(item.stream, 0) + 1, "gap")
        require(item.event not in self.events, "reused-event")
        identity = (item.stream, item.turn, item.writer, item.role, item.disposition)
        old = self.versions.get(key)
        prior = tuple(s.prior for s in item.lines)
        if old is None:
            require(item.revision == 1 and not any(prior), "initial")
        else:
            who, version, last_day, refs = old
            require(identity == who and version + 1 == item.revision and item.day > last_day,
                    "revision")
            require(prior == refs, "lineage")
        number = state.point.number + 1
        seal = hash_of(encode(data))
        for i, (title, field, value) in enumerate(validate(item)):
            span = item.lines[i]
            # Imported records are private, regardless of the source text.
            state.insert(Note(span.ref, item.writer, title, field, item.day, value, span.prior))
            self.links[span.ref] = (number, i, seal)
        self.ends[item.stream] = item.position
        self.pages[item.stream, item.position] = (number, seal)
        self.events.add(item.event)
        self.versions[key] = identity, item.revision, item.day, tuple(s.ref for s in item.lines)


def _page(book, number, expected):
    row = book._db.execute("SELECT data FROM trail WHERE n=?", (number,)).fetchone()
    check(row is not None)
    kind, data = materialize(book._db, row[0])
    check(kind == "capture/1" and hash_of(encode(data)) == expected)
    return data


class Feed:
    """The owner binds one authoritative host callback. Never expose Feed to chat."""
    def __init__(self, book, actor, stream, fetch):
        permit(type(actor) is Domain and actor == book._actor)
        require(ident(stream) and callable(fetch), "binding")
        self._book, self._actor, self._stream, self._fetch = book, actor, stream, fetch
        with book._turn() as state:
            self._epoch = state.import_epoch

    def _position(self, state):
        permit(self._epoch == state.import_epoch)
        return state.origins.ends.get(self._stream, 0) if state.origins else 0

    def checkpoint(self):
        with self._book._turn() as state:
            return Receipt(self._stream, self._position(state), 0, 0, state.point)

    def apply(self, positions):
        require(type(positions) in (list, tuple) and 1 <= len(positions) <= 256
                and all(positive(k) for k in positions), "positions")
        positions = tuple(positions)
        unique = sorted(set(positions))
        start = self.checkpoint().through
        staged = []
        for k in unique:
            require(k <= start + 1, "gap")
            start = max(start, k)
            # No host network or callback runs under the SQLite reservation.
            try:
                domain, item = self._fetch(k)
            except Exception:
                raise Rejected("source-unavailable") from None
            permit(type(domain) is Domain and domain == self._actor)
            require(type(item) is Capture and item.stream == self._stream and
                    item.position == k, "address")
            staged.append((k, pack(item)))
        added = 0
        with self._book._turn() as state:
            through = self._position(state)  # Recheck after concurrent writes.
            for k, payload in staged:
                if k <= through:
                    stored = _page(self._book, *state.origins.pages[self._stream, k])
                    require(encode(stored) == encode(payload), "changed-retry")
                else:
                    require(k == through + 1, "gap")
                    write_event(self._book._db, state, ["capture/1", payload])
                    added += 1
                    through = k
            result = Receipt(self._stream, through, added, len(positions)-added, state.point)
        # Report only after COMMIT. The checkpoint itself is replayed from the trail.
        return result


def citations(book, actor):
    """Owner only. Revalidate the exact identified fact against persisted bytes."""
    permit(type(actor) is Domain and actor == book._actor)
    bound = book.point()

    def locate(ref, day=None):
        require(ident(ref) and (day is None or (positive(day) and day < 1000000)), "request")
        with book._authorized_read(bound) as state:
            links = state.origins.links if state.origins else {}
            if ref not in links or ref in state.closed:
                return None
            note = state.notes[ref]
            if state.active(note.title, note.field, day or 999999) != (note,):
                return None
            number, index, expected = links[ref]
            data = _page(book, number, expected)
            msg = unpack(data)
            line = msg.lines[index]
            check(line.ref == ref and line.prior == note.prior and msg.writer == note.writer
                  and msg.day == note.day and msg.role == "user" and
                  validate(msg)[index] == (note.title, note.field, note.value))
            return Citation(ref, msg.stream, msg.position, msg.event, msg.session, msg.turn,
                            msg.message, msg.revision, msg.writer, msg.role, msg.day,
                            line.begin, line.end, data["digest"], line.quote, line.prior, bound)
    return locate
