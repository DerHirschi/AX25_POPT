"""
Connection history in the SQL database (Autosave V2 S3, BAUPLAN_V2_LAUFZEITDATEN; design DEV-Cleanup
entwurf/conn_history_store.py, DB part DEV-DB).

Entries keep the format of cfg.default_config.getNew_ConnHistory_struc (time: datetime, via: list,
duration: timedelta after a disconnect, else 0), so the GUI tables need no change.

Duplicates: the table has a UNIQUE key (time, port_id, ch_id, from_call); time is stored with microseconds.
Inserts skip duplicates, so the one-time import from popt_cfg.popt can run again after a crash or after an
older PoPT version added entries to the pickle in between - it only adds what is missing.
"""
from datetime import datetime, timedelta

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


def _time_text(value) -> str:
    if isinstance(value, datetime):
        return value.strftime(CONN_HIST_TIME_FORMAT)
    text = str(value or '')
    for fmt in (CONN_HIST_TIME_FORMAT, '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).strftime(CONN_HIST_TIME_FORMAT)
        except ValueError:
            pass
    return datetime.now().strftime(CONN_HIST_TIME_FORMAT)


def conn_hist_to_row(ent: dict) -> tuple:
    """ History entry -> values in column order (text cut to the column length, MySQL strict mode). """
    dur = ent.get('duration', 0)
    dur_s = dur.total_seconds() if isinstance(dur, timedelta) else float(dur or 0)
    via = ent.get('via', [])
    via_s = ','.join(str(v) for v in via) if isinstance(via, (list, tuple)) else str(via or '')
    values = {
        'time': _time_text(ent.get('time')),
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
        time=datetime.strptime(d['time'], CONN_HIST_TIME_FORMAT),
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
        """ One entry. Returns its ID; None if it was already stored or the DB is off. Errors: sql_Error. """
        query = (f"{self._insert_ignore()} ConnHistory ({','.join(_COL_NAMES)}) "
                 f"VALUES ({','.join(['%s'] * len(_COL_NAMES))});")
        return self._insert(query, conn_hist_to_row(ent))

    def conn_hist_import(self, entries: list) -> int:
        """
        One-time move from popt_cfg.popt: all entries in ONE transaction, oldest first (IDs follow the time),
        duplicates skipped. Returns the number of new rows (0 when run again). Holds the DB lock for the whole
        import - call it at start, before the ports run.
        """
        rows = sorted((conn_hist_to_row(e) for e in entries if isinstance(e, dict)), key=lambda r: r[0])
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
            return self.conn_hist_count() - before

    def conn_hist_page(self, before_id=None, limit=500, port_id=None, call=None, typ_like=None) -> list:
        """
        Newest first: [(ID, entry), ...]. before_id=None: the newest `limit` entries, else the ones older than
        before_id (loading more when the GUI table is scrolled to the end). Filters: port, call (from_call),
        typ_like (SQL LIKE pattern on typ).
        """
        where, args = [], []
        if before_id is not None:
            where.append('ID < %s')
            args.append(int(before_id))
        if port_id is not None:
            where.append('port_id = %s')
            args.append(int(port_id))
        if call:
            where.append('from_call = %s')
            args.append(str(call))
        if typ_like:
            where.append('typ LIKE %s')
            args.append(str(typ_like))
        args.append(int(limit))
        query = (f"SELECT ID,{','.join(_COL_NAMES)} FROM ConnHistory "
                 f"{'WHERE ' + ' AND '.join(where) + ' ' if where else ''}ORDER BY ID DESC LIMIT %s;")
        return [conn_hist_from_row(r) for r in (self._send_query_bin(query, tuple(args)) or [])]

    def conn_hist_count(self) -> int:
        ret = self._send_query("SELECT COUNT(*) FROM ConnHistory;")
        return int(ret[0][0]) if ret else 0

    def conn_hist_delete_all(self):
        """ For the reset in the MH window. """
        self._commit_query("DELETE FROM ConnHistory;")
