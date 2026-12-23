"""Trusted-host example only. Never expose this entry point as a model tool."""
from pathlib import Path
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from archive import Archive, DEMO, initialize, check, blocks


def import_reviewed(archive, store, number, expected_seal, review=None):
    """One explicit approval for one current snapshot. Caller holds the Store.
    review is trusted application code. Its result must come from an independent
    host review, never a descriptor supplied in a message or log.
    """
    check(callable(review))
    check(type(number) is int and number > 0)
    with archive.transaction() as db:
        row = db.execute("SELECT src FROM events WHERE n=?", (number,)).fetchone()
        check(row)
        item = archive.latest(db, row[0])
        check(item["sequence"] == number and item["kind"] == "snapshot")
        check(item["seal"] == expected_seal and 0 < item["bytes"] <= 65536)
        actor = store.owner
        bound = (actor.account,actor.assistant,actor.space,actor.project,actor.subject)
        check(tuple(archive.scope.split("/")) == bound)
        raw = b"".join(blocks(db,item))
        approved = review(archive.vault, number, expected_seal, actor)
        if approved is None:
            raise PermissionError("approval required")
        check(approved.raw.encode("utf8") == raw)
        check(approved.disposition == "attested" and approved.role == "user")
        return store.ingest(approved.stream,[approved.position],lambda k:(actor,approved))


def demo():
    # Only the sibling release is used. No plugin or real host is invoked.
    core = here.parents[1] / "core" / "fast"
    if not (core / "folio10.py").is_file():
        raise SystemExit("Place this optional directory under extras/ in a trusted release.")
    sys.path.insert(0,str(core))
    from folio10 import Store, Domain, Capture, Line, API_VERSION
    from archive import Invalid
    from dataclasses import replace
    if not __debug__ or API_VERSION != 1:
        raise SystemExit("requires API 1 and enabled assertions")

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        box = initialize(p/"diary", DEMO)
        raw = "春灯|材质|纸"
        source = box/"s1.log"
        source.write_bytes(raw.encode())
        a = Archive(p/"diary",DEMO)
        assert a.once()["saved"] == 1
        point = a.verify()
        actor = Domain(*DEMO.split("/"))
        store = Store.new(actor,p/"approved")
        other = Store.new(replace(actor,assistant="cedar"),p/"other")
        # A synthetic host reviewed the entire message, its role and citation.
        fact = Capture("garden",1,"entry","meeting",1,"msg",1,"guide","user",
                       9,"attested",raw,(Line("p1",0,len(raw.encode()),raw),))

        def allow(vault,n,seal,owner):
            return fact if [vault,n,seal] == point and owner == actor else None

        def denied(s,fn):
            try:
                import_reviewed(a,s,1,point[2],fn)
            except (Invalid,PermissionError,ValueError):
                return
            raise AssertionError("expected denial")

        denied(store,None)
        denied(store,lambda *_:None)
        denied(other,allow)
        denied(store,lambda *_:replace(fact,role="timer"))
        denied(store,lambda *_:replace(fact,raw="春灯|材质|玻璃"))
        denied(store,lambda *_:replace(fact,lines=(Line("p1",1,3,"错"),)))
        assert not store.evidence("p1",9) and not other.evidence("p1",9)
        store,receipt = import_reviewed(a,store,1,point[2],allow)
        assert receipt.added == 1 and store.evidence("p1",9).quote == raw
        store,receipt = import_reviewed(a,store,1,point[2],allow)
        assert receipt.added == 0 and receipt.repeated == 1
        a.pause()
        denied(store,allow)
        a.pause(False)
        source.write_bytes(b"changed")
        assert a.once()["saved"] == 1
        denied(store,allow)
        print("PASS API 1: reviewed 1, replay 0 new, 8 denials, citation verified")


if __name__ == "__main__":
    demo()
