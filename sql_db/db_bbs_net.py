"""
BBS network data for the partner proposals (PRIO 58c; DEV-BBS SKIZZE_PRIO58_AUTO_MODUS section 5, interface
BBS>DB-12/-13, DB>BBS-11/-12; DB part DEV-DB). The BBS reads what arrives anyway (R: lines, beacons, forward)
and keeps the day in memory; it writes the state of the day every 10 minutes (upsert replaces the values).

  bbs_net_node        one row per box: H address, first/last seen, origin of the entry     PK callsign
  bbs_net_edge_day    per day and edge src_call -> dst_call from the R: lines              PK (day, src_call, dst_call)
  bbs_net_origin_day  per day, origin box and our partner the mail came from               PK (day, origin_call, via_call)
  bbs_net_hint        state of the proposals                                                PK (kind, subject)

Times are UTC text 'YYYY-MM-DD HH:MM:SS', days 'YYYY-MM-DD'. Calls are upper case without SSID (at most 9).
New tables only (migration rule 1): group 'bbs_net', created at the first use; older PoPT versions ignore them.
bbs_in_paths_page() only reads pms_in_msg (old mails, page by page). Errors: None/[]/False when the DB is off,
ValueError for a missing or too long key, sql_Error classes on SQL errors.
"""
import time
from datetime import datetime, timezone

NET_CALL_MAX = 9
NET_TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
NET_PRUNE_CHUNK = 1000
NET_PAGE_MAX = 5000
_CHUNK_VARS = 900               # bound values per statement (SQLite before 3.32: at most 999)

_CALL = ('VARCHAR(9)', 'VARCHAR(9) CHARACTER SET ascii COLLATE ascii_bin')


def _t(n):
    return ('VARCHAR(%d)' % n, 'VARCHAR(%d)' % n)


_INT = ('INTEGER', 'INT')
_SMALL = ('SMALLINT', 'SMALLINT')

# table -> (columns [(name, types, is_key)], extra indexes)
BBS_NET_TABLES = {
    'bbs_net_node': ([('callsign', _CALL, True), ('address', _t(60), False), ('first_seen', _t(19), False),
                      ('last_seen', _t(19), False), ('src', _t(8), False)], ()),
    'bbs_net_edge_day': ([('day', _t(10), True), ('src_call', _CALL, True), ('dst_call', _CALL, True),
                          ('n', _INT, False), ('n_pn', _INT, False), ('n_bl', _INT, False), ('med_s', _INT, False),
                          ('max_s', _INT, False)],
                         (('idx_bbsnet_edge_dst', 'dst_call, day'), ('idx_bbsnet_edge_src', 'src_call, day'))),
    'bbs_net_origin_day': ([('day', _t(10), True), ('origin_call', _CALL, True), ('via_call', _CALL, True),
                            ('n', _INT, False), ('med_hops', _SMALL, False), ('med_s', _INT, False),
                            ('max_s', _INT, False)], (('idx_bbsnet_origin', 'origin_call, day'),)),
    'bbs_net_hint': ([('kind', _t(12), True), ('subject', _t(30), True), ('state', _t(10), False),
                      ('until_ts', _t(19), False), ('first_seen', _t(19), False), ('last_text', _t(200), False)], ()),
}
_DAY_TABLES = ('bbs_net_edge_day', 'bbs_net_origin_day')
_CALL_COLS = ('callsign', 'src_call', 'dst_call', 'origin_call', 'via_call')


def _q(col):
    return f'`{col}`'


def _len(types) -> int:
    return int(types[0][8:-1])


def bbs_net_table_ddl(table: str, mysql: bool) -> str:
    cols, indexes = BBS_NET_TABLES[table]
    lines = [f"{_q(n)} {types[1] if mysql else types[0]}" + (' NOT NULL' if key else '') for n, types, key in cols]
    lines.append('PRIMARY KEY (%s)' % ', '.join(_q(n) for n, _t_, key in cols if key))
    if mysql:
        lines += [f"KEY {name} ({c})" for name, c in indexes]
    tail = ') ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;' if mysql else ');'
    return f"CREATE TABLE IF NOT EXISTS {table} (\n" + ',\n'.join(lines) + '\n' + tail


def bbs_net_tables(mysql: bool) -> dict:
    """ table name -> CREATE TABLE for check_tables_exists('bbs_net'). """
    return {t: bbs_net_table_ddl(t, mysql) for t in BBS_NET_TABLES}


def bbs_net_group_indexes() -> tuple:
    """ GROUP_INDEXES entries (SQLite only; in MySQL the keys are part of CREATE TABLE). """
    return tuple((t, name, f"CREATE INDEX IF NOT EXISTS {name} ON {t}({c});", None)
                 for t, (_cols, idx) in BBS_NET_TABLES.items() for name, c in idx)


def _now() -> str:
    return datetime.now(timezone.utc).strftime(NET_TIME_FORMAT)


def _day(day) -> str:
    text = str(day or '')[:10]
    if len(text) != 10:
        raise ValueError(f"BBS net: day 'YYYY-MM-DD' expected: {day!r}")
    return text


class BbsNetDBMixin:
    """ Methods of SQL_Database for the bbs_net_* tables (uses _run/transaction of DBBase). """

    _bbs_net_ready = False

    def _bbs_net(self) -> bool:
        if not self._bbs_net_ready:
            if self.db is None:
                return False
            self.check_tables_exists('bbs_net')
            self._bbs_net_ready = True
        return self.db is not None

    @staticmethod
    def _bbs_net_row(table: str, row) -> tuple:
        """ dict -> values in column order; calls upper case, texts cut; ValueError for a missing/too long key. """
        cols, _idx = BBS_NET_TABLES[table]
        out = []
        for name, types, key in cols:
            v = row.get(name)
            if v is not None and types[0].startswith('VARCHAR'):
                v = str(v).strip()
                if name in _CALL_COLS:
                    v = v.upper()
                if name == 'day':
                    v = _day(v)
                if len(v) > _len(types):
                    if key:
                        raise ValueError(f"{table}.{name} longer than {_len(types)}: {v!r}")
                    v = v[:_len(types)]
            if key and not v and v != 0:
                raise ValueError(f"{table}: key {name} missing in {row!r}")
            out.append(v)
        return tuple(out)

    def _bbs_net_replace(self, table: str, rows) -> int:
        """ Upsert that replaces every non-key column (the BBS writes the state of the day). One transaction. """
        cols, _idx = BBS_NET_TABLES[table]
        values = [self._bbs_net_row(table, r) for r in rows or ()]
        if not values:
            return 0
        if not self._bbs_net():
            return None
        names = [n for n, _t_, _k in cols]
        keys = [n for n, _t_, k in cols if k]
        other = [n for n, _t_, k in cols if not k]
        if self.MYSQL:
            tail = ' ON DUPLICATE KEY UPDATE ' + ', '.join(f"{_q(n)} = VALUES({_q(n)})" for n in other) + ';'
        else:
            tail = (f" ON CONFLICT({', '.join(_q(k) for k in keys)}) DO UPDATE SET " +
                    ', '.join(f"{_q(n)} = excluded.{_q(n)}" for n in other) + ';')
        head = f"INSERT INTO {table} ({', '.join(_q(n) for n in names)}) VALUES "
        one = '(' + ', '.join(['%s'] * len(names)) + ')'
        per = max(1, _CHUNK_VARS // len(names))
        with self.transaction():
            for i in range(0, len(values), per):
                part = values[i:i + per]
                self._run(head + ', '.join([one] * len(part)) + tail, tuple(v for r in part for v in r),
                          commit=True)
        return None if self.db is None else len(values)

    def _bbs_net_list(self, table: str, where: str = '', data=(), order: str = '') -> list:
        if not self._bbs_net():
            return []
        names = [n for n, _t_, _k in BBS_NET_TABLES[table][0]]
        query = f"SELECT {', '.join(_q(n) for n in names)} FROM {table}" + where + order + ';'
        return [dict(zip(names, r)) for r in (self._run(query, tuple(data)) or [])]

    # ----------------------------------------------------------------------------------------------- boxes
    def bbs_net_node_upsert(self, callsign, address=None, src=None, now=None) -> bool:
        """ first_seen stays, last_seen/src are set, address=None keeps the old address. False if the DB is off. """
        now = now or _now()
        vals = self._bbs_net_row('bbs_net_node', {'callsign': callsign, 'address': address, 'first_seen': now,
                                                  'last_seen': now, 'src': src})
        if not self._bbs_net():
            return False
        if self.MYSQL:
            tail = (" ON DUPLICATE KEY UPDATE `address` = COALESCE(VALUES(`address`), `address`), "
                    "`last_seen` = VALUES(`last_seen`), `src` = COALESCE(VALUES(`src`), `src`);")
        else:
            tail = (" ON CONFLICT(`callsign`) DO UPDATE SET `address` = COALESCE(excluded.`address`, `address`), "
                    "`last_seen` = excluded.`last_seen`, `src` = COALESCE(excluded.`src`, `src`);")
        self._run("INSERT INTO bbs_net_node (`callsign`, `address`, `first_seen`, `last_seen`, `src`) "
                  "VALUES (%s, %s, %s, %s, %s)" + tail, vals, commit=True)
        return self.db is not None

    def bbs_net_nodes(self) -> list:
        return self._bbs_net_list('bbs_net_node', order=' ORDER BY callsign')

    # ----------------------------------------------------------------------------------------------- days
    def bbs_net_edges_upsert(self, rows) -> int:
        """ rows: dicts day, src_call, dst_call, n, n_pn, n_bl, med_s, max_s. Replaces the values. """
        return self._bbs_net_replace('bbs_net_edge_day', rows)

    def bbs_net_edges_since(self, day) -> list:
        return self._bbs_net_list('bbs_net_edge_day', ' WHERE day >= %s', (_day(day),),
                                  ' ORDER BY day, src_call, dst_call')

    def bbs_net_origins_upsert(self, rows) -> int:
        """ rows: dicts day, origin_call, via_call, n, med_hops, med_s, max_s. Replaces the values. """
        return self._bbs_net_replace('bbs_net_origin_day', rows)

    def bbs_net_origins_since(self, day) -> list:
        return self._bbs_net_list('bbs_net_origin_day', ' WHERE day >= %s', (_day(day),),
                                  ' ORDER BY day, origin_call, via_call')

    # ----------------------------------------------------------------------------------------------- proposals
    def bbs_net_hint_get(self, kind, subject):
        rows = self._bbs_net_list('bbs_net_hint', ' WHERE kind = %s AND subject = %s', (str(kind), str(subject)))
        return rows[0] if rows else None

    def bbs_net_hint_set(self, kind, subject, state, until_ts=None, text=None, now=None) -> bool:
        """ first_seen stays; state, until_ts ('' = NULL) and last_text are set. False if the DB is off. """
        vals = self._bbs_net_row('bbs_net_hint', {'kind': kind, 'subject': subject, 'state': state,
                                                  'until_ts': until_ts or None, 'first_seen': now or _now(),
                                                  'last_text': text})
        if not self._bbs_net():
            return False
        upd = ('state', 'until_ts', 'last_text')
        if self.MYSQL:
            tail = ' ON DUPLICATE KEY UPDATE ' + ', '.join(f"{_q(n)} = VALUES({_q(n)})" for n in upd) + ';'
        else:
            tail = (' ON CONFLICT(`kind`, `subject`) DO UPDATE SET ' +
                    ', '.join(f"{_q(n)} = excluded.{_q(n)}" for n in upd) + ';')
        self._run("INSERT INTO bbs_net_hint (`kind`, `subject`, `state`, `until_ts`, `first_seen`, `last_text`) "
                  "VALUES (%s, %s, %s, %s, %s, %s)" + tail, vals, commit=True)
        return self.db is not None

    def bbs_net_hints(self) -> list:
        return self._bbs_net_list('bbs_net_hint', order=' ORDER BY kind, subject')

    # ----------------------------------------------------------------------------------------------- upkeep
    def bbs_net_prune(self, before_day, should_stop=None, chunk=NET_PRUNE_CHUNK, pause=0.05) -> dict:
        """ Deletes day rows older than before_day from bbs_net_edge_day and bbs_net_origin_day in portions,
            each its own transaction; should_stop() between portions. {table: rows deleted}, None if off. """
        before = _day(before_day)
        if not self._bbs_net():
            return None
        out = {}
        for t in _DAY_TABLES:
            ret = self._run(f"SELECT COUNT(*) FROM {t} WHERE day < %s;", (before,))
            if ret is None:
                return None
            left = int(ret[0][0] or 0) if ret else 0
            out[t] = 0
            if self.MYSQL:
                query = f"DELETE FROM {t} WHERE day < %s LIMIT %s;"
            else:
                query = f"DELETE FROM {t} WHERE rowid IN (SELECT rowid FROM {t} WHERE day < %s LIMIT %s);"
            while left > 0:
                if should_stop is not None and should_stop():
                    return out
                self._run(query, (before, int(chunk)), commit=True)
                if self.db is None:
                    return None
                done = min(left, int(chunk))
                out[t] += done
                left -= done
                if left > 0 and pause:
                    time.sleep(pause)
        return out

    def bbs_in_paths_page(self, after_msgid=0, limit=500) -> list:
        """ Old received mails page by page: [(MSGID, path, rx_time, typ)] with MSGID > after_msgid, ascending.
            Pass the last MSGID back in; [] = done (or DB off). Read only. """
        if self.db is None:
            return []
        limit = max(1, min(int(limit), NET_PAGE_MAX))
        ret = self._run("SELECT MSGID, path, rx_time, typ FROM pms_in_msg WHERE MSGID > %s ORDER BY MSGID LIMIT %s;",
                        (int(after_msgid), limit))
        return [tuple(r) for r in ret or []]
