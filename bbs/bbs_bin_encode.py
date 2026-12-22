"""B1 (FA/FB binary) encoding of forward mails off the main thread (TESTBBS>BBS-45, F1).

The pure Python LZHUF encoder needs seconds for a long bulletin (62 kB: 5.5 s on a small box). It ran in the
BBS tasker on the main thread, once per forward partner: the whole station (L2 timers, GUI) stood still for 11 s.

Now a mail of SYNC_MAX bytes or less is encoded at once as before. A longer one is encoded once by one worker
thread; until it is ready the mail is left out of the forward queue, the worker then asks for a new queue
build. The result is kept per BID and content, so a bulletin for several partners is encoded only once.
"""
import hashlib
import threading
from collections import OrderedDict

from bbs.bbs_fnc import encode_fa_header
from cfg.logger_config import BBS_LOG

SYNC_MAX = 8 * 1024             # bytes encoded at once in the caller (well under a second)
CACHE_MAX = 32                  # finished mails kept (a 5 block of 5 partners fits)
CACHE_MAX_BYTES = 2 * 1024 * 1024


def _key(bid: str, title: str, content: bytes) -> tuple:
    digest = hashlib.sha1(title.encode('utf-8', 'replace') + b'\0' + bytes(content)).hexdigest()
    return str(bid), digest


class BinEncoder:
    def __init__(self, on_ready=None, encode=None):
        self._on_ready = on_ready           # called from the worker thread when a mail is ready
        self._encode = encode or (lambda content, title: encode_fa_header(mail_content=content, title=title))
        self._lock = threading.Lock()
        self._done = OrderedDict()          # key -> bytes
        self._todo = OrderedDict()          # key -> (title, content)
        self._failed = set()
        self._worker = None

    def get(self, bid: str, title: str, content: bytes):
        """ the encoded mail, or None while the worker is still busy with it """
        if len(content) <= SYNC_MAX:
            return bytes(self._encode(content, title))
        key = _key(bid, title, content)
        with self._lock:
            if key in self._done:
                self._done.move_to_end(key)
                return self._done[key]
            if key in self._failed:
                self._failed.discard(key)   # once more, in the caller: an error shows up there as before
                fail = True
            else:
                fail = False
                if key not in self._todo:   # one INFO per job, not per partner and queue build (DEV-Core a)
                    BBS_LOG.info(f'B1 encoding of {bid} ({len(content)} bytes) in background')
                    self._todo[key] = (title, bytes(content))
                self._start()
        if fail:
            return bytes(self._encode(content, title))
        return None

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
                if not self._todo:
                    self._worker = None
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
                    self._prune()
            if self._on_ready is not None:
                try:
                    self._on_ready()
                except Exception as ex:     # noqa: BLE001  never let the callback kill the worker
                    BBS_LOG.error(f'B1 encode: ready callback failed: {ex!r}')

    def _prune(self):
        while len(self._done) > CACHE_MAX or (
                len(self._done) > 1 and sum(len(v) for v in self._done.values()) > CACHE_MAX_BYTES):
            self._done.popitem(last=False)
