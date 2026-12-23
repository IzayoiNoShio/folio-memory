"""Folio Store 05. The host owns this object. Expose only narrow read functions."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
from threading import Lock


class Invalid(Exception):
    pass


def check(ok):
    if not ok:
        raise Invalid("invalid record or checkpoint")


def permit(ok):
    if not ok:
        raise PermissionError("not authorized")


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":")).encode("utf-8")


def hash_of(data):
    return sha256(data).hexdigest()


def tag(x):
    return type(x) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", x) is not None


@dataclass(frozen=True, slots=True)
class Domain:
    account: str
    assistant: str
    space: str
    project: str
    subject: str

    def __post_init__(self):
        check(all(tag(t) for t in asdict(self).values()))


@dataclass(frozen=True, slots=True)
class Note:
    ref: str
    writer: str
    title: str
    field: str
    day: int
    value: str
    prior: str = ""
    shareable: bool = False

    def __post_init__(self):
        check(tag(self.ref) and tag(self.writer) and self.ref.isalnum() and self.writer.isalnum())
        check(type(self.prior) is str and (self.prior == "" or (tag(self.prior) and self.prior.isalnum())))
        check(type(self.day) is int and 0 < self.day < 1000000)
        check(type(self.shareable) is bool)
        check(all(type(x) is str and x.isalnum() and len(x) <= 28
                  for x in (self.title, self.field)))
        check(type(self.value) is str and self.value.isprintable()
              and self.value.strip() and len(self.value.encode()) <= 2048)


@dataclass(frozen=True, slots=True)
class Point:
    book: str
    number: int
    seal: str

    def __post_init__(self):
        check(type(self.number) is int and self.number >= 0)
        for v, size in ((self.book, 32), (self.seal, 64)):
            check(type(v) is str and len(v) == size and re.fullmatch('[0-9a-f]+', v))

    def dump(self):
        return encode(asdict(self)).decode()

    @staticmethod
    def parse(text):
        return Point(**json.loads(text))


class _Index:
    """Deterministic projection of committed operations, never an authorization list."""
    def __init__(self, owner, book):
        self.owner = owner
        self.point = Point(book, 0, hash_of(encode(["cabinet/1", book, asdict(owner)])))
        self.notes = {}
        self.groups = {}
        self.successor = {}
        self.closed = set()
        self.origins = None
        self.import_epoch = 0
        self.body_keys = set()

    def active(self, title, field, day):
        return tuple(n for n in self.groups.get((title, field), ())
                     if n.day <= day and n.ref not in self.closed
                     and (n.ref not in self.successor or self.successor[n.ref].day > day))

    def confirm_share(self, actor, refs):
        permit(type(actor) is Domain and actor != self.owner and
               replace(self.owner, assistant=actor.assistant) == actor)
        permit(type(refs) is tuple and 0 < len(refs) <= 32 and all(map(tag, refs))
               and len(set(refs)) == len(refs))
        for ref in refs:
            item = self.notes.get(ref)
            permit(item is not None and item.shareable and
                   self.active(item.title, item.field, 999999) == (item,))

    def insert(self, n):
        check(n.ref not in self.notes)
        if n.prior:
            p = self.notes.get(n.prior)
            check(p is not None and p.ref not in self.closed and
                  p.ref not in self.successor and p.day < n.day and
                  (p.title, p.field) == (n.title, n.field))
            self.successor[p.ref] = n
        self.notes[n.ref] = n
        self.groups.setdefault((n.title, n.field), []).append(n)

    def reduce(self, event):
        kind = event[0]
        if kind == "put":
            _, fields = event
            n = Note(**fields)
            check(fields == asdict(n))
            check(not self.origins or n.prior not in self.origins.links)
            self.insert(n)
            self.body_keys.add(hash_of(n.value.encode()))
        elif kind == "capture/1":
            from intake import Sources
            if self.origins is None:
                self.origins = Sources()
            self.origins.add(self, event)
            self.body_keys.add(hash_of(event[1]["raw"].encode()))
        elif kind == "hide":
            _, ref = event
            check(ref in self.notes and ref not in self.closed)
            while self.notes[ref].prior:
                ref = self.notes[ref].prior
            while True:
                self.closed.add(ref)
                if ref not in self.successor:
                    break
                ref = self.successor[ref].ref
        elif kind == "permit":
            _, actor, refs = event
            self.confirm_share(Domain(**actor), tuple(refs))
        else:
            check(event == ["reset"])
            self.import_epoch += 1
        p = self.point
        self.point = Point(p.book, p.number + 1,
                           hash_of(encode([p.seal, p.number + 1, event])))


def regular(path):
    check(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)


def directory(path):
    check(path.is_dir() and not path.is_symlink()
          and not getattr(path, "is_junction", lambda: False)())


TEXT_FIELD = {"put": "value", "capture/1": "raw"}


def materialize(db, data):
    body = json.loads(data)
    check(encode(body) == data)
    if body[0] in TEXT_FIELD:
        digest = body[1].pop("text_id")
        row = db.execute("SELECT value FROM texts WHERE k=?", (digest,)).fetchone()
        check(row and hash_of(row[0].encode()) == digest)
        body[1][TEXT_FIELD[body[0]]] = row[0]
    return body


def write_event(db, state, event):
    state.reduce(event)
    packed = event
    if event[0] in TEXT_FIELD:
        record = event[1].copy()
        text = record.pop(TEXT_FIELD[event[0]])
        key = hash_of(text.encode())
        db.execute("INSERT OR IGNORE INTO texts VALUES(?,?)", (key, text))
        check(db.execute("SELECT value FROM texts WHERE k=?", (key,)).fetchone() == (text,))
        record["text_id"] = key
        packed = [event[0], record]
    p = state.point
    db.execute("INSERT INTO trail VALUES(?,?,?)", (p.number, encode(packed), p.seal))


def _make(folder, owner, book, events, expected):
    check(type(owner) is Domain)
    state = _Index(owner, book)
    folder = Path(folder).absolute()
    folder.mkdir(mode=0o700)  # Exclusive, on local storage under a private parent.
    part = folder / "building"
    db = sqlite3.connect(part, isolation_level=None)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN EXCLUSIVE")
        db.execute("CREATE TABLE header (domain BLOB, book TEXT)")
        db.execute("CREATE TABLE texts (k TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE trail (n INTEGER PRIMARY KEY, data BLOB NOT NULL, h TEXT NOT NULL)")
        db.execute("INSERT INTO header VALUES(?,?)", (encode(asdict(owner)), book))
        for event in events:
            write_event(db, state, event)
        check(expected is None or state.point == expected)
        db.execute("COMMIT")
        check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
    finally:
        db.close()
    part.rename(folder / "pages.sqlite")
    return state.point


def create(folder, owner):
    return _make(folder, owner, secrets.token_hex(16), (), None)


def restore(archive, destination, owner, latest, *, max_bytes=64*1024*1024):
    """latest must be supplied separately, by the trusted operator."""
    check(type(owner) is Domain and type(latest) is Point)
    archive = Path(archive)
    directory(archive)
    path = archive / "records.json"
    regular(path)
    # This local reader loads JSON in memory. Reject oversized archives
    # before allocation; offline large-store recovery needs a separate tool.
    check(type(max_bytes) is int and max_bytes>0)
    size=path.stat().st_size
    check(size <= max_bytes)
    with path.open("rb") as src:
        raw = src.read(size+1)
    check(len(raw) == size)
    payload = json.loads(raw)
    check(raw == encode(payload))
    version, identity, book, history = payload
    check(version == 1 and type(version) is int and type(history) is list)
    permit(identity == asdict(owner))
    check(book == latest.book and len(history) == latest.number)
    simulation = _Index(owner, book)
    for event in history:
        simulation.reduce(event)
    check(simulation.point == latest)
    return _make(destination, owner, book, history, latest)


class Cabinet:
    """One instance per host connection, one file per private authority.

    Reads and changes take the same SQLite write reservation. This deliberately
    trades read parallelism for an unambiguous order across local processes.
    """
    def __init__(self, folder, owner, checkpoint, *, recover_tail=False):
        check(type(owner) is Domain and type(checkpoint) is Point and type(recover_tail) is bool)
        directory(Path(folder))
        path = Path(folder).absolute() / "pages.sqlite"
        regular(path)
        self._gate = Lock()
        self._actor = owner
        self._book = checkpoint.book
        self._state = None
        self._db = sqlite3.connect(path.as_uri()+"?mode=rw", uri=True,
                                   isolation_level=None, timeout=5, check_same_thread=False)
        try:
            self._db.execute("PRAGMA trusted_schema=OFF")
            self._db.execute("PRAGMA synchronous=FULL")
            with self._turn() as state:
                check(self._db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
                check(self._db.execute("SELECT COUNT(*) FROM trail").fetchone() == (state.point.number,))
                check(len(state.body_keys) ==
                      self._db.execute("SELECT COUNT(*) FROM texts").fetchone()[0])
                if recover_tail and checkpoint.number < state.point.number:
                    if checkpoint.number:
                        check(self._db.execute("SELECT h FROM trail WHERE n=?",
                                               (checkpoint.number,)).fetchone() == (checkpoint.seal,))
                    else:
                        check(checkpoint == _Index(owner, self._book).point)
                else:
                    check(checkpoint == state.point)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        with self._gate:
            if self._db is not None:
                self._db.close()
            self._db = self._state = None

    @contextmanager
    def _turn(self,*,snapshot=False):
        with self._gate:
            db = self._db
            permit(db is not None)
            db.execute("BEGIN" if snapshot else "BEGIN IMMEDIATE")
            try:
                permit(db.execute("SELECT * FROM header").fetchall() ==
                       [(encode(asdict(self._actor)), self._book)])
                if self._state is None:
                    self._state = _Index(self._actor, self._book)
                state = self._state
                pos = state.point.number
                if pos:
                    check(db.execute("SELECT h FROM trail WHERE n=?", (pos,)).fetchone()
                          == (state.point.seal,))
                for n, data, digest in db.execute(
                        "SELECT n,data,h FROM trail WHERE n>? ORDER BY n", (pos,)):
                    state.reduce(materialize(db, data))
                    check((n, digest) == (state.point.number, state.point.seal))
                yield state
                db.execute("COMMIT")
            except BaseException:
                self._state = None
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    @contextmanager
    def _authorized_read(self, expected):
        # Only read in this fresh transaction. If obsolete, close this read-only
        # transaction normally before denying. Never yield stale state.
        with self._turn(snapshot=True) as current:
            if current.point == expected:
                yield current
                return
        raise PermissionError("stale reader")

    def point(self):
        with self._turn() as state:
            return state.point

    def post(self, *notes):
        with self._turn() as state:
            for n in notes:
                check(type(n) is Note)
                if n.ref in state.notes:
                    check(n == state.notes[n.ref])
                else:
                    write_event(self._db, state, ["put", asdict(n)])
            return state.point

    def hide(self, ref):
        with self._turn() as state:
            check(tag(ref))
            if ref not in state.closed:
                write_event(self._db, state, ["hide", ref])
            return state.point

    def cancel(self):
        with self._turn() as state:
            write_event(self._db, state, ["reset"])
            return state.point

    def reader(self, actor):
        permit(type(actor) is Domain and actor == self._actor)
        with self._turn() as state:
            point = state.point
        return self._query(point, None)

    def share(self, actor, refs):
        """Owner-only issuance. A new issuance invalidates all older readers."""
        with self._turn() as state:
            state.confirm_share(actor, refs)
            write_event(self._db, state, ["permit", asdict(actor), list(refs)])
            point = state.point
        return self._query(point, refs)

    def _query(self, bound, refs):
        def read(title, field, day=None):
            check(type(title) is str and type(field) is str)
            if refs is not None:
                permit(day is None)
            with self._authorized_read(bound) as state:
                if refs is not None:
                    # Only inspect the explicit grant, never search a private index.
                    return tuple(replace(state.notes[r], prior="")
                                 for r in refs if (state.notes[r].title, state.notes[r].field)
                                 == (title, field))
                check(day is None or (type(day) is int and 0 < day <= 999999))
                return state.active(title, field, day or 999999)
        return read

    def audit(self):
        with self._turn() as state:
            return [(i, materialize(self._db, data), digest)
                    for i, data, digest in self._db.execute("SELECT * FROM trail ORDER BY n")]

    def backup(self, target, *, max_bytes=64*1024*1024):
        check(type(max_bytes) is int and max_bytes>0)
        with self._turn() as state:
            events = [materialize(self._db, data) for data, in
                      self._db.execute("SELECT data FROM trail ORDER BY n")]
            verify = _Index(self._actor, self._book)
            for event in events:
                verify.reduce(event)
            check(verify.point == state.point)
            payload = encode([1, asdict(self._actor), self._book, events])
            check(len(payload) <= max_bytes)
            target = Path(target)
            target.mkdir(mode=0o700)
            temp = target / "writing"
            with temp.open("xb") as out:
                out.write(payload)
                out.flush()
                os.fsync(out.fileno())
            temp.rename(target / "records.json")
            return state.point

    def attach(self, actor, factory):
        """Trusted owner-only adapter. Keep the projection inside the host."""
        with self._turn() as state:
            permit(type(actor) is Domain and actor == self._actor)
            point = state.point
            handler = factory(tuple(n for n in state.notes.values() if n.ref not in state.closed))

        def ask(text):
            permit(type(text) is str)
            with self._authorized_read(point):
                return handler(text)
        return ask


if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        folder = Path(tmp)/"fresh"
        me = Domain("operator", "owl", "studio", "rain", "team")
        mark = create(folder, me)
        with Cabinet(folder, me, mark) as book:
            latest = book.post(Note("x", "writer", "雨伞", "图案", 1, "云"))
            book.backup(Path(tmp)/"copy")
        restore(Path(tmp)/"copy", Path(tmp)/"again", me, latest)
        with Cabinet(Path(tmp)/"again", me, latest) as book:
            print(book.reader(me)("雨伞", "图案")[0].value)
