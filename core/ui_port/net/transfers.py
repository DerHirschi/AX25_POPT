"""
Large results in parts (doc/protokolle/fern_gui.md §5.3, TW-P147, R75): the core's side.

A result whose wire form is over PART_BYTES goes to a login that announced caps ["parts"] as a transfer: the first
answer carries part 0 and {id, parts, bytes, sha256}, the client pulls the others with POST /gui/v1/part. Part n is
the base64 of bytes n*PART_BYTES .. of the UTF-8 text (a fixed size in the message: 128 KiB -> 171 KiB).

    store = TransferStore()
    meta, part0 = store.offer(login, name, text, secret)      # JobFailed when too large or too many are open
    data, of, secret = store.part(login, tid, n, may)         # Gone when unknown, ended, of another login, no right
    store.cancel(login, tid); store.drop_login(login); store.sweep()

Ends: cancel (the client sends it when the result is whole, or gives up), end of the login (GuiApi._on_end ->
drop_login), PART_IDLE_S after the last part answer (counted only from the first: a job_done may wait in the events
queue, PLAN-PROTOKOLL>CORE-2 M2; an answer with part 0 counts as one), PART_MAX_S after the offer (SECRET_MAX_S
for a secret result). The bytes are freed then; nothing is ever pushed. Limits: TRANSFERS_PER_LOGIN open
transfers and TRANSFER_BYTES_MAX / LOGIN_SHARE bytes per login (a new one drops the login's own oldest, never one of
another login), TRANSFER_BYTES_MAX for all logins (then 'busy', 429, the client does not ask again by itself).

result_max: set by the listener from web.gui.result_max (set_result_max, clamped); the listener hands it to the
login's client record, queries._limit_of reads it there (the bound of slow results of that login).

Tk-free, standard library only (Python >= 3.8).
"""
import base64
import hashlib
import secrets
import threading
import time

from core.ui_port.jobs import JobFailed
from core.ui_port.net.errors import Gone

PART_BYTES = 128 * 1024
RESULT_MAX_DEFAULT = 16 * 1024 * 1024
RESULT_MAX_RANGE = (256 * 1024, 64 * 1024 * 1024)
PART_IDLE_S = 30.0
PART_MAX_S = 600.0
SECRET_MAX_S = 60.0         # SECURITY>CORE-122 SOLL 2: a secret result is held this long at most
TRANSFERS_PER_LOGIN = 2     # PLAN-PROTOKOLL>CORE-2 S1: as the 2 results a client puts together at once
TRANSFER_BYTES_MAX = 64 * 1024 * 1024
LOGIN_SHARE = 4             # one login holds at most 1/LOGIN_SHARE of TRANSFER_BYTES_MAX (S1), at least one result_max
CAP = 'parts'

_result_max = RESULT_MAX_DEFAULT


def clamp_result_max(value) -> int:
    lo, hi = RESULT_MAX_RANGE
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return RESULT_MAX_DEFAULT
    return int(min(hi, max(lo, value)))


def set_result_max(value):
    global _result_max
    _result_max = clamp_result_max(value)


def result_max() -> int:
    return _result_max


def too_large_text(name: str, size: int, limit: int, for_client: bool = False) -> str:
    from cfg.log_helpers import safe_text
    name = safe_text(str(name or '?'), 60)
    if for_client:
        return (f'{name}: result too large for this client ({size} bytes, at most {limit}; a newer PoPT GUI fetches '
                f'it in parts)')
    return f'{name}: result too large ({size} bytes, at most {limit})'


class _Transfer:
    __slots__ = ('id', 'owner', 'name', 'data', 'parts', 'secret', 'created', 'last', 'sending')

    def __init__(self, tid, owner, name, data, parts, secret, now, served):
        self.id, self.owner, self.name, self.data, self.secret = tid, owner, name, data, bool(secret)
        self.parts, self.created = parts, now
        # M2 (PLAN-PROTOKOLL>CORE-2): the idle clock starts once an answer with a part (or the job_done naming the
        # transfer) is written to the client (delivered()), never at the build; while an answer is on its way
        # (sending > 0) there is no idle time - only PART_MAX_S
        self.last = None
        self.sending = 1 if served else 0

    def expired(self, now) -> bool:
        if now - self.created > (SECRET_MAX_S if self.secret else PART_MAX_S):
            return True
        return self.sending <= 0 and self.last is not None and now - self.last > PART_IDLE_S


class TransferStore:
    def __init__(self, clock=None, part_bytes: int = PART_BYTES, bytes_max: int = TRANSFER_BYTES_MAX):
        self._clock = clock or time.monotonic
        self._part = int(part_bytes)
        self._max = int(bytes_max)
        self._lock = threading.Lock()
        self._items = {}        # id -> _Transfer, oldest first

    # ------------------------------------------------------------------ build
    def offer(self, owner, name: str, data: bytes, secret: bool = False, served: bool = True) -> tuple:
        """ (meta, part 0) of a new transfer of data (the UTF-8 wire text) for the login owner (its token hash).
            served: part 0 goes out now (a query answer); False for a job_done that waits in the events queue """
        size = len(data)
        limit = result_max()
        if size > limit:
            raise JobFailed(too_large_text(name, size, limit))
        share = max(limit, self._max // LOGIN_SHARE)
        if size > share:
            raise JobFailed(too_large_text(name, size, share))
        now = self._clock()
        with self._lock:
            self._sweep_locked(now)
            own = [t for t in self._items.values() if t.owner == owner]
            while own and (len(own) >= TRANSFERS_PER_LOGIN or sum(len(t.data) for t in own) + size > share):
                del self._items[own.pop(0).id]          # the login's own oldest makes room (S1)
            if sum(len(t.data) for t in self._items.values()) + size > self._max:
                raise JobFailed(f'{name}: busy, too many large results open')
            tid = secrets.token_urlsafe(16)
            t = _Transfer(tid, owner, name, bytes(data), max(1, -(-size // self._part)), secret, now, served)
            self._items[tid] = t
        meta = {'id': tid, 'parts': t.parts, 'bytes': size, 'sha256': hashlib.sha256(t.data).hexdigest()}
        if t.secret:
            meta['secret'] = True
        return meta, self._b64(t, 0)

    def _b64(self, t, n) -> str:
        return base64.b64encode(t.data[n * self._part:(n + 1) * self._part]).decode('ascii')

    # ------------------------------------------------------------------ pull
    def part(self, owner, tid, n, may=None) -> tuple:
        """ (base64 data, count, secret) of part n, in any order and again; Gone for anything that is not a part
            of a living transfer of this login. may(name) not True (login ended, role): the transfer goes """
        now = self._clock()
        with self._lock:
            self._sweep_locked(now)
            t = self._items.get(tid) if isinstance(tid, str) else None
            if t is None or t.owner != owner:
                raise Gone('transfer gone')
            if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n < t.parts:
                raise Gone('transfer gone')
            if may is not None and not _true(may, t.name):
                del self._items[tid]
                raise Gone('transfer gone')
            data = self._b64(t, n)
            t.sending += 1              # idle again once this answer is written (delivered, M2)
            return data, t.parts, t.secret

    def delivered(self, tids, sending: bool = True):
        """ M2: the answers naming tids are written to the client (or failed): their idle clock starts now.
            sending: an answer that carried a part (part 0 or n) - False for a job_done (it carries none) """
        now = self._clock()
        with self._lock:
            for tid in tids:
                t = self._items.get(tid) if isinstance(tid, str) else None
                if t is None:
                    continue
                if sending:
                    t.sending = max(0, t.sending - 1)
                t.last = now

    def cancel(self, owner, tid) -> bool:
        """ idempotent: False when there was nothing (of this login) to cancel """
        with self._lock:
            t = self._items.get(tid) if isinstance(tid, str) else None
            if t is None or t.owner != owner:
                return False
            del self._items[tid]
            return True

    def drop_login(self, owner):
        with self._lock:
            for tid in [k for k, t in self._items.items() if t.owner == owner]:
                del self._items[tid]

    def sweep(self):
        with self._lock:
            self._sweep_locked(self._clock())

    def _sweep_locked(self, now):
        for tid in [k for k, t in self._items.items() if t.expired(now)]:
            del self._items[tid]

    def held_bytes(self, owner=None) -> int:
        with self._lock:
            return sum(len(t.data) for t in self._items.values() if owner is None or t.owner == owner)

    def count(self, owner=None) -> int:
        with self._lock:
            return sum(1 for t in self._items.values() if owner is None or t.owner == owner)


def _true(may, name) -> bool:
    try:
        return may(name) is True
    except Exception:       # noqa: BLE001  a check that raises refuses (MUSS 4)
        return False
