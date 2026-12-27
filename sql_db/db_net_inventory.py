"""
Network inventory tables (PRIO 63 part A, DEV-DB): storage of core/net_inventory (DEV-UserDB).

Data model: DEV-UserDB/berichte/DATENMODELL_NETZINVENTAR.md section 2 and 16; interface planning/NETZ_LAGEBILD
SKIZZE.md section 3 (agreed in USERDB>DB-8/-9, DB>USERDB-4). Reference of the semantics: core/net_inventory/
memory_store.py.

  net_station    one row per station (current state)               PK callsign
  net_seen_day   per UTC day, station, source and port              PK (day, callsign, src, port_id)
  net_link       edges a -> b per kind and port (current state)    PK (a, b, kind, port_id)
  net_link_day   per UTC day and edge (nr_route, digi, conn)       PK (day, a, b, kind)
  net_port       port id -> name, a new row when the name changes  PK (port_id, since)
  net_pos_hist   position changes                                   PK (callsign, ts)
  net_event      events (new station, typ change, ...)             id, index (ts) and (callsign, ts)
  net_node_profile  system profile learned from own connections    PK callsign (T1, USERDB>DB-10)

Times are UTC epoch seconds (BIGINT in MySQL), days 'YYYY-MM-DD' UTC, port_id -1 = without port.
Merge rules of the upserts (rows are dicts with the column names; a column missing in a row is not touched):
  first_*  smallest value          last_seen / last_ts  largest value
  n, seen_n (from seen_n_add), frames, bytes   added (None adds nothing)
  q_min / q_max  smallest / largest   every other column: the new value, None keeps the old one
  rule 'put' (net_node_profile): the core writes the finished row, None is stored as NULL (e.g. cand_key)
Keys of a row that are no column are dropped (WARNING once per table and key). A row without its key columns
raises ValueError before anything is written. Every public write is one transaction; net_inventory_write() puts
several tables into ONE transaction (all or nothing). Returns: rows written, None when the DB is off.
New tables only (migration rule 1), created at the first use; marker popt_schema 'net_inventory' = '1'.
"""
import re
import time
from datetime import datetime, timezone

from cfg.logger_config import logger

NET_SCHEMA_VERSION = '1'
NET_CHUNK_VARS = 900            # bound values per statement (SQLite before 3.32: at most 999)
NET_IN_MAX = 500                # values per IN list
NET_PURGE_CHUNK = 1000          # rows per DELETE portion of the purge

_CALL = ('VARCHAR(12)', 'VARCHAR(12) CHARACTER SET ascii COLLATE ascii_bin')
_TS = ('INTEGER', 'BIGINT')
_INT = ('INTEGER', 'INT')
_SMALL = ('SMALLINT', 'SMALLINT')
_TINY = ('TINYINT', 'TINYINT')
_REAL = ('REAL', 'DOUBLE')


def _txt(n):
    return ('VARCHAR(%d)' % n, 'VARCHAR(%d)' % n)


# table -> (columns [(name, (sqlite type, mysql type), merge rule, default)], key columns, extra indexes)
# merge rules: 'key', 'min', 'max', 'add', 'set' (None keeps the old value)
NET_TABLES = {
    'net_station': ([
        ('callsign', _CALL, 'key', None), ('base_call', _CALL, 'set', None), ('typ', _txt(10), 'set', None),
        ('typ_src', _txt(3), 'set', None), ('typ_time', _TS, 'set', None), ('alias', _txt(10), 'set', None),
        ('alias_hidden', _TINY, 'set', 0), ('software', _txt(20), 'set', None), ('first_seen', _TS, 'min', None),
        ('last_seen', _TS, 'max', None), ('last_src', _txt(3), 'set', None), ('last_how', _txt(10), 'set', None),
        ('last_port', _SMALL, 'set', None), ('lat', _REAL, 'set', None), ('lon', _REAL, 'set', None),
        ('loc', _txt(8), 'set', None), ('pos_src', _txt(3), 'set', None), ('pos_time', _TS, 'set', None),
        ('mobile', _TINY, 'set', 0), ('seen_n', _INT, 'add', 0), ('pinned', _TINY, 'set', 0),
    ], ('callsign',), (('idx_netst_last', 'last_seen'), ('idx_netst_base', 'base_call'))),
    'net_seen_day': ([
        ('day', _txt(10), 'key', None), ('callsign', _CALL, 'key', None), ('src', _txt(3), 'key', None),
        ('port_id', _SMALL, 'key', None), ('n', _INT, 'add', 0), ('first_ts', _TS, 'min', None),
        ('last_ts', _TS, 'max', None), ('frames', _TS, 'add', None), ('bytes', _TS, 'add', None),
    ], ('day', 'callsign', 'src', 'port_id'), (('idx_netseen_call', 'callsign, day'),)),
    'net_link': ([
        ('a', _CALL, 'key', None), ('b', _CALL, 'key', None), ('kind', _txt(12), 'key', None),
        ('port_id', _SMALL, 'key', None), ('first_seen', _TS, 'min', None), ('last_seen', _TS, 'max', None),
        ('n', _INT, 'add', 0), ('quality', _SMALL, 'set', None), ('src', _txt(3), 'set', None),
    ], ('a', 'b', 'kind', 'port_id'), (('idx_netlink_b', 'b, kind'), ('idx_netlink_last', 'last_seen'))),
    'net_link_day': ([
        ('day', _txt(10), 'key', None), ('a', _CALL, 'key', None), ('b', _CALL, 'key', None),
        ('kind', _txt(12), 'key', None), ('n', _INT, 'add', 0), ('q_min', _SMALL, 'min', None),
        ('q_max', _SMALL, 'max', None), ('q_last', _SMALL, 'set', None), ('first_ts', _TS, 'min', None),
        ('last_ts', _TS, 'max', None),
    ], ('day', 'a', 'b', 'kind'), ()),
    'net_port': ([
        ('port_id', _SMALL, 'key', None), ('since', _TS, 'key', None), ('name', _txt(40), 'set', None),
        ('kind', _txt(12), 'set', None),
    ], ('port_id', 'since'), ()),
    'net_pos_hist': ([
        ('callsign', _CALL, 'key', None), ('ts', _TS, 'key', None), ('lat', _REAL, 'set', None),
        ('lon', _REAL, 'set', None), ('loc', _txt(8), 'set', None), ('src', _txt(3), 'set', None),
        ('accepted', _TINY, 'set', 1), ('mobile', _TINY, 'set', 0),
    ], ('callsign', 'ts'), ()),
    'net_event': ([
        ('ts', _TS, 'key', None), ('callsign', _CALL, 'key', None), ('kind', _txt(16), 'key', None),
        ('old', _txt(40), 'set', None), ('new', _txt(40), 'set', None), ('src', _txt(3), 'set', None),
    ], None, (('idx_netev_ts', 'ts'), ('idx_netev_call', 'callsign, ts'))),
    # T1 (PRIO 62/63, USERDB>DB-10): catalogue values are checked by the core, the DB only checks keys and lengths
    'net_node_profile': ([
        ('callsign', _CALL, 'key', None), ('profile_id', _txt(32), 'put', None), ('sw_family', _txt(12), 'put', None),
        ('sw_version', _txt(24), 'put', None), ('prompt_style', _txt(12), 'put', None),
        ('login_style', _txt(16), 'put', None), ('confirm_n', _SMALL, 'put', None), ('cand_key', _txt(64), 'put', None),
        ('cand_n', _SMALL, 'put', None), ('src', _txt(3), 'put', None), ('first_seen', _TS, 'min', None),
        ('last_seen', _TS, 'max', None),
    ], ('callsign',), (('idx_netprof_last', 'last_seen'),)),
}
NET_WRITE_ORDER = ('net_station', 'net_node_profile', 'net_seen_day', 'net_pos_hist', 'net_event', 'net_link', 'net_link_day')
NET_DAY_TABLES = ('net_seen_day', 'net_link_day')
# purge: table -> time column (epoch) or day column; net_station keeps pinned rows, net_node_profile the profiles
# of pinned stations
_PURGE_COL = {'net_event': 'ts', 'net_pos_hist': 'ts', 'net_seen_day': 'day', 'net_link_day': 'day',
              'net_link': 'last_seen', 'net_node_profile': 'last_seen', 'net_station': 'last_seen'}
_PURGE_ORDER = ('net_event', 'net_pos_hist', 'net_seen_day', 'net_link_day', 'net_link', 'net_node_profile',
                'net_station')
# tables whose cutoff may be a dict (R41 S5, USERDB>DB-18): net_seen_day per source {src: cutoff, '*': cutoff},
# net_pos_hist {'mobile': cutoff, '*': cutoff} ('*' = fixed positions); a plain epoch still means all rows
_PURGE_SPLIT = {'net_seen_day': 'src', 'net_pos_hist': 'mobile'}
NET_SEEN_CALL_DAYS = 400
_PURGE_KEEP = {'net_station': " AND COALESCE(pinned, 0) = 0",
               'net_node_profile': " AND callsign NOT IN (SELECT callsign FROM net_station WHERE COALESCE(pinned, 0) <> 0)"}


def _q(col: str) -> str:
    return f'`{col}`'


def _length(typ: str):
    if typ.startswith('VARCHAR('):
        return int(typ[8:typ.index(')')])
    return None


def net_table_ddl(table: str, mysql: bool) -> str:
    cols, key, indexes = NET_TABLES[table]
    lines = []
    if key is None:
        lines.append('`id` BIGINT NOT NULL AUTO_INCREMENT' if mysql else '`id` INTEGER PRIMARY KEY AUTOINCREMENT')
    for name, types, rule, default in cols:
        line = f"{_q(name)} {types[1] if mysql else types[0]}"
        if rule == 'key':
            line += ' NOT NULL'
        if default is not None:
            line += f' DEFAULT {default}'
        lines.append(line)
    if key is not None:
        lines.append('PRIMARY KEY (%s)' % ', '.join(_q(k) for k in key))
    elif mysql:
        lines.append('PRIMARY KEY (`id`)')
    if mysql:
        lines += [f"KEY {name} ({cols_})" for name, cols_ in indexes]
    tail = ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;' if mysql else ');'
    return f"CREATE TABLE IF NOT EXISTS {table} (\n" + ',\n'.join(lines) + '\n' + tail


def net_tables(mysql: bool) -> dict:
    """ table name -> CREATE TABLE for check_tables_exists('net_inventory'). """
    return {t: net_table_ddl(t, mysql) for t in NET_TABLES}


def net_group_indexes() -> tuple:
    """ GROUP_INDEXES entries: (table, name, sqlite ddl, None) - in MySQL the keys are part of CREATE TABLE. """
    return tuple((t, name, f"CREATE INDEX IF NOT EXISTS {name} ON {t}({cols});", None)
                 for t, (_c, _k, idx) in NET_TABLES.items() for name, cols in idx)


_DAY_RE = re.compile(r'\d{4}-\d{2}-\d{2}')     # fullmatch: no '\n' (R73)


def _day(epoch) -> str:
    return datetime.fromtimestamp(int(epoch), timezone.utc).strftime('%Y-%m-%d')


def _purge_parts(table: str, cutoff) -> list:
    """ [(condition, args)] for one table; a dict cutoff (only _PURGE_SPLIT tables) gives one part per key.
        ValueError for anything else, before the purge deletes anything. """
    col = _PURGE_COL[table]

    def limit(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"net_inventory_purge: cutoff of {table} must be an epoch, not {value!r}")
        return _day(value) if col == 'day' else int(value)

    keep = _PURGE_KEEP.get(table, '')
    if not isinstance(cutoff, dict):
        return [(f"{_q(col)} < %s" + keep, (limit(cutoff),))]
    split = _PURGE_SPLIT.get(table)
    if split is None:
        raise ValueError(f"net_inventory_purge: {table} takes no cutoff per {sorted(cutoff)}")
    parts = []
    if split == 'mobile':
        bad = set(cutoff) - {'mobile', '*'}
        if bad:
            raise ValueError(f"net_inventory_purge: net_pos_hist keys are 'mobile' and '*', not {sorted(bad)}")
        for key, test in (('mobile', '<> 0'), ('*', '= 0')):
            if key in cutoff:
                parts.append((f"{_q(col)} < %s AND COALESCE(`mobile`, 0) {test}" + keep, (limit(cutoff[key]),)))
        return parts
    named = []
    for key in sorted(k for k in cutoff if k != '*'):
        if not isinstance(key, str) or not 0 < len(key) <= 3:
            raise ValueError(f"net_inventory_purge: source {key!r} of {table} is no short name (1..3)")
        named.append(key)
        parts.append((f"{_q(col)} < %s AND `src` = %s" + keep, (limit(cutoff[key]), key)))
    if '*' in cutoff:
        if named:
            marks = ', '.join(['%s'] * len(named))
            parts.append((f"{_q(col)} < %s AND `src` NOT IN ({marks})" + keep, (limit(cutoff['*']),) + tuple(named)))
        else:
            parts.append((f"{_q(col)} < %s" + keep, (limit(cutoff['*']),)))
    return parts


class NetInventoryDBMixin:
    """ Methods of SQL_Database for the network inventory (uses _run/transaction of DBBase). """

    _net_ready = False
    _net_warned = None

    def _net_in_use(self) -> bool:
        """ The inventory was used on this DB (marker popt_schema 'net_inventory' set); creates nothing. """
        if self._net_ready:
            return True
        tables = {str(t).lower() for t in (self._call_backend(lambda db: db.get_all_tables()) or ())}
        if 'popt_schema' not in tables:
            return False
        return self.schema_marker_get('net_inventory') is not None

    def _net_tables(self) -> bool:
        if not self._net_ready:
            if self.db is None:
                return False
            self.check_tables_exists('net_inventory')
            if self.schema_marker_get('net_inventory') is None:
                self.schema_marker_set('net_inventory', NET_SCHEMA_VERSION)
            self._net_ready = True
        return self.db is not None

    # ------------------------------------------------------------------------------------------- writing
    def _net_clean(self, table: str, rows) -> list:
        """ Rows -> list of dicts with known columns only; seen_n_add -> seen_n; texts cut to the column length.
            ValueError if a key column is missing (before anything is written). """
        cols, key, _idx = NET_TABLES[table]
        spec = {name: (types[0], rule) for name, types, rule, _d in cols}
        keys = [c for c, _t, rule, _d in cols if rule == 'key']
        out = []
        for row in rows or ():
            row = dict(row)
            if table == 'net_station' and 'seen_n_add' in row:
                row['seen_n'] = row.pop('seen_n_add')
            clean = {}
            for k, v in row.items():
                if k not in spec:
                    self._net_warn_once(table, k)
                    continue
                if v is None and spec[k][1] not in ('key', 'put'):
                    continue            # None changes nothing: insert takes the default, update keeps the old value
                length = _length(spec[k][0])
                if length and v is not None:
                    v = str(v)
                    if len(v) > length:
                        if spec[k][1] == 'key':
                            raise ValueError(f"{table}.{k} longer than {length}: {v!r}")
                        v = v[:length]
                clean[k] = v
            missing = [k for k in keys if clean.get(k) is None]
            if missing:
                raise ValueError(f"{table}: key columns {missing} missing in {row!r}")
            out.append(clean)
        return out

    def _net_warn_once(self, table, key):
        if self._net_warned is None:
            self._net_warned = set()
        if (table, key) not in self._net_warned:
            self._net_warned.add((table, key))
            logger.warning(self._logTag + f"net inventory: unknown column {key!r} for {table} dropped")

    def _net_merge_expr(self, col: str, rule: str) -> str:
        new = f"VALUES({_q(col)})" if self.MYSQL else f"excluded.{_q(col)}"
        old = _q(col)
        lo, hi = ('LEAST', 'GREATEST') if self.MYSQL else ('MIN', 'MAX')
        if rule == 'min':
            return f"{lo}(COALESCE({new}, {old}), COALESCE({old}, {new}))"
        if rule == 'max':
            return f"{hi}(COALESCE({new}, {old}), COALESCE({old}, {new}))"
        if rule == 'add':
            return f"CASE WHEN {new} IS NULL THEN {old} ELSE COALESCE({old}, 0) + {new} END"
        if rule == 'put':
            return new
        return f"COALESCE({new}, {old})"

    def _net_put(self, table: str, rows: list) -> int:
        """ Upsert (or plain INSERT for net_event) of clean rows; rows with the same columns share a statement. """
        cols, key, _idx = NET_TABLES[table]
        rules = {name: rule for name, _t, rule, _d in cols}
        groups = {}
        for row in rows:
            groups.setdefault(tuple(sorted(row)), []).append(row)
        for names, group in groups.items():
            per = max(1, NET_CHUNK_VARS // len(names))
            head = f"INSERT INTO {table} ({', '.join(_q(n) for n in names)}) VALUES "
            upd = [n for n in names if rules[n] != 'key']
            if key is None:
                tail = ';'
            elif not upd:
                head = f"{self._insert_ignore()} {table} ({', '.join(_q(n) for n in names)}) VALUES "
                tail = ';'
            elif self.MYSQL:
                tail = ' ON DUPLICATE KEY UPDATE ' + ', '.join(
                    f"{_q(n)} = {self._net_merge_expr(n, rules[n])}" for n in upd) + ';'
            else:
                tail = (f" ON CONFLICT({', '.join(_q(k) for k in key)}) DO UPDATE SET " +
                        ', '.join(f"{_q(n)} = {self._net_merge_expr(n, rules[n])}" for n in upd) + ';')
            one = '(' + ', '.join(['%s'] * len(names)) + ')'
            for i in range(0, len(group), per):
                part = group[i:i + per]
                data = tuple(r[n] for r in part for n in names)
                self._run(head + ', '.join([one] * len(part)) + tail, data, commit=True)
        return len(rows)

    def net_inventory_write(self, tables: dict):
        """ ONE transaction over several tables: {'net_station': rows, 'net_seen_day': rows, 'net_pos_hist': rows,
            'net_event': rows, 'net_link': rows, 'net_link_day': rows,
            'net_node_profile': rows} (every key optional). All or nothing.
            Returns the number of rows written, None if the DB is off. Unknown table: ValueError. """
        unknown = set(tables or {}) - set(NET_WRITE_ORDER)
        if unknown:
            raise ValueError(f"net_inventory_write: unknown tables {sorted(unknown)}")
        clean = {t: self._net_clean(t, tables[t]) for t in NET_WRITE_ORDER if (tables or {}).get(t)}
        if not self._net_tables():
            return None
        written = 0
        with self.transaction():
            for t in NET_WRITE_ORDER:
                if clean.get(t):
                    written += self._net_put(t, clean[t])
        return None if self.db is None else written

    def net_station_upsert(self, rows):
        return self.net_inventory_write({'net_station': rows})

    def net_seen_day_add(self, rows):
        return self.net_inventory_write({'net_seen_day': rows})

    def net_link_upsert(self, rows):
        return self.net_inventory_write({'net_link': rows})

    def net_link_day_add(self, rows):
        return self.net_inventory_write({'net_link_day': rows})

    def net_pos_hist_add(self, rows):
        return self.net_inventory_write({'net_pos_hist': rows})

    def net_event_add(self, rows):
        return self.net_inventory_write({'net_event': rows})

    def net_node_profile_upsert(self, rows):
        return self.net_inventory_write({'net_node_profile': rows})

    def net_port_sync(self, ports, now=None):
        """ ports: {port_id: name} or {port_id: (name, kind)}. A new net_port row only when the name (or kind) of
            an id changed. Returns the number of new rows, None if the DB is off. """
        if not self._net_tables():
            return None
        now = int(time.time() if now is None else now)
        added = 0
        with self.transaction():
            for pid, val in sorted((ports or {}).items()):
                name, kind = (val if isinstance(val, (tuple, list)) else (val, None))[:2]
                name = None if name is None else str(name)[:40]
                kind = None if kind is None else str(kind)[:12]
                last = self._run("SELECT name, kind FROM net_port WHERE port_id = %s ORDER BY since DESC LIMIT 1;",
                                 (int(pid),))
                if last and tuple(last[0]) == (name, kind):
                    continue
                self._run(f"{self._insert_ignore()} net_port (port_id, since, name, kind) VALUES (%s, %s, %s, %s);",
                          (int(pid), now, name, kind), commit=True)
                added += 1
        return None if self.db is None else added

    # ------------------------------------------------------------------------------------------- reading
    def _net_rows(self, table: str, query: str, data=()) -> list:
        cols = self._net_cols(table)
        ret = self._run(query, tuple(data)) or []
        return [dict(zip(cols, r)) for r in ret]

    @staticmethod
    def _net_cols(table: str) -> list:
        cols, key, _idx = NET_TABLES[table]
        return (['id'] if key is None else []) + [c for c, _t, _r, _d in cols]

    def _net_select(self, table: str) -> str:
        return f"SELECT {', '.join(_q(c) for c in self._net_cols(table))} FROM {table}"

    def net_station_get(self, callsigns) -> dict:
        """ {callsign: row} of the known ones; {} if the DB is off. """
        return self._net_get_by_call('net_station', callsigns)

    def net_node_profile_get(self, callsigns) -> dict:
        """ T1: {callsign: profile row} of the known ones; {} if the DB is off. """
        return self._net_get_by_call('net_node_profile', callsigns)

    def _net_get_by_call(self, table: str, callsigns) -> dict:
        calls = list(dict.fromkeys(str(c) for c in (callsigns or ()) if c))
        if not calls or not self._net_tables():
            return {}
        out = {}
        for i in range(0, len(calls), NET_IN_MAX):
            part = calls[i:i + NET_IN_MAX]
            for row in self._net_rows(table, self._net_select(table) +
                                      f" WHERE callsign IN ({', '.join(['%s'] * len(part))});", part):
                out[row['callsign']] = row
        return out

    def net_station_info(self, callsign, days=7, now=None) -> dict:
        """ Row of net_station plus 'days': net_seen_day rows of the last `days` UTC days (newest first).
            None if unknown or the DB is off. Distance and visibility (hidden alias) are up to the caller. """
        rows = self.net_station_get([callsign])
        row = rows.get(str(callsign))
        if row is None:
            return None
        since = _day((time.time() if now is None else now) - (max(1, int(days)) - 1) * 86400)
        row['days'] = self._net_rows('net_seen_day', self._net_select('net_seen_day') +
                                     " WHERE callsign = %s AND day >= %s ORDER BY day DESC, src, port_id;",
                                     (str(callsign), since))
        return row

    def net_stations(self, typ=None, src=None, since=None, bbox=None, limit=500) -> list:
        """ Stations for table/map, newest last_seen first. src = source of the last sighting (last_src);
            bbox = (lat_min, lon_min, lat_max, lon_max). [] if the DB is off. """
        if not self._net_tables():
            return []
        where, data = [], []
        if typ is not None:
            where.append('typ = %s')
            data.append(str(typ))
        if src is not None:
            where.append('last_src = %s')
            data.append(str(src))
        if since is not None:
            where.append('last_seen >= %s')
            data.append(int(since))
        if bbox is not None:
            lat0, lon0, lat1, lon1 = (float(v) for v in bbox)
            where.append('lat BETWEEN %s AND %s AND lon BETWEEN %s AND %s')
            data += [lat0, lat1, lon0, lon1]
        query = self._net_select('net_station') + (' WHERE ' + ' AND '.join(where) if where else '')
        query += ' ORDER BY last_seen DESC, callsign LIMIT %s;'
        return self._net_rows('net_station', query, data + [max(0, int(limit))])

    def net_links(self, kinds=None, since=None, call=None, limit=5000) -> list:
        """ Edges; kinds = iterable of kinds (None = all), call = only edges of this station (a or b). """
        if not self._net_tables():
            return []
        where, data = [], []
        if kinds is not None:
            kinds = [str(k) for k in kinds]
            if not kinds:
                return []
            where.append(f"kind IN ({', '.join(['%s'] * len(kinds))})")
            data += kinds
        if since is not None:
            where.append('last_seen >= %s')
            data.append(int(since))
        if call is not None:
            where.append('(a = %s OR b = %s)')
            data += [str(call), str(call)]
        query = self._net_select('net_link') + (' WHERE ' + ' AND '.join(where) if where else '')
        query += ' ORDER BY last_seen DESC, a, b LIMIT %s;'
        return self._net_rows('net_link', query, data + [max(0, int(limit))])

    def net_summary(self) -> dict:
        """ Counts for diagnosis: stations (all, per typ, per last_src), edges per kind, rows of the other
            tables, newest last_seen. {} if the DB is off. """
        if not self._net_tables():
            return {}

        def pairs(query):
            return {('' if k is None else k): int(n) for k, n in (self._run(query) or [])}

        out = {'by_typ': pairs("SELECT typ, COUNT(*) FROM net_station GROUP BY typ;"),
               'by_src': pairs("SELECT last_src, COUNT(*) FROM net_station GROUP BY last_src;"),
               'links_by_kind': pairs("SELECT kind, COUNT(*) FROM net_link GROUP BY kind;")}
        out['stations'] = sum(out['by_typ'].values())
        out['links'] = sum(out['links_by_kind'].values())
        for t in ('net_seen_day', 'net_link_day', 'net_pos_hist', 'net_event', 'net_port', 'net_node_profile'):
            ret = self._run(f"SELECT COUNT(*) FROM {t};")
            out['rows_' + t] = int(ret[0][0]) if ret else 0
        ret = self._run("SELECT MAX(last_seen) FROM net_station;")
        out['last_seen'] = ret[0][0] if ret else None
        return out

    # ------------------------------------------------------------------------------------------- purge
    def net_inventory_purge(self, cutoffs: dict, should_stop=None, chunk=NET_PURGE_CHUNK, pause=0.05) -> dict:
        """ Night job: deletes rows older than cutoffs[table] (epoch; day tables by UTC day) in portions of
            `chunk` rows, each portion its own transaction; should_stop() is checked between portions.
            net_station keeps pinned rows. Dependent tables first. Returns {table: rows deleted}, None if off;
            {} without creating anything if the inventory was never used on this DB (CORE>DB-5: the night job runs
            also with the inventory switched off).
            R41 S5: net_seen_day may take {src: cutoff, '*': cutoff} (a source without its own key and without '*'
            is kept), net_pos_hist {'mobile': cutoff, '*': cutoff} ('*' = fixed). ValueError for a bad cutoff, before
            anything is deleted.
            Compaction to months comes with the night job (round 3). """
        unknown = set(cutoffs or {}) - set(_PURGE_COL)
        if unknown:
            raise ValueError(f"net_inventory_purge: unknown tables {sorted(unknown)}")
        parts = [(t, part) for t in _PURGE_ORDER if t in (cutoffs or {}) for part in _purge_parts(t, cutoffs[t])]
        if self.db is None:
            return None
        if not self._net_in_use():
            return {}               # inventory never used: nothing to delete, and no empty tables created at night
        if not self._net_tables():
            return None
        out = {}
        for t, (cond, args) in parts:
            if self.MYSQL:
                query = f"DELETE FROM {t} WHERE {cond} LIMIT %s;"
            else:
                query = f"DELETE FROM {t} WHERE rowid IN (SELECT rowid FROM {t} WHERE {cond} LIMIT %s);"
            ret = self._run(f"SELECT COUNT(*) FROM {t} WHERE {cond};", args)
            if ret is None:
                return None
            left = int(ret[0][0] or 0) if ret else 0     # the cutoff is fixed: no new rows match meanwhile
            out.setdefault(t, 0)
            while left > 0:
                if should_stop is not None and should_stop():
                    return out
                self._run(query, args + (int(chunk),), commit=True)
                if self.db is None:
                    return None
                done = min(left, int(chunk))
                out[t] += done
                left -= done
                if left > 0:
                    self._pace(should_stop)     # R44: the WAL is copied back before the next portion
                    if pause:
                        time.sleep(pause)
        return out

    def net_seen_call(self, call, since=None, base=False, now=None) -> list:
        """ Sightings of one call per (day, src, port_id): dicts with day, callsign, src, port_id, n, first_ts,
            last_ts, frames, bytes; ordered by day, src, port_id, callsign. base=True: the base call with every SSID
            (MD1ABC, MD1ABC-1 ...; a range on idx_netseen_call). since: UTC day 'YYYY-MM-DD' or epoch; without it the
            last NET_SEEN_CALL_DAYS days. Summing per day and source is up to the core (S5, DB>USERDB-8).
            [] if the DB is off or the inventory was never used (nothing is created). ValueError for a bad since. """
        call = str(call or '').strip().upper()
        if base:
            call = call.split('-')[0]
        if since is None:
            since = _day((time.time() if now is None else now) - (NET_SEEN_CALL_DAYS - 1) * 86400)
        elif isinstance(since, str):
            if not _DAY_RE.fullmatch(since):
                raise ValueError(f"net_seen_call: since {since!r} is no day YYYY-MM-DD")
        elif isinstance(since, bool) or not isinstance(since, (int, float)):
            raise ValueError(f"net_seen_call: since {since!r} is no day or epoch")
        else:
            since = _day(since)
        if not call or self.db is None or not self._net_in_use() or not self._net_tables():
            return []
        if base:
            where, args = "(callsign = %s OR (callsign >= %s AND callsign < %s))", (call, call + '-', call + '.')
        else:
            where, args = "callsign = %s", (call,)
        return self._net_rows('net_seen_day', self._net_select('net_seen_day') +
                              f" WHERE {where} AND day >= %s ORDER BY day, src, port_id, callsign;",
                              args + (since,))
