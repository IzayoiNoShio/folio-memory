"""Pause strictly after a successful child result and before final host checks."""
import sys,time,sqlite3,tempfile
from pathlib import Path
from threading import Thread,Event
if not __debug__:raise SystemExit("assertions required")
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/"fast"))
from suite import seed,Host
from host09 import Connection
from lease09 import Supervisor
from cabinet import Note

def exercise(path,mode):
    path.mkdir()
    s=seed(path/'store')
    admin=Supervisor(path/'ledger')
    t=(s.owner,s.head,s.folder,20)
    ready,resume=Event(),Event()
    class Paused(Connection):
        def _release(self,result):
            assert result["data"]["sources"][0]["ref"]=="c"
            ready.set()
            assert resume.wait(6)
            return super()._release(result)
    q="枫桥灯的颜色呢"
    with Paused(admin,t) as c:
        out=[]
        th=Thread(target=lambda:out.append(c.lookup(q)))
        th.start()
        try:
            assert ready.wait(6)
            if mode=="revoke":admin.revoke(c.scope)
            if mode=="hide":
                with s.open() as book:book.hide("c")
            if mode=="append":
                with s.open() as book:book.post(Note("extra","host","花朵","数量",19,"五"))
            if mode=="corrupt":
                db=sqlite3.connect(s.folder/'pages.sqlite')
                try:
                    with db:assert db.execute("UPDATE texts SET value='damaged' WHERE instr(value,'琥珀')>0").rowcount
                finally:db.close()
        finally:
            resume.set()
            th.join(timeout=8)
        assert len(out)==1 and not th.is_alive()
        sent=bool(out[0]["data"])
        again=bool(c.lookup(q)["data"])
        print(mode,"in_flight",sent,"next",again)
        return sent,again

def wrong_file(path):
    store=seed(path)
    db=path/"pages.sqlite"
    before=db.read_bytes()
    try:Supervisor(db)
    except Exception:pass
    print("unrelated file unchanged",before==db.read_bytes())
    return before==db.read_bytes()

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        results=[exercise(p/name,name) for name in ("revoke","hide","append","corrupt")]
        unchanged=wrong_file(p/"collision")
        if "--observe" not in sys.argv:
            assert unchanged and results==[(False,False)]*4
