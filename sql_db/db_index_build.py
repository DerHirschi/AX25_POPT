"""
Building missing indexes in the background (SOLL S2, KOORDINATION>DB-14/-15).

A new index on a big table takes long (782 MB SQLite: 17 s on NVMe, much longer on a Pi with an SD card).
Every query also works without its index, so PoPT does not have to wait for it at start:

    db.index_progress = on_progress       # optional (splash), before check_tables_exists()
    db.check_tables_exists('bbs') ...     # tables are still created at once; a missing index of a big table
                                          # is noted and one daemon thread builds the noted indexes

Only for a SQLite file with more than SMALL_TABLE_ROWS rows in the table. A small table, MySQL and an
in-memory database get the index at once, as before (MySQL: no second connection, so a build in the
background would hold PoPT's lock and closing PoPT would wait for it - DB-S3).

The thread builds on its own connection. Reads of PoPT go on (WAL). A write waits for the index, but at most
WRITE_WAIT_MAX seconds: then the build gives way (rolled back, the gate opens) and tries again after
RETRY_AFTER (DB-S1). After MAX_DAY_TRIES such tries an index is built only in the night window
[NIGHT_START, + NIGHT_HOURS); there writes wait for it. close_db() stops the build; what is missing is built
at the next start.

on_progress(IndexProgress) is called from the builder thread (a GUI has to hand it over to its own thread):
per index 'start' / 'running' (about once a second, seconds so far) / 'done' / 'failed' / 'stopped' /
'yielded' (gave way to a write, tried again later) / 'waiting' (for the night window); at the end once
'finished' with the seconds of the whole run.
"""
import sqlite3
import threading
import time
from collections import namedtuple
from datetime import datetime, time as day_time, timedelta

from cfg.logger_config import logger
from sql_db.sql_Error import SQLSyntaxError

IndexProgress = namedtuple('IndexProgress', 'step total table name state seconds')

PROGRESS_OPS = 100000           # SQLite VM steps between two looks at the clock / the stop and yield flags
PROGRESS_EVERY = 1.0            # seconds between two 'running' reports
SMALL_TABLE_ROWS = 50000        # up to this the index is built at once (milliseconds; new installs, tests)
WRITE_WAIT_MAX = 2.0            # a write waits at most this long for the build, then the build gives way
RETRY_AFTER = 300.0             # next try after giving way
MAX_DAY_TRIES = 3               # then only in the night window
NIGHT_START = day_time(3, 30)
NIGHT_HOURS = 4
NIGHT_POLL = 60.0               # seconds between two looks at the clock while waiting for the night


class IndexBuildMixin:
    """ Mixed into SQL_Database (DBBase: _lock, _writes_open, _send_query*; db_main: _index_exists, _ensure_index). """
    background_indexes = False
    index_progress = None           # on_progress for the builder started by check_tables_exists
    _index_build_thread = None
    _index_build_stop = None
    _index_yield = None             # set by a write that waited WRITE_WAIT_MAX
    _index_no_yield = False         # night window: writes wait for the build
    _night_wait_logged = False      # one log line per night build when a write has to wait for it
    _pending_indexes = None
    _index_build_done = 0
    _pending_lock = threading.Lock()
    _db_file = None

    @staticmethod
    def _index_clock() -> datetime:
        return datetime.now()

    def _small_table(self, table: str) -> bool:
        """ At most SMALL_TABLE_ROWS rows; reads at most that many row ids, never the whole table. """
        try:
            ret = self._send_query_bin(f"SELECT 1 FROM {table} LIMIT 1 OFFSET %s;", (SMALL_TABLE_ROWS,))
        except SQLSyntaxError:
            return True
        return not ret

    def _want_index(self, table: str, name: str, ddl: str):
        """ check_tables_exists: build now, or note it for the builder (SQLite file, big table). """
        if not self.background_indexes or self.MYSQL or not self._sqlite_file() or self._small_table(table):
            self._ensure_index(table, name, ddl)
            return
        if self._pending_indexes is None:
            self._pending_indexes = []
        if any(p[1] == name for p in self._pending_indexes):
            return
        try:
            if self._index_exists(table, name):
                return
        except SQLSyntaxError as e:
            logger.warning(self._logTag + f"Index {name} on {table} not checked: {e}")
            return
        logger.info(self._logTag + f"Index {name} on {table} missing, will be created in the background")
        with self._pending_lock:
            self._pending_indexes.append((table, name, ddl))
        self.start_index_build(self.index_progress)

    def pending_indexes(self) -> list:
        """ Names of the indexes still to be built. """
        return [p[1] for p in self._pending_indexes or ()]

    def index_build_running(self) -> bool:
        return bool(self._index_build_thread and self._index_build_thread.is_alive())

    def start_index_build(self, on_progress=None) -> bool:
        """
        Starts the builder thread for the noted indexes. False if there is nothing to do or it runs already
        (a running builder takes indexes noted later, too).
        """
        with self._pending_lock:
            if self._index_build_thread is not None or not self._pending_indexes or self.db is None:
                return False
            stop = self._index_build_stop = threading.Event()
            self._index_yield = threading.Event()
            self._index_build_done = 0
            thread = threading.Thread(target=self._build_indexes, name='DB-Index', args=(on_progress, stop),
                                      daemon=True)
            self._index_build_thread = thread
            thread.start()
        return True

    def _next_index(self, me, stop):
        """ The next noted index, or None: then this builder is marked as ended (under the same lock, so a
        builder started right after is never cleared by this one - DB-S2). """
        with self._pending_lock:
            if self._pending_indexes and not stop.is_set():
                self._index_build_done += 1
                return self._pending_indexes.pop(0)
            if self._index_build_thread is me:
                self._index_build_thread = None
            return None

    def _requeue(self, job):
        with self._pending_lock:
            self._pending_indexes.insert(0, job)
            self._index_build_done -= 1

    def _write_blocked(self):
        """ DBBase._acquire: a write waited WRITE_WAIT_MAX for the gate. The build gives way (not at night). """
        if self._index_no_yield:
            if not self._night_wait_logged:          # R20b NIT: the night wait has no limit - say so, once
                self._night_wait_logged = True
                logger.warning(self._logTag + "a write waits for the index build in the night window "
                                              "(no time limit until the index is done)")
            return
        if self._index_yield is not None:
            self._index_yield.set()

    def stop_index_build(self, timeout: float = 5.0) -> bool:
        """ Stops a running build (close_db); indexes not built yet are built at the next start.
        True if no build runs any more. """
        thread = self._index_build_thread
        if not thread or not thread.is_alive():
            return True
        self._index_build_stop.set()
        thread.join(timeout)
        return not thread.is_alive()

    def wait_index_build(self, timeout=None) -> bool:
        """ For tests and tools. True if no build runs any more. """
        thread = self._index_build_thread
        if thread:
            thread.join(timeout)
        return not (thread and thread.is_alive())

    # --- builder thread -------------------------------------------------------------------------------

    def _sqlite_file(self) -> str:
        """ Path of the SQLite file of PoPT's connection (remembered); '' for MySQL or an in-memory database. """
        if self.MYSQL:
            return ''
        if self._db_file is None:
            try:
                rows = self._send_query("PRAGMA database_list;")
            except SQLSyntaxError:
                rows = None
            self._db_file = next((str(r[2] or '') for r in rows or () if r[1] == 'main'), '')
        return self._db_file

    def _wait_night(self, stop) -> bool:
        """ Until the night window; False if stopped meanwhile. """
        while not stop.is_set():
            now = self._index_clock()
            start = datetime.combine(now.date(), NIGHT_START)
            if start <= now < start + timedelta(hours=NIGHT_HOURS):
                return True
            following = start if now < start else start + timedelta(days=1)
            stop.wait(max(0.0, min(NIGHT_POLL, (following - now).total_seconds())))
        return False

    def _build_indexes(self, on_progress, stop):
        me = threading.current_thread()
        start_all, display, tries, path = time.monotonic(), [on_progress], {}, self._sqlite_file()

        def report(step, table, name, state, seconds):
            if display[0]:
                total = step + len(self._pending_indexes or ())
                try:
                    display[0](IndexProgress(step, total, table, name, state, round(seconds, 1)))
                except Exception as e:          # a broken display must not stop the build; logged once
                    logger.warning(self._logTag + f"index progress display failed, switched off: {e!r}")
                    display[0] = None
        step = 0
        try:
            while True:
                job = self._next_index(me, stop)
                if job is None:
                    break
                step, (table, name, ddl) = self._index_build_done, job
                night = tries.get(name, 0) >= MAX_DAY_TRIES
                if night:
                    report(step, table, name, 'waiting', 0)
                    logger.info(self._logTag + f"Index {name} on {table}: waits for the night window")
                    if not self._wait_night(stop):
                        self._requeue(job)
                        break
                report(step, table, name, 'start', 0)
                logger.info(self._logTag + f"Index {name} on {table}: creating in the background"
                                           f"{' (night window: writes wait until it is done)' if night else ''} ...")
                start = time.monotonic()
                self._night_wait_logged = False
                self._index_no_yield = night
                self._index_yield.clear()
                try:
                    state = self._build_one(path, ddl, stop,
                                            lambda s, t=table, n=name, i=step: report(i, t, n, 'running', s))
                finally:
                    self._index_no_yield = False
                seconds = time.monotonic() - start
                log = logger.info if state == 'done' else logger.warning
                log(self._logTag + f"Index {name} on {table}: {state} after {seconds:.1f} s")
                report(step, table, name, state, seconds)
                if state == 'yielded':
                    tries[name] = tries.get(name, 0) + 1
                    self._requeue(job)
                    if tries[name] < MAX_DAY_TRIES and stop.wait(RETRY_AFTER):
                        break
        finally:
            with self._pending_lock:
                if self._index_build_thread is me:
                    self._index_build_thread = None
            report(step, '', '', 'finished', time.monotonic() - start_all)

    def _build_one(self, path: str, ddl: str, stop, running) -> str:
        """ 'done', 'failed', 'stopped' or 'yielded'. """
        start, last = time.monotonic(), [time.monotonic()]

        def progress():
            now = time.monotonic()
            if now - last[0] >= PROGRESS_EVERY:
                last[0] = now
                running(now - start)
            return 1 if stop.is_set() or self._index_yield.is_set() else 0   # non-zero aborts the statement

        conn = None
        with self._lock:                          # no transaction of PoPT is open while the gate closes
            self._writes_open.clear()
        try:
            # busy: a write of PoPT holds the file; do not keep the gate closed longer than a write may wait
            conn = sqlite3.connect(path, timeout=WRITE_WAIT_MAX)
            conn.set_progress_handler(progress, PROGRESS_OPS)
            conn.execute(ddl)
            conn.commit()
            return 'done'
        except sqlite3.Error as e:
            if stop.is_set():
                return 'stopped'
            if self._index_yield.is_set() or 'locked' in str(e) or 'busy' in str(e):
                return 'yielded'
            logger.warning(self._logTag + f"index not created: {e}")
            return 'failed'
        finally:
            if conn is not None:
                try:
                    conn.rollback()
                    conn.close()
                except sqlite3.Error:
                    pass
            self._writes_open.set()
