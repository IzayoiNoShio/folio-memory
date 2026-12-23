"""Local authority. Only a trusted supervisor may issue or revoke grants."""
import hashlib,json,secrets,sqlite3,time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from cabinet import Domain,Point,regular,directory
import os

# Application identifier distinguishes a dedicated ledger from a data store.
APP_ID=0x464C4131

def require(condition):
    if not condition:
        raise PermissionError("authorization unavailable")

def binding(owner,head,path,day):
    require(type(owner) is Domain and type(head) is Point and type(day) is int and day>0)
    raw=json.dumps([asdict(owner),asdict(head),str(Path(path).resolve(strict=True)),day],
                   sort_keys=True,separators=(",",":")).encode()
    return hashlib.sha256(raw).hexdigest()

@contextmanager
def transaction(path,create=False,*,read=False):
    path=Path(path).absolute()
    directory(path.parent)
    fresh=False
    if create:
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            fresh=True
    regular(path)
    target=path.as_uri()
    db=sqlite3.connect(target+("?mode=ro" if read else "?mode=rw"),
                       timeout=.5,uri=True,isolation_level=None)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN" if read else "BEGIN IMMEDIATE")
        marker=db.execute("PRAGMA application_id").fetchone()[0]
        if fresh:
            require(marker==0 and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone())
            db.execute("PRAGMA application_id="+str(APP_ID))
        else:
            require(marker==APP_ID)
            if create:
                require(set(db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))==
                        {("table","boot"),("table","grants")})
        yield db
        db.commit()
    finally:
        db.close()

class Supervisor:
    """One instance per trusted host lifetime. Boot invalidates every old pipe."""
    def __init__(self,path):
        self.path=Path(path).absolute()
        self.epoch=secrets.token_hex(16)
        with transaction(path,True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS boot(id INTEGER PRIMARY KEY CHECK(id=1),epoch TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS grants(channel TEXT PRIMARY KEY,scope TEXT,wall REAL,tick REAL,ttl INTEGER,used INTEGER)")
            db.execute("DELETE FROM grants")
            db.execute("INSERT OR REPLACE INTO boot VALUES(1,?)",(self.epoch,))

    def approve(self,channel,scope,ttl):
        require(type(ttl) is int and 1<=ttl<=600 and type(channel) is str and len(channel)==64)
        with transaction(self.path) as db:
            require(db.execute("SELECT epoch FROM boot").fetchall()==[(self.epoch,)])
            db.execute("INSERT INTO grants VALUES(?,?,?,?,?,0)",
                       (channel,scope,time.time(),time.monotonic(),ttl))

    def revoke(self,scope):
        with transaction(self.path) as db:
            require(db.execute("SELECT epoch FROM boot").fetchall()==[(self.epoch,)])
            db.execute("UPDATE grants SET used=2 WHERE scope=?",(scope,))

def check(path,epoch,channel,scope,consume=False):
    with transaction(path,read=not consume) as db:
        row=db.execute("SELECT wall,tick,ttl,used FROM grants JOIN boot ON boot.id=1 "
                       "WHERE epoch=? AND channel=? AND scope=?",(epoch,channel,scope)).fetchone()
        require(row is not None)
        wall,tick,ttl,used=row
        require(used==(0 if consume else 1) and 0<=time.time()-wall<ttl
                and 0<=time.monotonic()-tick<ttl)
        if consume:
            db.execute("UPDATE grants SET used=1 WHERE channel=?",(channel,))
