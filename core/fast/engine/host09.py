"""Trusted parent. Expose only the lookup text argument via a tool schema."""
import sys,subprocess,json,tempfile
from dataclasses import asdict
from pathlib import Path
from threading import Lock,Timer
from contextlib import contextmanager
from time import monotonic
import sqlite3
from cabinet import regular,directory
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from host08 import Client
from pipe08 import fixture,encode
from lease09 import Supervisor,binding,check,require

def setup(base,name):
    path=Path(base)/name
    book,actor=fixture(path,name)
    with book:return actor,book.point(),path,20

class Connection(Client):
    """Explicit owner approval is required before constructing each instance."""
    def __init__(self,admin,target,ttl=120,*,timeout=8,startup_timeout=20):
        for value in (timeout,startup_timeout):
            require(type(value) in (int,float) and .05<=value<=120)
        self.timeout=timeout
        self._single=Lock()
        self._dead=False
        self._probe=None
        actor,head,path,day=target
        path=Path(path)
        self.scope=binding(*target)
        self.lock=Lock()
        self.seq=0
        self.sid=None
        self.proc=subprocess.Popen([sys.executable,"-I","-B","-X","utf8",str(root/"gateway09.py")],
              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            with self._deadline(startup_timeout):
                self._start(admin,actor,head,path,day,ttl)
        except BaseException:
            self.stop()
            raise

    @contextmanager
    def _deadline(self,seconds):
        # Single owner per connection. Disarm with a lock so a late timer
        # cannot terminate a later request. Never target a PID supplied by data.
        gate=Lock()
        armed=True
        end=monotonic()+seconds
        def expire():
            with gate:
                if armed:
                    self._dead=True
                    self.proc.kill()
        timer=Timer(seconds,expire)
        timer.daemon=True
        timer.start()
        try:
            yield
        finally:
            with gate:
                armed=False
                timer.cancel()
        if self._dead or monotonic()>=end:
            raise TimeoutError("request expired")

    def stop(self):
        self._dead=True
        self.sid=None
        if self._probe is not None:
            self._probe.close()
            self._probe=None
        if self.proc.poll() is None:
            try:self.proc.stdin.close()
            except OSError:pass
            try:self.proc.wait(timeout=.4)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        for stream in (self.proc.stdin,self.proc.stdout):
            try:stream.close()
            except OSError:pass

    def _start(self,admin,actor,head,path,day,ttl):
            challenge=self.receive()["challenge"]
            self.auth=(admin.path,admin.epoch,challenge,self.scope)
            admin.approve(challenge,self.scope,ttl)
            # Pin a read-only connection before the worker opens its view.
            directory(path)
            self._file=path.absolute()/"pages.sqlite"
            regular(self._file)
            self._identity=self._file.stat()
            self._head=head
            db=self._probe=sqlite3.connect(self._file.as_uri()+"?mode=ro",uri=True,
                timeout=.5,isolation_level=None,check_same_thread=False)
            db.execute("PRAGMA trusted_schema=OFF")
            require(db.execute("PRAGMA journal_mode").fetchone()==("delete",))
            self._generation=db.execute("PRAGMA data_version").fetchone()
            cfg=dict(owner=asdict(actor),head=asdict(head),folder=str(path.resolve()),day=day,
                     ledger=str(admin.path.resolve()),epoch=admin.epoch)
            self.proc.stdin.write(encode(cfg)+b"\n")
            self.proc.stdin.flush()
            self.hello=self.receive()
            require(self.hello["status"]=="hello")
            self.call("open",budget=256)

    def _release(self,result):
        # No database locks during IPC. A new short rollback-journal read
        # snapshot pins the checked book until the final grant read returns.
        db=self._probe
        db.execute("BEGIN")
        try:
            last=db.execute("SELECT n,h FROM trail ORDER BY n DESC LIMIT 1").fetchone()
            expected=(self._head.number,self._head.seal) if self._head.number else None
            require(last==expected)
            require(db.execute("PRAGMA journal_mode").fetchone()==("delete",))
            require(db.execute("PRAGMA data_version").fetchone()==self._generation)
            regular(self._file)
            current=self._file.stat()
            require((current.st_dev,current.st_ino)==(self._identity.st_dev,self._identity.st_ino))
            check(*self.auth)
        finally:
            db.rollback()
        return result

    def lookup(self,text):
        denied={"status":"denied","data":None,"bytes":0}
        if not self._single.acquire(blocking=False):
            return denied
        try:
            if self._dead:return denied
            require(type(text) is str and self.sid is not None and 0<len(text)<=120 and text.isprintable())
            with self._deadline(self.timeout):
                check(*self.auth)
                r=super().lookup(text)
                require(r["status"]=="result")
                return self._release(r)
        except Exception:
            self.stop()
            return denied
        finally:
            self._single.release()

if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=root) as area:
        admin=Supervisor(Path(area)/"authority.sqlite")
        target=setup(area,"harbor")
        with Connection(admin,target) as a,Connection(admin,target) as b:
            print("虚构演示。两个独立进程持有同一范围的独立许可。")
            print("可问 航海课在哪儿？ 或 几点开始呀？ 空行撤销两条连接。")
            for line in sys.stdin:
                if not line.strip():break
                result=a.lookup(line.strip())
                print(json.dumps(result,ensure_ascii=False),flush=True)
                if result["status"]!="result":break
            admin.revoke(a.scope)
            print("撤权后",a.lookup("航海课地点")["status"],b.lookup("航海课地点")["status"])
