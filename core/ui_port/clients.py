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

from cfg.logger_config import logger
from core.ui_port.roles import ROLES

ORIGINS = ('local', 'net')
# open waiting job queries (query/slow) and asynchronous ones (query_async, S3.4c), by the origin the registry
# issued (never an argument of the caller); 'net' counts per account: a new login of the same call shares them, a
# job stays counted until it ended in the core, also after a logout (SECURITY>CORE-48 MUSS 1, KOORDINATION>CORE-109)
MAX_OPEN_QUERIES_BY_ORIGIN = {'local': 4, 'net': 2}
MAX_OPEN_QUERIES = MAX_OPEN_QUERIES_BY_ORIGIN['net']    # the smallest (old name; GUI helpers size by it)
MAX_OPEN_ASYNC = {'local': 32, 'net': 8}
MAX_OPEN_CALLS = {'local': 64, 'net': 8}   # call_async tickets per client (fern_gui.md 5.2b): net = the job room of one account
ACCOUNTS_MAX = 256              # idle account counters beyond this are forgotten
RATE_PER_S = 20.0               # 'net'
RATE_BURST = 40.0
LOCAL_RATE_PER_S = 200.0        # 'local' (SECURITY>KOORDINATION-252: a high rate rather than none)
LOCAL_RATE_BURST = 400.0
_RATES = {'local': (LOCAL_RATE_PER_S, LOCAL_RATE_BURST), 'net': (RATE_PER_S, RATE_BURST)}


STEP_UP_S = 600.0               # S4 (SKIZZE_FERN_ADMIN_TRANSPORT §5): a step-up holds 10 minutes per login

_SLOTS_LOCK = threading.Lock()     # open counts may be shared by records of one account


class _Slots:
    """ open counts and the rate of one client, or of one account (all its 'net' logins share both, so a new login
    does not get a fresh burst: SECURITY>CORE-49 KANN 1, KOORDINATION>CORE-115 3) """
    __slots__ = ('queries', 'async_', 'records', 'tokens', 'stamp')

    def __init__(self):
        self.queries = self.async_ = 0
        self.records = 0                # live records using it (registry lock)
        self.tokens = None              # set by the first record from its origin's burst (under _SLOTS_LOCK)
        self.stamp = time.monotonic()

    def rate_full(self, rate: float, burst: float, now: float = None) -> bool:
        """ the rate is back at its burst (an idle account may be forgotten then) """
        if self.tokens is None:
            return True
        now = time.monotonic() if now is None else now
        return self.tokens + (now - self.stamp) * rate >= burst


class ClientRecord:
    __slots__ = ('id', 'origin', 'role', 'account', '_slots', '_lock', '_rate', '_burst', 'step_up_until', 'peer',
                 'plain', 'result_max')

    def __init__(self, client_id: str, origin: str, role: str, account: str = '', slots=None):
        self.id, self.origin, self.role = client_id, origin, role
        self.account = account
        self.step_up_until = None       # S4 secret_read: monotonic end of the login's step-up (mark_step_up)
        self.peer = ''                  # S4: the login's peer address for audit lines (set by the listener, DEV-Web)
        # PRIO 137: may this login's transport carry what an admin sees unredacted (secret_gate.standing): True or a
        # callable the listener sets for an admin login (TLS / loopback, or N201 secrets_plain); None: never
        self.plain = None
        self.result_max = None          # fern_gui.md §5.3: a login with caps 'parts' takes slow results up to this
        self._slots = slots if slots is not None else _Slots()
        self._rate, self._burst = _RATES[origin]
        with _SLOTS_LOCK:
            if self._slots.tokens is None:
                self._slots.tokens, self._slots.stamp = self._burst, time.monotonic()
        self._lock = threading.Lock()

    def __repr__(self):
        return f'ClientRecord({self.id!r}, {self.origin!r}, {self.role!r})'

    def mark_step_up(self, now: float = None):
        """ S4: the login proved its password again (the listener's POST /gui/v1/step_up, DEV-Web); holds STEP_UP_S """
        self.step_up_until = (time.monotonic() if now is None else now) + STEP_UP_S

    def step_up_ok(self, now: float = None) -> bool:
        """ a step-up of the last STEP_UP_S holds (core/ui_port/secret_gate.py) """
        until = self.step_up_until
        if not isinstance(until, (int, float)) or isinstance(until, bool):
            return False
        now = time.monotonic() if now is None else now
        return now < until <= now + STEP_UP_S

    @property
    def open_queries(self) -> int:
        return self._slots.queries

    @property
    def open_async(self) -> int:
        return self._slots.async_

    def take_query(self, now: float = None) -> str:
        """ '' when one more job query may start (counted as open), else the reason """
        now = time.monotonic() if now is None else now
        with self._lock:
            with _SLOTS_LOCK:
                self._refill(now)
                if self._slots.queries >= MAX_OPEN_QUERIES_BY_ORIGIN[self.origin]:
                    return 'too many open queries'
                if self._slots.tokens < 1.0:
                    return 'too many queries'
                self._slots.queries += 1
                self._slots.tokens -= 1.0
            return ''

    def take_async(self, now: float = None) -> str:
        """ '' when one more asynchronous query may start (counted as open until async_done), else the reason """
        now = time.monotonic() if now is None else now
        with self._lock:
            with _SLOTS_LOCK:
                self._refill(now)
                if self._slots.async_ >= MAX_OPEN_ASYNC[self.origin]:
                    return 'too many open queries'
                if self._slots.tokens < 1.0:
                    return 'too many queries'
                self._slots.async_ += 1
                self._slots.tokens -= 1.0
            return ''

    def async_done(self):
        with _SLOTS_LOCK:
            self._slots.async_ = max(0, self._slots.async_ - 1)

    def take_rate(self, now: float = None) -> str:
        """ a snapshot query: only the rate """
        now = time.monotonic() if now is None else now
        with self._lock:
            with _SLOTS_LOCK:
                self._refill(now)
                if self._slots.tokens < 1.0:
                    return 'too many queries'
                self._slots.tokens -= 1.0
            return ''

    def _refill(self, now: float):
        """ under _SLOTS_LOCK: the shared rate of the account (or of this client) """
        sl = self._slots
        sl.tokens = min(self._burst, sl.tokens + max(0.0, now - sl.stamp) * self._rate)
        sl.stamp = max(sl.stamp, now)

    def query_done(self):
        with _SLOTS_LOCK:
            self._slots.queries = max(0, self._slots.queries - 1)


class ClientRegistry:

    def __init__(self):
        self._lock = threading.Lock()
        self._clients = {}
        self._numbers = itertools.count(1)
        self._accounts = {}             # account -> _Slots ('net': shared by its logins)

    def register(self, origin: str, role: str, account: str = '') -> ClientRecord:
        """ account: the login's call ('net', set by the server from the login, never by the client) """
        if origin not in ORIGINS:
            raise ValueError(f'unknown origin {origin!r}')
        if role not in ROLES:
            raise ValueError(f'unknown role {role!r}')
        account = str(account or '').upper() if origin == 'net' else ''
        with self._lock:
            slots = None
            if account:
                slots = self._accounts.get(account)
                if slots is None:
                    if len(self._accounts) >= ACCOUNTS_MAX:
                        self._forget_idle()
                    slots = self._accounts[account] = _Slots()
                slots.records += 1
            rec = ClientRecord(f'{origin}{next(self._numbers)}', origin, role, account, slots)
            self._clients[rec.id] = rec
        return rec

    def _forget_idle(self):
        """ under _lock: account counters without a login and without an open job """
        with _SLOTS_LOCK:
            rate, burst = _RATES['net']
            for acc in [a for a, sl in self._accounts.items() if not sl.records and not sl.queries
                        and not sl.async_ and sl.rate_full(rate, burst)]:
                del self._accounts[acc]

    def get(self, client_id):
        return self._clients.get(client_id) if isinstance(client_id, str) else None

    def drop(self, client_id):
        """ the record goes; an account's open counts stay until its jobs ended (MUSS 1) """
        with self._lock:
            rec = self._clients.pop(client_id, None)
            if rec is not None and rec.account:
                sl = self._accounts.get(rec.account)
                if sl is not None:
                    sl.records = max(0, sl.records - 1)
        try:
            from core.ui_port.cfg_port import forget_reads
            forget_reads(client_id)         # SECURITY-769 KANN 1: the reads go with the record
        except Exception as ex:     # noqa: BLE001  the record is gone anyway; the reads go at _READ_MAX
            logger.warning(f'UI clients: reads of {client_id!r} not dropped ({ex!r})')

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


# S4 (KANN 4, DEV-Web): the gui listener ends the other logins of an account whose password changed
_PW_HOOK = [None]


def set_password_changed_hook(fnc):
    """ fnc(account, client_id) or None; called from the job thread after gui.own_password_set succeeded """
    _PW_HOOK[0] = fnc


def password_changed(account: str, client_id: str):
    """ never raises: without a hook or when it fails the listener's fingerprint ends every login (fail-closed) """
    fnc = _PW_HOOK[0]
    if fnc is None:
        return
    try:
        fnc(account, client_id)
    except Exception as ex:     # noqa: BLE001  the password is changed; the fingerprint ends the logins anyway
        logger.warning(f'UI clients: password_changed hook failed: {ex!r}')
