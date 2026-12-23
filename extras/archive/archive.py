"""Folio Archive lab. One trusted owner, one dedicated local inbox per vault."""
import argparse
import base64
from contextlib import contextmanager, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import tempfile
import time

CHUNK = 65536
LIMIT = 128 * 1024 * 1024
NAME = re.compile(r"([a-z][a-z0-9]{0,29})(?:--[a-z0-9_-]{1,40})?\.log")
SCHEMA = """
CREATE TABLE config(domain TEXT, vault TEXT, folder TEXT, paused INTEGER);
CREATE TABLE events(n INTEGER PRIMARY KEY, src TEXT, info TEXT, seal TEXT);
CREATE INDEX history ON events(src,n);
CREATE TABLE chunks(hash TEXT PRIMARY KEY, body BLOB) WITHOUT ROWID;
CREATE TRIGGER frozen BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER retain BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable'); END;
"""


def publish(scratch, target):
    # Windows rename refuses existing destinations. POSIX rename would replace them.
    if os.name != "nt":
        scratch.chmod(0o600)
    if os.name == "nt":
        os.rename(scratch, target)
    else:
        os.link(scratch, target)


class Invalid(Exception):
    pass


def check(ok):
    if not ok:
        raise Invalid("invalid binding or damaged archive")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(data):
    return sha256(data).hexdigest()


def plain(path, directory=False):
    st = path.lstat()
    check(not getattr(st, "st_file_attributes", 0) & 1024)
    check(stat.S_ISDIR(st.st_mode) if directory else
          stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
    return st


def clean(path):
    p = Path(path).absolute()
    check(".." not in p.parts)
    for parent in reversed(p.parents):
        plain(parent, True)
    return p


def domain(text):
    fields = text.split("/")
    check(len(fields) == 5 and all(re.fullmatch("[a-z][a-z0-9]{0,23}", f) for f in fields))
    return text


def identity(folder):
    st = plain(folder, True)
    check(st.st_ino != 0)
    return encode([str(folder.resolve()), st.st_dev, st.st_ino])


def initialize(path, scope):
    domain(scope)
    root = clean(path)
    root.mkdir(mode=0o700)
    box = root / "inbox"
    box.mkdir(mode=0o700)
    db = root / "archive.sqlite"
    db.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO config VALUES (?,?,?,0)",
                     (scope, secrets.token_hex(16), identity(box)))
    return box


def change_clock(f):
    if os.name != "nt":
        return os.fstat(f.fileno()).st_ctime_ns
    # Windows st_ctime may mean creation. Ask for NTFS ChangeTime explicitly.
    import ctypes as c
    import msvcrt
    data = (c.c_int64 * 5)()
    query = c.WinDLL("kernel32").GetFileInformationByHandleEx
    query.argtypes = [c.c_void_p, c.c_int, c.c_void_p, c.c_ulong]
    ok = query(msvcrt.get_osfhandle(f.fileno()), 0, c.byref(data), c.sizeof(data))
    return data[3] if ok and data[3] else None


def stamp(f, path):
    st = os.fstat(f.fileno())
    link = plain(path)
    check(st.st_ino and os.path.samestat(st, link) and st.st_nlink == 1)
    check(st.st_size <= LIMIT)
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, change_clock(f)]


def seal(scope, vault, seq, src, info):
    return digest(encode([scope, vault, seq, src, info]).encode())


def checked(row, scope, vault):
    n, src, data, expected = row
    check(expected == seal(scope, vault, n, src, data))
    return dict(json.loads(data), sequence=n, source=src, seal=expected)


def chunk(db, key):
    row = db.execute("SELECT body FROM chunks WHERE hash=?", (key,)).fetchone()
    check(row and digest(row[0]) == key)
    return row[0]


def blocks(db, item):
    h = sha256()
    total = 0
    for key in item["chunks"]:
        b = chunk(db, key)
        total += len(b)
        h.update(b)
        yield b
    check(total == item["bytes"] and h.hexdigest() == item["sha256"])


class Archive:
    """Only a trusted caller chooses the vault and scope. No authentication here."""
    def __init__(self, root, scope):
        self.root = clean(root)
        self.scope = domain(scope)
        self.box = self.root / "inbox"
        self.file = self.root / "archive.sqlite"
        plain(self.root, True)
        self.vault = None
        with self.transaction(allow_pause=True):
            pass

    @contextmanager
    def transaction(self, allow_pause=False):
        plain(self.root, True)
        plain(self.file)
        for suffix in ("-journal", "-wal", "-shm"):
            side = self.file.with_name(self.file.name + suffix)
            if os.path.lexists(side):
                plain(side)
        with closing(sqlite3.connect(self.file.as_uri()+"?mode=rw", uri=True,
                                     timeout=3, isolation_level=None)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            check(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
            db.execute("BEGIN IMMEDIATE")
            try:
                (binding,) = db.execute("SELECT * FROM config").fetchall()
                scope, vault, folder, paused = binding
                check(scope == self.scope and self.vault in (None, vault))
                self.vault, self.folder = vault, folder
                if not allow_pause and paused != 0:
                    raise PermissionError("paused")
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def pause(self, value=True):
        with self.transaction(allow_pause=True) as db:
            db.execute("UPDATE config SET paused=?", (int(value),))

    def listing(self):
        check(identity(self.box) == self.folder)
        names = {}
        for p in self.box.iterdir():
            if not p.name.lower().endswith(".log"):
                continue
            match = NAME.fullmatch(p.name)
            check(match)
            names.setdefault(match[1], []).append(p)
        return names

    def latest(self, db, src):
        row = db.execute("SELECT * FROM events WHERE src=? ORDER BY n DESC LIMIT 1",
                         (src,)).fetchone()
        return checked(row, self.scope, self.vault) if row else None

    def record(self, db, src, path, mark, keys, checksum):
        last = db.execute("SELECT n,seal FROM events ORDER BY n DESC LIMIT 1").fetchone()
        n, previous = (last[0]+1,last[1]) if last else (1,"")
        data = encode(dict(previous=previous, observed_ns=time.time_ns(),
                           kind="snapshot" if path else "missing",
                           filename=path.name if path else None, stamp=mark,
                           bytes=mark[2] if mark else 0, chunks=keys, sha256=checksum))
        db.execute("INSERT INTO events VALUES (?,?,?,?)",
                   (n,src,data,seal(self.scope, self.vault, n, src, data)))

    def capture(self, db, src, path, stats, full):
        before = self.latest(db, src)
        plain(path)
        with path.open("rb") as f:
            mark = stamp(f, path)
            if (before and not full and mark[-1] is not None
                    and before["filename"] == path.name and before["stamp"] == mark):
                return "skipped"
            keys, h, size = [], sha256(), 0
            while b := f.read(CHUNK):
                size += len(b)
                stats["read_bytes"] += len(b)
                check(size <= LIMIT)
                h.update(b)
                key = digest(b)
                keys.append(key)
                if not db.execute("INSERT OR IGNORE INTO chunks VALUES (?,?)",(key,b)).rowcount:
                    check(chunk(db, key) == b)
            check(stamp(f, path) == mark and size == mark[2])
            check(identity(self.box) == self.folder)
            if (before and before["filename"] == path.name and before["stamp"] == mark
                    and before["sha256"] == h.hexdigest()):
                return "skipped"
            self.record(db, src, path, mark, keys, h.hexdigest())
            return "saved"

    def once(self, full=False):
        stats = dict(read_bytes=0, saved=0, skipped=0, missing=0, failed=0)
        with self.transaction() as db:
            names = self.listing()
            known = {r[0] for r in db.execute("SELECT DISTINCT src FROM events")}
        for src in sorted(set(names) | known):
            try:
                with self.transaction() as db:
                    check(identity(self.box) == self.folder)
                    if src in names:
                        check(len(names[src]) == 1)
                        action = self.capture(db, src, names[src][0], stats, full)
                    else:
                        # Missing is an observation, never an instruction to erase.
                        if self.latest(db, src)["kind"] == "missing":
                            continue
                        check(src not in self.listing())
                        self.record(db, src, None, None, [], digest(b""))
                        action = "missing"
                stats[action] += 1
            except (Invalid, OSError, sqlite3.Error, ValueError):
                stats["failed"] += 1
        return stats

    def records(self, db):
        previous = ""
        for n, row in enumerate(db.execute("SELECT * FROM events ORDER BY n"),1):
            item = checked(row, self.scope, self.vault)
            check(item["sequence"] == n and item["previous"] == previous)
            previous = item["seal"]
            yield item

    def verify(self, expected=None):
        with self.transaction() as db:
            check(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)])
            point = [self.vault, 0, ""]
            for item in self.records(db):
                for _ in blocks(db, item):
                    pass
                point = [self.vault, item["sequence"], item["seal"]]
            check(expected is None or point == expected)
            return point

    def read(self, number):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM events WHERE n=?", (number,)).fetchone()
            check(row)
            item = checked(row, self.scope, self.vault)
            check(item["kind"] == "snapshot")
            return item, b"".join(blocks(db, item))

    def export(self, target):
        target = clean(target)
        check(not target.is_relative_to(self.root))
        with self.transaction() as db, tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            scratch = Path(tmp)/"out"
            with scratch.open("xb") as out:
                def emit(row):
                    out.write((encode(row)+"\n").encode())
                emit(dict(schema="folio.archive.1", scope=self.scope, vault=self.vault))
                for item in self.records(db):
                    emit(item)
                    for i,b in enumerate(blocks(db,item)):
                        emit(dict(sequence=item["sequence"], index=i,
                                  base64=base64.b64encode(b).decode()))
                out.flush()
                os.fsync(out.fileno())
            publish(scratch, target)  # atomic publish, refuses existing targets

    def backup(self, target):
        """Separate local snapshot. Store returned pin in a different trust boundary."""
        target = clean(target)
        check(not target.is_relative_to(self.root))
        with self.transaction(), tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            scratch = Path(tmp)/"snapshot"
            with closing(sqlite3.connect(self.file.as_uri()+"?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(scratch)) as dest:
                    src.backup(dest)
            pin = file_hash(scratch)
            publish(scratch, target)
            return pin


def file_hash(path):
    with path.open("rb") as f:
        return sha256_stream(f)


def sha256_stream(f):
    h = sha256()
    while block := f.read(CHUNK):
        h.update(block)
    return h.hexdigest()


def restore(snapshot, pin, destination, scope):
    """Restore into an empty, new inbox. No acquisition authority transfers."""
    import shutil
    snapshot = clean(snapshot)
    plain(snapshot)
    target = clean(destination)
    domain(scope)
    check(file_hash(snapshot) == pin)
    target.mkdir(mode=0o700)
    box = target / "inbox"
    box.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=target) as staging:
        dbfile = Path(staging) / "archive.sqlite"
        shutil.copyfile(snapshot, dbfile)
        check(file_hash(dbfile) == pin)
        test = Archive(staging, scope)
        with test.transaction(allow_pause=True) as db:
            db.execute("UPDATE config SET folder=?, paused=0", (identity(box),))
        point = test.verify()
        test.pause()
        publish(dbfile, target / "archive.sqlite")
    return point


DEMO = "lab/birch/stage/gallery/house"


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)/"vault"
        box = initialize(root, DEMO)
        source = box/"s1--garden.log"
        source.write_bytes("春灯|材质|纸".encode())
        for step in ("first", "unchanged", "append"):
            if step == "append":
                with source.open("ab") as f:
                    f.write(b"\r\nfictional event")
            print(step, Archive(root, DEMO).once())
        a = Archive(root, DEMO)
        a.export(Path(tmp)/"samples.jsonl")
        point = a.verify()
        pin = a.backup(Path(tmp)/"save")
        check(restore(Path(tmp)/"save", pin, Path(tmp)/"restored", DEMO) == point)
        print("PASS export + recovery, restored scanner paused")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["demo","init","once","audit","pause","resume",
                                     "verify","export","backup","restore"])
    p.add_argument("root",nargs="?",type=Path)
    p.add_argument("--domain")
    p.add_argument("--file",type=Path)
    p.add_argument("--pin")
    opt = p.parse_args()
    if opt.action == "demo":
        demo()
        return
    check(opt.root and opt.domain)
    if opt.action == "init":
        initialize(opt.root,opt.domain)
    elif opt.action == "restore":
        check(opt.file and opt.pin)
        restore(opt.file,opt.pin,opt.root,opt.domain)
        print("restored paused")
    else:
        a = Archive(opt.root,opt.domain)
        if opt.action in ("pause","resume"):
            a.pause(opt.action == "pause")
        elif opt.action in ("once","audit"):
            result = a.once(opt.action == "audit")
            print(encode(result))
            if result["failed"]:
                raise SystemExit(2)
        elif opt.action == "verify":
            print(encode(a.verify()))
        elif opt.action == "backup":
            check(opt.file)
            print(a.backup(opt.file))
        else:
            check(opt.file)
            a.export(opt.file)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("stopped",type(e).__name__)
        raise SystemExit(1)
