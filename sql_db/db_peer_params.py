"""
Parameters of the AX.25 peer, estimated passively (R43, KOORDINATION>DB-17/-18, DEV-DB): the table.

Specification: doc/protokolle/AX25_GEGENSTATION_PARAMETER.md (95e13212), sections 2, 5 and 7. The record, its
merge and the confidence belong to DEV-UserDB (UserDB/peer_params.py: record_to_row / row_to_record,
ROW_COLUMNS, USERDB>DB-20); the estimators to DEV-AX25. This module stores rows only and knows nothing of their
meaning beyond types and lengths.

  peer_params   one row per peer call with SSID and port id of ours      PK (callsign, port_id)

Row (dict, columns as UserDB.peer_params.ROW_COLUMNS):
  callsign, port_id, ver, first_seen, last_seen (Unix s), links, t1_med, resp_med, t3_med, n2_med (summary for
  lists), maxframe_min, paclen_min, modulo, dama (NULL = unknown), sw (<= 40), data (JSON text: samples and XID,
  the truth; at most DATA_MAX characters). A missing column is stored as NULL; last_seen is required.

Writing (spec 5): never per frame. peer_params_put(rows) replaces whole rows in ONE transaction;
peer_params_update(call, port, fn) reads the stored row, calls fn(old row or None) and writes what it returns,
in one transaction under the DB lock, so two links of the same peer ending at once cannot lose samples.
After a write the table is held at max_rows (setting peer_params_max, default PEER_PARAMS_MAX): the rows not seen
for the longest time (last_seen) are evicted, never a row of this write.
Clean-up (spec 7): peer_params_purge() deletes rows with last_seen older than PEER_PARAMS_KEEP_DAYS.
New table only (migration rule 1), created at the first write; reads, delete and purge create nothing.
modulo is TINYINT UNSIGNED in MySQL (R47, live 2.127.63: an EAX peer has modulo 128, the signed TINYINT took only
up to 127 and its whole row was refused). peer_params_migrate() widens the column of an older MySQL table, called
by check_tables_exists('peer_params'); SQLite stores 128 in its TINYINT column as it is.
"""
import math
import re
import time

from cfg.logger_config import logger

PEER_PARAMS_MAX = 5000          # spec 7: peer_params_max default
PEER_PARAMS_KEEP_DAYS = 365     # spec 7: clean-up
KEEP_MAX = 200                  # rows of one write protected from eviction (2 values each)
DATA_MAX = 60000                # characters of `data` (UserDB: about 3-4 KB per row)
_CALL_RE = re.compile(r'[A-Z0-9/]{1,9}(-[0-9]{1,2})?')     # fullmatch: no '\n' (R73)
_TABLE = 'peer_params'
_INDEX = 'idx_peerpar_last'

# column, sqlite type, mysql type, kind ('key', 'int', 'real', 'text' with max length)
_COLS = (('callsign', 'VARCHAR(12)', 'VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin', 'key'),
         ('port_id', 'SMALLINT', 'SMALLINT', 'key'),
         ('ver', 'TINYINT', 'TINYINT', 'int'),
         ('first_seen', 'INTEGER', 'BIGINT', 'int'),
         ('last_seen', 'INTEGER', 'BIGINT', 'int'),
         ('links', 'INTEGER', 'INT', 'int'),
         ('t1_med', 'REAL', 'DOUBLE', 'real'),
         ('resp_med', 'REAL', 'DOUBLE', 'real'),
         ('t3_med', 'REAL', 'DOUBLE', 'real'),
         ('n2_med', 'REAL', 'DOUBLE', 'real'),
         ('maxframe_min', 'SMALLINT', 'SMALLINT', 'int'),
         ('paclen_min', 'SMALLINT', 'SMALLINT', 'int'),
         ('modulo', 'TINYINT', 'TINYINT UNSIGNED', 'int'),     # 8 or 128 (R47)
         ('dama', 'TINYINT', 'TINYINT', 'int'),
         ('sw', 'VARCHAR(40)', 'VARCHAR(40)', 40),
         ('data', 'TEXT', 'TEXT', DATA_MAX))
COLUMNS = tuple(c[0] for c in _COLS)
_INT_RANGE = {'TINYINT': (-128, 127), 'TINYINT UNSIGNED': (0, 255), 'SMALLINT': (-32768, 32767),
              'INT': (-2 ** 31, 2 ** 31 - 1), 'BIGINT': (-2 ** 63, 2 ** 63 - 1)}


def peer_params_tables(mysql: bool) -> dict:
    """ table name -> CREATE TABLE for check_tables_exists('peer_params'). """
    lines = [f"`{name}` {my if mysql else lite}" + (' NOT NULL' if kind == 'key' else '')
             for name, lite, my, kind in _COLS]
    lines.append('PRIMARY KEY (`callsign`, `port_id`)')
    if mysql:
        lines.append(f'KEY {_INDEX} (`last_seen`)')
    tail = ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;' if mysql else ');'
    return {_TABLE: f"CREATE TABLE IF NOT EXISTS {_TABLE} (\n" + ',\n'.join(lines) + '\n' + tail}


def peer_params_group_indexes() -> tuple:
    """ GROUP_INDEXES entries (table, name, sqlite ddl, None) - in MySQL the key is part of CREATE TABLE. """
    return ((_TABLE, _INDEX, f"CREATE INDEX IF NOT EXISTS {_INDEX} ON {_TABLE}(`last_seen`);", None),)


def _key(call, port) -> tuple:
    c = str(call or '').strip().upper()
    if not _CALL_RE.fullmatch(c):
        raise ValueError(f"peer_params: {call!r} is no call with SSID")
    if isinstance(port, bool) or not isinstance(port, int) or not -32768 <= port <= 32767:
        raise ValueError(f"peer_params: port {port!r} is no port id")
    return c, port


def clean_row(row) -> tuple:
    """ Row dict -> values in COLUMNS order. ValueError (before anything is written) for an unknown column, a bad
        key, a value of the wrong type or out of the column's range, or a missing last_seen. """
    if not isinstance(row, dict):
        raise ValueError(f"peer_params: row is {type(row).__name__}, not dict")
    unknown = set(row) - set(COLUMNS)
    if unknown:
        raise ValueError(f"peer_params: unknown columns {sorted(unknown)}")
    call, port = _key(row.get('callsign'), row.get('port_id'))
    out = [call, port]
    for name, _lite, my, kind in _COLS[2:]:
        v = row.get(name)
        if v is None:
            out.append(None)
            continue
        if kind in ('int', 'real'):
            if isinstance(v, bool):
                v = int(v)
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ValueError(f"peer_params: {name} = {v!r} is no number")
            if kind == 'int':
                low, high = _INT_RANGE[my]
                if v != int(v) or not low <= int(v) <= high:
                    raise ValueError(f"peer_params: {name} = {v!r} is no integer for {my}")
                v = int(v)
            else:
                v = float(v)
        else:
            if not isinstance(v, str):
                raise ValueError(f"peer_params: {name} is {type(v).__name__}, not text")
            if len(v) > kind:
                if name == 'data':
                    raise ValueError(f"peer_params: data has {len(v)} characters, more than {kind}")
                v = v[:kind]
        out.append(v)
    if out[COLUMNS.index('last_seen')] is None:
        raise ValueError("peer_params: last_seen is missing (eviction and clean-up go by it)")
    return tuple(out)


class PeerParamsDBMixin:
    """ Methods of SQL_Database for the peer parameter table (uses _run/transaction of DBBase). """

    _peer_ready = False

    def _peer_exists(self) -> bool:
        """ The table exists; creates nothing. """
        if self._peer_ready:
            return True
        tables = {str(t).lower() for t in (self._call_backend(lambda db: db.get_all_tables()) or ())}
        return _TABLE in tables

    def peer_params_migrate(self) -> list:
        """ R47: modulo of an older MySQL table (signed TINYINT, 128 did not fit) becomes TINYINT UNSIGNED.
            Widening only; no stored value changes (only 8 could be stored). Returns the columns changed;
            a second call changes nothing. SQLite: nothing to do. """
        if not self.MYSQL:
            return []
        ret = self._run("SELECT column_type FROM information_schema.columns WHERE table_schema = DATABASE() "
                        "AND table_name = %s AND column_name = %s;", (_TABLE, 'modulo'))
        if not ret or 'unsigned' in str(ret[0][0]).lower():
            return []                       # no table yet (created with the new type) or done
        if not self._before_migration(f'{_TABLE}.modulo'):
            return []                       # no backup: unchanged, tried again at the next start
        self._run(f"ALTER TABLE {_TABLE} MODIFY `modulo` TINYINT UNSIGNED NULL;", commit=True)
        return [f'{_TABLE}.modulo']

    def _peer_table(self) -> bool:
        if not self._peer_ready:
            if self.db is None:
                return False
            self.check_tables_exists('peer_params')
            self._peer_ready = self._peer_exists()
        return self._peer_ready and self.db is not None

    @staticmethod
    def _peer_limit(max_rows):
        if isinstance(max_rows, bool) or not isinstance(max_rows, int) or max_rows < 1:
            raise ValueError(f"peer_params: max_rows {max_rows!r} is no positive integer")

    def _peer_rows(self, where: str, args: tuple) -> list:
        rows = self._run(f"SELECT {', '.join(f'`{c}`' for c in COLUMNS)} FROM {_TABLE} WHERE {where};", args)
        return None if rows is None else [dict(zip(COLUMNS, r)) for r in rows]

    def peer_params_get(self, call, port=None):
        """ Rows of call (with SSID) on port, or on every port when port is None (ordered by port_id).
            [] if there is none or the table was never created; None if the DB is off. """
        c, p = _key(call, 0 if port is None else port)
        if self.db is None:
            return None
        if not self._peer_exists():
            return []
        if port is None:
            return self._peer_rows("`callsign` = %s ORDER BY `port_id`", (c,))
        return self._peer_rows("`callsign` = %s AND `port_id` = %s", (c, p))

    def _peer_write(self, values: tuple, exists: bool):
        if exists:
            sets = ', '.join(f'`{n}` = %s' for n in COLUMNS[2:])
            self._run(f"UPDATE {_TABLE} SET {sets} WHERE `callsign` = %s AND `port_id` = %s;",
                      values[2:] + values[:2], commit=True)
        else:
            self._run(f"INSERT INTO {_TABLE} ({', '.join(f'`{n}`' for n in COLUMNS)}) VALUES "
                      f"({', '.join(['%s'] * len(COLUMNS))});", values, commit=True)

    def peer_params_put(self, rows, max_rows=PEER_PARAMS_MAX):
        """ Replaces (or inserts) whole rows in one transaction, then holds the table at max_rows.
            Rows written; None if the DB is off. ValueError for a bad row (nothing written). """
        if isinstance(rows, dict):
            rows = [rows]
        values = [clean_row(r) for r in rows]
        self._peer_limit(max_rows)
        if self.db is None or not self._peer_table():
            return None
        with self.transaction():
            for v in values:
                ret = self._run(f"SELECT COUNT(*) FROM {_TABLE} WHERE `callsign` = %s AND `port_id` = %s;", v[:2])
                if ret is None:
                    return None
                self._peer_write(v, bool(ret and ret[0][0]))
            self._peer_evict([v[:2] for v in values], max_rows)
        return len(values)

    def peer_params_update(self, call, port, fn, max_rows=PEER_PARAMS_MAX):
        """ fn(stored row or None) -> new row (or None: nothing written), in one transaction under the DB lock
            (keep fn quick, no I/O). The new row must keep callsign and port_id. Returns the row written, None if
            nothing was written or the DB is off. ValueError for a bad row (nothing written). """
        c, p = _key(call, port)
        self._peer_limit(max_rows)
        if self.db is None or not self._peer_table():
            return None
        with self.transaction():
            rows = self._peer_rows("`callsign` = %s AND `port_id` = %s", (c, p))
            if rows is None:
                return None
            new = fn(rows[0] if rows else None)
            if new is None:
                return None
            values = clean_row(new)
            if values[:2] != (c, p):
                raise ValueError(f"peer_params: update returned {values[0]}/{values[1]}, not {c}/{p}")
            self._peer_write(values, bool(rows))
            self._peer_evict([(c, p)], max_rows)
        return dict(zip(COLUMNS, values))

    def _peer_evict(self, keep: list, max_rows: int):
        """ Inside the write transaction: the rows not seen for the longest time beyond max_rows go, never a row of
            this write (keep). """
        ret = self._run(f"SELECT COUNT(*) FROM {_TABLE};")
        over = int(ret[0][0] or 0) - max_rows if ret else 0
        if over <= 0:
            return
        if len(keep) > KEEP_MAX:
            keep = []           # a bulk write: bound values stay below SQLite's limit, the oldest rows go
        cond = ' AND '.join(["NOT (`callsign` = %s AND `port_id` = %s)"] * len(keep)) or '1 = 1'
        args = tuple(x for k in keep for x in k)
        if self.MYSQL:
            query = f"DELETE FROM {_TABLE} WHERE {cond} ORDER BY `last_seen`, `callsign`, `port_id` LIMIT %s;"
        else:
            query = (f"DELETE FROM {_TABLE} WHERE rowid IN (SELECT rowid FROM {_TABLE} WHERE {cond} "
                     f"ORDER BY `last_seen`, `callsign`, `port_id` LIMIT %s);")
        self._run(query, args + (over,), commit=True)
        logger.info(self._logTag + f"peer_params: {over} row(s) evicted (limit {max_rows})")

    def peer_params_delete(self, call, port=None):
        """ Deletes the row of (call, port), or of call on every port. Rows deleted; None if the DB is off. """
        c, p = _key(call, 0 if port is None else port)
        if self.db is None:
            return None
        if not self._peer_exists():
            return 0
        where, args = ("`callsign` = %s", (c,)) if port is None else ("`callsign` = %s AND `port_id` = %s", (c, p))
        with self.transaction():
            ret = self._run(f"SELECT COUNT(*) FROM {_TABLE} WHERE {where};", args)
            self._run(f"DELETE FROM {_TABLE} WHERE {where};", args, commit=True)
        return int(ret[0][0] or 0) if ret else 0

    def peer_params_purge(self, now=None, keep_days=PEER_PARAMS_KEEP_DAYS):
        """ Clean-up (spec 7): deletes rows with last_seen older than keep_days. Rows deleted; 0 without creating
            the table if it was never used; None if the DB is off. ValueError for a bad keep_days. """
        if isinstance(keep_days, bool) or not isinstance(keep_days, (int, float)) or keep_days < 1:
            raise ValueError(f"peer_params_purge: keep_days {keep_days!r} is no number of days >= 1")
        if self.db is None:
            return None
        if not self._peer_exists():
            return 0
        cutoff = int((time.time() if now is None else now) - keep_days * 86400)
        with self.transaction():
            ret = self._run(f"SELECT COUNT(*) FROM {_TABLE} WHERE `last_seen` < %s;", (cutoff,))
            self._run(f"DELETE FROM {_TABLE} WHERE `last_seen` < %s;", (cutoff,), commit=True)
        return int(ret[0][0] or 0) if ret else 0

    def peer_params_paclen_rows(self, limit: int = PEER_PARAMS_MAX, min_links: int = 2) -> list:
        """ C4 (KOORDINATION>CORE-237): the start fill of the store's PacLen cache - (callsign, port_id, paclen_min,
            links, last_seen) of rows with a paclen_min seen on at least min_links links, newest first, at most
            limit (long read: own connection on SQLite). [] without the table, None if the DB is off. """
        if self.db is None:
            return None
        if not self._peer_exists():
            return []
        limit = max(1, min(int(limit), 50000))
        rows = self._read(f"SELECT `callsign`, `port_id`, `paclen_min`, `links`, `last_seen` FROM {_TABLE} "
                          f"WHERE `paclen_min` IS NOT NULL AND `links` >= {int(min_links)} "
                          f"ORDER BY `last_seen` DESC LIMIT {limit};")
        return None if rows is None else [tuple(r) for r in rows]

    def peer_params_count(self) -> int:
        """ Number of rows; 0 if the table was never created, None if the DB is off. """
        if self.db is None:
            return None
        if not self._peer_exists():
            return 0
        ret = self._run(f"SELECT COUNT(*) FROM {_TABLE};")
        return int(ret[0][0] or 0) if ret else 0
