"""
S2 (Fern-GUI, security review M2/M3): the core hands out the client ids and keeps the limits per client.

    rec = registry(core).register('net', 'viewer')     -> ClientRecord, rec.id 'net1' (never chosen by the client)
    registry(core).get('net1')                          -> the record, or None
    registry(core).drop('net1')

dispatch() and run_query() accept a client id only if the core issued it with the same origin and role: a client
cannot take another one's id (its job_done, its job names) or claim another origin or role.

Limits per client (M3): at most MAX_OPEN_QUERIES job queries waiting at a time, and a rate of RATE_PER_S queries
(burst RATE_BURST) - the rest is refused before it reaches the job queue.

Tk-free, standard library only (Python >= 3.8).
"""
import itertools
import threading
import time

from core.ui_port.roles import ROLES

ORIGINS = ('local', 'net')
MAX_OPEN_QUERIES = 2
RATE_PER_S = 20.0
RATE_BURST = 40.0


class ClientRecord:
    __slots__ = ('id', 'origin', 'role', 'open_queries', '_tokens', '_stamp', '_lock')

    def __init__(self, client_id: str, origin: str, role: str):
        self.id, self.origin, self.role = client_id, origin, role
        self.open_queries = 0
        self._tokens = RATE_BURST
        self._stamp = time.monotonic()
        self._lock = threading.Lock()

    def __repr__(self):
        return f'ClientRecord({self.id!r}, {self.origin!r}, {self.role!r})'

    def take_query(self, now: float = None) -> str:
        """ '' when one more job query may start (counted as open), else the reason """
        now = time.monotonic() if now is None else now
        with self._lock:
            self._tokens = min(RATE_BURST, self._tokens + (now - self._stamp) * RATE_PER_S)
            self._stamp = now
            if self.open_queries >= MAX_OPEN_QUERIES:
                return 'too many open queries'
            if self._tokens < 1.0:
                return 'too many queries'
            self._tokens -= 1.0
            self.open_queries += 1
            return ''

    def take_rate(self, now: float = None) -> str:
        """ a snapshot query: only the rate """
        now = time.monotonic() if now is None else now
        with self._lock:
            self._tokens = min(RATE_BURST, self._tokens + (now - self._stamp) * RATE_PER_S)
            self._stamp = now
            if self._tokens < 1.0:
                return 'too many queries'
            self._tokens -= 1.0
            return ''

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
