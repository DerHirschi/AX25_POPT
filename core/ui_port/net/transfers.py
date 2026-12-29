"""
Large results in parts (doc/protokolle/fern_gui.md §5.3, TW-P147, R75): the core's side.

A result whose wire form is over the login's part size (PART_BYTES unless it asked another, PRIO 168) goes to a
login that announced caps ["parts"] as a transfer: the first answer carries part 0 and {id, parts, bytes, sha256,
part_bytes}, the client pulls the others with POST /gui/v1/part. Part n is the base64 of bytes n*part_bytes .. of
the UTF-8 text (part_bytes of this transfer; 128 KiB -> 171 KiB in the message).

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

PRIO 168 (SKIZZE_P168_TEILGROESSE, SECURITY>CORE-147): the part size is the login's (clamp_part_bytes of its want,
PART_BYTES_RANGE of the client up to PART_BYTES) and fixed per transfer at its offer (meta part_bytes; a part n is
cut by the transfer's size, never the login's current one). offer raises it so that a transfer has at most
max(PARTS_MAX, size / PART_BYTES) parts (each part costs the client's rate, SOLL 1). TRANSFERS_MAX open transfers
of all logins (SOLL 3; then 'busy', 429).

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
TRANSFERS_PER_LOGIN = 8     # PRIO 168 (CORE>WEB-17): small parts make many answers transfers (was 2, S1)
TRANSFERS_MAX = 64          # PRIO 168 SOLL 3: open transfers of all logins
THRESHOLD_MIN = 16 * 1024    # PRIO 168 (WEB>CORE-40): an answer up to this goes in one piece, whatever the part size
PARTS_MAX = 32              # PRIO 168 SOLL 1: offer raises the part size up to PART_BYTES to stay at this - under
                            # the client's burst (clients.RATE_BURST 40): a GUI thread that never waits gets them
TRANSFER_BYTES_MAX = 64 * 1024 * 1024
LOGIN_SHARE = 4             # one login holds at most 1/LOGIN_SHARE of TRANSFER_BYTES_MAX (S1), at least one result_max
CAP = 'parts'

_result_max = RESULT_MAX_DEFAULT


def part_bytes_range() -> tuple:
    """ (lowest, highest) part size a login may ask: the client's PART_BYTES_RANGE, at most PART_BYTES """
    from core.ui_port.net.assemble import PART_BYTES_RANGE
    return PART_BYTES_RANGE[0], min(PART_BYTES_RANGE[1], PART_BYTES)


def clamp_part_bytes(want) -> int:
    """ PRIO 168: the part size of a login from its want - clamped, never taken; no int (a bool, a float, None,
    anything else) or not above 0: PART_BYTES """
    if isinstance(want, bool) or not isinstance(want, int) or want <= 0:
        return PART_BYTES
    lo, hi = part_bytes_range()
    return int(min(hi, max(lo, want)))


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
    __slots__ = ('id', 'owner', 'name', 'data', 'parts', 'part', 'secret', 'created', 'last', 'sending')

    def __init__(self, tid, owner, name, data, part, secret, now, served):
        self.id, self.owner, self.name, self.data, self.secret = tid, owner, name, data, bool(secret)
        self.part = part                                    # PRIO 168: fixed at the offer
        self.parts, self.created = max(1, -(-len(data) // part)), now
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
    def part_for(self, size: int, part_bytes=None) -> int:
        """ the part size of a transfer of size bytes: the login's (default the store's), raised so that it has
        at most PARTS_MAX parts, never above PART_BYTES (then more parts, as before PRIO 168) """
        part = self._part if part_bytes is None else int(part_bytes)
        return max(part, min(max(self._part, PART_BYTES), -(-size // PARTS_MAX)))

    def offer(self, owner, name: str, data: bytes, secret: bool = False, served: bool = True,
              part_bytes: int = None) -> tuple:
        """ (meta, part 0) of a new transfer of data (the UTF-8 wire text) for the login owner (its token hash).
            served: part 0 goes out now (a query answer); False for a job_done that waits in the events queue.
            part_bytes: the login's part size (clamp_part_bytes), default the store's """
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
            if sum(len(t.data) for t in self._items.values()) + size > self._max \
                    or len(self._items) >= TRANSFERS_MAX:
                raise JobFailed(f'{name}: busy, too many large results open')
            tid = secrets.token_urlsafe(16)
            t = _Transfer(tid, owner, name, bytes(data), self.part_for(size, part_bytes), secret, now, served)
            self._items[tid] = t
        meta = {'id': tid, 'parts': t.parts, 'bytes': size, 'sha256': hashlib.sha256(t.data).hexdigest(),
                'part_bytes': t.part}
        if t.secret:
            meta['secret'] = True
        return meta, self._b64(t, 0)

    def _b64(self, t, n) -> str:
        return base64.b64encode(t.data[n * t.part:(n + 1) * t.part]).decode('ascii')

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
                raise Gone(f'transfer gone: no part n={safe_n(n)} (it has {t.parts})')     # SOLL 2: a clear reason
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


def safe_n(n) -> str:
    """ a part number as the client sent it, short and plain for an error text """
    return str(n)[:12] if isinstance(n, (int, bool)) else type(n).__name__


def _true(may, name) -> bool:
    try:
        return may(name) is True
    except Exception:       # noqa: BLE001  a check that raises refuses (MUSS 4)
        return False
