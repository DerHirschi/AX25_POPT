"""
Statistics tables for the compaction S2b (DEV-Statistik, BERICHT_STATISTIK_ANALYSE §4.2/4.3; DB part DEV-DB).

Which rows are compacted when (ages, order, the duplicate rule) is DEV-Statistik's business
(core/statistics/compactor.py); this module only offers the tables and the statements, each portion in ONE
transaction, bound values only (B-0047), the same on SQLite and MySQL.

Tables (created with the group 'port_stat'; older PoPT versions ignore them):
  PortStatHour / PortStatDay  one row per (port_id, hour/day): the sums of PortStatistic, `minutes` (minutes with
                              data), max_N_pack / max_DATA_W_HEADER (peak minute). PRIMARY KEY (port_id, time).
  PortStatTx                  S2c (KOORDINATION>DB-20, decision B): TX of a minute, one row per (port_id, time),
                              tx_bytes / tx_frames. PortStatistic is a table of 2.127.11 and keeps its columns
                              (migration rule 1); its minute rows and these are summed separately.
                              PortStatHour / PortStatDay carry tx_bytes / tx_frames as columns (added by
                              stat_migrate_columns to tables of older states).
  StatUptime                  one row per PoPT run: start, last_seen (updated every minute).
  StatStationDay              frames/bytes per (day, port_id, call), first/last heard.
  popt_schema                 markers and progress (name -> value), e.g. 'stat_migration' (any group creates it).

Times are local time text 'YYYY-MM-DD HH:MM:SS' like PortStatistic.time; an hour row has time 'YYYY-MM-DD HH:00:00',
a day row 'YYYY-MM-DD 00:00:00'. Text order is time order.

Roll-up (stat_roll_up): INSERT ... SELECT ... GROUP BY into the next level, adding to a row that is already there
(upsert), then DELETE of the source rows - in one transaction, so a crash or stop leaves either both or none.
`minutes` counts distinct minutes: a minute stored in two partial rows (autosave, F1) is one minute.
Upsert needs SQLite >= 3.24 (ON CONFLICT DO UPDATE); MySQL/MariaDB use ON DUPLICATE KEY UPDATE with VALUES().
"""
from datetime import datetime

from cfg.constant import MAX_PORTS, SQL_TIME_FORMAT

# Sum columns of PortStatistic (same names in the hour and day tables). S2c adds its columns here and to the tables.
STAT_SUM_COLS = (
    'N_pack', 'I', 'SABM', 'DM', 'DISC', 'REJ', 'SREJ', 'RR', 'RNR', 'UA', 'UI', 'FRMR',
    'n_I', 'n_SABM', 'n_DM', 'n_DISC', 'n_REJ', 'n_SREJ', 'n_RR', 'n_RNR', 'n_UA', 'n_UI', 'n_FRMR',
    'DATA_W_HEADER', 'DATA',
)
# (column in hour/day, column in PortStatistic): the peak minute
STAT_MAX_COLS = (('max_N_pack', 'N_pack'), ('max_DATA_W_HEADER', 'DATA_W_HEADER'))
# S2c: TX sums, minutes in PortStatTx, hours and days as columns of the level tables (at the end)
STAT_TX_COLS = ('tx_bytes', 'tx_frames')
STAT_TX_TABLE = 'PortStatTx'
# Columns of the hour and day tables, in table order (stat_rows returns dicts with these keys)
STAT_LEVEL_COLS = ('time', 'port_id', 'minutes') + STAT_SUM_COLS + tuple(c for c, _ in STAT_MAX_COLS) + STAT_TX_COLS

STAT_LEVEL_TABLES = {'minute': 'PortStatistic', 'hour': 'PortStatHour', 'day': 'PortStatDay'}
# roll-up: level -> (source table, length of the time prefix kept, suffix)
_ROLL_UP = {
    'hour': ('PortStatistic', 13, ':00:00'),
    'day': ('PortStatHour', 10, ' 00:00:00'),
}
STAT_DELETE_BATCH = 500             # IDs per DELETE statement (duplicates)


def stat_time(value) -> str:
    """ datetime or text -> 'YYYY-MM-DD HH:MM:SS' as stored in the statistics tables. """
    if isinstance(value, datetime):
        return value.strftime(SQL_TIME_FORMAT)
    return str(value)[:19]


def _q(col: str) -> str:
    return f"`{col}`"


def _level_ddl(table: str, mysql: bool) -> str:
    big = "BIGINT NOT NULL DEFAULT 0"
    cols = ["`time` varchar(19) NOT NULL", "`port_id` int NOT NULL", "`minutes` int NOT NULL DEFAULT 0"]
    cols += [f"{_q(c)} {big}" for c in STAT_SUM_COLS]
    cols += [f"{_q(c)} {big}" for c, _ in STAT_MAX_COLS]
    cols += [f"{_q(c)} {big}" for c in STAT_TX_COLS]
    cols.append("PRIMARY KEY (port_id, time)")
    return f"CREATE TABLE IF NOT EXISTS {table} (\n\t" + ",\n\t".join(cols) + "\n);"


_TX_DDL = ("CREATE TABLE IF NOT EXISTS PortStatTx (\n"
           "\t`time` varchar(19) NOT NULL,\n"
           "\t`port_id` int NOT NULL,\n"
           "\t`tx_bytes` BIGINT NOT NULL DEFAULT 0,\n"
           "\t`tx_frames` BIGINT NOT NULL DEFAULT 0,\n"
           "\tPRIMARY KEY (port_id, time)\n"
           ");")


def _uptime_ddl(mysql: bool) -> str:
    id_col = "`ID` int NOT NULL AUTO_INCREMENT" if mysql else "`ID` INTEGER PRIMARY KEY AUTOINCREMENT"
    tail = ",\n\tPRIMARY KEY (ID)" if mysql else ""
    return ("CREATE TABLE IF NOT EXISTS StatUptime (\n"
            f"\t{id_col},\n"
            "\t`start` varchar(19) NOT NULL,\n"
            f"\t`last_seen` varchar(19) NOT NULL{tail}\n);")


_STATION_DDL = ("CREATE TABLE IF NOT EXISTS StatStationDay (\n"
                "\t`day` varchar(10) NOT NULL,\n"
                "\t`port_id` int NOT NULL,\n"
                "\t`call` varchar(15) NOT NULL,\n"
                "\t`frames` BIGINT NOT NULL DEFAULT 0,\n"
                "\t`bytes` BIGINT NOT NULL DEFAULT 0,\n"
                "\t`first` varchar(19) NOT NULL,\n"
                "\t`last` varchar(19) NOT NULL,\n"
                "\tPRIMARY KEY (day, port_id, `call`)\n"
                ");")

SCHEMA_TABLE_DDL = ("CREATE TABLE IF NOT EXISTS popt_schema (\n"
                    "\t`name` varchar(40) NOT NULL,\n"
                    "\t`value` varchar(200) NOT NULL,\n"
                    "\t`updated` varchar(19) NOT NULL,\n"
                    "\tPRIMARY KEY (name)\n"
                    ");")


def stat_tables(mysql: bool) -> dict:
    """ table name -> CREATE TABLE for check_tables_exists('port_stat'). """
    return {
        'PortStatHour': _level_ddl('PortStatHour', mysql),
        'PortStatDay': _level_ddl('PortStatDay', mysql),
        STAT_TX_TABLE: _TX_DDL,
        'StatUptime': _uptime_ddl(mysql),
        'StatStationDay': _STATION_DDL,
    }


SCHEMA_TABLES = {'popt_schema': SCHEMA_TABLE_DDL}


def _ports_and_range(since, until) -> tuple:
    """ "port_id IN (...) AND time >= %s AND time < %s" and its values: with the port list the (port_id, time) key
    serves the time range (a time range alone reads the whole table: 270 ms instead of a few ms per day). """
    marks = '(' + ','.join(['%s'] * MAX_PORTS) + ')'
    return (f"port_id IN {marks} AND time >= %s AND time < %s",
            tuple(range(MAX_PORTS)) + (stat_time(since), stat_time(until)))


class StatisticDBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _insert, transaction, _in_list). Reads/writes from the core thread. """

    ############################################
    # Markers / progress (popt_schema)
    def schema_marker_get(self, name: str, default=None):
        """ Stored text of the marker, default if it is not set or the DB is off. """
        ret = self._run("SELECT value FROM popt_schema WHERE name = %s;", (str(name),))
        return ret[0][0] if ret else default

    def schema_marker_set(self, name: str, value, now=None):
        """ Sets the marker (text, max. 200 characters). False if the DB is off. """
        data = (str(name), str(value)[:200], stat_time(now or datetime.now()))
        if self.MYSQL:
            query = ("INSERT INTO popt_schema (name, value, updated) VALUES (%s, %s, %s) "
                     "ON DUPLICATE KEY UPDATE value = VALUES(value), updated = VALUES(updated);")
        else:
            query = ("INSERT INTO popt_schema (name, value, updated) VALUES (%s, %s, %s) "
                     "ON CONFLICT(name) DO UPDATE SET value = excluded.value, updated = excluded.updated;")
        return self._run(query, data, commit=True) is not None

    ############################################
    # Port statistics: compaction
    def _time_prefix(self, length: int, suffix: str) -> str:
        if self.MYSQL:
            return f"CONCAT(LEFT(time, {length}), '{suffix}')"
        return f"(substr(time, 1, {length}) || '{suffix}')"

    def stat_roll_up(self, level: str, since, until) -> tuple:
        """
        Moves the rows of the level below with since <= time < until into `level` ('hour': minutes -> hours,
        'day': hours -> days), adding to rows already there, and deletes them - in ONE transaction.
        Give whole hours/days and keep a portion small (one day). Only ports 0..MAX_PORTS-1 (the key serves the
        range); rows of other port ids stay where they are (stat_delete_older removes them by age).
        S2c: 'hour' also moves the TX minutes (PortStatTx) into the tx columns of the hours, 'day' sums them on.
        Returns (target rows written, source rows deleted) of the PortStatistic/PortStatHour rows (TX rows are
        not counted); (0, 0) if the DB is off. SQL errors: sql_Error.
        """
        src, length, suffix = _ROLL_UP[level]
        dst = STAT_LEVEL_TABLES[level]
        key = self._time_prefix(length, suffix)
        if level == 'hour':
            sel_minutes = "COUNT(DISTINCT time)"
            sel_max = [f"MAX({_q(src_col)})" for _, src_col in STAT_MAX_COLS]
        else:
            sel_minutes = "SUM(minutes)"
            sel_max = [f"MAX({_q(col)})" for col, _ in STAT_MAX_COLS]
        # A10: without the tx columns (migration skipped, no backup) the TX stays in PortStatTx / out of the days
        tx_day = level == 'day' and self._stat_tx_ready('PortStatHour') and self._stat_tx_ready('PortStatDay')
        sums = STAT_SUM_COLS + (STAT_TX_COLS if tx_day else ())
        cols = ('time', 'port_id', 'minutes') + sums + tuple(c for c, _ in STAT_MAX_COLS)
        select = ([key, 'port_id', sel_minutes] + [f"SUM({_q(c)})" for c in sums] + sel_max)
        add_cols = ('minutes',) + sums
        if self.MYSQL:
            upd = [f"{_q(c)} = {_q(c)} + VALUES({_q(c)})" for c in add_cols]
            upd += [f"{_q(c)} = GREATEST({_q(c)}, VALUES({_q(c)}))" for c, _ in STAT_MAX_COLS]
            on_dup = " ON DUPLICATE KEY UPDATE " + ", ".join(upd)
        else:
            upd = [f"{_q(c)} = {_q(c)} + excluded.{_q(c)}" for c in add_cols]
            upd += [f"{_q(c)} = MAX({_q(c)}, excluded.{_q(c)})" for c, _ in STAT_MAX_COLS]
            on_dup = " ON CONFLICT(port_id, time) DO UPDATE SET " + ", ".join(upd)
        cond, rng = _ports_and_range(since, until)
        query = (f"INSERT INTO {dst} ({', '.join(_q(c) for c in cols)}) "
                 f"SELECT {', '.join(select)} FROM {src} WHERE {cond} "
                 f"GROUP BY port_id, {key}{on_dup};")
        with self.transaction():
            n_src = self._run(f"SELECT COUNT(*) FROM {src} WHERE {cond};", rng)
            n_src = int(n_src[0][0] or 0) if n_src else 0
            groups = 0
            if n_src:
                ret = self._run(f"SELECT COUNT(*) FROM (SELECT 1 FROM {src} WHERE {cond} "
                                f"GROUP BY port_id, {key}) g;", rng)
                groups = int(ret[0][0]) if ret else 0
                self._run(query, rng, commit=True)
                self._run(f"DELETE FROM {src} WHERE {cond};", rng, commit=True)
            if level == 'hour' and self._stat_tx_ready('PortStatHour'):
                self._stat_roll_up_tx(key, cond, rng)     # else the TX minutes wait for the migration
        return groups, n_src

    def _stat_roll_up_tx(self, key: str, cond: str, rng: tuple):
        """ Inside the roll-up transaction: TX minutes -> tx columns of the hours (adding), then deleted. """
        if self.MYSQL:
            on_dup = " ON DUPLICATE KEY UPDATE " + ", ".join(f"{_q(c)} = {_q(c)} + VALUES({_q(c)})"
                                                             for c in STAT_TX_COLS)
        else:
            on_dup = " ON CONFLICT(port_id, time) DO UPDATE SET " + ", ".join(f"{_q(c)} = {_q(c)} + excluded.{_q(c)}"
                                                                           for c in STAT_TX_COLS)
        n = self._run(f"SELECT COUNT(*) FROM {STAT_TX_TABLE} WHERE {cond};", rng)
        if not n or not n[0][0]:
            return
        self._run(f"INSERT INTO PortStatHour (time, port_id, {', '.join(_q(c) for c in STAT_TX_COLS)}) "
                  f"SELECT {key}, port_id, {', '.join(f'SUM({_q(c)})' for c in STAT_TX_COLS)} FROM {STAT_TX_TABLE} "
                  f"WHERE {cond} GROUP BY port_id, {key}{on_dup};", rng, commit=True)
        self._run(f"DELETE FROM {STAT_TX_TABLE} WHERE {cond};", rng, commit=True)

    ############################################
    # S2c: TX (PortStatTx, tx columns of the hours and days)
    def _stat_columns(self, table: str) -> set:
        if self.MYSQL:
            ret = self._run("SELECT column_name FROM information_schema.columns WHERE table_schema = DATABASE() "
                            "AND table_name = %s;", (table,))
            return {str(r[0]) for r in ret or ()}
        return {str(r[1]) for r in self._run(f"PRAGMA table_info({table});") or ()}

    def _stat_tx_ready(self, table: str) -> bool:
        """ The tx columns are in table (cached; stat_migrate_columns clears it). False only for an older table whose
            migration was skipped (A10: no backup); then readers count 0 and the TX minutes stay in PortStatTx. """
        have = self.__dict__.setdefault('_stat_tx_have', {})
        if table not in have:
            cols = self._stat_columns(table)
            have[table] = not cols or all(c in cols for c in STAT_TX_COLS)     # no table (DB off): created new
        return have[table]

    def stat_migrate_columns(self) -> list:
        """ Adds the tx columns to PortStatHour / PortStatDay of an older state (ALTER TABLE ADD COLUMN, DEFAULT 0,
            at the end; PortStatistic is never altered). Returns the columns added as 'table.column'. Called by
            check_tables_exists('port_stat'); a second call adds nothing. """
        added = []
        self.__dict__['_stat_tx_have'] = {}
        for table in ('PortStatHour', 'PortStatDay'):
            have = self._stat_columns(table)
            if not have:
                continue                    # table missing (DB off): created with the columns later
            for col in STAT_TX_COLS:
                if col not in have:
                    if not self._before_migration(f'{table}.{col}'):
                        return added        # no backup: nothing changed, tried again at the next start
                    self._run(f"ALTER TABLE {table} ADD COLUMN {_q(col)} BIGINT NOT NULL DEFAULT 0;", commit=True)
                    added.append(f'{table}.{col}')
        return added

    def stat_tx_add(self, time, port_id, tx_bytes=0, tx_frames=0) -> bool:
        """ Adds TX of a minute to PortStatTx (a second write of the same minute adds up: partial rows of the
            autosave). Nothing is written for 0/0. False if the DB is off. """
        values = (int(tx_bytes or 0), int(tx_frames or 0))
        if values == (0, 0):
            return True
        cols = ', '.join(_q(c) for c in STAT_TX_COLS)
        if self.MYSQL:
            upd = "ON DUPLICATE KEY UPDATE " + ", ".join(f"{_q(c)} = {_q(c)} + VALUES({_q(c)})" for c in STAT_TX_COLS)
        else:
            upd = "ON CONFLICT(port_id, time) DO UPDATE SET " + ", ".join(f"{_q(c)} = {_q(c)} + excluded.{_q(c)}"
                                                                         for c in STAT_TX_COLS)
        return self._run(f"INSERT INTO {STAT_TX_TABLE} (time, port_id, {cols}) VALUES (%s, %s, %s, %s) {upd};",
                         (stat_time(time), int(port_id)) + values, commit=True) is not None

    def stat_tx_sums(self, since, until) -> dict:
        """ TX per port for since <= time < until over minutes, hours and days: {port_id: {'tx_bytes': n,
            'tx_frames': n}} (ports without TX are missing). Give whole days for a month: hour and day rows count
            with their start time. {} if the DB is off. """
        cond, rng = _ports_and_range(since, until)
        out = {}
        for table in (STAT_TX_TABLE, 'PortStatHour', 'PortStatDay'):
            if table != STAT_TX_TABLE and not self._stat_tx_ready(table):
                continue
            ret = self._read(f"SELECT port_id, {', '.join(f'SUM({_q(c)})' for c in STAT_TX_COLS)} FROM {table} "
                             f"WHERE {cond} GROUP BY port_id;", rng)
            for port_id, nb, nf in ret or ():
                if nb or nf:
                    d = out.setdefault(int(port_id), dict.fromkeys(STAT_TX_COLS, 0))
                    d['tx_bytes'] += int(nb or 0)
                    d['tx_frames'] += int(nf or 0)
        return out

    def stat_duplicate_minutes(self, since, until) -> list:
        """ IDs of PortStatistic rows that have a twin (same port_id and time) which is more complete
        (more N_pack; equal: the higher ID). since <= time < until. Read only. """
        cond, data = _ports_and_range(since, until)
        cond = cond.replace('port_id', 'a.port_id').replace('time', 'a.time')
        ret = self._run("SELECT a.ID FROM PortStatistic a JOIN PortStatistic b "
                        "ON b.port_id = a.port_id AND b.time = a.time AND b.ID <> a.ID "
                        "AND (b.N_pack > a.N_pack OR (b.N_pack = a.N_pack AND b.ID > a.ID)) "
                        f"WHERE {cond} GROUP BY a.ID ORDER BY a.ID;", data)
        return [r[0] for r in ret or ()]

    def stat_drop_duplicate_minutes(self, since, until) -> int:
        """ Deletes the rows stat_duplicate_minutes finds, in ONE transaction. Returns the number deleted.
        Whether two rows of a minute are a duplicate or two partial rows (F1 fixed) is the caller's rule:
        only call this for the time range where the caller knows they are duplicates. """
        with self.transaction():
            ids = self.stat_duplicate_minutes(since, until)
            for i in range(0, len(ids), STAT_DELETE_BATCH):
                marks, data = self._in_list(ids[i:i + STAT_DELETE_BATCH])
                self._run(f"DELETE FROM PortStatistic WHERE ID IN {marks};", data, commit=True)
        return len(ids)

    def stat_delete_older(self, level: str, before) -> int:
        """ Deletes the rows of `level` ('minute', 'hour', 'day') with time < before. Returns the number. """
        table = STAT_LEVEL_TABLES[level]
        with self.transaction():
            if level == 'minute':           # S2c: the TX minutes go with them (not counted)
                self._run(f"DELETE FROM {STAT_TX_TABLE} WHERE time < %s;", (stat_time(before),), commit=True)
            n = self._run(f"SELECT COUNT(*) FROM {table} WHERE time < %s;", (stat_time(before),))
            if not n or not n[0][0]:
                return 0
            self._run(f"DELETE FROM {table} WHERE time < %s;", (stat_time(before),), commit=True)
        return int(n[0][0])

    def stat_oldest(self, level: str):
        """ Oldest time text of `level` over all ports, None if empty (per port over the (port_id, time) key). """
        tables = (STAT_LEVEL_TABLES[level],) + ((STAT_TX_TABLE,) if level == 'minute' else ())
        oldest = None
        for table in tables:                # S2c: a TX minute without its PortStatistic row is rolled up as well
            for port_id in range(MAX_PORTS):
                ret = self._run(f"SELECT MIN(time) FROM {table} WHERE port_id = %s;", (port_id,))
                if ret and ret[0][0] and (oldest is None or ret[0][0] < oldest):
                    oldest = ret[0][0]
        return oldest

    def stat_rows(self, level: str, port_id=None, since=None, until=None, limit=100000) -> list:
        """ Rows of 'hour' or 'day' as dicts (keys STAT_LEVEL_COLS), oldest first; since <= time < until. """
        table = STAT_LEVEL_TABLES[level]
        if level == 'minute':
            raise ValueError("minutes: PortStat_get_data_f_port_range")
        where, data = [], []
        if port_id is not None:
            where.append("port_id = %s")
            data.append(int(port_id))
        if since is not None:
            where.append("time >= %s")
            data.append(stat_time(since))
        if until is not None:
            where.append("time < %s")
            data.append(stat_time(until))
        data.append(max(1, int(limit)))
        cond = (" WHERE " + " AND ".join(where)) if where else ""
        tx = self._stat_tx_ready(table)
        sel = ', '.join(_q(c) if tx or c not in STAT_TX_COLS else '0' for c in STAT_LEVEL_COLS)
        ret = self._read(f"SELECT {sel} FROM {table}{cond} "
                         f"ORDER BY time, port_id LIMIT %s;", tuple(data))
        return [dict(zip(STAT_LEVEL_COLS, r)) for r in ret or ()]

    ############################################
    # Run time of PoPT (StatUptime)
    def stat_uptime_start(self, now=None):
        """ New run: one row start = last_seen = now. Returns its ID (keep it for stat_uptime_seen), None if off. """
        t = stat_time(now or datetime.now())
        return self._insert("INSERT INTO StatUptime (start, last_seen) VALUES (%s, %s);", (t, t))

    def stat_uptime_seen(self, row_id, now=None) -> bool:
        """ Every minute: last_seen = now for the run. False if the DB is off. """
        return self._run("UPDATE StatUptime SET last_seen = %s WHERE ID = %s;",
                         (stat_time(now or datetime.now()), int(row_id)), commit=True) is not None

    def stat_uptime_list(self, since=None, until=None) -> list:
        """ Runs that overlap [since, until): list of (start, last_seen) text, oldest first. """
        where, data = [], []
        if since is not None:
            where.append("last_seen >= %s")
            data.append(stat_time(since))
        if until is not None:
            where.append("start < %s")
            data.append(stat_time(until))
        cond = (" WHERE " + " AND ".join(where)) if where else ""
        ret = self._run(f"SELECT start, last_seen FROM StatUptime{cond} ORDER BY start, ID;", tuple(data))
        return [tuple(r) for r in ret or ()]

    def stat_uptime_delete_older(self, before) -> bool:
        """ Deletes runs that ended before `before`. """
        return self._run("DELETE FROM StatUptime WHERE last_seen < %s;", (stat_time(before),),
                         commit=True) is not None

    ############################################
    # Stations per day (StatStationDay)
    def stat_station_day_add(self, rows) -> int:
        """
        rows: (day 'YYYY-MM-DD', port_id, call, frames, bytes, first, last). Adds frames/bytes to the row of the
        day, first = earliest, last = latest. All rows in ONE transaction. Returns the number of rows given.
        """
        rows = [(str(d)[:10], int(p), str(c)[:15], int(f), int(b), stat_time(t0), stat_time(t1))
                for d, p, c, f, b, t0, t1 in rows]
        if not rows:
            return 0
        if self.MYSQL:
            query = ("INSERT INTO StatStationDay (day, port_id, `call`, frames, bytes, first, last) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s) ON DUPLICATE KEY UPDATE "
                     "frames = frames + VALUES(frames), bytes = bytes + VALUES(bytes), "
                     "first = LEAST(first, VALUES(first)), last = GREATEST(last, VALUES(last));")
        else:
            query = ("INSERT INTO StatStationDay (day, port_id, `call`, frames, bytes, first, last) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT(day, port_id, `call`) DO UPDATE SET "
                     "frames = frames + excluded.frames, bytes = bytes + excluded.bytes, "
                     "first = MIN(first, excluded.first), last = MAX(last, excluded.last);")
        with self.transaction():
            for row in rows:
                if self._run(query, row, commit=True) is None:
                    return 0
        return len(rows)

    def stat_station_day_list(self, day_from, day_to, port_id=None, limit=10000) -> list:
        """ (day, port_id, call, frames, bytes, first, last) for day_from <= day <= day_to, most frames first. """
        data = [str(day_from)[:10], str(day_to)[:10]]
        cond = ""
        if port_id is not None:
            cond = " AND port_id = %s"
            data.append(int(port_id))
        data.append(max(1, int(limit)))
        ret = self._run("SELECT day, port_id, `call`, frames, bytes, first, last FROM StatStationDay "
                        f"WHERE day >= %s AND day <= %s{cond} ORDER BY day, frames DESC, `call` LIMIT %s;",
                        tuple(data))
        return [tuple(r) for r in ret or ()]

    def stat_station_day_delete_older(self, before_day) -> bool:
        """ Deletes the days before before_day ('YYYY-MM-DD'). """
        return self._run("DELETE FROM StatStationDay WHERE day < %s;", (str(before_day)[:10],),
                         commit=True) is not None
