"""Synthetic white-box checks. Does not inspect any existing archive."""
from pathlib import Path
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import archive as ar


def child(*args):
    return subprocess.Popen([sys.executable,"-I","-B","-X","utf8",*map(str,args)],
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding="utf8")


def wait(proc, code=0):
    try:
        out,err = proc.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
        raise
    if proc.returncode != code:
        raise AssertionError((proc.returncode,err))
    return out


class TestArchive(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base/"archive"
        self.box = ar.initialize(self.root,ar.DEMO)
        self.a = ar.Archive(self.root,ar.DEMO)
        self.x = self.box/"x.log"

    def cli(self):
        return child(HERE/"archive.py","once",self.root,"--domain",ar.DEMO)

    def test_fresh_process_no_reread(self):
        for i in range(27):
            (self.box/f"s{i}.log").write_bytes(bytes([i])*ar.CHUNK)
        start = json.loads(wait(self.cli()))
        self.assertEqual(start["saved"],27)
        again = json.loads(wait(self.cli()))
        self.assertEqual(again["skipped"],27)
        self.assertEqual(again["read_bytes"],0)
        with (self.box/"s3.log").open("ab") as f:
            f.write(b"tail")
        changed = json.loads(wait(self.cli()))
        self.assertEqual(changed["read_bytes"],ar.CHUNK+4)
        self.assertEqual(changed["saved"],1)
        self.assertEqual(changed["skipped"],26)
        with self.a.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM chunks").fetchone()[0],28)
        print("fresh workers",start,again,changed)

    def test_same_size_same_mtime_and_audit(self):
        self.x.write_bytes(b"aaaa")
        saved = self.x.stat().st_mtime_ns
        self.a.once()
        time.sleep(.025)
        self.x.write_bytes(b"bbbb")
        os.utime(self.x,ns=(saved,saved))
        self.assertEqual(saved,self.x.stat().st_mtime_ns)
        self.assertEqual(self.a.once()["saved"],1)
        self.assertEqual(self.a.read(2)[1],b"bbbb")
        self.assertEqual(self.a.once(full=True)["read_bytes"],4)
        with patch.object(ar,"change_clock",return_value=None):
            self.a.once()
            self.assertEqual(self.a.once()["read_bytes"],4)

    def test_truncate_move_reappear(self):
        self.x.write_bytes(b"\x00abc\xff\r\n")
        self.a.once()
        self.x.write_bytes(b"")
        self.a.once()
        moved = self.x.rename(self.box/"x--new.log")
        self.a.once()
        self.assertEqual(self.a.read(3)[0]["source"],"x")
        moved.rename(self.base/"outside")
        self.assertEqual(self.a.once()["missing"],1)
        self.assertEqual(self.a.once()["missing"],0)
        self.x.write_bytes(b"new")
        self.a.once()
        self.assertEqual(self.a.read(1)[1],b"\x00abc\xff\r\n")
        self.assertEqual(self.a.read(2)[1],b"")
        self.assertEqual(self.a.read(5)[1],b"new")

    def test_collision_and_partial_retry(self):
        self.x.write_bytes(b"1")
        alias = self.box/"x--other.log"
        alias.write_bytes(b"2")
        (self.box/"ok.log").write_bytes(b"3")
        s = self.a.once()
        self.assertEqual((s["failed"],s["saved"]),(1,1))
        alias.rename(self.box/"y.log")
        self.assertEqual(self.a.once()["saved"],2)
        self.assertEqual(self.a.verify()[1],3)

    def test_real_crash_and_concurrency(self):
        self.x.write_bytes(b"uncommitted")
        wait(child(__file__,"--crash",self.root),74)
        self.assertEqual(self.a.verify()[1],0)
        with self.a.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM chunks").fetchone()[0],0)
        group = [self.cli(),self.cli()]
        results = [json.loads(wait(p)) for p in group]
        self.assertEqual(sorted(x["saved"] for x in results),[0,1])
        self.assertEqual(self.a.verify()[1],1)

    def test_unstable_file_retries(self):
        self.x.write_bytes(b"first")
        initial = ar.stamp
        calls = 0
        def unstable(f,p):
            nonlocal calls
            calls += 1
            if calls == 2:
                with self.x.open("ab") as out:
                    out.write(b"second")
            return initial(f,p)
        with patch.object(ar,"stamp",unstable):
            self.assertEqual(self.a.once()["failed"],1)
        self.assertEqual(self.a.verify()[1],0)
        self.assertEqual(self.a.once()["saved"],1)
        self.assertEqual(self.a.read(1)[1],b"firstsecond")

    def test_pause_domain_and_directory(self):
        self.x.write_bytes(b'{"domain":"self-grant"}')
        for i in range(5):
            parts = ar.DEMO.split("/")
            parts[i] = "another"
            with self.assertRaises(ar.Invalid):
                ar.Archive(self.root,"/".join(parts))
        self.a.pause()
        wait(self.cli(),1)
        self.a.pause(False)
        self.a.once()
        self.box.rename(self.root/"moved")
        self.box.mkdir()
        with self.assertRaises(ar.Invalid):
            self.a.once()
        self.assertEqual(self.a.verify()[1],1)

    def test_binary_export_and_no_overwrite(self):
        data = bytes(range(256))*600
        self.x.write_bytes(data)
        self.a.once()
        target = self.base/"out.jsonl"
        self.a.export(target)
        records = [json.loads(x) for x in target.read_text().splitlines()]
        self.assertEqual(records[1]["sha256"],ar.digest(data))
        self.assertEqual(b"".join(base64.b64decode(r["base64"]) for r in records[2:]),data)
        with self.assertRaises(FileExistsError):
            self.a.export(target)
        with self.assertRaises(ar.Invalid):
            self.a.export(self.box/"output.log")

    def test_corruption(self):
        self.x.write_bytes(b"one")
        self.a.once()
        with self.a.transaction() as db:
            db.execute("UPDATE chunks SET body=?",(b"two",))
        with self.assertRaises(ar.Invalid):
            self.a.read(1)
        with self.assertRaises(ar.Invalid):
            self.a.verify()
        with self.assertRaises(ar.Invalid):
            self.a.export(self.base/"bad")
        self.assertFalse((self.base/"bad").exists())

    def test_pinned_backup(self):
        self.x.write_bytes(b"sample")
        self.a.once()
        point = self.a.verify()
        backup = self.base/"snap"
        pin = self.a.backup(backup)
        with self.assertRaises(FileExistsError):
            self.a.backup(backup)
        with self.assertRaises(ar.Invalid):
            ar.restore(backup,"bad",self.base/"reject",ar.DEMO)
        with self.assertRaises(ar.Invalid):
            ar.restore(backup,pin,self.base/"wrong",ar.DEMO+"b")
        dst = self.base/"new"
        self.assertEqual(ar.restore(backup,pin,dst,ar.DEMO),point)
        clone = ar.Archive(dst,ar.DEMO)
        with self.assertRaises(PermissionError):
            clone.once()
        clone.pause(False)
        self.assertEqual(clone.read(1)[1],b"sample")
        with self.assertRaises(FileExistsError):
            ar.restore(backup,pin,dst,ar.DEMO)


if __name__ == "__main__":
    if len(sys.argv)==3 and sys.argv[1]=="--crash":
        vault = ar.Archive(sys.argv[2],ar.DEMO)
        real = vault.record
        def crash(*args):
            real(*args)
            os._exit(74)
        vault.record = crash
        vault.once()
        raise SystemExit(1)
    unittest.main(verbosity=2)
