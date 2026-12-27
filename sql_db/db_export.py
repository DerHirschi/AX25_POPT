"""
Neutral export and import of the PoPT database (data plan S7, sketch DEV-DB/berichte/SKIZZE_MYSQL_SICHERUNG_S7.md).

The online backup for MySQL/MariaDB (no backup API in the driver) and the way back; the same format moves a
database between SQLite and MySQL. Only the standard library and the driver PoPT already uses (no new dependency).

    export_neutral(conn, mysql, target_dir)   while PoPT runs: one consistent snapshot (SQLite: read transaction;
                                              InnoDB: START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY), every
                                              table in portions to <table>.jsonl.gz, manifest.json last, self check,
                                              then the directory gets its final name; rotation like db_maint
    verify_export(src_dir)                    rows and SHA-256 of every file against the manifest
    import_neutral(conn, mysql, src_dir)      PoPT stopped, into an EMPTY database: mode 'create' (only tables
                                              PoPT knows, created with PoPT's own DDL of the target backend) or
                                              'existing' (tables created by PoPT before, all empty); columns by
                                              name, so also the move between backends; ids and AUTO_INCREMENT /
                                              sqlite_sequence as exported (BID!)
    An export may come from elsewhere: the manifest is checked (names, types, sizes, DDL allowlist), its DDL is
    never run, and SQLite refuses ATTACH, PRAGMA, triggers and views while the import creates tables.
    check_mysql(conn)                         CHECK TABLE ... QUICK for every table (weekly check on MySQL)

Format 'popt-neutral-1': directory popt_db_export_<YYYYmmdd-HHMMSS>/ with manifest.json and one <table>.jsonl.gz
per table; one JSON list per row in the column order of the manifest. bytes as {"b": base64}; datetime, Decimal and
other types of the driver as text. rows and sha256 per table are counted over the uncompressed lines.

Works on connections of its own, never with the main connection of SQL_Database (its lock is not held). No logging
and no PoPT imports at module level (tools/popt_dbtool.py uses it without starting PoPT). Callers log the returned
MaintResult. Python >= 3.8, no Tk.
"""
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from typing import Optional

from sql_db.db_maint import (DIR_MODE, FILE_MODE, SPACE_MARGIN, MaintResult, _fsync_dir, _make_private_dir,
                             _mb, rotate_details, rotation_victims)

EXPORT_FORMAT = 'popt-neutral-1'
EXPORT_PREFIX = 'popt_db_export_'
EXPORT_TIME_FORMAT = '%Y%m%d-%H%M%S'
_EXPORT_RE = re.compile(re.escape(EXPORT_PREFIX) + r'(?P<ts>\d{8}-\d{6})')    # fullmatch: no '\n' (R73)
PART_SUFFIX = '.part'
MANIFEST = 'manifest.json'
EXPORT_CHUNK = 1000
EXPORT_MAX_SECONDS = 1800       # a snapshot kept open longer holds old row versions (InnoDB undo): give up
_AUTO_RE = re.compile(r'\bAUTO_INCREMENT=(\d+)', re.I)
# an export may come from elsewhere: its manifest is checked before anything is read or run (SECURITY>DB-1)
MANIFEST_MAX_BYTES = 16_000_000
LINE_MAX_BYTES = 64_000_000     # one row (a mail of a few MB is base64 in it)
BATCH_MAX_BYTES = 16_000_000    # rows kept in memory for one INSERT batch
# R73 (Testwache RE-DOLLAR): fullmatch only - a '$' at the end lets a trailing '\n' through (a table
# or column name of a manifest is SQL; SECURITY)
NAME_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,63}')
_SHA_RE = re.compile(r'[0-9a-f]{64}')
_QUOTED_RE = re.compile(r"`[^`]*`|\"[^\"]*\"|'(?:[^']|'')*'")
# words that never belong into CREATE TABLE / INDEX of PoPT (ON UPDATE / ON DELETE of a column or key are removed
# before; TEMP and VIRTUAL tables fail the CREATE TABLE pattern itself)
_DDL_FORBIDDEN = re.compile(r'\b(ATTACH|DETACH|PRAGMA|TRIGGER|VIEW|DROP|ALTER|INSERT|UPDATE|DELETE|REPLACE|SELECT|'
                            r'GRANT|REVOKE|DIRECTORY|OUTFILE|DUMPFILE|DATABASE|SCHEMA)\b', re.I)
_ON_ACTION_RE = re.compile(r'\bON\s+(UPDATE|DELETE)\b', re.I)
_ENGINE_RE = re.compile(r'\bENGINE\s*=\s*(\w+)', re.I)


class _Stop(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class _CheckError(Exception):
    pass


class _Refused(Exception):
    def __init__(self, reason, details):
        super().__init__(reason)
        self.reason, self.details = reason, details


def _q(name: str) -> str:
    return '`' + str(name).replace('`', '``') + '`'


def _enc(value):
    if value is None or isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {'b': base64.b64encode(bytes(value)).decode('ascii')}
    if isinstance(value, set):                      # MySQL SET
        return ','.join(sorted(str(v) for v in value))
    return str(value)                               # datetime, date, time, timedelta, Decimal


def _dec(value):
    if isinstance(value, dict) and set(value) == {'b'}:
        return base64.b64decode(value['b'])
    return value


def _line(row) -> bytes:
    return (json.dumps([_enc(v) for v in row], ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


# ----------------------------------------------------------------------------------------- backend details
class _Dialect:
    def __init__(self, conn, mysql: bool):
        self.conn = conn
        self.mysql = bool(mysql)
        self.mark = '%s' if mysql else '?'

    def rows(self, query, data=()):
        cur = self.conn.cursor()
        try:
            cur.execute(query, tuple(data)) if data else cur.execute(query)
            return cur.fetchall()
        finally:
            cur.close()

    def run(self, query, data=()):
        cur = self.conn.cursor()
        try:
            cur.execute(query, tuple(data)) if data else cur.execute(query)
        finally:
            cur.close()

    def run_many(self, query, rows):
        cur = self.conn.cursor()
        try:
            cur.executemany(query, rows)
        finally:
            cur.close()

    def begin_snapshot(self):
        if self.mysql:
            self.conn.start_transaction(consistent_snapshot=True, isolation_level='REPEATABLE READ',
                                        readonly=True)
        else:
            self.conn.isolation_level = None
            self.run("BEGIN;")
            self.rows("SELECT COUNT(*) FROM sqlite_master;")        # the snapshot starts with the first read

    def end_snapshot(self):
        if self.mysql:
            self.conn.rollback()
        else:
            self.run("COMMIT;")

    def tables(self) -> list:
        if self.mysql:
            return sorted(str(r[0]) for r in self.rows("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE';"))
        return [r[0] for r in self.rows("SELECT name FROM sqlite_master WHERE type = 'table' "
                                        "AND name NOT LIKE 'sqlite_%' ORDER BY name;")]

    def engines(self) -> dict:
        if not self.mysql:
            return {}
        return {str(r[0]): str(r[1] or '') for r in self.rows(
            "SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() "
            "AND TABLE_TYPE = 'BASE TABLE';")}

    def size_bytes(self) -> int:
        if self.mysql:
            ret = self.rows("SELECT COALESCE(SUM(DATA_LENGTH + INDEX_LENGTH), 0) FROM information_schema.TABLES "
                            "WHERE TABLE_SCHEMA = DATABASE();")
            return int(ret[0][0] or 0) if ret else 0
        pages = self.rows("PRAGMA page_count;")[0][0]
        return int(pages) * int(self.rows("PRAGMA page_size;")[0][0])

    def ddl(self, table) -> list:
        """ statements that create the table and its indexes (manifest only: checked, never run) """
        if self.mysql:
            create = self.rows(f"SHOW CREATE TABLE {_q(table)};")[0][1]
            return [_AUTO_RE.sub('', str(create)).rstrip() + ';']
        out = [r[0] + ';' for r in self.rows("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?;",
                                             (table,)) if r[0]]
        out += [r[0] + ';' for r in self.rows("SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? "
                                              "AND sql IS NOT NULL ORDER BY name;", (table,))]
        return out

    def columns(self, table) -> list:
        if self.mysql:
            return [str(r[0]) for r in self.rows(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION;", (table,))]
        return [r[1] for r in self.rows(f"PRAGMA table_info({_q(table)});")]

    def primary_key(self, table) -> list:
        if self.mysql:
            return [str(r[0]) for r in self.rows(
                "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_NAME = %s AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION;", (table,))]
        info = sorted((r[5], r[1]) for r in self.rows(f"PRAGMA table_info({_q(table)});") if r[5])
        return [name for _n, name in info]

    def auto_increment(self, table):
        if self.mysql:
            create = str(self.rows(f"SHOW CREATE TABLE {_q(table)};")[0][1])
            m = _AUTO_RE.search(create)
            return int(m.group(1)) if m else None
        try:
            ret = self.rows("SELECT seq FROM sqlite_sequence WHERE name = ?;", (table,))
        except sqlite3.OperationalError as e:
            if 'no such table' not in str(e):
                raise                               # e.g. 'locked': the export fails, never a lost BID counter
            return None                             # no AUTOINCREMENT table in this file: no sqlite_sequence
        return int(ret[0][0]) if ret else None

    def order(self, table, pk) -> tuple:
        """ (ORDER BY text, keyset column or None) for reading the table in a fixed order """
        if not self.mysql:
            ddl = ' '.join(self.ddl(table)[:1]).upper()
            if 'WITHOUT ROWID' not in ddl:
                return 'rowid', 'rowid'
        if len(pk) == 1:
            return _q(pk[0]), pk[0]
        cols = pk or self.columns(table)
        return ', '.join(_q(c) for c in cols), None


def _read(d: _Dialect, table, cols, chunk, should_stop, deadline, pause):
    """ rows of a table in a fixed order, in portions """
    order, key = d.order(table, d.primary_key(table))
    select = ', '.join(_q(c) for c in cols)
    if key is not None:
        key_sel = 'rowid' if key == 'rowid' else _q(key)
        last = None
        while True:
            _ask(should_stop, deadline)
            if last is None:
                part = d.rows(f"SELECT {key_sel}, {select} FROM {_q(table)} ORDER BY {order} LIMIT {int(chunk)};")
            else:
                part = d.rows(f"SELECT {key_sel}, {select} FROM {_q(table)} WHERE {key_sel} > {d.mark} "
                              f"ORDER BY {order} LIMIT {int(chunk)};", (last,))
            for row in part:
                yield row[1:]
            if len(part) < chunk:
                return
            last = part[-1][0]
            if pause:
                time.sleep(pause)
    offset = 0
    while True:
        _ask(should_stop, deadline)
        part = d.rows(f"SELECT {select} FROM {_q(table)} ORDER BY {order} LIMIT {int(chunk)} OFFSET {int(offset)};")
        yield from part
        if len(part) < chunk:
            return
        offset += len(part)
        if pause:
            time.sleep(pause)


def _ask(should_stop, deadline):
    if should_stop is not None and should_stop():
        raise _Stop('stopped')
    if deadline is not None and time.monotonic() > deadline:
        raise _Stop('too_long')


# ----------------------------------------------------------------------------------------- export
def export_name(now: datetime) -> str:
    return EXPORT_PREFIX + now.strftime(EXPORT_TIME_FORMAT)


def list_exports(target_dir: str) -> list:
    """ [(time, path)] of the finished exports in target_dir, newest first """
    out = []
    try:
        names = os.listdir(target_dir)
    except OSError:
        return []
    for name in names:
        m = _EXPORT_RE.fullmatch(name)
        if m and os.path.isfile(os.path.join(target_dir, name, MANIFEST)):
            try:
                out.append((datetime.strptime(m.group('ts'), EXPORT_TIME_FORMAT), os.path.join(target_dir, name)))
            except ValueError:
                continue
    return sorted(out, reverse=True)


def rotate_exports(target_dir: str, keep_daily: int = 3, keep_weekly: int = 2, failed: Optional[list] = None) -> list:
    """ Like db_maint.rotate_backups for the export folders; failed gets (path, reason) of a folder that stays. """
    removed = []
    for path in rotation_victims(list_exports(target_dir), keep_daily, keep_weekly):
        errors = []
        if sys.version_info >= (3, 12):         # onerror is deprecated from 3.12 on
            shutil.rmtree(path, onexc=lambda _f, _p, exc: errors.append(exc))
        else:
            shutil.rmtree(path, onerror=lambda _f, _p, exc: errors.append(exc[1]))
        if not os.path.exists(path):
            removed.append(path)
        elif failed is not None:
            e = errors[0] if errors else None
            failed.append((path, (getattr(e, 'strerror', None) or str(e)) if e else 'still there'))
    return removed


def _private_file(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    return os.fdopen(fd, 'wb')


def export_neutral(conn, mysql: bool, target_dir: str, now: Optional[datetime] = None, chunk: int = EXPORT_CHUNK,
                   pause: float = 0.0, should_stop=None, keep_daily: int = 3, keep_weekly: int = 2,
                   max_seconds: float = EXPORT_MAX_SECONDS) -> MaintResult:
    """
    Export of all tables of the connected database (a connection of its own; it is used read only and left in no
    transaction). reason when not ok: not_innodb (MySQL table with another engine: no consistent snapshot),
    no_space, stopped, too_long, check_failed, error. Nothing is left in target_dir on a failure.
    """
    start = time.monotonic()
    now = now or datetime.now()
    d = _Dialect(conn, mysql)
    final = os.path.join(target_dir, export_name(now))
    part = final + PART_SUFFIX
    try:
        _make_private_dir(target_dir)
        for name in os.listdir(target_dir):         # leftovers of an aborted run (only our own names)
            if name.endswith(PART_SUFFIX) and _EXPORT_RE.fullmatch(name[:-len(PART_SUFFIX)]):
                shutil.rmtree(os.path.join(target_dir, name), ignore_errors=True)
        bad = sorted(t for t, e in d.engines().items() if e.upper() != 'INNODB')
        if bad:
            return MaintResult(False, 'export', 'not_innodb', time.monotonic() - start, '', {'tables': bad})
        need = int(d.size_bytes() * SPACE_MARGIN)
        free = shutil.disk_usage(target_dir).free
        if free < need:
            return MaintResult(False, 'export', 'no_space', time.monotonic() - start, '',
                               {'need_mb': _mb(need), 'free_mb': _mb(free)})
        os.mkdir(part, DIR_MODE)
        deadline = start + max_seconds if max_seconds else None
        manifest = {'format': EXPORT_FORMAT, 'backend': 'mysql' if mysql else 'sqlite',
                    'created': now.strftime('%Y-%m-%d %H:%M:%S'), 'tables': {}}
        d.begin_snapshot()
        try:
            for table in d.tables():
                cols = d.columns(table)
                digest, n = hashlib.sha256(), 0
                with _private_file(os.path.join(part, table + '.jsonl.gz')) as raw, \
                        gzip.GzipFile(fileobj=raw, mode='wb', mtime=0) as out:
                    for row in _read(d, table, cols, max(1, int(chunk)), should_stop, deadline, pause):
                        line = _line(row)
                        digest.update(line)
                        out.write(line)
                        n += 1
                manifest['tables'][table] = {'columns': cols, 'primary_key': d.primary_key(table),
                                             'ddl': d.ddl(table), 'auto_increment': d.auto_increment(table),
                                             'rows': n, 'sha256': digest.hexdigest()}
        finally:
            d.end_snapshot()
        manifest['seconds'] = round(time.monotonic() - start, 2)
        with _private_file(os.path.join(part, MANIFEST)) as f:
            f.write(json.dumps(manifest, indent=1, sort_keys=True).encode('utf-8'))
        result = verify_export(part)
        if not result.ok:
            raise _CheckError('; '.join(result.details.get('messages', [])) or result.reason)
        os.replace(part, final)
        _fsync_dir(target_dir)
        size = sum(os.path.getsize(os.path.join(final, f)) for f in os.listdir(final))
        failed = []
        details = {'size_mb': _mb(size), 'tables': len(manifest['tables']),
                   'rows': sum(t['rows'] for t in manifest['tables'].values()),
                   'removed': rotate_exports(target_dir, keep_daily, keep_weekly, failed=failed)}
        rotate_details(details, failed)
        return MaintResult(True, 'export', '', time.monotonic() - start, final, details)
    except _Stop as e:
        shutil.rmtree(part, ignore_errors=True)
        return MaintResult(False, 'export', e.reason, time.monotonic() - start)
    except _CheckError as e:
        shutil.rmtree(part, ignore_errors=True)
        return MaintResult(False, 'export', 'check_failed', time.monotonic() - start, '', {'error': str(e)})
    except Exception as e:                          # driver errors of both backends, OSError
        shutil.rmtree(part, ignore_errors=True)
        return MaintResult(False, 'export', 'error', time.monotonic() - start, '', {'error': str(e)[:300]})


def _load_manifest(src_dir: str) -> dict:
    """ The manifest, checked: names, types and the DDL (_check_ddl). _CheckError for anything else. """
    with open(os.path.join(src_dir, MANIFEST), 'rb') as f:
        raw = f.read(MANIFEST_MAX_BYTES + 1)
    if len(raw) > MANIFEST_MAX_BYTES:
        raise _CheckError('manifest too large')
    try:
        manifest = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError) as e:
        raise _CheckError(f'manifest not readable: {e}') from e
    if not isinstance(manifest, dict) or manifest.get('format') != EXPORT_FORMAT:
        raise _CheckError(f"unknown format {manifest.get('format') if isinstance(manifest, dict) else None!r}")
    if manifest.get('backend') not in ('sqlite', 'mysql') or not isinstance(manifest.get('tables'), dict):
        raise _CheckError('manifest: backend or tables missing')
    for table, spec in manifest['tables'].items():
        _check_spec(table, spec, manifest['backend'] == 'mysql')
    return manifest


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_spec(table, spec, mysql):
    if not isinstance(table, str) or not NAME_RE.fullmatch(table):
        raise _CheckError(f'manifest: table name not allowed: {str(table)[:70]!r}')
    if not isinstance(spec, dict):
        raise _CheckError(f'manifest: {table}: no table entry')
    cols, pk, ddl = spec.get('columns'), spec.get('primary_key'), spec.get('ddl')
    if (not isinstance(cols, list) or not cols or len(cols) > 500
            or not all(isinstance(c, str) and NAME_RE.fullmatch(c) for c in cols) or len(set(cols)) != len(cols)):
        raise _CheckError(f'manifest: {table}: columns not allowed')
    if not isinstance(pk, list) or not all(c in cols for c in pk):
        raise _CheckError(f'manifest: {table}: primary key not allowed')
    if not _is_int(spec.get('rows')) or spec['rows'] < 0 or not _SHA_RE.fullmatch(str(spec.get('sha256', ''))):
        raise _CheckError(f'manifest: {table}: rows / sha256 not allowed')
    auto = spec.get('auto_increment')
    if auto is not None and (not _is_int(auto) or auto < 0):
        raise _CheckError(f'manifest: {table}: auto_increment not allowed')
    if not isinstance(ddl, list) or not ddl or not all(isinstance(x, str) for x in ddl):
        raise _CheckError(f'manifest: {table}: ddl missing')
    for i, stmt in enumerate(ddl):
        _check_ddl(stmt, table, mysql, first=(i == 0))


def _check_ddl(stmt: str, table: str, mysql: bool, first: bool):
    """ One statement only: the first CREATE TABLE <table> (...), the others CREATE [UNIQUE] INDEX <name> ON <table>
    (...). No ATTACH, PRAGMA, TRIGGER, VIEW, DROP, SELECT, file options; on MySQL only ENGINE=InnoDB. """
    text = stmt.strip()
    if text.endswith(';'):
        text = text[:-1]
    bare = _QUOTED_RE.sub('""', text)              # identifiers and literals do not count as words
    if ';' in bare or '--' in bare or '/*' in bare or '#' in bare:
        raise _CheckError(f'manifest: {table}: more than one statement or a comment in the ddl')
    m = _DDL_FORBIDDEN.search(_ON_ACTION_RE.sub(' ', bare))
    if m:
        raise _CheckError(f'manifest: {table}: {m.group(1).upper()} not allowed in the ddl')
    name = r'[`"]?' + re.escape(table) + r'[`"]?'
    if first:
        pattern = r'^\s*CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?' + name + r'\s*\('
    else:
        pattern = (r'^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(IF\s+NOT\s+EXISTS\s+)?[`"]?[A-Za-z_][A-Za-z0-9_]{0,63}[`"]?'
                   r'\s+ON\s+' + name + r'\s*\(')
    if not re.match(pattern, text, re.I):
        raise _CheckError(f'manifest: {table}: ddl is not CREATE {"TABLE" if first else "INDEX"} of this table')
    engine = _ENGINE_RE.search(bare)
    if mysql and engine and engine.group(1).upper() != 'INNODB':
        raise _CheckError(f'manifest: {table}: engine {engine.group(1)} not allowed')


def _lines(src_dir, table):
    """ lines of a table file; a line over LINE_MAX_BYTES is a damaged (or hostile) export """
    path = os.path.join(src_dir, table + '.jsonl.gz')
    if os.path.dirname(os.path.realpath(path)) != os.path.realpath(src_dir):
        raise _CheckError(f'{table}: file outside the export')
    with gzip.open(path, 'rb') as f:
        while True:
            line = f.readline(LINE_MAX_BYTES + 1)
            if not line:
                return
            if len(line) > LINE_MAX_BYTES:
                raise _CheckError(f'{table}: line longer than {LINE_MAX_BYTES} bytes')
            yield line


def verify_export(src_dir: str) -> MaintResult:
    """ Every table file against the manifest (rows, sha256); details['messages'] lists the differences. """
    start = time.monotonic()
    try:
        manifest = _load_manifest(src_dir)
    except (OSError, ValueError, _CheckError) as e:
        return MaintResult(False, 'verify', 'check_failed', time.monotonic() - start, src_dir,
                           {'messages': [str(e) if isinstance(e, _CheckError) else f'manifest: {e}']})
    messages = []
    for table, spec in sorted(manifest['tables'].items()):
        digest, n = hashlib.sha256(), 0
        try:
            for line in _lines(src_dir, table):
                digest.update(line)
                n += 1
        except (OSError, EOFError, ValueError, _CheckError) as e:
            messages.append(f'{table}: {e}')
            continue
        if n != spec['rows'] or digest.hexdigest() != spec['sha256']:
            messages.append(f"{table}: {n} rows / checksum differ from the manifest ({spec['rows']} rows)")
    ok = not messages
    return MaintResult(ok, 'verify', '' if ok else 'check_failed', time.monotonic() - start, src_dir,
                       {'messages': messages, 'tables': len(manifest['tables'])})


# ----------------------------------------------------------------------------------------- import
def import_neutral(conn, mysql: bool, src_dir: str, mode: str = 'create', chunk: int = EXPORT_CHUNK,
                   should_stop=None, schema: Optional[dict] = None) -> MaintResult:
    """
    PoPT stopped. Reads an export into an empty database of the connection.
    mode 'create': the tables must not exist; only tables PoPT knows (schema, default db_main.popt_schema of the
    target backend) are created, with PoPT's own DDL - the DDL in the manifest is checked but never run
    (SECURITY>DB-1 M1); also from an export of the other backend. mode 'existing': every table of the export
    exists (created by PoPT) and is empty. Both: columns are matched by name, a column of the export missing in
    the target is refused (reason 'columns').
    Afterwards AUTO_INCREMENT / sqlite_sequence as exported (never below the highest id: the BID counter) and
    every table is read back: rows always, checksum when both backends are the same (details['checksum']).
    A failed import is undone (details['undone']): the target is empty again.
    reason when not ok: check_failed (export damaged or hostile), unknown_tables, not_empty, columns, stopped,
    error.
    """
    start = time.monotonic()
    pre = verify_export(src_dir)
    if not pre.ok:
        return MaintResult(False, 'import', 'check_failed', time.monotonic() - start, src_dir, pre.details)
    manifest = _load_manifest(src_dir)
    same = manifest['backend'] == ('mysql' if mysql else 'sqlite')
    if mode not in ('create', 'existing'):
        raise ValueError(f'import_neutral: unknown mode {mode!r}')
    d = _Dialect(conn, mysql)
    if not mysql:
        conn.isolation_level = None
    created, touched = [], []
    try:
        present = {t.lower() for t in d.tables()}
        tables = sorted(manifest['tables'])
        if mode == 'create':
            if schema is None:
                from sql_db.db_main import popt_schema      # late: the module needs no PoPT for export/verify
                schema = popt_schema(mysql)
            unknown = [t for t in tables if t not in schema]
            if unknown:
                raise _Refused('unknown_tables', {'tables': unknown})
            clash = [t for t in tables if t.lower() in present]
            if clash:
                raise _Refused('not_empty', {'tables': clash})
            for t in tables:
                created.append(t)
                with _ddl_guard(conn, mysql):       # PoPT's own DDL; the guard only as a second line
                    for stmt in schema[t]:
                        d.run(stmt)
            present = {x.lower() for x in d.tables()}
        missing = [t for t in tables if t.lower() not in present]
        if missing:
            raise _Refused('columns', {'missing_tables': missing})
        full = [t for t in tables if d.rows(f"SELECT COUNT(*) FROM {_q(t)};")[0][0]]
        if full:
            raise _Refused('not_empty', {'tables': full})
        for t in tables:
            have = {c.lower() for c in d.columns(t)}
            lost = [c for c in manifest['tables'][t]['columns'] if c.lower() not in have]
            if lost:
                raise _Refused('columns', {'table': t, 'columns': lost})
        rows_in = {}
        for t in tables:
            spec = manifest['tables'][t]
            cols = spec['columns']
            query = (f"INSERT INTO {_q(t)} ({', '.join(_q(c) for c in cols)}) "
                     f"VALUES ({', '.join([d.mark] * len(cols))});")
            batch, n = [], 0
            _ask(should_stop, None)
            touched.append(t)
            if not mysql:
                d.run("BEGIN;")
            size = 0
            for line in _lines(src_dir, t):
                row = json.loads(line)
                if not isinstance(row, list) or len(row) != len(cols):
                    raise _CheckError(f'{t}: row does not fit the columns')
                batch.append(tuple(_dec(v) for v in row))
                size += len(line)
                if len(batch) >= chunk or size >= BATCH_MAX_BYTES:
                    _ask(should_stop, None)
                    d.run_many(query, batch)
                    n += len(batch)
                    batch, size = [], 0
            if batch:
                d.run_many(query, batch)
                n += len(batch)
            _set_auto_increment(d, t, spec)
            conn.commit() if mysql else d.run("COMMIT;")
            rows_in[t] = n
        result = _read_back(d, manifest, same, start, src_dir, rows_in)
    except _Refused as e:
        result = MaintResult(False, 'import', e.reason, time.monotonic() - start, src_dir, e.details)
    except _Stop as e:
        result = MaintResult(False, 'import', e.reason, time.monotonic() - start, src_dir)
    except Exception as e:
        result = MaintResult(False, 'import', 'error', time.monotonic() - start, src_dir, {'error': str(e)[:300]})
    if not result.ok:
        _rollback(conn, mysql)
        result.details['undone'] = _undo(d, created, touched)
    return result


def _rollback(conn, mysql):
    try:
        if mysql:
            conn.rollback()
        elif conn.in_transaction:
            conn.execute("ROLLBACK;")
    except Exception:
        pass                                        # connection already gone: the caller reports the first error


# SQLite authorizer codes refused while the DDL of a manifest runs (defence in depth behind _check_ddl)
_DDL_DENY = {getattr(sqlite3, n) for n in (
    'SQLITE_ATTACH', 'SQLITE_DETACH', 'SQLITE_PRAGMA', 'SQLITE_CREATE_TRIGGER', 'SQLITE_CREATE_TEMP_TRIGGER',
    'SQLITE_CREATE_VIEW', 'SQLITE_CREATE_TEMP_VIEW', 'SQLITE_CREATE_TEMP_TABLE', 'SQLITE_CREATE_TEMP_INDEX',
    'SQLITE_CREATE_VTABLE', 'SQLITE_DROP_TABLE', 'SQLITE_DROP_INDEX', 'SQLITE_DROP_TRIGGER', 'SQLITE_DROP_VIEW',
    'SQLITE_ALTER_TABLE', 'SQLITE_FUNCTION') if hasattr(sqlite3, n)}


class _ddl_guard:
    def __init__(self, conn, mysql):
        self.conn = None if mysql else conn

    def __enter__(self):
        if self.conn is not None:
            self.conn.set_authorizer(lambda code, *_a: sqlite3.SQLITE_DENY if code in _DDL_DENY else sqlite3.SQLITE_OK)

    def __exit__(self, *_exc):
        if self.conn is not None:
            # Python < 3.11 takes None as the authorizer itself: every later statement would be "not authorized"
            self.conn.set_authorizer(None if sys.version_info >= (3, 11) else _allow_all)
        return False


def _allow_all(*_a):
    return sqlite3.SQLITE_OK


def _undo(d: _Dialect, created, touched) -> bool:
    """ After a failed import the target is as before: tables of mode 'create' dropped, rows of mode 'existing'
    deleted (an empty database again, never a half filled one PoPT could start on). False when that failed too. """
    try:
        for t in reversed(created):
            d.run(f"DROP TABLE IF EXISTS {_q(t)};")
        for t in reversed([t for t in touched if t not in created]):
            d.run(f"DELETE FROM {_q(t)};")
            if not d.mysql:
                try:
                    d.run("DELETE FROM sqlite_sequence WHERE name = ?;", (t,))
                except sqlite3.OperationalError as e:
                    if 'no such table' not in str(e):
                        raise                       # reported as undone False
                    # no AUTOINCREMENT table in the target: nothing to reset
        if d.mysql:
            d.conn.commit()
        return True
    except Exception:
        return False                                # reported as details['undone'] False: the caller says so


def _set_auto_increment(d: _Dialect, table, spec):
    pk = spec['primary_key']
    want = spec.get('auto_increment')
    if len(pk) != 1:
        return
    top = d.rows(f"SELECT MAX({_q(pk[0])}) FROM {_q(table)};")[0][0]
    if d.mysql:
        if want is None and top is None:
            return
        try:
            value = max(int(want or 0), int(top or 0) + 1)
        except (TypeError, ValueError):
            return                                  # no integer key
        d.run(f"ALTER TABLE {_q(table)} AUTO_INCREMENT={value};")       # DDL: no placeholder, int only
        return
    if want is None:
        return                                      # no AUTOINCREMENT table (SQLite counts by MAX(rowid))
    try:
        has = d.rows("SELECT COUNT(*) FROM sqlite_sequence WHERE name = ?;", (table,))[0][0]
    except sqlite3.OperationalError as e:
        if 'no such table' not in str(e):
            raise                                   # the import fails and is undone, never a lost BID counter
        return                                      # target without AUTOINCREMENT table
    value = max(int(want), int(top or 0))
    if has:
        d.run("UPDATE sqlite_sequence SET seq = ? WHERE name = ?;", (value, table))
    else:
        d.run("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?);", (table, value))


def _read_back(d: _Dialect, manifest, same, start, src_dir, rows_in) -> MaintResult:
    messages = []
    for t, spec in sorted(manifest['tables'].items()):
        digest, n = hashlib.sha256(), 0
        for row in _read(d, t, spec['columns'], EXPORT_CHUNK, None, None, 0):
            digest.update(_line(row))
            n += 1
        if n != spec['rows']:
            messages.append(f"{t}: {n} rows after the import, {spec['rows']} exported")
        elif same and digest.hexdigest() != spec['sha256']:
            messages.append(f'{t}: content differs from the export')
    ok = not messages
    return MaintResult(ok, 'import', '' if ok else 'check_failed', time.monotonic() - start, src_dir,
                       {'messages': messages, 'rows': sum(rows_in.values()), 'tables': len(rows_in),
                        'checksum': same})


# ----------------------------------------------------------------------------------------- MySQL check
def check_mysql(conn) -> MaintResult:
    """ CHECK TABLE ... QUICK for every table of the connected MySQL/MariaDB database (weekly check). """
    start = time.monotonic()
    d = _Dialect(conn, True)
    messages = []
    try:
        for t in d.tables():
            for row in d.rows(f"CHECK TABLE {_q(t)} QUICK;"):
                kind, text = str(row[2]).lower(), str(row[3])
                if kind in ('error', 'warning') or (kind == 'status' and text.lower() != 'ok'):
                    messages.append(f'{t}: {kind} {text}'[:200])
    except Exception as e:
        return MaintResult(False, 'check_mysql', 'error', time.monotonic() - start, '', {'error': str(e)[:300]})
    ok = not messages
    return MaintResult(ok, 'check_mysql', '' if ok else 'check_failed', time.monotonic() - start, '',
                       {'messages': messages[:20]})


# ----------------------------------------------------------------------------------------- for the night job
class MysqlMaintMixin:
    """
    SQL_Database: export and check of a MySQL/MariaDB database for the night job (DEV-Core), each on a new connection
    of its own with the settings PoPT started with (the main connection and its lock stay free). SQLite: None (the
    night job uses sql_db/db_maint.py on the file). Run in a worker thread: an export takes minutes on a large
    database. Never raises; a failed connection is a MaintResult with reason 'error'.
    """

    def _mysql_maint_connection(self):
        import mysql.connector
        cfg = {k: v for k, v in self._db_config.items() if k not in ('raise_on_warnings', 'get_warnings')}
        return mysql.connector.connect(connection_timeout=10, **cfg)

    def _mysql_maint(self, action, work):
        if not getattr(self, 'MYSQL', False) or self.db is None:
            return None
        start = time.monotonic()
        try:
            conn = self._mysql_maint_connection()
        except Exception as e:                      # the driver's errors carry no password
            return MaintResult(False, action, 'error', time.monotonic() - start, '', {'error': str(e)[:300]})
        try:
            return work(conn)
        except Exception as e:                      # never into the night job thread
            return MaintResult(False, action, 'error', time.monotonic() - start, '', {'error': str(e)[:300]})
        finally:
            try:
                conn.close()
            except Exception:
                pass                                # the result is already known; a lost connection is fine here

    def mysql_export(self, target_dir: str, now: Optional[datetime] = None, should_stop=None, keep_daily: int = 3,
                     keep_weekly: int = 2, pause: float = 0.0):
        return self._mysql_maint('export', lambda conn: export_neutral(
            conn, True, target_dir, now=now, should_stop=should_stop, keep_daily=keep_daily,
            keep_weekly=keep_weekly, pause=pause))

    def mysql_check(self):
        return self._mysql_maint('check_mysql', check_mysql)
