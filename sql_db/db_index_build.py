"""
Building missing indexes in the background (SOLL S2, KOORDINATION>DB-14).

A new index on a big table takes long (782 MB SQLite: 17 s on NVMe, much longer on a Pi with an SD card).
Every query also works without its index, so PoPT does not have to wait for it at start:

    db.index_progress = on_progress       # optional (splash), before check_tables_exists()
    db.check_tables_exists('bbs') ...     # tables are still created at once; a missing index is noted and
                                          # one daemon thread builds the noted indexes, one after the other

SQL_Database() sets background_indexes = True; an instance without __init__ (tests, tools) and
background_indexes = False build at once, as before.

SQLite (file): the thread builds on its own connection. Reads of PoPT go on (WAL); a write waits until the
index is done (DBBase._acquire) instead of failing with "database is locked" after the busy timeout.
MySQL and an in-memory SQLite: the thread builds on PoPT's connection under the lock; every access waits.
close_db() stops a running build (SQLite: aborted at once, rolled back; it is built again at the next start).

on_progress(IndexProgress) is called from the builder thread (a GUI has to hand it over to its own thread):
state 'start' / 'running' (about once a second, with the seconds so far) / 'done' / 'failed' / 'stopped' per
index, at the end once 'finished' with step == total and the seconds of the whole build.
"""
import sqlite3
import threading
import time
from collections import namedtuple

from cfg.logger_config import logger
from sql_db.sql_Error import SQLSyntaxError

IndexProgress = namedtuple('IndexProgress', 'step total table name state seconds')

INDEX_BUSY_TIMEOUT = 60.0       # own connection: wait for a write of PoPT that is already running
PROGRESS_OPS = 100000           # SQLite VM steps between two looks at the clock / the stop flag
PROGRESS_EVERY = 1.0            # seconds between two 'running' reports
SMALL_TABLE_ROWS = 50000        # up to this the index is built at once (milliseconds; new installs, tests)


class IndexBuildMixin:
    """ Mixed into SQL_Database (DBBase: _lock, _writes_open, _commit_query; db_main: _index_exists). """
    background_indexes = False
    index_progress = None           # on_progress for the builder started by check_tables_exists
    _index_build_thread = None
    _index_build_stop = None
    _pending_indexes = None
    _index_build_done = 0
    _pending_lock = threading.Lock()

    def _small_table(self, table: str) -> bool:
        """ At most SMALL_TABLE_ROWS rows; reads at most that many row ids, never the whole table. """
        try:
            ret = self._send_query_bin(f"SELECT 1 FROM {table} LIMIT 1 OFFSET %s;", (SMALL_TABLE_ROWS,))
        except SQLSyntaxError:
            return True
        return not ret

    def _want_index(self, table: str, name: str, ddl: str):
        """ check_tables_exists: build now (small table, or background off), or note it for the builder. """
        if not self.background_indexes or self._small_table(table):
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
            self._index_build_stop = threading.Event()
            self._index_build_done = 0
            self._index_build_thread = threading.Thread(target=self._build_indexes, name='DB-Index',
                                                        args=(on_progress, self._index_build_stop), daemon=True)
            self._index_build_thread.start()
        return True

    def _next_index(self):
        """ The next noted index, or None: then the builder is marked as ended (under the same lock). """
        with self._pending_lock:
            if self._pending_indexes and not self._index_build_stop.is_set():
                self._index_build_done += 1
                return self._pending_indexes.pop(0)
            self._index_build_thread = None
            return None

    def stop_index_build(self, timeout: float = 5.0) -> bool:
        """ Stops a running build (close_db); indexes not built yet are built at the next start.
        True if no build runs any more. """
        thread = self._index_build_thread
        if not thread or not thread.is_alive():
            return True
        self._index_build_stop.set()
        if not self._own_index_connection():
            backend_conn = getattr(self.db, 'conn', None)
            if isinstance(backend_conn, sqlite3.Connection):
                backend_conn.interrupt()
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
        """ Path of the SQLite file of PoPT's connection; '' for MySQL or an in-memory database. """
        if self.MYSQL:
            return ''
        try:
            rows = self._send_query("PRAGMA database_list;")
        except SQLSyntaxError:
            return ''
        return next((str(r[2] or '') for r in rows or () if r[1] == 'main'), '')

    def _own_index_connection(self) -> bool:
        return bool(getattr(self, '_index_build_file', ''))

    def _build_indexes(self, on_progress, stop):
        start_all, display = time.monotonic(), [on_progress]
        self._index_build_file = self._sqlite_file()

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
                job = self._next_index()
                if job is None:
                    break
                step, (table, name, ddl) = self._index_build_done, job
                report(step, table, name, 'start', 0)
                logger.info(self._logTag + f"Index {name} on {table}: creating in the background ...")
                start = time.monotonic()
                state = self._build_one(ddl, stop, lambda s, t=table, n=name, i=step: report(i, t, n, 'running', s))
                seconds = time.monotonic() - start
                log = logger.info if state == 'done' else logger.warning
                log(self._logTag + f"Index {name} on {table}: {state} after {seconds:.1f} s")
                report(step, table, name, state, seconds)
        finally:
            self._index_build_file = ''
            with self._pending_lock:
                self._index_build_thread = None
            report(step, '', '', 'finished', time.monotonic() - start_all)

    def _build_one(self, ddl: str, stop, running) -> str:
        """ 'done', 'failed' or 'stopped'. """
        start, last = time.monotonic(), [time.monotonic()]

        def progress():
            now = time.monotonic()
            if now - last[0] >= PROGRESS_EVERY:
                last[0] = now
                running(now - start)
            return 1 if stop.is_set() else 0     # non-zero aborts the statement

        if self._index_build_file:
            return self._build_own_connection(ddl, stop, progress)
        return self._build_shared(ddl, stop, progress)

    def _build_own_connection(self, ddl, stop, progress) -> str:
        conn = None
        with self._lock:                          # no transaction of PoPT is open while the gate closes
            self._writes_open.clear()
        try:
            conn = sqlite3.connect(self._index_build_file, timeout=INDEX_BUSY_TIMEOUT)
            conn.set_progress_handler(progress, PROGRESS_OPS)
            conn.execute(ddl)
            conn.commit()
            return 'done'
        except sqlite3.Error as e:
            if stop.is_set():
                return 'stopped'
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

    def _build_shared(self, ddl, stop, progress) -> str:
        with self._lock:
            backend_conn = getattr(self.db, 'conn', None)
            handler = isinstance(backend_conn, sqlite3.Connection)
            if handler:
                backend_conn.set_progress_handler(progress, PROGRESS_OPS)
            try:
                self._commit_query(ddl)
                return 'done'
            except Exception as e:
                if stop.is_set():
                    return 'stopped'
                logger.warning(self._logTag + f"index not created: {e}")
                return 'failed'
            finally:
                if handler:
                    backend_conn.set_progress_handler(None, 0)
