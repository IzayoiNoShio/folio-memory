"""Trusted stdio child, never attach these streams to a model directly."""
import json,secrets,sys
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from cabinet import Cabinet,Domain,Point
from pipe08 import serve,encode,Local,unique
from lease09 import check,require,binding

class Guard:
    def __init__(self,auth,reader,writer):
        self.auth,self.reader,self.writer=auth,reader,writer
        self.done=False

    def readline(self,n):
        if self.done:return b""
        raw=self.reader.readline(n)
        if raw:check(*self.auth)
        return raw

    def write(self,data):
        status=json.loads(data)["status"]
        if status in ("closed","rebind","denied","revoked"):
            self.done=True
        else:
            check(*self.auth)
        self.writer.write(data)

    def flush(self):
        self.writer.flush()

def worker(reader,writer):
    # Only the supervisor sends the bootstrap descriptor on this private pipe.
    channel=secrets.token_hex(32)
    writer.write(encode({"challenge":channel})+b"\n")
    writer.flush()
    cfg=json.loads(reader.readline(4096),object_pairs_hook=unique)
    require(set(cfg)=={"day","owner","head","folder","ledger","epoch"})
    actor,head=Domain(**cfg["owner"]),Point(**cfg["head"])
    folder,day=cfg["folder"],cfg["day"]
    scope=binding(actor,head,folder,day)
    auth=(cfg["ledger"],cfg["epoch"],channel,scope)
    check(*auth,consume=True)
    guard=Guard(auth,reader,writer)
    with Cabinet(folder,actor,head) as book:
        view=Local(book,actor,day)
        check(*auth)
        serve(view,guard,guard,allow_export=False)

if __name__=="__main__":
    try:worker(sys.stdin.buffer,sys.stdout.buffer)
    except Exception:
        raise SystemExit(2) from None
