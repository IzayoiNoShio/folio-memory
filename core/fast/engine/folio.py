"""Small in-memory reader for a trusted local application."""
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from re import fullmatch


@dataclass(frozen=True, slots=True)
class Area:
    account: str
    assistant: str
    space: str
    project: str
    subject: str

    def __post_init__(self):
        for tag in (self.account, self.assistant, self.space, self.project, self.subject):
            if type(tag) is not str or not fullmatch(r'[a-z][a-z0-9_]{0,30}', tag):
                raise ValueError("invalid area")


@dataclass(frozen=True, slots=True)
class Entry:
    ref: str
    writer: str
    title: str
    key: str
    day: int
    value: str
    replaces: str = ''


@dataclass(frozen=True, slots=True)
class Reply:
    status: str
    source: Entry | None = None


class Folio:
    """Each instance is one private area. Keep management on the host side."""

    def __init__(self, area, today, timer=monotonic):
        if type(area) is not Area or type(today) is not int or today <= 0:
            raise ValueError("unbound")
        self._area = area
        self._today = today
        self._time = timer
        self._mutex = Lock()
        self._pages = {}
        self._sealed = set()
        self._views = {}

    def add(self, entry):
        if type(entry) is not Entry or type(entry.day) is not int or not 1 <= entry.day <= self._today:
            raise ValueError("invalid date")
        for label in (entry.ref, entry.writer, entry.title, entry.key):
            if type(label) is not str or not label.isalnum() or len(label) > 28:
                raise ValueError("invalid label")
        if type(entry.replaces) is not str or type(entry.value) is not str or not entry.value.strip():
            raise ValueError("invalid entry")
        if not entry.value.isprintable() or len(entry.value.encode()) > 2048:
            raise ValueError("invalid body")
        with self._mutex:
            if entry.ref in self._pages:
                if entry != self._pages[entry.ref]:
                    raise ValueError("ref already used")
                return False
            if entry.replaces:
                old = self._pages.get(entry.replaces)
                if (not old or old.ref in self._sealed or old.day >= entry.day
                        or (old.title, old.key) != (entry.title, entry.key)
                        or any(p.replaces == old.ref for p in self._pages.values())):
                    raise ValueError("invalid revision")
            self._pages[entry.ref] = entry
            self._views.clear()
            return True

    def seal(self, ref):
        """Block the whole revision chain, even when asked about an older date."""
        with self._mutex:
            page = self._pages[ref]
            while page.replaces:
                page = self._pages[page.replaces]
            self._sealed.add(page.ref)
            for item in self._pages.values():  # Parents always precede children.
                if item.replaces in self._sealed:
                    self._sealed.add(item.ref)
            self._views.clear()

    def disconnect(self, channel):
        with self._mutex:
            self._views.pop(channel, None)

    def connect(self, area, channel, byte_cap=320):
        """Only the host authenticates area. Hand the returned function a string."""
        if type(area) is not Area or area != self._area:
            raise PermissionError("unavailable")
        if type(channel) is not str or not fullmatch(r'[a-z0-9]{1,24}', channel):
            raise ValueError("invalid channel")
        if type(byte_cap) is not int or not 0 <= byte_cap <= 512:
            raise ValueError("invalid budget")
        ticket = object()
        with self._mutex:
            if channel in self._views:
                raise PermissionError("unavailable")
            start = self._time()
            self._views[channel] = ticket
        previous = None
        last = start

        def ask(text):
            nonlocal previous, last
            with self._mutex:
                if self._views.get(channel) is not ticket:
                    return Reply("closed")
                instant = self._time()
                if not last <= instant < start + 600:
                    del self._views[channel]
                    return Reply("closed")
                carry = previous if instant - last < 45 else None
                previous, last = None, instant
                if type(text) is not str or not text.isprintable() or len(text) > 120:
                    return Reply("invalid")
                query = text.strip().removesuffix("？").removesuffix("?")
                if query in ("你好", "早安", "谢谢", ""):
                    return Reply("idle")
                explicit_date = query.startswith("第")
                if explicit_date:
                    dated = fullmatch(r"第([1-9][0-9]{0,5})天，(.+)", query)
                    if not dated or int(dated[1]) > self._today:
                        return Reply("unknown")
                    date, query = int(dated[1]), dated[2]
                else:
                    date = self._today
                named = fullmatch(r"(\w{1,28})的(\w{1,28})是什么", query)
                follow = fullmatch(r"(\w{1,28})呢", query)
                if named:
                    if query.count("的") != 1:
                        return Reply("clarify")
                    title, key = named.groups()
                elif follow and carry:
                    title, prior_date = carry
                    key = follow[1]
                    if not explicit_date:
                        date = prior_date
                else:
                    return Reply("clarify")
                visible = [p for p in self._pages.values() if p.ref not in self._sealed
                           and p.day <= date and (p.title, p.key) == (title, key)]
                superseded = {p.replaces for p in visible}
                heads = [p for p in visible if p.ref not in superseded]
                if not heads:
                    return Reply("unknown")
                if len(heads) != 1:
                    return Reply("conflict")
                evidence = heads[0]
                if len(evidence.value.encode()) > byte_cap:
                    return Reply("budget")
                previous = (title, date)
                return Reply("found", evidence)
        return ask
