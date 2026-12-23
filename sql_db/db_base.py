"""
Common access layer of SQL_Database: one lock for the one shared connection, one entry point for every
statement (_run), transactions spanning several statements (transaction).

Rules for callers (the domain methods in db_main, later the mixins):
* every statement goes through _run() (or the old names _send_query*/_commit_query*), values only as
  bound parameters (%s), lists via _in_list();
* a write that has to be on disk when the method returns uses commit=True (_commit_query*);
* several writes that belong together run inside "with self.transaction():" - they are committed
  together or rolled back together.

Errors: a lost connection (SQLConnectionError) is logged once, the database is switched off
(self.db = None, self.error = True) and the call returns None - as before. Every other error is
logged once, the open transaction is rolled back and the exception (sql_Error classes) goes to the
caller. The lock is released in every case. Exception (SQLite, R44): a single write that met 'database is locked'
is tried again (_call_backend) before its error goes to the caller.
"""
import os
import threading
import time
from contextlib import contextmanager

from cfg.logger_config import logger
from sql_db.sql_Error import SQLConnectionError


def _is_locked(error) -> bool:
    """ SQLite gave up waiting for another connection: 'database is locked' / 'database table is locked'. """
    return 'is locked' in str(error)


class DBBase:
    # Fallbacks for instances built without __init__ (tests use SQL_Database.__new__); a real instance
    # gets its own lock in _init_base().
    _lock = threading.RLock()
    _writes_open = threading.Event()      # cleared while an index is built on its own connection (db_index_build)
    _writes_open.set()
    _write_wait_max = 2.0                 # db_index_build.WRITE_WAIT_MAX
    _locked_retries = 2                   # SQLite: a write that met 'database is locked' is tried again (R44)
    _busy_ms = 10000                      # busy timeout of the SQLite connection (sql_db/sqlite.py)
    _retry_busy_ms = 1500                 # ... while a retry runs: worst case 10 + 2 x 1.5 s (CORE>DB-19)
    _tx_depth = 0
    _reader = None                        # read-only second connection (SQLite), opened on the first long read
    _reader_failed = False
    _reader_lock = None
    _logTag = "Database: "
    db = None
    error = False
    MYSQL = False
    _lost_since = None                    # time.time() when the connection was lost in operation (L2)
    _lost_reason = ''
    _dropped = 0                          # calls answered with their default since then (data not stored/read)
    _state_listeners = ()
    _fallback = ''                        # L13: why another backend than the configured one runs ('' = none)

    def _init_base(self):
        self._lock = threading.RLock()    # serialises all access to the shared connection
        self._tx_depth = 0                # > 0 while a transaction() block is open (owned by the lock holder)
        self._writes_open = threading.Event()
        self._writes_open.set()
        self._reader_lock = threading.Lock()  # the read connection is used by one thread at a time

    @staticmethod
    def _in_list(values) -> tuple:
        """ Bound parameters for SQL "IN (...)": ('(%s,%s)', (a, b)). Empty list: '(NULL)' (matches nothing). """
        values = tuple(values)
        if not values:
            return '(NULL)', ()
        return '(' + ','.join(['%s'] * len(values)) + ')', values

    ############################################
    # Single entry point
    def _run(self, query: str, data=None, commit=False):
        """
        Executes one statement under the lock. Returns the result rows ([] for statements without a
        result), or None when the database is not available.
        """
        return self._call_backend(
            lambda db: db.execute_query(query) if data is None else db.execute_query_bin(query, data),
            commit=commit)

    def _insert(self, query: str, data: tuple):
        """
        One INSERT with bound values, committed (or part of the open transaction). Returns the new row id,
        0 if the row was not inserted (duplicate with INSERT OR IGNORE / INSERT IGNORE), None if the DB is off.
        """
        return self._call_backend(lambda db: db.execute_insert(query, data), commit=True)

    def _insert_ignore(self) -> str:
        """ Dialect: INSERT that skips rows violating a UNIQUE key. """
        return "INSERT IGNORE INTO" if self.MYSQL else "INSERT OR IGNORE INTO"

    def _acquire(self, write: bool):
        """
        Takes the lock. A write (outside an open transaction) first waits, without the lock, until no index is
        being built on a second connection: reads go on meanwhile, writes wait instead of failing with
        "database is locked" after the busy timeout. The builder closes the gate under the lock; after
        _write_wait_max the write asks it to give way (_write_blocked), and asks again every _write_wait_max: a request
        made just before the builder started its next try would otherwise be lost (GUI>DB-2).
        """
        while True:
            while write and not self._writes_open.wait(self._write_wait_max):
                hook = getattr(self, '_write_blocked', None)   # db_index_build: the build gives way
                if hook:
                    hook()
            self._lock.acquire()
            if not write or self._tx_depth or self._writes_open.is_set():
                return
            self._lock.release()

    def _call_backend(self, func, commit=False, default=None):
        """ Runs func(backend) under the lock with the common error handling (see module doc).
            SQLite: a write outside a transaction() block that fails with 'database is locked' (the busy timeout of
            10 s ran out) is rolled back and tried again up to _locked_retries times, the lock released in between
            (R44: during the night job a WX value was lost this way). Inside a block the caller owns the retry.
            A retry waits only _retry_busy_ms: the caller may be the receive path of a port (CORE>DB-19). """
        tries = 0
        while True:
            self._acquire(write=commit)
            retry = False
            try:
                if self.db is None:
                    if self._lost_since is not None:
                        self._dropped += 1
                    return default
                if tries:
                    self._set_busy(self._retry_busy_ms)
                ret = func(self.db)
                if commit and not self._tx_depth:
                    self.db.commit_query()
                return ret
            except SQLConnectionError as e:
                self._connection_lost(e)
                return default
            except Exception as e:
                retry = (commit and not self._tx_depth and not self.MYSQL and tries < self._locked_retries
                         and _is_locked(e))
                if retry:
                    logger.warning(self._logTag + f"write waited past the busy timeout, tried again: {e}")
                else:
                    logger.error(self._logTag + f"query failed: {e}")
                if not self._tx_depth:
                    self._rollback()
                if not retry:
                    raise
            finally:
                if tries:
                    self._set_busy(self._busy_ms)
                self._lock.release()
            tries += 1

    def _set_busy(self, ms: int):
        """ Under the lock, SQLite only (retries). A failure is only logged: the retry goes on with the old value. """
        try:
            if self.db is not None:
                self.db.execute_query(f"PRAGMA busy_timeout={int(ms)};")
        except Exception as e:
            logger.warning(self._logTag + f"busy_timeout={int(ms)} not set: {e}")

    def _connection_lost(self, error):
        logger.error(self._logTag + f"connection lost, database disabled: {error or 'no connection'}")
        first = self.db is not None and self._lost_since is None
        self.error = True
        self.db = None
        if first:
            self._lost_since = time.time()
            self._lost_reason = str(error or 'no connection')[:200]
            self._notify_state()

    ############################################
    # State for the user (L2, gap audit R42 part 2): a database lost in operation was only a log line, while BBS
    # mails, APRS, statistics and BIDs were dropped without a word.
    def db_state(self) -> dict:
        """ Any thread, no DB access: {'ok': bool, 'backend': 'sqlite'|'mysql', 'lost_since': epoch or None,
            'reason': str, 'dropped': calls answered without the database since the loss}.
            ok is False also when the database could not be opened at start (lost_since None then).
            'fallback': 'mysql_connector_missing' when MySQL is set but its driver is missing and SQLite runs
            instead (L13; text db_fallback_msg), else ''. """
        return {'ok': self.db is not None and not self.error, 'backend': 'mysql' if self.MYSQL else 'sqlite',
                'lost_since': self._lost_since, 'reason': self._lost_reason, 'dropped': self._dropped,
                'fallback': self._fallback}

    def add_state_listener(self, callback):
        """ callback(db_state()) once when the connection is lost in operation. It runs in the thread that met the
            loss, under the DB lock: it must be quick and must not use the database (queue the message). """
        self._state_listeners = tuple(self._state_listeners) + (callback,)

    def remove_state_listener(self, callback):
        self._state_listeners = tuple(cb for cb in self._state_listeners if cb != callback)    # bound methods: ==

    def _notify_state(self):
        state = self.db_state()
        for callback in self._state_listeners:
            try:
                callback(state)
            except Exception as e:
                logger.error(self._logTag + f"state listener failed: {e!r}")

    def _rollback(self):
        """ Under the lock. A failing rollback must not hide the original error. """
        if self.db is None:
            return
        try:
            self.db.rollback()
        except SQLConnectionError as e:
            self._connection_lost(e)
        except Exception as e:
            logger.error(self._logTag + f"rollback failed: {e}")

    def _pace(self, should_stop=None):
        """ Between two portions of a big delete, never under the lock: waits while the WAL is big (SQLite,
            CheckpointMixin.wal_pace, R44); nothing for MySQL or a class without the checkpoint thread. """
        pace = getattr(self, 'wal_pace', None)
        if pace is not None:
            pace(should_stop)

    @contextmanager
    def transaction(self):
        """
        Groups several statements: inside the block _run() does not commit; at the end of the outermost
        block everything is committed, on an exception rolled back (and the exception re-raised).
        Holds the lock for the whole block - keep it short, no waiting on the network inside.
        A nested block joins the outer one.
        """
        self._acquire(write=True)
        try:
            self._tx_depth += 1
            try:
                yield
            except BaseException:
                self._tx_depth -= 1
                if not self._tx_depth:
                    self._rollback()
                raise
            else:
                self._tx_depth -= 1
                if not self._tx_depth:
                    self._call_backend(lambda db: None, commit=True)
        finally:
            self._lock.release()

    ############################################
    # Long reads on a connection of their own (U3, KOORDINATION>DB-23)
    read_connection = True      # SQLite: long reads (statistics, history) on a read-only second connection

    def _read(self, query: str, data=()):
        """
        A read-only statement that may take long (ranges of the statistics, the connection history). On SQLite
        it runs on a read-only connection of its own with its own lock, so it never holds the lock the writers
        (tasker: minute rows, MH, BBS) wait for; WAL lets both run at once. MySQL, a DB without a file
        (tests: ':memory:'), the read inside an open transaction of this thread, or a reader that cannot be
        opened: as _run. Returns the rows, None when the database is not available.
        """
        if self.db is None:
            return self._run(query, data)       # None; counted as dropped after a loss
        reader = self._get_reader()
        if reader is None or (self._tx_depth and getattr(self._lock, '_is_owned', lambda: True)()):
            return self._run(query, data)
        with self._reader_lock:
            try:
                return reader.execute_query_bin(query, tuple(data or ()))
            except SQLConnectionError as e:
                lost = e
            except Exception as e:
                logger.error(self._logTag + f"read failed: {e}")
                raise
        self._close_reader(reader)
        logger.warning(self._logTag + f"read connection lost, reading on the main one: {lost}")
        return self._run(query, data)

    def _get_reader(self):
        if not self.read_connection or getattr(self, 'MYSQL', False):
            return None
        reader = getattr(self, '_reader', None)
        if reader is not None:
            return reader
        if getattr(self, '_reader_failed', False):
            return None
        path = getattr(self.db, 'path', '')
        if not path or not os.path.isfile(path):
            return None
        if getattr(self, '_reader_lock', None) is None:
            self._reader_lock = threading.Lock()
        with self._reader_lock:
            if getattr(self, '_reader', None) is None:
                try:
                    self._reader = type(self.db).reader(path)
                except (SQLConnectionError, AttributeError) as e:
                    self._reader_failed = True          # once: every read goes the old way
                    logger.warning(self._logTag + f"no read connection, reading on the main one: {e}")
                    return None
        return self._reader

    def _close_reader(self, only=None):
        """ close the read connection (only: just this one, a newer one stays) """
        reader = getattr(self, '_reader', None)
        if reader is None or (only is not None and reader is not only):
            return
        with self._reader_lock:
            if self._reader is not reader:
                return
            self._reader = None
            try:
                reader.close()
            except Exception as e:
                logger.warning(self._logTag + f"read connection not closed: {e}")

    ############################################
    # Old names (all callers in db_main use them)
    def _send_query(self, query):
        return self._run(query)

    def _send_query_bin(self, query, data: tuple):
        return self._run(query, data)

    def _commit_query(self, query):
        return self._run(query, commit=True)

    def _commit_query_bin(self, query, data: tuple):
        return self._run(query, data, commit=True)

    def _db_commit(self):
        self._call_backend(lambda db: None, commit=True)
