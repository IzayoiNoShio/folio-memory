"""Synthetic recovery and limits, no external accounts or databases."""
import sqlite3,tempfile,sys,os
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/"fast"))
from suite import seed,Host,Store
from cabinet import Invalid
from lease09 import Supervisor
from origin import validate,Rejected
from scene06 import page
from dataclasses import replace
if not __debug__:raise SystemExit("assertions required")
def reject(fn,*args,**kw):
    try:fn(*args,**kw)
    except (PermissionError,Invalid,Rejected,sqlite3.Error):return
    raise AssertionError("expected rejection")

with tempfile.TemporaryDirectory() as d:
    p=Path(d)
    s=seed(p/'demo')
    proof=s.evidence("c",20)
    reject(s.backup,p/"tiny",max_bytes=10)
    assert not (p/"tiny").exists()
    pin=s.backup(p/"saved")
    reject(Store.recover,s.owner,p/'saved',p/'bad',pin,max_bytes=10)
    assert not (p/"bad").exists()
    clone=Store.recover(s.owner,p/'saved',p/'clone',pin)
    assert clone.evidence("c",20)==proof
    item=page(1,[("f","桌子|位置|角落","")])
    reject(validate,replace(item,raw="字"*22000))
    h=Host(p/"auth")
    if os.name=="posix":
        assert not (p/"auth").stat().st_mode & 0o077
    with h.approved(clone,20,ttl=30) as query:
        assert query("问"*121)==dict(status="denied",data=None,bytes=0)
    bad=p/"bad-ledger"
    bad.write_bytes(b"broken")
    reject(Supervisor,bad)
    assert bad.read_bytes()==b"broken"
    safe=p/"mock"
    db=sqlite3.connect(safe)
    db.execute("CREATE TABLE grants(x)")
    db.execute("INSERT INTO grants VALUES(123)")
    db.commit()
    db.close()
    before=safe.read_bytes()
    reject(Supervisor,safe)
    assert before==safe.read_bytes()
    data=clone.folder/"pages.sqlite"
    db=sqlite3.connect(data)
    assert db.execute("PRAGMA journal_mode=WAL").fetchone()==("wal",)
    db.close()
    try:
        with h.approved(clone,20,ttl=30) as query:raise AssertionError("WAL")
    except PermissionError:pass
    assert s.evidence("c",20)==proof
    print("PASS backup caps, empty recovery target, oversize source and query, foreign ledger, corrupt ledger, unsupported journal")
