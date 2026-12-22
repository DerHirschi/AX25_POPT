"""
    PoPT - statistics provider 'aprs': APRS weather stations (PRIO 23 G1, SKIZZE_APRS_GUI §2.5).
    The packet figures of the APRS monitor follow in G5 (same provider).

    Data: table APRSwx of the SQL DB (one row per received WX packet, values stored as text).
    The provider reads in the caller's thread - the hub thread for the GUI (hub.cached), never Tk.
    Values are metric and unformatted (cfg/units.py formats them): temperature degC, pressure hPa,
    humidity %, rain mm, wind km/h (aprslib gives m/s), wind direction degrees, luminosity W/m2.
    A bucket without a value stays None (a gap), never 0.

    DB access: db.aprsWX_get_series(call, since, until) / db.aprsWX_get_stations(since) when the DB
    has them (DEV-DB, APRS>DB-1), else the older queries filtered here.

    Spec: doc/specs/statistics_provider.txt
"""
import math
import time
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import ColumnDef, Entity, Event, Kpi, MetricDef, Series, SeriesSet, Table, TableDef
from fnc.str_fnc import convert_str_to_datetime

MS_TO_KMH = 3.6

# metric id -> (column in the WX plot / series query, kind, unit, factor)
# columns: 0 pressure, 1 humidity, 2 rain_1h, 3 rain_24h, 4 rain_since_midnight, 5 temperature,
#          6 wind_direction, 7 wind_gust, 8 wind_speed, 9 luminosity, ... 15 rx_time
WX_METRICS = {
    'wx_temp':     (5, 'gauge', 'temperature', 1.0),
    'wx_pressure': (0, 'gauge', 'pressure', 1.0),
    'wx_humidity': (1, 'gauge', 'humidity', 1.0),
    'wx_wind':     (8, 'gauge', 'wind', MS_TO_KMH),
    'wx_gust':     (7, 'peak', 'wind', MS_TO_KMH),
    'wx_wind_dir': (6, 'gauge', 'count', 1.0),      # degrees; circular mean
    'wx_rain_1h':  (2, 'peak', 'rain', 1.0),
    'wx_rain_24h': (3, 'peak', 'rain', 1.0),
    'wx_rain_day': (4, 'peak', 'rain', 1.0),
    'wx_lum':      (9, 'gauge', 'count', 1.0),
}
SERIES_TIME_COL = 15
MAX_ALL_STATIONS = 10        # series(entity_ids=None): newest stations only, one DB query each
CLI_LABELS = {'wx_temp': 'Temp', 'wx_pressure': 'Press', 'wx_humidity': 'Hum', 'wx_wind': 'Wind',
              'wx_gust': 'Gust', 'wx_wind_dir': 'Dir', 'wx_rain_1h': 'Rain1h', 'wx_rain_24h': 'Rain24h',
              'wx_rain_day': 'RainDay', 'wx_lum': 'Lum'}

# table 'wx_stations': rows of db.aprsWX_get_data_f_wxTree / aprsWX_get_stations
# 0 rx_time, 1 call, 2 port, 3 locator, 4 distance, 5 pressure, 6 humidity, 7 rain_1h, 8 rain_24h,
# 9 rain_since_midnight, 10 temperature, 11 wind_direction, 12 wind_gust, 13 wind_speed, 14 luminosity,
# 15 comment
STATION_COLUMNS = (
    # id, unit, source column, factor (None: text)
    ('call', 'text', 1, None),
    ('last', 'time', 0, None),
    ('port', 'text', 2, None),
    ('locator', 'text', 3, None),
    ('distance', 'distance', 4, 1.0),
    ('temp', 'temperature', 10, 1.0),
    ('humidity', 'humidity', 6, 1.0),
    ('pressure', 'pressure', 5, 1.0),
    ('wind', 'wind', 13, MS_TO_KMH),
    ('gust', 'wind', 12, MS_TO_KMH),
    ('wind_dir', 'count', 11, 1.0),
    ('rain_1h', 'rain', 7, 1.0),
    ('rain_24h', 'rain', 8, 1.0),
    ('rain_day', 'rain', 9, 1.0),
    ('lum', 'count', 14, 1.0),
    ('comment', 'text', 15, None),
)


def wx_number(value, factor=1.0):
    """ DB text -> float (times factor); '' / None / unreadable / NaN -> None """
    if value is None or value == '':
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(num) or math.isinf(num):
        return None
    return num * factor


def wx_time(value):
    """ rx_time column (text 'YYYY-MM-DD HH:MM:SS' or datetime) -> datetime or None """
    if isinstance(value, datetime):
        return value
    return convert_str_to_datetime(value) or None


def _sql_time(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime(SQL_TIME_FORMAT)


class _Bucket:
    __slots__ = ('n', 'total', 'vmin', 'vmax', 'sin', 'cos')

    def __init__(self):
        self.n, self.total, self.vmin, self.vmax, self.sin, self.cos = 0, 0.0, None, None, 0.0, 0.0

    def add(self, value):
        self.n += 1
        self.total += value
        self.vmin = value if self.vmin is None else min(self.vmin, value)
        self.vmax = value if self.vmax is None else max(self.vmax, value)
        rad = math.radians(value)
        self.sin += math.sin(rad)
        self.cos += math.cos(rad)


def aggregate(rows, metric_ids, start, end, resolution):
    """ WX rows -> (buckets, {metric_id: (values, vmin, vmax)}). Core of series(), Tk-free.
    gauge: mean with min/max band (wind direction: circular mean, no band); peak: maximum.
    A bucket without a value is None. """
    buckets = bucket_starts(start, end, resolution)
    index = {b: i for i, b in enumerate(buckets)}
    acc = {mid: [None] * len(buckets) for mid in metric_ids}
    for row in rows or ():
        try:
            rx_time = wx_time(row[SERIES_TIME_COL])
        except (IndexError, TypeError):
            continue
        if rx_time is None:
            continue
        ts = rx_time.timestamp()
        if not start <= ts < end:
            continue
        i = index.get(bucket_of(rx_time, resolution))
        if i is None:
            continue
        for mid in metric_ids:
            col, _kind, _unit, factor = WX_METRICS[mid]
            value = wx_number(row[col] if col < len(row) else None, factor)
            if value is None:
                continue
            if acc[mid][i] is None:
                acc[mid][i] = _Bucket()
            acc[mid][i].add(value)
    out = {}
    for mid in metric_ids:
        kind = WX_METRICS[mid][1]
        values, vmin, vmax = [], [], []
        for b in acc[mid]:
            if b is None:
                values.append(None)
                vmin.append(None)
                vmax.append(None)
            elif mid == 'wx_wind_dir':
                values.append(round(math.degrees(math.atan2(b.sin, b.cos)) % 360.0, 1))
                vmin.append(None)
                vmax.append(None)
            elif kind == 'peak':
                values.append(b.vmax)
                vmin.append(None)
                vmax.append(None)
            else:
                values.append(b.total / b.n)
                vmin.append(b.vmin)
                vmax.append(b.vmax)
        has_band = kind == 'gauge' and mid != 'wx_wind_dir'
        out[mid] = (values, vmin if has_band else None, vmax if has_band else None)
    return buckets, out


class APRSStatProvider(StatProvider):
    id = 'aprs'
    title_key = 'stat_area_aprs'
    order = 50
    public = True               # APRS data is public (the stations send it to everyone)

    def __init__(self, get_db, clock=time.time, get_mon_stats=None, get_ais_events=None):
        """ get_db() -> SQL DB object (sql_db/db_main) or None;
            get_mon_stats() -> APRSmonStats (monitor counters, G5) or None;
            get_ais_events() -> [(epoch, kind)] APRS-IS connection history (PRIO 71 A4) or None """
        self._get_db = get_db
        self._clock = clock
        self._get_mon_stats = get_mon_stats
        self._get_ais_events = get_ais_events

    # ---------------------------------------------------------------- DB access
    def _db(self):
        db = self._get_db()
        return db if hasattr(db, 'aprsWX_get_data_f_call') else None

    def station_rows(self, start: float, end: float):
        """ newest row per WX station heard in [start, end), newest station first """
        db = self._db()
        if db is None:
            return []
        if hasattr(db, 'aprsWX_get_stations'):
            rows = db.aprsWX_get_stations(_sql_time(start))
        else:
            days = max(1, int(math.ceil((self._clock() - start) / 86400.0)))
            rows = db.aprsWX_get_data_f_wxTree(last_rx_days=days)
        out = []
        for row in rows or ():
            try:
                rx_time = wx_time(row[0])
            except (IndexError, TypeError):
                continue
            if rx_time is not None and start <= rx_time.timestamp() < end:
                out.append((rx_time, row))
        out.sort(key=lambda r: r[0], reverse=True)
        return [row for _, row in out]

    def series_rows(self, call: str, start: float, end: float):
        """ WX rows of one station in [start, end), oldest first """
        db = self._db()
        if db is None or not call:
            return []
        if hasattr(db, 'aprsWX_get_series'):
            rows = db.aprsWX_get_series(call, _sql_time(start), _sql_time(end))
        else:
            rows = db.aprsWX_get_data_f_call(call)
        out = []
        for row in rows or ():
            try:
                rx_time = wx_time(row[SERIES_TIME_COL])
            except (IndexError, TypeError):
                continue
            if rx_time is not None and start <= rx_time.timestamp() < end:
                out.append((rx_time, row))
        out.sort(key=lambda r: r[0])
        return [row for _, row in out]

    # ---------------------------------------------------------------- description
    def available(self):
        if self._db() is None:
            return False, 'stat_aprs_no_db'
        return True, ''

    def metrics(self):
        return [MetricDef(mid, f'stat_m_{mid}', unit=unit, kind=kind, entity_type='station',
                          cli_label=CLI_LABELS[mid])
                for mid, (_col, kind, unit, _f) in WX_METRICS.items()]

    def tables(self):
        return [TableDef('wx_stations', 'stat_t_aprs_wx_stations',
                         [ColumnDef(cid, f'stat_c_aprs_{cid}', unit) for cid, unit, _c, _f in STATION_COLUMNS],
                         default_sort='last', entity_type='station')]

    # no views (user 20.12.): APRS weather is not shown in the statistics window, only in the WX window
    # (G2), which reads series/table/entities of this provider through the hub

    def entities(self, entity_type, start, end):
        if entity_type != 'station':
            return []
        return [Entity(str(row[1]), str(row[1])) for row in self.station_rows(start, end)]

    def coverage(self):
        # WX packets come every few minutes: minute buckets only when asked for explicitly
        # (WX window, 24 h); 'auto' gives hours up to 31 days, days beyond
        return {'minute': self._clock(), 'hour': 0.0, 'day': 0.0}

    # ---------------------------------------------------------------- data
    def series(self, query):
        resolution = query.resolution if query.resolution in ('minute', 'hour', 'day') else 'hour'
        metric_ids = [m for m in query.metric_ids if m in WX_METRICS]
        result = SeriesSet(resolution, bucket_starts(query.start, query.end, resolution), source='APRSwx')
        if not metric_ids:
            return result
        calls = query.entity_ids
        if calls is None:                       # None = all stations (the window preselects nothing up to 5)
            calls = [str(row[1]) for row in self.station_rows(query.start, query.end)][:MAX_ALL_STATIONS]
        for call in calls:
            rows = self.series_rows(call, query.start, query.end)
            buckets, data = aggregate(rows, metric_ids, query.start, query.end, resolution)
            result.buckets = buckets
            for mid in metric_ids:
                values, vmin, vmax = data[mid]
                result.series.append(Series(mid, values, entity_id=call, vmin=vmin, vmax=vmax))
        return result

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != 'wx_stations':
            return None
        wanted = set(entity_ids) if entity_ids else None
        rows = []
        for row in self.station_rows(start, end):
            if wanted is not None and str(row[1]) not in wanted:
                continue
            out = []
            for cid, _unit, col, factor in STATION_COLUMNS:
                value = row[col] if col < len(row) else None
                if cid == 'last':
                    rx_time = wx_time(value)
                    out.append(rx_time.timestamp() if rx_time else None)
                elif factor is None:
                    out.append('' if value is None else str(value))
                else:
                    out.append(wx_number(value, factor))
            rows.append(out)
            if limit and len(rows) >= limit:
                break
        return Table('wx_stations', rows)

    def kpis(self, start, end):
        out = []
        stats = self._get_mon_stats() if self._get_mon_stats is not None else None
        if stats is not None:
            # live monitor counters (memory only): packets received in the last 10 minutes, trend per minute
            snap = stats.snapshot('10m')
            out.append(Kpi('rx_10m', 'stat_k_aprs_rx_10m', float(snap['total']), unit='count',
                           trend=[float(a + b) for a, b in zip(snap['series_rf'], snap['series_is'])],
                           cli_label='APRS 10 min'))
        return out

    def events(self, start, end, kinds=None):
        """ PRIO 71 A4: APRS-IS connected / lost / login or connect failed / watchdog (no host, no call) """
        history = self._get_ais_events() if self._get_ais_events is not None else None
        out = []
        for ts, kind in history or ():
            if kind not in AIS_EVENT_SEVERITY or not start <= ts <= end or (kinds and kind not in kinds):
                continue
            out.append(Event(ts, kind, f'stat_e_aprs_{kind}', {}, severity=AIS_EVENT_SEVERITY[kind]))
        return out


AIS_EVENT_SEVERITY = {'ais_up': 'info', 'ais_lost': 'warn', 'ais_login_fail': 'warn',
                      'ais_connect_fail': 'warn', 'ais_watchdog': 'warn', 'ais_config_error': 'warn'}


def make(popt_core):
    if popt_core is None or not hasattr(popt_core, 'get_database'):
        return None
    def get_mon_stats():
        ais = popt_core.get_aprs_ais() if hasattr(popt_core, 'get_aprs_ais') else None
        return getattr(ais, 'mon_stats', None)
    def get_ais_events():
        ais = popt_core.get_aprs_ais() if hasattr(popt_core, 'get_aprs_ais') else None
        return ais.ais_events() if hasattr(ais, 'ais_events') else None
    return APRSStatProvider(get_db=popt_core.get_database, get_mon_stats=get_mon_stats,
                            get_ais_events=get_ais_events)
