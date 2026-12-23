"""Trusted example host. Only lookup's text input may originate in a model."""
import sys,json,subprocess
from pathlib import Path
from threading import Lock
root=Path(__file__).resolve().parent

class Client:
    def __init__(self,scope="harbor",export=False):
        if scope not in ("harbor","studio") or type(export)!=bool:
            raise ValueError("trusted configuration required")
        cmd=[sys.executable,"-I","-B","-X","utf8",str(root/"pipe08.py"),"--demo",scope]
        self.proc=subprocess.Popen(cmd+(["--allow-export"] if export else []),
              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.lock=Lock()
        self.seq=0
        self.sid=None
        try:
            self.hello=self.receive()
            if self.hello["status"]!="hello":raise RuntimeError("no handshake")
        except Exception:
            self.stop()
            raise

    def receive(self):
        raw=self.proc.stdout.readline(8193)
        if len(raw)>8192 or not raw.endswith(b"\n"):
            raise EOFError("pipe closed")
        return json.loads(raw)

    def call(self,op,**args):
        with self.lock:
            self.seq+=1
            msg=dict(v=1,nonce=self.hello["nonce"],seq=self.seq,op=op,**args)
            if op in ("ask","close","export"):
                msg["sid"]=self.sid
            self.proc.stdin.write(json.dumps(msg).encode()+b"\n")
            self.proc.stdin.flush()
            r=self.receive()
            if r.get("seq")!=self.seq or r["v"]!=1:
                raise RuntimeError("denied")
            if r["status"]=="opened": self.sid=r["sid"]
            if r["status"] in ("closed","revoked","rebind"):self.sid=None
            return r

    def lookup(self,text):
        if type(text)!=str:raise TypeError("text only")
        return self.call("ask",text=text)

    def stop(self):
        try:self.proc.stdin.close()
        except OSError:pass
        try:self.proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def __enter__(self):return self
    def __exit__(self,*args):self.stop()

if __name__=="__main__":
    with Client() as c:
        c.call("open",budget=256)
        print("仅虚构。可问 航海课在哪儿？ → 几点开始呀？ → 航海课堂的地点。空行结束。")
        for q in sys.stdin:
            if not q.strip():break
            result=c.lookup(q.strip())
            print(json.dumps(result,ensure_ascii=False),flush=True)
            if result["status"]!="result":break
        if c.sid:
            c.call("close")
            print(c.call("revoke")["status"])
