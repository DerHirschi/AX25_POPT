"""
APRS weather queries for the WX station view and the retention (APRS>DB-1, PRIO 23).

Bound values only (B-0047). rx_time is varchar 'YYYY-MM-DD HH:MM:SS': text order is time order.
Reads come from DEV-APRS's statistics provider in the hub thread, the retention from the nightly job;
never from the Tk thread. The retention setting (days, 0 = never) belongs to the APRS config, not here.
"""
from datetime import datetime, timedelta

from cfg.constant import SQL_TIME_FORMAT

WX_KEEP_DAYS_DEFAULT = 365
WX_SERIES_DEFAULT_LIMIT = 10000     # ~35 days of a station sending every 5 minutes
WX_SERIES_MAX_LIMIT = 200000
WX_DELETE_BATCH = 2000              # rows per lock hold when deleting old data

# Columns of aprsWX_get_series: the same as aprsWX_get_data_f_call (the plot and the CLI read these indexes).
WX_SERIES_COLS = ("pressure, humidity, rain_1h, rain_24h, rain_since_midnight, temperature, wind_direction, "
                  "wind_gust, wind_speed, luminosity, from_call, comment, locator, latitude, longitude, rx_time, "
                  "distance, port_id")
# Columns of aprsWX_get_stations: those of aprsWX_get_data_f_wxTree, then latitude, longitude.
WX_STATION_COLS = ("rx_time, from_call, port_id, locator, distance, pressure, humidity, rain_1h, rain_24h, "
                   "rain_since_midnight, temperature, wind_direction, wind_gust, wind_speed, luminosity, comment, "
                   "latitude, longitude")


def wx_time(value) -> str:
    """ datetime or text -> 'YYYY-MM-DD HH:MM:SS' as stored in rx_time. """
    if isinstance(value, datetime):
        return value.strftime(SQL_TIME_FORMAT)
    return str(value)[:19]


def wx_cutoff(keep_days, now=None):
    """ The 'before' for aprsWX_delete_older from the retention in days; None for 0/negative/invalid (keep all). """
    try:
        keep_days = int(keep_days)
    except (TypeError, ValueError):
        return None
    if keep_days <= 0:
        return None
    return wx_time((now or datetime.now()) - timedelta(days=keep_days))


WX_TIME_INDEX = 'idx_aprswx_time_call'


class AprsWxDBMixin:
    """ Mixed into SQL_Database (DBBase: _send_query_bin, _commit_query_bin, _in_list, transaction; _index_exists). """
    _wx_time_index_ok = False

    def _wx_time_index_hint(self) -> str:
        """
        Forces the rx_time index for "per station since": without the hint both planners prefer the
        (from_call, rx_time) index for the GROUP BY and read the whole index (2M rows: 320 ms instead of 8 ms).
        '' while the index does not exist yet (the hint would be an error); a found index is remembered.
        """
        if not self._wx_time_index_ok:
            self._wx_time_index_ok = self._index_exists('APRSwx', WX_TIME_INDEX)
        if not self._wx_time_index_ok:
            return ''
        return f" FORCE INDEX ({WX_TIME_INDEX})" if self.MYSQL else f" INDEXED BY {WX_TIME_INDEX}"

    def _wx_kept_first(self):
        """ PRIO 164 S3b: the WX rows kept for the StatBatch go in before a read or delete (SQL_Database) """
        flush = getattr(self, 'aprsWX_flush_pending', None)
        if flush is not None:
            flush()

    def aprsWX_get_series(self, call: str, since, until=None, limit=WX_SERIES_DEFAULT_LIMIT) -> list:
        """
        Measurements of one station with since <= rx_time [< until], oldest first, columns WX_SERIES_COLS.
        More rows than limit: the newest limit rows of the period. [] if the DB is off.
        """
        self._wx_kept_first()
        if not call:
            return []
        try:
            limit = max(1, min(WX_SERIES_MAX_LIMIT, int(limit)))
        except (TypeError, ValueError):
            limit = WX_SERIES_DEFAULT_LIMIT
        where, args = ["from_call = %s", "rx_time >= %s"], [str(call), wx_time(since)]
        if until is not None:
            where.append("rx_time < %s")
            args.append(wx_time(until))
        query = (f"SELECT {WX_SERIES_COLS} FROM ("
                 f"SELECT {WX_SERIES_COLS}, ID FROM APRSwx WHERE {' AND '.join(where)} "
                 f"ORDER BY rx_time DESC, ID DESC LIMIT %s) newest "
                 f"ORDER BY rx_time, ID;")
        return list(self._send_query_bin(query, tuple(args) + (limit,)) or [])

    def aprsWX_get_stations(self, since) -> list:
        """ The newest row of every station heard since since, columns WX_STATION_COLS, by call. """
        self._wx_kept_first()
        query = (f"SELECT {', '.join('w.' + c.strip() for c in WX_STATION_COLS.split(','))} FROM APRSwx w "
                 f"JOIN (SELECT MAX(ID) AS last_id FROM APRSwx{self._wx_time_index_hint()} WHERE rx_time >= %s "
                 f"GROUP BY from_call) last "
                 f"ON w.ID = last.last_id ORDER BY w.from_call;")
        return list(self._send_query_bin(query, (wx_time(since),)) or [])

    def aprsWX_delete_call(self, call: str) -> int:
        """ Deletes all rows of one station. Returns the number deleted (0 if the DB is off). """
        self._wx_kept_first()
        if not call:
            return 0
        with self.transaction():
            ret = self._send_query_bin("SELECT COUNT(*) FROM APRSwx WHERE from_call = %s;", (str(call),))
            n = int(ret[0][0]) if ret else 0
            if n:
                self._commit_query_bin("DELETE FROM APRSwx WHERE from_call = %s;", (str(call),))
        return n

    def aprsWX_delete_older(self, before, batch=WX_DELETE_BATCH, should_stop=None) -> int:
        """
        Retention for the nightly job: deletes rows with rx_time < before (see wx_cutoff). Walks the table by ID
        in windows of batch rows, one short lock per window, so PoPT keeps writing meanwhile. Stops at the first
        window without an old row (rx_time grows with the ID) or when should_stop() is true.
        Returns the number deleted; 0 if before is None or the DB is off.
        """
        self._wx_kept_first()
        if before is None:
            return 0
        before, batch, last_id, total = wx_time(before), max(1, int(batch)), -1, 0
        while not (should_stop and should_stop()):
            with self.transaction():
                rows = self._send_query_bin("SELECT ID, rx_time FROM APRSwx WHERE ID > %s ORDER BY ID LIMIT %s;",
                                            (last_id, batch))
                if not rows:
                    break
                last_id = rows[-1][0]
                old = [row[0] for row in rows if str(row[1]) < before]
                if old:
                    placeholders, data = self._in_list(old)
                    self._commit_query_bin(f"DELETE FROM APRSwx WHERE ID IN {placeholders};", data)
                    total += len(old)
            if not old:
                break
            self._pace(should_stop)         # R44: the WAL is copied back before the next window
        return total
