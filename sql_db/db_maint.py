"""
Maintenance of the SQLite database file (data plan S2, planung/DATEN/PLAN_DATEN.md).

Every function works on the file path with connections of its own, never with the main connection of
SQL_Database: its RLock is not held, PoPT keeps writing meanwhile.

* while PoPT runs:     storage_info(), check(), backup_online() (+ rotate_backups())
* PoPT stopped only:   restore_offline(), vacuum_offline() - refused (reason 'in_use') while any other
                       connection has the database open; the file stays locked for the whole operation.

backup_online keeps ONE read transaction open over all copy steps: the copy is the state at its start
and is never restarted by writes of PoPT (measured: without it a stepped copy restarted thousands of
times under a writer). WAL: readers do not block the writer, the WAL only grows until the copy is done.
The copy is written without journal (a new file, checked before it is renamed) and synced once at the
end; fsync every few steps made writers of PoPT wait longer, not shorter. The pause runs in the progress
callback: the sleep argument of Connection.backup only applies to BUSY/LOCKED steps. Writer waits could
not be measured reliably on the shared dev machine (stalls of seconds without any backup) - measure on a Pi.

MySQL is not handled here (no backup API in the driver; a neutral export is plan step S7).
No logging and no PoPT imports at module level: the offline tool (tools/popt_dbtool.py) uses this
without starting PoPT. Callers log the returned MaintResult. No Tk. Python >= 3.8.
"""
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, time as day_time
from typing import Optional

BACKUP_PREFIX = 'popt_db_'
BACKUP_SUFFIX = '.sqlite'
BACKUP_TIME_FORMAT = '%Y%m%d-%H%M%S'
_BACKUP_RE = re.compile(r'^' + re.escape(BACKUP_PREFIX) + r'(?:(?P<kind>[a-z_]+)_)?(?P<ts>\d{8}-\d{6})'
                        + re.escape(BACKUP_SUFFIX) + r'$')
PART_SUFFIX = '.part'
SYNC_EVERY_STEPS = 0            # backup copy: fsync every n steps (0: only at the end)
SPACE_MARGIN = 1.1              # free space needed: size of the database (+ WAL) + 10 %
FILE_MODE = 0o600               # backups hold mails and user data: owner only (review R17 D1)
DIR_MODE = 0o700
CHECK_MAX_MESSAGES = 20
VACUUM_MIN_FREE_RATIO = 0.2


@dataclass
class MaintResult:
    """ Outcome of one action. reason when not ok: not_found, in_use, no_space, check_failed, not_needed,
    stopped, error. """
    ok: bool
    action: str
    reason: str = ''
    seconds: float = 0.0
    file: str = ''
    details: dict = field(default_factory=dict)

    @property
    def level(self) -> str:
        """ For an event of the S4 job: info (ok, not needed), alarm (damage found), warn (anything else). """
        if self.ok or self.reason in ('not_needed', 'stopped'):
            return 'info'
        return 'alarm' if self.reason == 'check_failed' else 'warn'

    def line(self) -> str:
        """ One short line for log, event or CLI (numbers only, no data from the tables). """
        text = f"DB {self.action}: {'ok' if self.ok else 'FAILED (' + self.reason + ')'} in {self.seconds:.1f} s"
        if self.file:
            text += f", {os.path.basename(self.file)}"
        if 'size_mb' in self.details:
            text += f", {self.details['size_mb']:.1f} MB"
        if self.details.get('removed'):
            text += f", {len(self.details['removed'])} old backup(s) removed"
        if self.details.get('error'):
            text += f": {self.details['error']}"
        return text


def sqlite_db_file() -> str:
    """ Name of the SQLite file in data/ (unchanged by the database settings: their 'name' is the MySQL one). """
    from cfg import constant
    return getattr(constant, 'MYSQL_DB', '') or 'popt_db'


def default_db_path() -> str:
    """ The SQLite file PoPT uses (data directory + sqlite_db_file()). """
    from cfg.constant import CFG_data_path
    return os.path.join(CFG_data_path, sqlite_db_file())


def _mb(n_bytes) -> float:
    return round(n_bytes / 1e6, 1)


def _file_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def db_size(path: str) -> int:
    """ Bytes of the database file and its WAL. """
    return _file_size(path) + _file_size(path + '-wal')


def _make_private_dir(path: str):
    """ Creates the folder (0700) if missing; an existing folder keeps its rights. """
    if os.path.isdir(path):
        return
    os.makedirs(path, exist_ok=True)
    try:
        os.chmod(path, DIR_MODE)
    except OSError:
        pass                                        # e.g. a file system without POSIX rights


def _new_private_file(path: str):
    """ Empty new file with FILE_MODE (independent of the umask); SQLite takes an empty file as a new database. """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    os.close(fd)
    try:
        os.chmod(path, FILE_MODE)
    except OSError:
        pass


def _connect(path: str, read_only: bool, timeout: float = 10.0) -> sqlite3.Connection:
    """ Never creates a database: a missing file raises FileNotFoundError. """
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    conn = sqlite3.connect(path, timeout=timeout, isolation_level=None, check_same_thread=False)
    if read_only:
        conn.execute("PRAGMA query_only=1;")
    return conn


def _tables(conn) -> list:
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;")]


def _row_counts(conn) -> dict:
    # names come from sqlite_master of the same file, quoted as identifiers
    return {t: conn.execute('SELECT COUNT(*) FROM "{}";'.format(t.replace('"', '""'))).fetchone()[0]
            for t in _tables(conn)}


def _pragma(conn, name: str):
    return conn.execute(f"PRAGMA {name};").fetchone()[0]


# --- online ---------------------------------------------------------------------------------------------

def storage_info(path: str, count_rows: bool = True) -> dict:
    """
    Size of the file, WAL, free pages, schema version and per table rows (count_rows) and MB (when SQLite
    has dbstat). Read only; counting rows of a large table takes a few seconds.
    """
    conn = _connect(path, read_only=True)
    try:
        page_size, page_count, freelist = (_pragma(conn, 'page_size'), _pragma(conn, 'page_count'),
                                           _pragma(conn, 'freelist_count'))
        info = {
            'file_mb': _mb(_file_size(path)),
            'wal_mb': _mb(_file_size(path + '-wal')),
            'page_size': page_size,
            'page_count': page_count,
            'free_pages': freelist,
            'free_ratio': round(freelist / page_count, 3) if page_count else 0.0,
            'user_version': _pragma(conn, 'user_version'),
            'journal_mode': _pragma(conn, 'journal_mode'),
            'tables': {t: None for t in _tables(conn)},
            'table_mb': None,
        }
        if count_rows:
            info['tables'] = _row_counts(conn)
        try:
            rows = conn.execute("SELECT name, SUM(pgsize) FROM dbstat GROUP BY name;").fetchall()
            info['table_mb'] = {name: _mb(size) for name, size in rows}
        except sqlite3.Error:
            pass                                        # SQLite built without dbstat
        return info
    finally:
        conn.close()


def check(path: str, full: bool = False, max_messages: int = CHECK_MAX_MESSAGES) -> MaintResult:
    """ PRAGMA quick_check (full=False) or integrity_check on a read connection. """
    action = 'integrity_check' if full else 'quick_check'
    start = time.monotonic()
    try:
        conn = _connect(path, read_only=True)
    except FileNotFoundError:
        return MaintResult(False, action, 'not_found', file=path)
    try:
        rows = [r[0] for r in conn.execute(f"PRAGMA {action}({int(max_messages)});")]
        ok = rows == ['ok']
        return MaintResult(ok, action, '' if ok else 'check_failed', time.monotonic() - start, path,
                           {'messages': [] if ok else rows})
    except sqlite3.DatabaseError as e:              # e.g. "file is not a database", "malformed"
        return MaintResult(False, action, 'check_failed', time.monotonic() - start, path,
                           {'messages': [str(e)], 'error': str(e)})
    finally:
        conn.close()


def backup_name(now: datetime, kind: str = '') -> str:
    return f"{BACKUP_PREFIX}{kind + '_' if kind else ''}{now.strftime(BACKUP_TIME_FORMAT)}{BACKUP_SUFFIX}"


def list_backups(target_dir: str, kind: str = '') -> list:
    """ [(time, path), ...] of the backups of one kind in target_dir, newest first. Other files are ignored. """
    out = []
    try:
        names = os.listdir(target_dir)
    except OSError:
        return []
    for name in names:
        m = _BACKUP_RE.match(name)
        if not m or (m.group('kind') or '') != kind:
            continue
        try:
            out.append((datetime.strptime(m.group('ts'), BACKUP_TIME_FORMAT), os.path.join(target_dir, name)))
        except ValueError:
            continue
    return sorted(out, reverse=True)


def rotate_backups(target_dir: str, keep_daily: int = 3, keep_weekly: int = 2, dry_run: bool = False) -> list:
    """
    Keeps the newest backup of each of the last keep_daily days and of each of the last keep_weekly
    ISO weeks; deletes the other daily backups (only files named by backup_name, kind ''). The newest
    backup always stays, also with 0/0 (review R17 D2). Returns the removed paths (dry_run: the paths that
    would be removed, nothing is deleted).
    """
    backups = list_backups(target_dir)
    keep = {backups[0][1]} if backups else set()
    for key, n in ((lambda t: t.date(), keep_daily), (lambda t: t.isocalendar()[:2], keep_weekly)):
        seen = []
        for ts, path in backups:                    # newest first: the first of each day/week stays
            k = key(ts)
            if k in seen:
                continue
            if len(seen) >= n:
                break
            seen.append(k)
            keep.add(path)
    victims = [path for _ts, path in backups if path not in keep]
    if dry_run:
        return victims
    removed = []
    for path in victims:
        try:
            os.remove(path)
            removed.append(path)
        except OSError:
            pass
    return removed


class _BackupCheckError(Exception):
    pass


class _Stopped(Exception):
    pass


def _fsync_path(path: str):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_dir(path: str):
    try:
        _fsync_path(path)
    except OSError:
        pass                                        # not possible on every system (Windows)


def _copy_paced(src: sqlite3.Connection, part: str, step_pages: int, pause: float, should_stop=None):
    """ src -> new file `part`, step by step with a pause, synced at the end (and every SYNC_EVERY_STEPS steps).
    should_stop() true after a step: _Stopped (raised in the progress callback, which ends Connection.backup). """
    _new_private_file(part)
    dst = sqlite3.connect(part)
    steps = [0]

    def progress(_status, _remaining, _total):
        steps[0] += 1
        if SYNC_EVERY_STEPS and steps[0] % SYNC_EVERY_STEPS == 0:
            _fsync_path(part)
        if should_stop is not None and should_stop():
            raise _Stopped()
        if pause:
            time.sleep(pause)
    try:
        dst.execute("PRAGMA journal_mode=OFF;")     # new file, checked before it is used
        dst.execute("PRAGMA synchronous=OFF;")
        src.backup(dst, pages=step_pages, progress=progress)
    finally:
        dst.close()
    _fsync_path(part)


def backup_online(path: str, target_dir: str, step_pages: int = 1024, pause: float = 0.05,
                  keep_daily: int = 3, keep_weekly: int = 2, verify_rows: bool = False,
                  now: Optional[datetime] = None, should_stop=None) -> MaintResult:
    """
    Consistent copy while PoPT runs, then quick_check of the copy and rotation.
    step_pages per step (1024 pages = 4 MB at 4 KB pages), pause seconds between the steps (IO of the SD card).
    Too little free space in target_dir (< database + WAL + 10 %): nothing is started.
    The copy is written as <name>.part and renamed only after the check; on any failure no file is left.
    verify_rows: also compare the row count of every table with the snapshot (slow on large tables; tests).
    should_stop: callable, asked after every step; true -> abort, no file left, reason 'stopped' (PoPT ends).
    """
    start = time.monotonic()
    now = now or datetime.now()
    if not os.path.isfile(path):
        return MaintResult(False, 'backup', 'not_found', file=path)
    _make_private_dir(target_dir)
    need = int(db_size(path) * SPACE_MARGIN)
    free = shutil.disk_usage(target_dir).free
    if free < need:
        return MaintResult(False, 'backup', 'no_space', 0.0, '',
                           {'need_mb': _mb(need), 'free_mb': _mb(free)})
    final = os.path.join(target_dir, backup_name(now))
    part = final + PART_SUFFIX
    for name in os.listdir(target_dir):             # leftovers of an aborted run (only our own names)
        if name.endswith(PART_SUFFIX) and _BACKUP_RE.match(name[:-len(PART_SUFFIX)]):
            try:
                os.remove(os.path.join(target_dir, name))
            except OSError:
                pass
    details = {}
    try:
        src = _connect(path, read_only=True)
        try:
            src.execute("BEGIN;")                   # one snapshot for all steps: no restart by writers
            src.execute("SELECT COUNT(*) FROM sqlite_master;").fetchone()
            counts = _row_counts(src) if verify_rows else None
            _copy_paced(src, part, max(1, int(step_pages)), max(0.0, float(pause)), should_stop)
            src.execute("COMMIT;")
        finally:
            src.close()
        result = check(part)
        if not result.ok:
            raise _BackupCheckError('quick_check of the copy: ' + '; '.join(result.details.get('messages', [])))
        if counts is not None:
            copy = sqlite3.connect(part)
            try:
                if _row_counts(copy) != counts:
                    raise _BackupCheckError('row counts of the copy differ')
            finally:
                copy.close()
        os.replace(part, final)
        _fsync_dir(target_dir)
        details['size_mb'] = _mb(_file_size(final))
        details['removed'] = rotate_backups(target_dir, keep_daily, keep_weekly)
        return MaintResult(True, 'backup', '', time.monotonic() - start, final, details)
    except (sqlite3.Error, OSError, _BackupCheckError, _Stopped) as e:
        try:
            os.remove(part)
        except OSError:
            pass
        if isinstance(e, _Stopped):
            return MaintResult(False, 'backup', 'stopped', time.monotonic() - start)
        reason = 'check_failed' if isinstance(e, _BackupCheckError) else 'error'
        return MaintResult(False, 'backup', reason, time.monotonic() - start, '', {'error': str(e)})


# --- offline --------------------------------------------------------------------------------------------

class DatabaseInUse(Exception):
    """ Another connection (PoPT) has the database open. """


@contextmanager
def exclusive_access(path: str):
    """
    Connection that holds the database exclusively until the block ends; DatabaseInUse if any other
    connection has it open (also an idle PoPT: in WAL mode the exclusive locking mode needs every other
    connection closed). Meanwhile PoPT cannot open it either.
    """
    conn = _connect(path, read_only=False, timeout=0)
    try:
        try:
            conn.execute("PRAGMA locking_mode=EXCLUSIVE;")
            conn.execute("BEGIN EXCLUSIVE;")
            conn.execute("SELECT COUNT(*) FROM sqlite_master;").fetchone()
            conn.execute("COMMIT;")
        except sqlite3.OperationalError as e:
            raise DatabaseInUse(str(e)) from e
        yield conn
    finally:
        conn.close()


def db_in_use(path: str) -> bool:
    try:
        with exclusive_access(path):
            return False
    except DatabaseInUse:
        return True


def restore_offline(path: str, source: str, backup_dir: str, now: Optional[datetime] = None) -> MaintResult:
    """
    PoPT stopped: replaces the content of the database by the backup `source`. First the source is checked
    (quick_check), then the current database is copied to backup_dir as popt_db_before_restore_<time>.sqlite
    (kept, it is the way back). The content is copied in one step into the locked database.
    """
    start = time.monotonic()
    now = now or datetime.now()
    pre = check(source)
    if not pre.ok:
        return MaintResult(False, 'restore', pre.reason, time.monotonic() - start, source, pre.details)
    if not os.path.isfile(path):
        return MaintResult(False, 'restore', 'not_found', file=path)
    need = int(db_size(path) * SPACE_MARGIN)
    _make_private_dir(backup_dir)
    free = shutil.disk_usage(backup_dir).free
    if free < need:
        return MaintResult(False, 'restore', 'no_space', 0.0, '', {'need_mb': _mb(need), 'free_mb': _mb(free)})
    before = os.path.join(backup_dir, backup_name(now, 'before_restore'))
    try:
        with exclusive_access(path) as conn:
            _new_private_file(before)
            dst = sqlite3.connect(before)
            try:
                conn.backup(dst)
            finally:
                dst.close()
            src = _connect(source, read_only=True)
            try:
                src.backup(conn)
            finally:
                src.close()
    except DatabaseInUse as e:
        return MaintResult(False, 'restore', 'in_use', time.monotonic() - start, path, {'error': str(e)})
    except (sqlite3.Error, OSError) as e:
        return MaintResult(False, 'restore', 'error', time.monotonic() - start, path,
                           {'error': str(e), 'before_restore': before})
    post = check(path)
    return MaintResult(post.ok, 'restore', post.reason, time.monotonic() - start, path,
                       {'before_restore': before, 'size_mb': _mb(_file_size(path))})


def vacuum_offline(path: str, min_free_ratio: float = VACUUM_MIN_FREE_RATIO, force: bool = False) -> MaintResult:
    """
    PoPT stopped: VACUUM when the free share is at least min_free_ratio (or force). Needs about the size
    of the database as free space next to it.
    """
    start = time.monotonic()
    if not os.path.isfile(path):
        return MaintResult(False, 'vacuum', 'not_found', file=path)
    size_before = db_size(path)
    try:
        with exclusive_access(path) as conn:
            page_count, freelist = _pragma(conn, 'page_count'), _pragma(conn, 'freelist_count')
            ratio = freelist / page_count if page_count else 0.0
            details = {'free_ratio': round(ratio, 3), 'before_mb': _mb(size_before)}
            if ratio < min_free_ratio and not force:
                return MaintResult(False, 'vacuum', 'not_needed', time.monotonic() - start, path, details)
            free = shutil.disk_usage(os.path.dirname(os.path.abspath(path))).free
            if free < int(size_before * SPACE_MARGIN):
                details.update(need_mb=_mb(int(size_before * SPACE_MARGIN)), free_mb=_mb(free))
                return MaintResult(False, 'vacuum', 'no_space', time.monotonic() - start, path, details)
            conn.execute("VACUUM;")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    except DatabaseInUse as e:
        return MaintResult(False, 'vacuum', 'in_use', time.monotonic() - start, path, {'error': str(e)})
    except sqlite3.Error as e:
        return MaintResult(False, 'vacuum', 'error', time.monotonic() - start, path, {'error': str(e)})
    details['size_mb'] = _mb(db_size(path))
    return MaintResult(True, 'vacuum', '', time.monotonic() - start, path, details)


# --- job for the tasker (data plan S4) ------------------------------------------------------------------

class DbMaintJob:
    """
    Nightly backup and weekly quick_check for the tasker (S4, the job itself is DEV-Core's).

        job = DbMaintJob(db_path, backup_dir, backup_enabled=...)
        backup, check = job.due(now)         # cheap: in the tasker, e.g. once a minute
        if backup or check:
            results = job.run(now)            # seconds to minutes: in a worker thread, never in the tasker
            for r in results: log r.line() at r.level, event r.level

    Inside the window [at, at + window) the backup runs once per day (when enabled), the check once per ISO
    week on check_weekday (0 = Monday). A run that fails is not repeated before the next day/week (one error,
    no storm). After a restart the newest backup file tells whether today's backup is done.
    """

    def __init__(self, path: str, backup_dir: str, backup_enabled: bool = False, check_enabled: bool = True,
                 at: day_time = day_time(3, 30), window: timedelta = timedelta(hours=4), check_weekday: int = 6,
                 keep_daily: int = 3, keep_weekly: int = 2):
        self.path, self.backup_dir = path, backup_dir
        self.backup_enabled, self.check_enabled = backup_enabled, check_enabled
        self.at, self.window, self.check_weekday = at, window, check_weekday
        self.keep_daily, self.keep_weekly = keep_daily, keep_weekly
        backups = list_backups(backup_dir)
        self.last_backup_day = backups[0][0].date() if backups else None
        self.last_check_week = None
        self._running = threading.Lock()

    def _in_window(self, now: datetime) -> bool:
        start = datetime.combine(now.date(), self.at)
        return start <= now < start + self.window

    def due(self, now: Optional[datetime] = None) -> tuple:
        """ (backup due, check due) """
        if self._running.locked():
            return False, False
        return self._due(now or datetime.now())

    def run(self, now: Optional[datetime] = None, should_stop=None) -> list:
        """ Does what is due; [] if nothing is due or a run is going on. Never raises.
        should_stop: see backup_online (PoPT is ending). """
        now = now or datetime.now()
        if not self._running.acquire(blocking=False):
            return []
        try:
            backup, check_ = self._due(now)
            results = []
            if backup:
                self.last_backup_day = now.date()
                results.append(self._safe('backup', lambda: backup_online(
                    self.path, self.backup_dir, keep_daily=self.keep_daily, keep_weekly=self.keep_weekly, now=now,
                    should_stop=should_stop)))
            if check_:
                self.last_check_week = now.isocalendar()[:2]
                results.append(self._safe('quick_check', lambda: check(self.path)))
            return results
        finally:
            self._running.release()

    def _due(self, now: datetime) -> tuple:
        if not self._in_window(now):
            return False, False
        return (self.backup_enabled and self.last_backup_day != now.date(),
                self.check_enabled and now.weekday() == self.check_weekday
                and self.last_check_week != now.isocalendar()[:2])

    @staticmethod
    def _safe(action: str, func) -> MaintResult:
        try:
            return func()
        except Exception as e:                      # the job must not end the tasker
            return MaintResult(False, action, 'error', details={'error': repr(e)})
