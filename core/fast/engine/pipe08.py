"""Private host pipe. Do not expose its lifecycle operations to a model."""
import json,secrets,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
from natural07 import Local,Budget
from select06 import acceptable


def demand(ok):
    if not ok:
        raise ValueError("protocol")


def unique(pairs):
    d=dict(pairs)
    demand(len(d)==len(pairs))
    return d


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode()


def serve(view,reader,writer,*,allow_export=False,limit=256):
    """One trusted host per pipe. Scope and snapshot fixed before first frame."""
    demand(type(view) is Local and type(allow_export) is bool)
    Budget(limit)
    nonce=secrets.token_hex(16)
    number=1
    active=None
    def send(status,**more):
        writer.write(encode(dict(v=1,status=status,**more))+b"\n")
        writer.flush()
    try:
        send("hello",nonce=nonce,cap=limit,export=allow_export)
        while True:
            line=reader.readline(4097)
            if not line:
                return
            demand(len(line)<=4096 and line.endswith(b"\n"))
            msg=json.loads(line.decode(),object_pairs_hook=unique)
            demand(type(msg)==dict and type(msg["v"])==int and msg["v"]==1
                   and type(msg["seq"])==int and msg["seq"]==number and msg["nonce"]==nonce)
            op=msg["op"]
            extra={"open":{"budget"},"ask":{"text","sid"},"export":{"text","sid"},
                   "close":{"sid"},"revoke":set()}[op]
            demand(set(msg)==extra|{"v","nonce","seq","op"})
            seq=number
            number+=1
            if op=="revoke":
                if active:
                    active.close()
                    active=None
                send("revoked",seq=seq)
                return
            if op=="open":
                demand(active is None and type(msg["budget"])==int and 0<=msg["budget"]<=limit)
                active=view.session(Budget(msg["budget"]))
                sid=secrets.token_hex(16)
                send("opened",seq=seq,sid=sid)
                continue
            demand(active is not None and msg["sid"]==sid)
            if op=="close":
                active.close()
                active=None
                send("closed",seq=seq)
                continue
            demand(acceptable(msg["text"]))
            msg["text"].encode("utf8")
            demand(op!="export" or allow_export)
            answer=active.ask(msg["text"])
            if answer.reason in ("expired","revoked","closed","unavailable","busy","time-binding-required","invalid"):
                send("rebind",seq=seq)
                return
            data=json.loads(answer.packet) if answer.packet else None
            if data:
                demand(encode(data)==answer.packet and data["kind"]=="untrusted_data")
            if op=="export" and data:
                # Export only this response. Never return authority or the raw turn.
                for item in data["sources"]:
                    c=view._cite(item["ref"],view._day)
                    demand(c and c.checkpoint==view._point and c.quote==item["quote"]
                           and c.revision==item["v"] and c.day==item["day"])
                    item.update(begin=c.begin,end=c.end,message=c.message,stream=c.stream)
                if len(encode(data))>active._budget.bytes:
                    active.close()
                    send("rebind",seq=seq)
                    return
            view._check()
            send("result",seq=seq,reason=answer.reason,bytes=len(encode(data)) if data else 0,data=data)
    except (Exception,):
        send("denied")
    finally:
        if active:
            active.close()


def fixture(path,scope):
    from scene06 import Domain,page,Cabinet,create,Feed
    demand(scope in ("harbor","studio"))
    owner=Domain("demo","boat" if scope=="harbor" else "reed","lab",scope,"crew")
    rows=[("h","蓝湾号|颜色|橘红",""),("m","蓝湾号|材质|杉木",""),
          ("b","蓝湾号角|颜色|银白",""),("n","航海课|地点|南馆",""),
          ("t","航海课|时间|九点",""),("r","航海课堂|地点|北馆",""),
          ("p","修琴班|地点|东厅",""),("s","修琴班|时间|六点","")]
    item=page(1,rows if scope=="harbor" else [("h","蓝湾号|颜色|紫色","")])
    with Cabinet(path,owner,create(path,owner)) as b:
        pt=Feed(b,owner,"river",lambda i:(owner,item)).apply([1]).point
    return Cabinet(path,owner,pt),owner


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--demo",required=True,choices=("harbor","studio"))
    p.add_argument("--allow-export",action="store_true")
    a=p.parse_args()
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        cabinet,owner=fixture(Path(tmp)/"fiction",a.demo)
        with cabinet:
            serve(Local(cabinet,owner,20),sys.stdin.buffer,sys.stdout.buffer,
                  allow_export=a.allow_export)
