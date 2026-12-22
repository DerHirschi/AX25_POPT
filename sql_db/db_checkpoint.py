"""
WAL checkpoints of the SQLite database outside the commits of PoPT (DB>CORE-9, order of DEV-Koordination 22.12.).

With the default wal_autocheckpoint (1000 pages) the commit that fills the WAL also copies the WAL back into the
database file and syncs it. That commit runs under the lock of SQL_Database: every other user of the database
(tasker, GUI, BBS, MH writer) waited for it, on an SD card for seconds (U3 r40: _mh_task up to 5.75 s).

Now the main connection runs with wal_autocheckpoint=0 and WalCheckpointer copies the WAL back on a connection of
its own, in a thread of its own, never under that lock:
* PASSIVE: never waits for and never blocks a reader or a writer; what a reader still needs stays in the WAL and
  follows in a later round. Throttled: at most every MIN_GAP_S, when the WAL has CHECKPOINT_PAGES pages or more,
  else every IDLE_S when anything is in it.
* RESTART when the WAL file has grown past RESTART_BYTES anyway: under steady writes a PASSIVE round never catches
  up with the newest frame, and SQLite only starts the WAL from the beginning again after a complete checkpoint
  (measured: 236 MB WAL in 60 s of heavy writes). RESTART right after a PASSIVE round has little left to copy; it
  waits at most RESTART_BUSY_MS for the writers and gives up otherwise (next round).
* TRUNCATE only on request (night job, wal_checkpoint()): waits for readers (busy timeout) and shrinks the WAL file.
* Safety net: if the thread is gone (crashed, not started) the WAL would grow without end; `stop()` and a failed
  start switch the main connection back to the autocheckpoint of SQLite (DEFAULT_AUTOCHECKPOINT).
Closing PoPT: the last connection to close checkpoints and removes the WAL itself (SQLite), so close_db only stops
the thread first.

No PoPT imports at module level; no Tk. Python >= 3.8.
"""
import os
import sqlite3
import threading
import time
from typing import Optional

from sql_db.db_maint import MaintResult

DEFAULT_AUTOCHECKPOINT = 1000   # pages, SQLite's own default
CHECKPOINT_PAGES = 1000         # WAL frames that start a PASSIVE round (about 4 MB with 4 KiB pages)
MIN_GAP_S = 1.0                 # at most one round per second
IDLE_S = 30.0                   # anything in the WAL is checkpointed after this time anyway
POLL_S = 0.5                    # the thread looks at the size of the WAL file this often (os.stat, cheap)
BUSY_TIMEOUT_MS = 2000          # TRUNCATE waits this long for readers / writers
RESTART_BYTES = 16_000_000      # WAL file size from which a round ends with RESTART (so the WAL is reused)
RESTART_BUSY_MS = 200           # RESTART waits at most this long for readers / writers
MODES = ('PASSIVE', 'FULL', 'RESTART', 'TRUNCATE')


def wal_path(path: str) -> str:
    return path + '-wal'


def wal_bytes(path: str) -> int:
    try:
        return os.path.getsize(wal_path(path))
    except OSError:
        return 0


def checkpoint(path: str, mode: str = 'PASSIVE', conn: Optional[sqlite3.Connection] = None,
               busy_timeout_ms: int = BUSY_TIMEOUT_MS) -> MaintResult:
    """
    One checkpoint of the database file on a connection of its own (or conn: one of the caller's, not the main
    connection of PoPT). details: busy (1: could not finish, a reader or writer was in the way), wal_pages,
    done_pages, wal_mb_before / wal_mb_after. Never raises.
    """
    mode = str(mode).upper()
    if mode not in MODES:
        raise ValueError(f'checkpoint: unknown mode {mode!r}')
    start = time.monotonic()
    before = wal_bytes(path)
    own = conn is None
    try:
        if own:
            if not os.path.isfile(path):
                return MaintResult(False, 'checkpoint', 'not_found', file=path)
            conn = sqlite3.connect(path, timeout=busy_timeout_ms / 1000.0, isolation_level=None,
                                   check_same_thread=False)
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)};")
        busy, log, done = conn.execute(f"PRAGMA wal_checkpoint({mode});").fetchone()
    except sqlite3.Error as e:
        return MaintResult(False, 'checkpoint', 'error', time.monotonic() - start, path, {'error': str(e)[:300]})
    finally:
        if own and conn is not None:
            conn.close()
    details = {'mode': mode, 'busy': busy, 'wal_pages': log, 'done_pages': done,
               'wal_mb_before': round(before / 1e6, 1), 'wal_mb_after': round(wal_bytes(path) / 1e6, 1)}
    # busy with PASSIVE is normal (a reader is in the way), not a failure
    ok = not busy or mode == 'PASSIVE'
    return MaintResult(ok, 'checkpoint', '' if ok else 'busy', time.monotonic() - start, path, details)


class WalCheckpointer:
    """
    Thread that checkpoints `path` (PASSIVE, throttled) on its own connection. set_autocheckpoint(pages) is called
    with 0 when it runs and with DEFAULT_AUTOCHECKPOINT when it ends (the caller sets it on the main connection
    under its own lock). on_error(text) for a log line (throttled by the caller), optional.
    """

    def __init__(self, path: str, set_autocheckpoint=None, on_error=None, pages: int = CHECKPOINT_PAGES,
                 min_gap: float = MIN_GAP_S, idle: float = IDLE_S, poll: float = POLL_S,
                 restart_bytes: int = RESTART_BYTES):
        self.path = path
        self._set_auto = set_autocheckpoint
        self._on_error = on_error
        self._pages = max(1, int(pages))
        self._min_gap = float(min_gap)
        self._idle = float(idle)
        self._poll = float(poll)
        self._restart_bytes = int(restart_bytes)
        self._stop = threading.Event()
        self._thread = None
        self._conn = None
        self._page_size = 4096
        self.rounds = 0
        self.restarts = 0
        self.busy_rounds = 0
        self.errors = 0
        self.last_seconds = 0.0
        self.max_seconds = 0.0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        try:
            self._conn = sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_MS / 1000.0, isolation_level=None,
                                         check_same_thread=False)
            self._page_size = int(self._conn.execute("PRAGMA page_size;").fetchone()[0]) or 4096
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name='DB-Checkpoint', daemon=True)
            self._thread.start()
        except (sqlite3.Error, RuntimeError, OSError) as e:
            self._close_conn()
            self._report(f'checkpoint thread not started, SQLite checkpoints in the commits: {e}')
            return False
        self._autocheckpoint(0)
        return True

    def stop(self, timeout: float = 5.0) -> bool:
        """ Ends the thread (a round in progress finishes first) and gives the checkpoints back to SQLite. """
        self._stop.set()
        thread, self._thread = self._thread, None
        alive = False
        if thread is not None:
            thread.join(timeout)
            alive = thread.is_alive()
        self._autocheckpoint(DEFAULT_AUTOCHECKPOINT)
        if not alive:
            self._close_conn()
        return not alive

    def stats(self) -> dict:
        return {'running': self.running, 'rounds': self.rounds, 'restarts': self.restarts,
                'busy_rounds': self.busy_rounds,
                'errors': self.errors, 'last_s': round(self.last_seconds, 3), 'max_s': round(self.max_seconds, 3),
                'wal_mb': round(wal_bytes(self.path) / 1e6, 1)}

    def _autocheckpoint(self, pages: int):
        if self._set_auto is None:
            return
        try:
            self._set_auto(pages)
        except Exception as e:
            self._report(f'wal_autocheckpoint={pages} not set: {e}')

    def _report(self, text):
        if self._on_error is not None:
            try:
                self._on_error(text)
            except Exception:
                pass                                # a log line must not end the thread

    def _close_conn(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass                                # closing at the end: nothing left to save

    def _run(self):
        last = time.monotonic()
        try:
            while not self._stop.wait(self._poll):
                size = wal_bytes(self.path)
                if not size:
                    last = time.monotonic()
                    continue
                since = time.monotonic() - last
                if since < self._min_gap:
                    continue
                if size < self._pages * self._page_size and since < self._idle:
                    continue
                res = checkpoint(self.path, 'PASSIVE', conn=self._conn)
                last = time.monotonic()
                self.rounds += 1
                self.last_seconds = res.seconds
                self.max_seconds = max(self.max_seconds, res.seconds)
                if not res.ok:
                    self.errors += 1
                    self._report(res.line())
                elif res.details.get('busy'):
                    self.busy_rounds += 1
                elif wal_bytes(self.path) >= self._restart_bytes:
                    res = checkpoint(self.path, 'RESTART', conn=self._conn, busy_timeout_ms=RESTART_BUSY_MS)
                    self.restarts += 1
                    self.max_seconds = max(self.max_seconds, res.seconds)
                    if res.reason == 'error':
                        self.errors += 1
                        self._report(res.line())
                    elif not res.ok:
                        self.busy_rounds += 1
        finally:
            # the thread ends (stop or a crash): SQLite checkpoints in the commits again, the WAL cannot grow
            # without end
            if not self._stop.is_set():
                self._report('checkpoint thread ended unexpectedly, SQLite checkpoints in the commits again')
                self._autocheckpoint(DEFAULT_AUTOCHECKPOINT)


class CheckpointMixin:
    """
    SQL_Database: the checkpoint thread for the SQLite file (started in __init__, stopped first in close_db) and
    wal_checkpoint() for the night job (DEV-Core). MySQL / database off: nothing runs, wal_checkpoint gives None.
    """
    checkpoint_thread = True                        # False: SQLite checkpoints in the commits as before
    _checkpointer = None

    def _sqlite_path(self):
        if getattr(self, 'MYSQL', False) or self.db is None:
            return None
        path = getattr(self.db, 'path', None)
        return path if path and os.path.isfile(path) else None

    def _set_autocheckpoint(self, pages: int):
        self._call_backend(lambda db: db.execute_query(f"PRAGMA wal_autocheckpoint={int(pages)};"))

    def start_checkpointer(self) -> bool:
        path = self._sqlite_path()
        if not self.checkpoint_thread or path is None or self._checkpointer is not None:
            return False
        from cfg.log_helpers import log_throttled
        from cfg.logger_config import logger
        import logging

        def on_error(text):
            log_throttled(logger, logging.WARNING, 'db_checkpoint', self._logTag + text)

        cp = WalCheckpointer(path, set_autocheckpoint=self._set_autocheckpoint, on_error=on_error)
        if not cp.start():
            return False
        self._checkpointer = cp
        logger.info(self._logTag + 'WAL checkpoints in their own thread (not in the commits)')
        return True

    def stop_checkpointer(self, timeout: float = 5.0) -> bool:
        cp, self._checkpointer = self._checkpointer, None
        return True if cp is None else cp.stop(timeout)

    def wal_checkpoint(self, mode: str = 'TRUNCATE'):
        """ Night job / shutdown: one checkpoint on a connection of its own, without the lock of the writers.
        TRUNCATE waits up to BUSY_TIMEOUT_MS for readers and writers. MaintResult; None for MySQL / DB off. """
        path = self._sqlite_path()
        if path is None:
            return None
        return checkpoint(path, mode)

    def wal_checkpoint_stats(self) -> Optional[dict]:
        cp = self._checkpointer
        return None if cp is None else cp.stats()
