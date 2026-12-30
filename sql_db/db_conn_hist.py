"""
Connection history in the SQL database (Autosave V2 S3, BAUPLAN_V2_LAUFZEITDATEN; design DEV-Cleanup
entwurf/conn_history_store.py, DB part DEV-DB).

Entries keep the format of cfg.default_config.getNew_ConnHistory_struc (time: datetime, via: list,
duration: timedelta after a disconnect, else 0), so the GUI tables need no change.

Duplicates: the table has a UNIQUE key (time, port_id, ch_id, from_call, disco); time is stored with
microseconds. Inserts skip duplicates, so the one-time import from popt_cfg.popt can run again after a crash
or after an older PoPT version added entries to the pickle in between - it only adds what is missing.
An entry without a readable time is skipped (never a stand-in time: that would be a new row on every run).

Pages are ordered by (time, ID), newest first; IDs alone do not follow the time when older entries are
imported after newer ones.

Retention (KOORDINATION, 21.12.): conn_hist_keep_days, factory 365, 0 = never delete. The nightly job calls
conn_hist_purge_old(); rows are deleted in short windows (conn_hist_delete_older); the job logs the count.
"""
from datetime import datetime, timedelta

from cfg.logger_config import logger

CONN_HIST_TIME_FORMAT = '%Y-%m-%d %H:%M:%S.%f'      # fixed width, sorts as text, same on SQLite and MySQL

# (column, max length for text columns or None); order = order in the table after ID
_COLS = (
    ('time', None), ('ch_id', None), ('port_id', None), ('from_call', 15), ('own_call', 15), ('via', 100),
    ('locator', 10), ('distance', None), ('typ', 30), ('image_typ', 40), ('conn_incoming', None), ('disco', None),
    ('inter_connect', None), ('duration_s', None), ('tx_bytes_n', None), ('rx_bytes_n', None), ('tx_pack_n', None),
    ('rx_pack_n', None),
)
_COL_NAMES = tuple(c for c, _ in _COLS)
# SQLite allows 999 bound values per statement in older versions: 50 rows x 18 columns
_IMPORT_ROWS_PER_STATEMENT = 50
CONN_HIST_KEEP_DAYS = 365       # factory retention in days; 0 = keep for ever
CONN_HIST_KEEP_DAYS_MAX = 36500
CONN_HIST_DELETE_BATCH = 1000   # rows per delete window (one short lock each)
CONN_HIST_OK_SECONDS = 30       # route audit: a connection counts as ok above this duration (with data)
CONN_HIST_ROUTE_LIMIT = 10000   # rows of conn_hist_route_stats at most


def _time_text(value):
    """ datetime or time text -> stored text; None if it cannot be read. """
    if isinstance(value, datetime):
        if value.tzinfo is None and value.year >= 1000:
            return value.isoformat(' ', 'microseconds')     # = strftime(CONN_HIST_TIME_FORMAT), 2x faster
        return value.strftime(CONN_HIST_TIME_FORMAT)
    text = str(value or '')
    for fmt in (CONN_HIST_TIME_FORMAT, '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).strftime(CONN_HIST_TIME_FORMAT)
        except ValueError:
            pass
    return None


def conn_hist_to_row(ent: dict):
    """ History entry -> values in column order (text cut to the column length, MySQL strict mode);
    None if the entry has no readable time. """
    time_text = _time_text(ent.get('time'))
    if time_text is None:
        return None
    dur = ent.get('duration', 0)
    dur_s = dur.total_seconds() if isinstance(dur, timedelta) else float(dur or 0)
    via = ent.get('via', [])
    via_s = ','.join(str(v) for v in via) if isinstance(via, (list, tuple)) else str(via or '')
    values = {
        'time': time_text,
        'ch_id': int(ent.get('ch_id') or 0),
        'port_id': int(ent.get('port_id') or 0),
        'from_call': str(ent.get('from_call', '')),
        'own_call': str(ent.get('own_call', '')),
        'via': via_s,
        'locator': str(ent.get('locator', '') or ''),
        'distance': int(ent.get('distance', -1) or 0),
        'typ': str(ent.get('typ', '')),
        'image_typ': str(ent.get('image_typ', '')),
        'conn_incoming': int(bool(ent.get('conn_incoming'))),
        'disco': int(bool(ent.get('disco'))),
        'inter_connect': int(bool(ent.get('inter_connect'))),
        'duration_s': dur_s,
        'tx_bytes_n': int(ent.get('tx_bytes_n', 0) or 0),
        'rx_bytes_n': int(ent.get('rx_bytes_n', 0) or 0),
        'tx_pack_n': int(ent.get('tx_pack_n', 0) or 0),
        'rx_pack_n': int(ent.get('rx_pack_n', 0) or 0),
    }
    return tuple(values[c][:n] if n else values[c] for c, n in _COLS)


def _parse_time(text: str) -> datetime:
    """ Stored text -> datetime. fromisoformat reads the fixed format ~40x faster than strptime. """
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return datetime.strptime(text, CONN_HIST_TIME_FORMAT)


def conn_hist_from_row(row) -> tuple:
    """ (ID, *columns) -> (ID, history entry as getNew_ConnHistory_struc builds it). """
    d = dict(zip(_COL_NAMES, row[1:]))
    disco = bool(d['disco'])
    ent = dict(
        ch_id=int(d['ch_id']),
        port_id=int(d['port_id']),
        from_call=d['from_call'],
        own_call=d['own_call'],
        via=[v for v in (d['via'] or '').split(',') if v],
        locator=d['locator'],
        distance=int(d['distance']),
        typ=d['typ'],
        conn_incoming=bool(d['conn_incoming']),
        time=_parse_time(d['time']),
        disco=disco,
        inter_connect=bool(d['inter_connect']),
        duration=timedelta(seconds=float(d['duration_s'] or 0)) if disco else 0,
        tx_bytes_n=int(d['tx_bytes_n']),
        rx_bytes_n=int(d['rx_bytes_n']),
        tx_pack_n=int(d['tx_pack_n']),
        rx_pack_n=int(d['rx_pack_n']),
        image_typ=d['image_typ'],
    )
    return row[0], ent


class ConnHistDBMixin:
    """ Methods of SQL_Database for the table ConnHistory (uses _run/_insert/transaction of DBBase). """

    def conn_hist_insert(self, ent: dict):
        """
        One entry. Returns its ID (> 0); 0 if it is not stored (already there, or no readable time - logged);
        None if the DB is off. SQL errors: sql_Error.
        """
        row = conn_hist_to_row(ent)
        if row is None:
            logger.warning(self._logTag + f"ConnHistory: entry without readable time skipped: {ent.get('time')!r}")
            return 0
        query = (f"{self._insert_ignore()} ConnHistory ({','.join(_COL_NAMES)}) "
                 f"VALUES ({','.join(['%s'] * len(_COL_NAMES))});")
        return self._insert(query, row)

    def conn_hist_import(self, entries: list) -> int:
        """
        One-time move from popt_cfg.popt: all entries in ONE transaction, oldest first, duplicates and entries
        without readable time skipped (one log line). Returns the number of new rows (0 when run again).
        Holds the DB lock for the whole import - call it at start, before the ports run.
        Database gone meanwhile: 0 (the transaction is lost, nothing was added).
        """
        rows = [conn_hist_to_row(e) for e in entries if isinstance(e, dict)]
        skipped = sum(1 for r in rows if r is None)
        if skipped:
            logger.warning(self._logTag + f"ConnHistory import: {skipped} entries without readable time skipped")
        rows = sorted((r for r in rows if r is not None), key=lambda r: r[0])
        if not rows:
            return 0
        one_row = '(' + ','.join(['%s'] * len(_COL_NAMES)) + ')'
        with self.transaction():
            before = self.conn_hist_count()
            for start in range(0, len(rows), _IMPORT_ROWS_PER_STATEMENT):
                chunk = rows[start:start + _IMPORT_ROWS_PER_STATEMENT]
                query = (f"{self._insert_ignore()} ConnHistory ({','.join(_COL_NAMES)}) "
                         f"VALUES {','.join([one_row] * len(chunk))};")
                self._commit_query_bin(query, tuple(v for row in chunk for v in row))
            after = self.conn_hist_count()
            if self.db is None:
                return 0
            return max(0, after - before)

    def conn_hist_page(self, before_id=None, limit=500, port_id=None, call=None, call_base=None, typ_like=None,
                       since=None, until=None, incoming=None) -> list:
        """
        Newest first by (time, ID): [(ID, entry), ...].
        before_id: only entries older than the entry with this ID (keyset: pass the ID of the last row of the
        previous page); an unknown ID gives [].
        Filters: port_id; call (exact from_call); call_base (the call with every SSID: 'MD1ABC', 'MD1ABC-1' ..., uses the index);
        call and call_base are upper-cased first (calls are stored upper case), so SQLite (case-sensitive) and MySQL
        (case-insensitive collation) give the same rows;
        typ_like (SQL LIKE pattern on typ); since <= time < until (datetime or time text); incoming (bool).
        """
        where, args = [], []
        if before_id is not None:
            ref = self._send_query_bin("SELECT time FROM ConnHistory WHERE ID = %s;", (int(before_id),))
            if not ref:
                return []
            where.append('(time < %s OR (time = %s AND ID < %s))')
            args += [ref[0][0], ref[0][0], int(before_id)]
        if port_id is not None:
            where.append('port_id = %s')
            args.append(int(port_id))
        if call:
            where.append('from_call = %s')
            args.append(str(call).strip().upper())
        if call_base:
            # base and base-<SSID>; a range instead of LIKE, so the index on from_call is used ('.' follows '-')
            base = str(call_base).strip().upper().split('-')[0]
            where.append("(from_call = %s OR (from_call >= %s AND from_call < %s))")
            args += [base, base + '-', base + '.']
        if typ_like:
            where.append('typ LIKE %s')
            args.append(str(typ_like))
        for value, op in ((since, '>='), (until, '<')):
            if value is not None:
                text = _time_text(value)
                if text is None:
                    raise ValueError(f"ConnHistory: unreadable time {value!r}")
                where.append(f'time {op} %s')
                args.append(text)
        if incoming is not None:
            where.append('conn_incoming = %s')
            args.append(int(bool(incoming)))
        args.append(int(limit))
        query = (f"SELECT ID,{','.join(_COL_NAMES)} FROM ConnHistory "
                 f"{'WHERE ' + ' AND '.join(where) + ' ' if where else ''}ORDER BY time DESC, ID DESC LIMIT %s;")
        return [conn_hist_from_row(r) for r in (self._read(query, tuple(args)) or [])]

    def conn_hist_route_stats(self, since, until, port_id=None, call=None, limit=CONN_HIST_ROUTE_LIMIT,
                              inter=False) -> list:
        """
        Route audit (E5, DB>STATISTIK-5): connections per way in since <= time < until (datetime or time text),
        grouped by (from_call, own_call, port_id, via). Optional filters port_id and call (exact from_call,
        upper-cased). inter=False (default, STATISTIK>DB-3) leaves out inter-connects (between own channels or
        stations, no way into the net). One row is written at the connect (disco 0) and one at the disconnect (disco 1, with
        duration and bytes); so:
          connects  rows with disco 0          discos  rows with disco 1
          ok        disconnects with duration_s > 30 and data (rx + tx bytes > 0)  - rule of DEV-Statistik
          sum_duration_s, rx_bytes, tx_bytes   sums over the disconnect rows
          first, last                          time text of the oldest / newest row of the way
        via stays the stored text 'D1,D2' ('' = direct); splitting it is up to the caller.
        Returns a list of dicts, most connects first, at most `limit`; [] if the DB is off. Index: time (or
        port_id / from_call with time). Unreadable time: ValueError.
        """
        where, args = [], [CONN_HIST_OK_SECONDS]         # the ok threshold is the first placeholder
        for value, op in ((since, '>='), (until, '<')):
            text = _time_text(value)
            if text is None:
                raise ValueError(f"ConnHistory: unreadable time {value!r}")
            where.append(f'time {op} %s')
            args.append(text)
        if port_id is not None:
            where.append('port_id = %s')
            args.append(int(port_id))
        if call:
            where.append('from_call = %s')
            args.append(str(call).strip().upper())
        if not inter:
            where.append('inter_connect = 0')
        args.append(int(limit))
        query = ("SELECT from_call, own_call, port_id, via, "
                 "SUM(CASE WHEN disco = 0 THEN 1 ELSE 0 END), SUM(CASE WHEN disco = 1 THEN 1 ELSE 0 END), "
                 "SUM(CASE WHEN disco = 1 AND duration_s > %s AND rx_bytes_n + tx_bytes_n > 0 THEN 1 ELSE 0 END), "
                 "SUM(CASE WHEN disco = 1 THEN duration_s ELSE 0 END), "
                 "SUM(CASE WHEN disco = 1 THEN rx_bytes_n ELSE 0 END), "
                 "SUM(CASE WHEN disco = 1 THEN tx_bytes_n ELSE 0 END), MIN(time), MAX(time) "
                 f"FROM ConnHistory WHERE {' AND '.join(where)} "
                 "GROUP BY from_call, own_call, port_id, via "
                 "ORDER BY 5 DESC, from_call, own_call, port_id, via LIMIT %s;")
        out = []
        for r in self._read(query, tuple(args)) or []:
            out.append(dict(from_call=r[0], own_call=r[1], port_id=int(r[2]), via=r[3] or '', connects=int(r[4] or 0),
                            discos=int(r[5] or 0), ok=int(r[6] or 0), sum_duration_s=float(r[7] or 0),
                            rx_bytes=int(r[8] or 0), tx_bytes=int(r[9] or 0), first=r[10], last=r[11]))
        return out

    def conn_hist_count(self) -> int:
        ret = self._send_query("SELECT COUNT(*) FROM ConnHistory;")
        return int(ret[0][0]) if ret else 0

    def conn_hist_delete_older(self, before, batch=CONN_HIST_DELETE_BATCH, should_stop=None) -> int:
        """
        Retention: deletes entries with time < before (datetime or time text), oldest first, in windows of
        batch rows - one short transaction each (index on time), so PoPT keeps writing in between.
        Stops when nothing old is left or should_stop() is true. Returns the number deleted; 0 if before is
        None or the DB is off. Unreadable before: ValueError.
        """
        if before is None:
            return 0
        text = _time_text(before)
        if text is None:
            raise ValueError(f"ConnHistory: unreadable time {before!r}")
        batch, total = max(1, int(batch)), 0
        while not (should_stop and should_stop()):
            with self.transaction():
                rows = self._send_query_bin("SELECT ID FROM ConnHistory WHERE time < %s ORDER BY time, ID LIMIT %s;",
                                            (text, batch))
                if rows:
                    placeholders, data = self._in_list(r[0] for r in rows)
                    self._commit_query_bin(f"DELETE FROM ConnHistory WHERE ID IN {placeholders};", data)
            if self.db is None:
                break
            total += len(rows or ())
            if not rows or len(rows) < batch:
                break
            self._pace(should_stop)         # R44: the WAL is copied back before the next window
        return total

    def conn_hist_set_image_typ(self, ent: dict, image_typ: str):
        """
        PRIO 118b (R82): the icon type of one stored entry, found by the UNIQUE key (time, port_id, ch_id,
        from_call, disco) - an auto link is claimed as a node interlink after its CONN entry was written.
        Returns True when the statement ran (0 rows when the entry is gone: rotation, delete - no error), False
        for an entry without readable time, None if the DB is off. SQL errors: sql_Error.
        """
        row = conn_hist_to_row(ent)
        if row is None:
            return False
        key = dict(zip(_COL_NAMES, row))
        res = self._commit_query_bin(
            "UPDATE ConnHistory SET image_typ = %s "
            "WHERE time = %s AND port_id = %s AND ch_id = %s AND from_call = %s AND disco = %s;",
            (str(image_typ)[:40], key['time'], key['port_id'], key['ch_id'], key['from_call'], key['disco']))
        return None if res is None else True

    def conn_hist_delete_all(self):
        """ For the reset in the MH window. """
        self._commit_query("DELETE FROM ConnHistory;")


def conn_hist_keep_days(value) -> int:
    """ Setting -> days (0 = never delete); unreadable or negative -> factory value. """
    try:
        days = int(value)
    except (TypeError, ValueError):
        return CONN_HIST_KEEP_DAYS
    if days < 0:
        return CONN_HIST_KEEP_DAYS
    return min(days, CONN_HIST_KEEP_DAYS_MAX)


def conn_hist_purge_old(db, keep_days=CONN_HIST_KEEP_DAYS, now=None, should_stop=None) -> int:
    """
    For the nightly job (never the Tk thread): deletes connection history older than keep_days days.
    keep_days 0 = never. Returns the number deleted; the nightly job logs the result line (CORE>DB-3).
    """
    days = conn_hist_keep_days(keep_days)
    if not days or db is None or not hasattr(db, 'conn_hist_delete_older'):
        return 0
    cutoff = (now or datetime.now()) - timedelta(days=days)
    deleted = db.conn_hist_delete_older(cutoff, should_stop=should_stop) or 0
    if deleted:
        logger.debug(f"ConnHistory: {deleted} entries older than {days} days deleted")   # DB-Nightjob logs INFO
    return deleted
