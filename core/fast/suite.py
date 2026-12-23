"""Only the demo commands below supply synthetic identity and source data."""
import argparse,json,sys,tempfile
from pathlib import Path
from dataclasses import asdict
sys.path.insert(0,str(Path(__file__).resolve().parent))
from folio10 import Host,Store,Point,VERSION
from scene06 import OWNER,stream

def seed(root,n=64):
    pages=stream(n)
    s=Store.new(OWNER,root)
    get=lambda i:(OWNER,pages[i])
    s,r=s.ingest("river",list(pages),get)
    if r.through!=len(pages):raise RuntimeError("incomplete")
    return s

def save(pin,store):
    with pin.open("x",encoding="utf8") as f:
        json.dump(asdict(store.head),f)

def workflow(area):
    live=seed(area/"live")
    pages=stream(64)
    again,r=live.ingest("river",[1,2],lambda i:(OWNER,pages[i]))
    if r.added or again!=live:raise RuntimeError("duplicate")
    print("导入与重放核验通过，重复新增",r.added)
    h=Host(area/"authority")
    q="枫桥灯的颜色呢"
    with h.approved(live,20,ttl=90) as a,h.approved(live,20,ttl=90) as b:
        got=a(q)
        src=got["data"]["sources"][0]
        proof=live.evidence(src["ref"],20)
        if (proof.quote,proof.revision)!=(src["quote"],src["v"]):raise RuntimeError("proof")
        print("当前",proof.quote,"来源",proof.message,"版本",proof.revision)
        if a("材质呢")["data"] is None or b("材质呢")["data"] is not None:
            raise RuntimeError("focus")
        h.revoke(live,20)
        if any(ask(q)["status"]!="denied" for ask in (a,b)):raise RuntimeError("revocation")
        print("两个进程均拒绝后续取证")
    expected=live.backup(area/"backup")
    restored=Store.recover(OWNER,area/"backup",area/"recovered",expected)
    if restored.evidence("c",20)!=proof:raise RuntimeError("recovery")
    h=Host(area/"authority")
    with h.approved(restored,5,ttl=90) as c:
        prior=c(q)["data"]["sources"][0]
        if prior["ref"]!="a":raise RuntimeError("historical version")
        print("恢复后重新批准第 5 天的历史视图",prior["quote"])
    print("PASS",VERSION)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=["demo","init","chat","backup","restore"])
    p.add_argument("area",type=Path,nargs="?")
    p.add_argument("--restored",action="store_true")
    a=p.parse_args()
    if a.action=="demo":
        if a.area or a.restored:p.error("demo requires no directory")
        with tempfile.TemporaryDirectory() as d:workflow(Path(d))
        return
    if not a.area or a.restored and a.action!="chat":p.error("invalid demo options")
    area=a.area.absolute()
    pin=area/"checkpoint.json"
    if a.action=="init":
        area.mkdir(mode=0o700)
        save(pin,seed(area/"live"))
        print("已新建虚构资料")
        return
    from cabinet import regular,directory
    directory(area)
    regular(pin)
    if pin.stat().st_size>4096:raise ValueError("checkpoint size")
    point=Point(**json.loads(pin.read_text("utf8")))
    s=Store(OWNER,area/("recovered" if a.restored else "live"),point)
    if a.action=="backup":
        if s.backup(area/"archive")!=point:raise RuntimeError("checkpoint")
        print("已备份，不含授权账本")
    elif a.action=="restore":
        Host(area/"authority")
        Store.recover(OWNER,area/"archive",area/"recovered",point)
        print("已恢复至新目录，需重新授权")
    else:
        h=Host(area/"authority")
        print("虚构会话。枫桥灯的颜色呢？ → 材质呢？ 空行关闭")
        with h.approved(s,20,ttl=300) as ask:
            while True:
                line=sys.stdin.readline(122)
                if len(line)>121 or len(line.rstrip("\r\n"))>120:
                    raise ValueError("line size")
                if not line.strip():break
                r=ask(line.strip())
                print(json.dumps(r,ensure_ascii=False))
                if r["status"]!="result":break
            h.revoke(s,20)

if __name__=="__main__":
    try:main()
    except Exception as e:
        print("停止。请检查目录、检查点与授权。",type(e).__name__,file=sys.stderr)
        sys.exit(1)
