"""
WAL checkpoints of the SQLite database outside the commits of PoPT (DB>CORE-9, order of DEV-Koordination 22.12.).

With the default wal_autocheckpoint (1000 pages) the commit that fills the WAL also copies the WAL back into the
database file and syncs it. That commit runs under the lock of SQL_Database: every other user of the database
(tasker, GUI, BBS, MH writer) waited for it, on an SD card for seconds (U3 r40: _mh_task up to 5.75 s).

Now the main connection runs with wal_autocheckpoint=0 and WalCheckpointer copies the WAL back on a connection of
its own, in a thread of its own, never under that lock:
* PASSIVE: never waits for and never blocks a reader or a writer; what a reader still needs stays in the WAL and
  follows in a later round. Throttled by the frames NOT YET COPIED (PRIO 164 S1): wal_frame_count reads them from
  the WAL file itself (header salts, binary search over the frame headers - a dozen reads of 24 bytes), minus the
  frames the last round copied in the same WAL cycle. None - no round; at least CHECKPOINT_PAGES - a round after
  MIN_GAP_S; fewer - after IDLE_S. Frames a reader kept count too, so they follow without a new commit. Before,
  the file's size decided: it only shrinks by journal_size_limit, so once it held CHECKPOINT_PAGES pages every
  second ran a round and each commit was copied back with three syncs within a second (measured x1: 3 400 rounds
  and 745 fsync per hour; on an SD card the worst pattern). A WAL file that cannot be read: the size as before.
* RESTART when the WAL holds RESTART_BYTES of frames: under steady writes a PASSIVE round never catches up with
  the newest frame, and SQLite only starts the WAL from the beginning again after a complete checkpoint (measured:
  236 MB WAL in 60 s of heavy writes). RESTART blocks every writer until it has copied what is left (like FULL), so
  it runs only when that is little: readers keep at most PINNED_MAX_PAGES (else a long reader is in the way and
  RESTART would only wait for it), then up to CATCH_UP_ROUNDS more PASSIVE rounds until one had at most
  RESTART_LEFT_PAGES new frames to copy - RESTART then copies only what came in during that short round. Past
  RESTART_FORCE_BYTES of frames RESTART follows the catch-up rounds anyway: without it the WAL is never started
  again while readers come and go, it only grows. RESTART waits at most RESTART_BUSY_MS for the writers and gives up otherwise (next round).
  Bug hunt DB maintenance 22.12. (pi1): the trigger was the size of the WAL file, which never shrinks by itself -
  after a 43 s backup every round ran RESTART, one copied for 38 s, and writers (forward, statistics, the WX
  retention) gave up with 'database is locked'. A first fix allowed RESTART only after a PASSIVE round of at most
  1 s - on the SD card of pi1 under load never, and the WAL grew to 17 GB until the disk was full; a second one
  only when readers kept at most 1000 frames - under the deletes of the night job never either (2 GB, stopped).
* TRUNCATE only on request (night job, wal_checkpoint()): waits for a round of the thread to end (two checkpoints
  at once: the second gives up busy at once), catches up in PASSIVE first (TRUNCATE blocks the writers like
  RESTART), then waits for readers (busy timeout) and shrinks the WAL file.
* journal_size_limit (sqlite.py): after a RESTART the next commit shrinks a WAL file that a long reader let grow.
* wal_pace() (R44, KOORDINATION>DB-33): the deletes of the night job (retention of WX, connection history, hold
  log, network inventory) wrote the WAL faster than a round copies it back on an SD card. Measured on pi1 under
  node load: WAL 594 MB, a RESTART copied for up to 66 s under the lock of the writers, writes waited up to 18.8 s
  and one WX row was lost ('database is locked'). Now a delete waits between its portions while the WAL holds
  PACE_BYTES of frames, until a round has copied it back and started it again (at most PACE_MAX_S per portion).
  The four earlier tries without the pause only moved the problem (WAL up to 17 GB).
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
RESTART_LEFT_PAGES = 1000       # RESTART after a PASSIVE round that had at most this many new frames to copy
PINNED_MAX_PAGES = 25000        # frames readers may keep (short readers under load); more: a long reader (backup)
RESTART_FORCE_BYTES = 64_000_000    # WAL frames from which RESTART follows the catch-up rounds anyway
CATCH_UP_ROUNDS = 3             # PASSIVE rounds to catch up before RESTART / the final mode of wal_checkpoint
CAUGHT_UP, BEHIND, BLOCKED = 'caught_up', 'behind', 'blocked'   # results of catch_up()
PACE_BYTES = 32_000_000         # wal_pace(): a big delete waits while the WAL holds this many bytes of frames
PACE_MAX_S = 30.0               # ... at most this long per portion, then it goes on (never stops the delete)
JOURNAL_SIZE_LIMIT = RESTART_BYTES  # sqlite.py: a WAL file grown past it shrinks to it when the WAL starts again
MODES = ('PASSIVE', 'FULL', 'RESTART', 'TRUNCATE')


def wal_path(path: str) -> str:
    return path + '-wal'


def wal_bytes(path: str) -> int:
    try:
        return os.path.getsize(wal_path(path))
    except OSError:
        return 0


WAL_HEADER = 32                 # SQLite file format §4: magic, version, page size, checkpoint seq, salt-1, salt-2, ...
FRAME_HEADER = 24               # page number, size after commit, salt-1, salt-2, checksum-1, checksum-2
WAL_MAGIC = (0x377F0682, 0x377F0683)


def wal_frame_count(path: str):
    """ (salts, frames) of the current WAL cycle, read from the file: the frames whose header carries the salts of
    the WAL header (a reset gives new salts; the frames after the last one written are of an older cycle). None
    when the file is missing, too short or not a WAL. Never raises """
    try:
        with open(wal_path(path), 'rb') as f:
            head = f.read(WAL_HEADER)
            if len(head) < WAL_HEADER or int.from_bytes(head[0:4], 'big') not in WAL_MAGIC:
                return None
            page = int.from_bytes(head[8:12], 'big')
            page = 65536 if page == 1 else page
            if page < 512 or page & (page - 1):
                return None
            salts = head[16:24]
            step = FRAME_HEADER + page
            size = os.fstat(f.fileno()).st_size
            lo, hi = 0, max(0, (size - WAL_HEADER) // step)

            def ours(i):
                f.seek(WAL_HEADER + i * step + 8)
                return f.read(8) == salts
            while lo < hi:                          # frames [0, lo) are of this cycle, [hi, ...) are not
                mid = (lo + hi) // 2
                if ours(mid):
                    lo = mid + 1
                else:
                    hi = mid
            return salts, lo
    except (OSError, ValueError):
        return None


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


def _frames(details: dict):
    """ (frames in the WAL, frames copied) of a checkpoint result; None when not in WAL mode or unknown """
    log, done = details.get('wal_pages'), details.get('done_pages')
    if not isinstance(log, int) or not isinstance(done, int) or log < 0 or done < 0:
        return None
    return log, done


def restart_due(details: dict, page_size: int, restart_bytes: int = RESTART_BYTES,
                pinned_max: int = PINNED_MAX_PAGES) -> bool:
    """ After a PASSIVE round: the WAL holds restart_bytes of frames (not the file size: the file only shrinks by
        journal_size_limit after a reset) and readers keep at most pinned_max of them. What a reader keeps is not
        copied by RESTART either (it waits RESTART_BUSY_MS for it); the cost of RESTART are the frames added since
        the PASSIVE round (catch_up). Under load short readers nearly always keep the frames of the last write
        transaction (pi1: thousands while the night job deletes - 'all copied' or 'at most 1000 left' never held,
        no RESTART, 2 GB WAL); a long reader (online backup) keeps far more, RESTART would only wait for it. """
    frames = _frames(details)
    return frames is not None and frames[0] * page_size >= restart_bytes and frames[0] - frames[1] <= pinned_max


def catch_up(path: str, details: dict, conn: Optional[sqlite3.Connection] = None, rounds: int = CATCH_UP_ROUNDS,
             left_pages: int = RESTART_LEFT_PAGES, busy_timeout_ms: int = BUSY_TIMEOUT_MS,
             pinned_max: int = PINNED_MAX_PAGES):
    """ PASSIVE rounds after the round of `details` until one had at most left_pages new frames to copy (frames
        the writers added during the round before). (state, last details, rounds run); state: CAUGHT_UP, BEHIND
        (rounds ran out: the writers add more than a round copies), BLOCKED (a round failed or a long reader keeps
        more than pinned_max frames: RESTART would only wait for it). """
    for done_rounds in range(1, rounds + 1):
        before = _frames(details)
        res = checkpoint(path, 'PASSIVE', conn=conn, busy_timeout_ms=busy_timeout_ms)
        now = _frames(res.details) if res.ok else None
        if before is None or now is None or now[0] - now[1] > pinned_max:
            return BLOCKED, res.details, done_rounds
        details = res.details
        if now[0] - before[0] <= left_pages:        # smaller: a writer started the WAL again meanwhile
            return CAUGHT_UP, details, done_rounds
    return BEHIND, details, rounds


def checkpoint_caught_up(path: str, mode: str = 'TRUNCATE', conn: Optional[sqlite3.Connection] = None,
                         busy_timeout_ms: int = BUSY_TIMEOUT_MS) -> MaintResult:
    """ FULL / RESTART / TRUNCATE block every writer while they copy: PASSIVE first and catch_up, so the final mode
        finds little left. PASSIVE: one round as checkpoint(). """
    mode = str(mode).upper()
    if mode in MODES and mode != 'PASSIVE':
        res = checkpoint(path, 'PASSIVE', conn=conn, busy_timeout_ms=busy_timeout_ms)
        if res.ok:
            catch_up(path, res.details, conn=conn, busy_timeout_ms=busy_timeout_ms)
    return checkpoint(path, mode, conn=conn, busy_timeout_ms=busy_timeout_ms)


def idle_s() -> float:
    """ PRIO 164 M2: the quiet time before a round for a few new frames - the SD mode's checkpoint_idle_s
        (600 s from the factory) while it is active, else IDLE_S (cfg/sd_mode.effective) """
    try:
        from cfg import sd_mode
        return float(sd_mode.effective('checkpoint_idle_s'))
    except Exception:       # noqa: BLE001 - today's value
        return IDLE_S


def round_due(left: int, since: float, pages: int = CHECKPOINT_PAGES, min_gap: float = MIN_GAP_S,
              idle: float = IDLE_S) -> bool:
    """ The rule of WalCheckpointer's thread for a poll without a kick (PRIO 164 S8, the budget test replays it):
        `left` frames in the WAL no round copied yet, `since` seconds since the last round (or the WAL was
        empty). A round when there are new frames, at least min_gap after the last, and either `pages` of them or
        nothing more for `idle` seconds. """
    if left <= 0 or since < min_gap:
        return False
    return left >= pages or since >= idle


class WalCheckpointer:
    """
    Thread that checkpoints `path` (PASSIVE, throttled) on its own connection. set_autocheckpoint(pages) is called
    with 0 when it runs and with DEFAULT_AUTOCHECKPOINT when it ends (the caller sets it on the main connection
    under its own lock). on_error(text) for a log line (throttled by the caller), optional.
    """

    def __init__(self, path: str, set_autocheckpoint=None, on_error=None, pages: int = CHECKPOINT_PAGES,
                 min_gap: float = MIN_GAP_S, idle: float = IDLE_S, poll: float = POLL_S,
                 restart_bytes: int = RESTART_BYTES, restart_left: int = RESTART_LEFT_PAGES,
                 force_bytes: int = RESTART_FORCE_BYTES, catch_up_rounds: int = CATCH_UP_ROUNDS,
                 pinned_max: int = PINNED_MAX_PAGES):
        self.path = path
        self._set_auto = set_autocheckpoint
        self._on_error = on_error
        self._pages = max(1, int(pages))
        self._min_gap = float(min_gap)
        self._idle = float(idle)
        self._poll = float(poll)
        self._restart_bytes = int(restart_bytes)
        self._restart_left = int(restart_left)
        self._force_bytes = int(force_bytes)
        self._catch_up_rounds = int(catch_up_rounds)
        self._pinned_max = int(pinned_max)
        self._round = threading.Lock()              # one checkpoint at a time: a round or checkpoint_now()
        self._kick = threading.Event()              # wal_pace(): next round now, without the gap / size rules
        self._done = threading.Condition()          # notified after every round of the thread
        self._seq = 0                               # rounds of the thread finished (under _done)
        self.wal_frames = None                      # frames in the WAL after the last round (None: not known)
        self.paced = 0                              # wal_pace() calls that waited
        self.pace_seconds = 0.0                     # ... seconds waited in all
        self.pace_timeouts = 0                      # ... gave up after max_s
        self._stop = threading.Event()
        self._thread = None
        self._conn = None
        self._page_size = 4096
        self._copied = None                         # (salts, frames copied) of the last round (S1)
        self._salts_before = None                   # salts of the WAL cycle read just before a round
        self.rounds = 0
        self.quiet = 0                              # polls with nothing new in the WAL (no round, S1)
        self.restarts = 0
        self.forced = 0                             # RESTART past force_bytes without catching up
        self.skipped = 0                            # RESTART due but left out (not caught up)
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
            self._conn.execute(f"PRAGMA journal_size_limit={int(JOURNAL_SIZE_LIMIT)};")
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
        self._kick.set()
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
        return {'running': self.running, 'rounds': self.rounds, 'quiet': self.quiet, 'restarts': self.restarts,
                'forced': self.forced,
                'skipped': self.skipped, 'busy_rounds': self.busy_rounds, 'paced': self.paced,
                'pace_s': round(self.pace_seconds, 1), 'pace_timeouts': self.pace_timeouts,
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
            while not self._stop.is_set():
                kicked = self._kick.wait(self._poll)
                self._kick.clear()
                if self._stop.is_set():
                    break
                if not kicked:
                    size = wal_bytes(self.path)
                    if not size:
                        last = time.monotonic()
                        continue
                    left = self._not_copied(size)
                    if left == 0:
                        self.quiet += 1                 # S1: nothing in the WAL the last round did not copy
                        continue
                    if not round_due(left, time.monotonic() - last, self._pages, self._min_gap, self._idle):
                        continue
                with self._round:
                    self._one_round()
                last = time.monotonic()
                with self._done:
                    self._seq += 1
                    self._done.notify_all()
        finally:
            # the thread ends (stop or a crash): SQLite checkpoints in the commits again, the WAL cannot grow
            # without end
            if not self._stop.is_set():
                self._report('checkpoint thread ended unexpectedly, SQLite checkpoints in the commits again')
                self._autocheckpoint(DEFAULT_AUTOCHECKPOINT)
            with self._done:
                self._done.notify_all()             # a waiting wal_pace() returns

    def pace(self, pace_bytes: int = PACE_BYTES, max_s: float = PACE_MAX_S, should_stop=None) -> float:
        """ Between two portions of a big delete (night job): returns at once while the WAL file is smaller than
            pace_bytes; else asks for rounds now and waits until one leaves fewer than pace_bytes of frames in the WAL
            (a RESTART started it again), at most max_s, while should_stop() is false and the thread runs. Without
            the pause the deletes filled the WAL faster than the thread copies it back (pi1: 594 MB), and the
            RESTART or TRUNCATE that followed blocked every writer for up to 66 s. Seconds waited. """
        if wal_bytes(self.path) < pace_bytes:
            return 0.0
        start = time.monotonic()
        while True:
            with self._done:
                target = self._seq + 1              # a round that starts after this call
                self._kick.set()
                while self._seq < target and self.running and not self._stop.is_set():
                    left = max_s - (time.monotonic() - start)
                    if left <= 0:
                        break
                    self._done.wait(min(left, 1.0))
            waited = time.monotonic() - start
            frames = self.wal_frames
            caught = self._seq >= target and frames is not None and frames * self._page_size < pace_bytes
            if caught or not self.running or self._stop.is_set() or (should_stop is not None and should_stop()):
                break
            if waited >= max_s:
                self.pace_timeouts += 1
                break
        self.paced += 1
        self.pace_seconds += waited
        return waited

    def checkpoint_now(self, mode: str = 'TRUNCATE') -> MaintResult:
        """ Night job: after a round of the thread (else SQLite gives up busy at once), caught up in PASSIVE first,
            on a connection of its own (the busy timeout of the thread's connection stays as it is). """
        with self._round:
            return checkpoint_caught_up(self.path, mode)

    def _not_copied(self, size: int) -> int:
        """ S1: frames in the WAL that no round copied yet (wal_frame_count minus what the last round copied in
        the same cycle); the file cannot be read: its size in pages, as before S1 """
        got = wal_frame_count(self.path)
        if got is None:
            return size // self._page_size
        salts, frames = got
        copied = self._copied
        if copied is not None and copied[0] == salts:
            return max(0, frames - copied[1])
        return frames

    def _note_copied(self, details):
        """ after a round: its copied frames in the cycle it saw (salts read just before it: a reset during the
        round gives other salts - then every frame counts as not copied, never one lost) """
        frames = _frames(details)
        salts = self._salts_before
        self._copied = None if frames is None or salts is None else (salts, frames[1])

    def _one_round(self):
        """ PASSIVE; when restart_due: catch_up, then RESTART (or past force_bytes anyway), see the module text """
        got = wal_frame_count(self.path)
        self._salts_before = None if got is None else got[0]
        res = checkpoint(self.path, 'PASSIVE', conn=self._conn)
        if res.ok:
            self._note_copied(res.details)
        self._count(res)
        frames = _frames(res.details) if res.ok else None
        self.wal_frames = None if frames is None else frames[0]
        if not res.ok:
            self.errors += 1
            self._report(res.line())
            return
        if res.details.get('busy'):
            self.busy_rounds += 1
            return
        if not restart_due(res.details, self._page_size, self._restart_bytes, self._pinned_max):
            return
        state, details, extra = catch_up(self.path, res.details, conn=self._conn, rounds=self._catch_up_rounds,
                                          left_pages=self._restart_left, pinned_max=self._pinned_max)
        self.rounds += extra
        self._note_copied(details)                  # the last catch-up round copied these
        frames = _frames(details)
        if frames is not None:
            self.wal_frames = frames[0]
        if state != CAUGHT_UP:
            if state == BLOCKED or frames is None or frames[0] * self._page_size < self._force_bytes:
                self.skipped += 1
                return
            self.forced += 1                        # BEHIND past force_bytes: else the WAL only grows
        res = checkpoint(self.path, 'RESTART', conn=self._conn, busy_timeout_ms=RESTART_BUSY_MS)
        self.restarts += 1
        self.max_seconds = max(self.max_seconds, res.seconds)
        if res.reason == 'error':
            self.errors += 1
            self._report(res.line())
        elif not res.ok:
            self.busy_rounds += 1
        else:
            self.wal_frames = 0                     # the next commit starts the WAL from the beginning

    def _count(self, res):
        self.rounds += 1
        self.last_seconds = res.seconds
        self.max_seconds = max(self.max_seconds, res.seconds)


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

        cp = WalCheckpointer(path, set_autocheckpoint=self._set_autocheckpoint, on_error=on_error, idle=idle_s())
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
        Waits for a round of the thread, catches up in PASSIVE first; TRUNCATE waits up to BUSY_TIMEOUT_MS for
        readers and writers. MaintResult; None for MySQL / DB off. """
        path = self._sqlite_path()
        if path is None:
            return None
        cp = self._checkpointer
        if cp is not None and cp.running:
            return cp.checkpoint_now(mode)
        return checkpoint_caught_up(path, mode)

    def wal_pace(self, should_stop=None, pace_bytes: int = PACE_BYTES, max_s: float = PACE_MAX_S) -> float:
        """ Big deletes between their portions (night job retention): waits while the WAL is big, see
        WalCheckpointer.pace. Never under the lock of the writers. 0.0 at once for MySQL / no thread. """
        cp = self._checkpointer
        if cp is None or not cp.running:
            return 0.0
        return cp.pace(pace_bytes, max_s, should_stop)

    def wal_checkpoint_stats(self) -> Optional[dict]:
        cp = self._checkpointer
        return None if cp is None else cp.stats()
