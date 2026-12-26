"""
S2 (Fern-GUI, security review M2/M3): the core hands out the client ids and keeps the limits per client.

    rec = registry(core).register('net', 'viewer')     -> ClientRecord, rec.id 'net1' (never chosen by the client)
    registry(core).get('net1')                          -> the record, or None
    registry(core).drop('net1')

dispatch() and run_query() accept a client id only if the core issued it with the same origin and role: a client
cannot take another one's id (its job_done, its job names) or claim another origin or role.

Limits per client (M3): at most MAX_OPEN_QUERIES job queries waiting at a time, and a rate of RATE_PER_S queries
(burst RATE_BURST) - the rest is refused before it reaches the job queue. 'net' commands share that rate (M5).
A 'local' client (LocalClient, the window in this process) has a much higher rate, LOCAL_RATE_PER_S (burst
LOCAL_RATE_BURST): its window polls snapshots and runs jobs from the Tk thread. The rate hangs on the origin the
registry issued (never on an argument of the caller, SECURITY>KOORDINATION-252); the job queue's own limits
(JobRunner: queue size, one waiting job per name) stay for every origin, so a window in a loop cannot flood the
core.

Tk-free, standard library only (Python >= 3.8).
"""
import itertools
import threading
import time

from core.ui_port.roles import ROLES

ORIGINS = ('local', 'net')
MAX_OPEN_QUERIES = 2
MAX_OPEN_ASYNC = {'local': 32, 'net': 8}    # query_async (S3.4c): open per client, beside MAX_OPEN_QUERIES
RATE_PER_S = 20.0               # 'net'
RATE_BURST = 40.0
LOCAL_RATE_PER_S = 200.0        # 'local' (SECURITY>KOORDINATION-252: a high rate rather than none)
LOCAL_RATE_BURST = 400.0
_RATES = {'local': (LOCAL_RATE_PER_S, LOCAL_RATE_BURST), 'net': (RATE_PER_S, RATE_BURST)}


class ClientRecord:
    __slots__ = ('id', 'origin', 'role', 'open_queries', 'open_async', '_tokens', '_stamp', '_lock', '_rate', '_burst')

    def __init__(self, client_id: str, origin: str, role: str):
        self.id, self.origin, self.role = client_id, origin, role
        self.open_queries = 0
        self.open_async = 0
        self._rate, self._burst = _RATES[origin]
        self._tokens = self._burst
        self._stamp = time.monotonic()
        self._lock = threading.Lock()

    def __repr__(self):
        return f'ClientRecord({self.id!r}, {self.origin!r}, {self.role!r})'

    def take_query(self, now: float = None) -> str:
        """ '' when one more job query may start (counted as open), else the reason """
        now = time.monotonic() if now is None else now
        with self._lock:
            self._refill(now)
            if self.open_queries >= MAX_OPEN_QUERIES:
                return 'too many open queries'
            if self._tokens < 1.0:
                return 'too many queries'
            self._tokens -= 1.0
            self.open_queries += 1
            return ''

    def take_async(self, now: float = None) -> str:
        """ '' when one more asynchronous query may start (counted as open until async_done), else the reason """
        now = time.monotonic() if now is None else now
        with self._lock:
            self._refill(now)
            if self.open_async >= MAX_OPEN_ASYNC[self.origin]:
                return 'too many open queries'
            if self._tokens < 1.0:
                return 'too many queries'
            self._tokens -= 1.0
            self.open_async += 1
            return ''

    def async_done(self):
        with self._lock:
            self.open_async = max(0, self.open_async - 1)

    def take_rate(self, now: float = None) -> str:
        """ a snapshot query: only the rate """
        now = time.monotonic() if now is None else now
        with self._lock:
            self._refill(now)
            if self._tokens < 1.0:
                return 'too many queries'
            self._tokens -= 1.0
            return ''

    def _refill(self, now: float):
        """ under _lock """
        self._tokens = min(self._burst, self._tokens + (now - self._stamp) * self._rate)
        self._stamp = now

    def query_done(self):
        with self._lock:
            self.open_queries = max(0, self.open_queries - 1)


class ClientRegistry:

    def __init__(self):
        self._lock = threading.Lock()
        self._clients = {}
        self._numbers = itertools.count(1)

    def register(self, origin: str, role: str) -> ClientRecord:
        if origin not in ORIGINS:
            raise ValueError(f'unknown origin {origin!r}')
        if role not in ROLES:
            raise ValueError(f'unknown role {role!r}')
        with self._lock:
            rec = ClientRecord(f'{origin}{next(self._numbers)}', origin, role)
            self._clients[rec.id] = rec
        return rec

    def get(self, client_id):
        return self._clients.get(client_id) if isinstance(client_id, str) else None

    def drop(self, client_id):
        with self._lock:
            self._clients.pop(client_id, None)

    def __len__(self):
        return len(self._clients)


_FALLBACK_LOCK = threading.Lock()


def registry(core) -> ClientRegistry:
    """ the core's registry (PoPTCore.ui_clients); a stand-in without one gets one on first use """
    reg = getattr(core, 'ui_clients', None)
    if reg is None:
        with _FALLBACK_LOCK:
            reg = getattr(core, 'ui_clients', None)
            if reg is None:
                reg = ClientRegistry()
                core.ui_clients = reg
    return reg
