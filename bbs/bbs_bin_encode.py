"""B1 (FA/FB binary) encoding of forward mails off the main thread (TESTBBS>BBS-45, F1).

The pure Python LZHUF encoder needs seconds for a long bulletin (62 kB: 5.5 s on a small box). It ran in the
BBS tasker on the main thread, once per forward partner: the whole station (L2 timers, GUI) stood still for 11 s.

Now a mail of SYNC_MAX bytes or less is encoded at once as before. A longer one is encoded once by one worker
thread; until it is ready the mail is left out of the forward queue, the worker then asks for a new queue
build. The result is kept per BID and content, so a bulletin for several partners is encoded only once.

Budget (Umstiegstest MD2BBS, R67): the short mails of one queue build together could still stop the station -
201 waiting mails of 3 kB after an update took 6 to 30 s in the core tasker (about 50 ms each here, a Pi is
several times slower). begin_round() starts a queue build; short mails are encoded at once only until
SYNC_BUDGET_S is spent in that build, the rest goes to the worker like a long mail.

Kept results (R68 J1): a result the worker made is kept until a queue build took it - never pushed out by newer
ones. Before, only CACHE_MAX (32) results were kept: with hundreds of short mails over the budget the worker made
more than 32 before the next build, the older ones went and were encoded again (2000 mails: 7649 encodings) and
the call to the partner waited for them again and again. Not yet taken results are bounded in bytes: over
PENDING_MAX_BYTES the worker pauses until a build took some (get() starts it again); a result not taken for
PENDING_MAX_S may go. Per queue build only the keys asked for are kept (KOORDINATION, Testwache R68): at
begin_round every result and job nobody asked for in the last build goes (its mail is queued or left the queue).
Before, results of mails gone could fill PENDING_MAX_BYTES and the worker paused for an hour while mails still
queued waited. Within a build a taken result stays for the other partners of a bulletin; taken results not asked
in this build are a small cache (CACHE_MAX, CACHE_MAX_BYTES).
"""
import hashlib
import threading
import time
from collections import OrderedDict

from bbs.bbs_fnc import encode_fa_header
from cfg.logger_config import BBS_LOG

SYNC_MAX = 8 * 1024             # bytes encoded at once in the caller (well under a second)
CACHE_MAX = 32                  # finished mails kept (a 5 block of 5 partners fits)
CACHE_MAX_BYTES = 2 * 1024 * 1024
SYNC_BUDGET_S = 0.3             # seconds of encoding at once per queue build (begin_round)
PENDING_MAX_BYTES = 32 * 1024 * 1024    # results made but not yet taken by a queue build (RAM bound)
PENDING_MAX_S = 3600            # a result not taken this long may go (its mail is no longer queued)


def _key(bid: str, title: str, content: bytes) -> tuple:
    digest = hashlib.sha1(title.encode('utf-8', 'replace') + b'\0' + bytes(content)).hexdigest()
    return str(bid), digest


class BinEncoder:
    def __init__(self, on_ready=None, encode=None):
        self._on_ready = on_ready           # called from the worker thread when a mail is ready
        self._encode = encode or (lambda content, title: encode_fa_header(mail_content=content, title=title))
        self._lock = threading.Lock()
        self._done = OrderedDict()          # key -> bytes
        self._untaken = {}                  # key -> time made: results no queue build took yet (J1)
        self._asked = set()                 # keys asked for since the last begin_round
        self._asked_last = set()            # ... and in the build before (kept while this build runs)
        self._todo = OrderedDict()          # key -> (title, content)
        self._failed = set()
        self._worker = None
        self._spent = 0.0                   # encoding at once in the current round (caller thread only)

    def begin_round(self):
        """ a new queue build: the budget for encoding at once starts again; the results the last build took
            beyond the small cache go (J1) """
        self._spent = 0.0
        with self._lock:
            for key in [k for k in self._done if k not in self._asked]:
                del self._done[key]         # not asked in the last build: its mail is queued or left the queue
                self._untaken.pop(key, None)
            for key in [k for k in self._todo if k not in self._asked]:
                del self._todo[key]         # nobody waits for this job any more
            self._asked_last, self._asked = self._asked, set()     # all that is left was asked: nothing to prune
            if self._todo and self._worker is None:
                self._start()               # a worker paused by the bound goes on

    def get(self, bid: str, title: str, content: bytes):
        """ the encoded mail, or None while the worker is still busy with it """
        key = _key(bid, title, content)
        with self._lock:
            self._asked.add(key)
        if len(content) <= SYNC_MAX:
            with self._lock:
                done = self._take(key)
            if done is not None:
                return done
            if self._spent < SYNC_BUDGET_S:
                start = time.monotonic()
                try:
                    return bytes(self._encode(content, title))
                finally:
                    self._spent += time.monotonic() - start
        with self._lock:
            done = self._take(key)
            if done is not None:
                return done
            if key in self._failed:
                self._failed.discard(key)   # once more, in the caller: an error shows up there as before
                fail = True
            else:
                fail = False
                if key not in self._todo:   # one INFO per job, not per partner and queue build (DEV-Core a)
                    (BBS_LOG.info if len(content) > SYNC_MAX else BBS_LOG.debug)(
                        f'B1 encoding of {bid} ({len(content)} bytes) in background')
                    self._todo[key] = (title, bytes(content))
                self._start()
        if fail:
            return bytes(self._encode(content, title))
        return None

    def _take(self, key):
        """ (lock held) the result of key, None if there is none; a taken result becomes a cache entry, a paused
            worker goes on when there is room again """
        done = self._done.get(key)
        if done is None:
            return None
        self._done.move_to_end(key)
        if self._untaken.pop(key, None) is not None and self._todo and self._worker is None:
            self._start()
        return done

    def _untaken_bytes(self) -> int:
        return sum(len(self._done.get(k, b'')) for k in self._untaken)

    def busy(self) -> bool:
        with self._lock:
            return bool(self._todo)

    def _start(self):
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._run, name='BBS-B1-encode', daemon=True)
        self._worker.start()

    def _run(self):
        while True:
            with self._lock:
                if not self._todo or self._untaken_bytes() >= PENDING_MAX_BYTES:
                    self._worker = None     # nothing to do, or paused until a queue build took results
                    return
                key, (title, content) = next(iter(self._todo.items()))
            try:
                out = bytes(self._encode(content, title))
            except Exception as ex:         # noqa: BLE001  any encoder error: the caller encodes once more
                BBS_LOG.error(f'B1 encode of {key[0]} failed: {ex!r}')
                out = None
            with self._lock:
                self._todo.pop(key, None)
                if out is None:
                    self._failed.add(key)
                else:
                    self._done[key] = out
                    self._untaken[key] = time.monotonic()
                    self._prune()
            if self._on_ready is not None:
                try:
                    self._on_ready()
                except Exception as ex:     # noqa: BLE001  never let the callback kill the worker
                    BBS_LOG.error(f'B1 encode: ready callback failed: {ex!r}')

    def _prune(self):
        """ (lock held) taken results beyond CACHE_MAX / CACHE_MAX_BYTES go, oldest first - but none asked for in
            this build or the one before (this build may still ask again, also for another partner of a bulletin); results not taken yet stay (J1) unless older
            than PENDING_MAX_S """
        now = time.monotonic()
        for key in [k for k, made in self._untaken.items() if now - made > PENDING_MAX_S]:
            del self._untaken[key]
        taken = [k for k in self._done
                 if k not in self._untaken and k not in self._asked and k not in self._asked_last]
        size, left = sum(len(self._done[k]) for k in taken), len(taken)
        for key in taken:
            if left <= CACHE_MAX and (size <= CACHE_MAX_BYTES or left <= 1):
                break
            size -= len(self._done.pop(key))
            left -= 1
