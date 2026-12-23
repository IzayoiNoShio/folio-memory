"""Folio Suite, trusted host API. No default domain or automatic grants."""
from pathlib import Path
import sys
from dataclasses import dataclass
from contextlib import contextmanager

BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE/"engine"))
from cabinet import Domain,Point,Cabinet,create,restore
from intake import Feed,citations
from origin import Capture,Line



VERSION="11.0-internal"
API_VERSION=1
__all__=["API_VERSION","VERSION","Domain","Point","Capture","Line","Store","Host"]


@dataclass(frozen=True)
class Store:
    owner: Domain
    folder: Path
    head: Point

    @classmethod
    def new(cls,owner,folder):
        path=Path(folder).absolute()
        return cls(owner,path,create(path,owner))

    @classmethod
    def recover(cls,owner,archive,destination,expected,*,max_bytes=64*1024*1024):
        path=Path(destination).absolute()
        return cls(owner,path,restore(archive,path,owner,expected,max_bytes=max_bytes))

    def open(self):
        return Cabinet(self.folder,self.owner,self.head)

    def ingest(self,stream,positions,trusted_fetch):
        """Fetch returns (verified Domain, Capture), never model-authored authority."""
        with self.open() as cabinet:
            receipt=Feed(cabinet,self.owner,stream,trusted_fetch).apply(positions)
            return Store(self.owner,self.folder,receipt.point),receipt

    def evidence(self,ref,day):
        with self.open() as cabinet:
            return citations(cabinet,self.owner)(ref,day)

    def backup(self,destination,*,max_bytes=64*1024*1024):
        with self.open() as cabinet:
            return cabinet.backup(destination,max_bytes=max_bytes)


class Host:
    def __init__(self,ledger):
        from lease09 import Supervisor
        self._admin=Supervisor(Path(ledger).absolute())

    @contextmanager
    def approved(self,store,day,*,ttl,timeout=8,startup_timeout=20):
        """Host authenticates and approves each opening before invoking this."""
        from host09 import Connection
        with Connection(self._admin,(store.owner,store.head,store.folder,day),ttl,timeout=timeout,startup_timeout=startup_timeout) as c:
            yield c.lookup

    def revoke(self,store,day):
        from lease09 import binding
        self._admin.revoke(binding(store.owner,store.head,store.folder,day))
