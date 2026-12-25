"""
    PoPT - APRS weather window: Tk-free model (PRIO 23 G2, SKIZZE_APRS_GUI §2).

    Holds what the window shows (list period, search, RF/APRS-IS filter, chosen station, graph period,
    visible graphs) and turns provider results ('aprs', ax25aprs/aprs_stat_provider.py) into list rows
    and plot lines. The window asks the statistics hub (hub.cached, hub thread) - never the DB.

    Values from the provider are metric (wind km/h); the display unit comes from cfg/units.py.
    Gaps: a packet without a value is a gap; no packet for more than GAP_FACTOR x the usual
    interval is a gap too; between packets the line is drawn.
"""
import math
from datetime import datetime

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_wx_stat_constant import STATION_COLUMNS
import cfg.units as units
from core.statistics.periods import PERIODS, STEP
from core.statistics.types import Query

LIST_PERIODS = ('1h', '24h', '7d', '30d')
PLOT_PERIODS = ('24h', '7d', '30d', '1y')
SOURCES = ('all', 'rf', 'is')
GAP_FACTOR = 3.0
LIST_LIMIT = 1000
LIVE_PLOT_S = 30.0          # the graph of the shown station follows new packets at most this often

# graph id -> visible by default (F6: temperature, pressure, wind, rain, humidity; light/dew point off)
GRAPHS = (
    ('temp', True),
    ('dewpoint', False),        # drawn into the temperature graph
    ('pressure', True),
    ('wind', True),
    ('rain', True),
    ('humidity', True),
    ('lum', False),
)
GRAPH_IDS = tuple(g for g, _ in GRAPHS)
PANELS = ('temp', 'pressure', 'wind', 'rain', 'humidity', 'lum')     # one axes each (dewpoint: in temp)
SERIES_METRICS = ('wx_temp', 'wx_pressure', 'wx_humidity', 'wx_wind', 'wx_gust', 'wx_wind_dir',
                  'wx_rain_1h', 'wx_rain_24h', 'wx_rain_day', 'wx_lum')

# list columns: (id, header string key, unit for the header, width, anchor)
LIST_COLUMNS = (
    ('last', 'aprs_wx_c_last', '', 120, 'w'),
    ('call', 'stat_c_aprs_call', '', 90, 'w'),
    ('port', 'stat_c_aprs_port', '', 55, 'center'),
    ('distance', 'stat_c_aprs_distance', 'distance', 70, 'e'),
    ('temp', 'stat_c_aprs_temp', 'temperature', 70, 'e'),
    ('humidity', 'stat_c_aprs_humidity', 'humidity', 70, 'e'),
    ('pressure', 'stat_c_aprs_pressure', 'pressure', 80, 'e'),
    ('wind', 'stat_c_aprs_wind', 'wind', 75, 'e'),
    ('gust', 'stat_c_aprs_gust', 'wind', 75, 'e'),
    ('wind_dir', 'stat_c_aprs_wind_dir', '', 70, 'e'),
    ('rain_1h', 'stat_c_aprs_rain_1h', 'rain', 70, 'e'),
    ('rain_24h', 'stat_c_aprs_rain_24h', 'rain', 70, 'e'),
    ('locator', 'stat_c_aprs_locator', '', 70, 'w'),
)
EMPTY = '—'
_ROW_INDEX = {cid: i for i, (cid, _u, _c, _f) in enumerate(STATION_COLUMNS)}


def getNew_wx_gui_cfg() -> dict:
    """ stored in gui_main_parm['gui_aprs_wx'] """
    return {
        'list_period': '24h',
        'plot_period': '24h',
        'source': 'all',
        'graphs': [g for g, on in GRAPHS if on],
        'sash': 0.25,               # list share of the height (GUI>APRS-6 #3: graphs get the room)
    }


def normalize_wx_gui_cfg(cfg) -> dict:
    out = getNew_wx_gui_cfg()
    if not isinstance(cfg, dict):
        return out
    if cfg.get('list_period') in LIST_PERIODS:
        out['list_period'] = cfg['list_period']
    if cfg.get('plot_period') in PLOT_PERIODS:
        out['plot_period'] = cfg['plot_period']
    if cfg.get('source') in SOURCES:
        out['source'] = cfg['source']
    graphs = cfg.get('graphs')
    if isinstance(graphs, (list, tuple)):
        out['graphs'] = [g for g in GRAPH_IDS if g in graphs]
    try:
        out['sash'] = min(0.9, max(0.1, float(cfg.get('sash', out['sash']))))
    except (TypeError, ValueError):
        pass
    return out


def dew_point(temp_c, humidity):
    """ Magnus formula (°C); None when a value is missing or humidity is not in 1..100 """
    if temp_c is None or humidity is None or not 0 < humidity <= 100:
        return None
    a, b = 17.62, 243.12
    gamma = a * temp_c / (b + temp_c) + math.log(humidity / 100.0)
    return b * gamma / (a - gamma)


def resolution_for(start: float, end: float) -> str:
    """ raw-like minute buckets up to 7 days, hours up to 31 days, days beyond (Skizze §2.2) """
    span = end - start - 3600       # slack: the window adds a minute and rounds to minutes
    if span <= 7 * 86400:
        return 'minute'
    if span <= 31 * 86400:
        return 'hour'
    return 'day'


def compass(deg) -> str:
    if deg is None:
        return ''
    names = ('N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW')
    return names[int((float(deg) % 360) / 45.0 + 0.5) % 8]


class WXViewModel:
    def __init__(self, cfg=None, unit_cfg=None):
        cfg = normalize_wx_gui_cfg(cfg)
        self.list_period = cfg['list_period']
        self.plot_period = cfg['plot_period']
        self.source = cfg['source']
        self.graphs = set(cfg['graphs'])
        self.sash = cfg['sash']
        self.search = ''
        self.station = ''
        self.plot_range = None          # (start, end) custom range, None = plot_period up to now
        self.unit_cfg = unit_cfg        # None: POPT_CFG

    # ---------------------------------------------------------------- settings
    def to_cfg(self) -> dict:
        return {'list_period': self.list_period, 'plot_period': self.plot_period, 'source': self.source,
                'graphs': [g for g in GRAPH_IDS if g in self.graphs], 'sash': self.sash}

    def set_graph(self, graph_id: str, on: bool):
        if graph_id not in GRAPH_IDS:
            return
        if on:
            self.graphs.add(graph_id)
        else:
            self.graphs.discard(graph_id)

    def visible_panels(self) -> list:
        return [p for p in PANELS if p in self.graphs]

    # ---------------------------------------------------------------- requests
    @staticmethod
    def _range(name, now):
        return now - PERIODS[name].total_seconds(), now

    def list_request(self, now: float) -> dict:
        start, end = self._range(self.list_period, now)
        return {'table_id': 'wx_stations', 'start': start, 'end': end + 60.0, 'entity_ids': None,
                'limit': LIST_LIMIT}

    def plot_span(self, now: float):
        if self.plot_range:
            return self.plot_range
        start, end = self._range(self.plot_period, now)
        return start, end + 60.0

    def series_query(self, now: float, call: str = None):
        call = call or self.station
        if not call:
            return None
        start, end = self.plot_span(now)
        # align to the minute so repeated requests within a minute hit the hub cache
        start, end = math.floor(start / 60.0) * 60.0, math.ceil(end / 60.0) * 60.0
        return Query(list(SERIES_METRICS), start, end, resolution_for(start, end), [call])

    # ---------------------------------------------------------------- list
    def header(self, unit_key: str) -> str:
        cfg = self.unit_cfg
        return {
            'distance': units.distance_unit(cfg),
            'temperature': units.temperature_unit(cfg),
            'pressure': units.pressure_unit(cfg),
            'wind': units.wind_unit(cfg),
            'rain': units.rain_unit(cfg),
            'humidity': '%',
        }.get(unit_key, '')

    def _cell(self, cid, row):
        value = row[_ROW_INDEX[cid]] if cid in _ROW_INDEX and _ROW_INDEX[cid] < len(row) else None
        cfg = self.unit_cfg
        if cid == 'last':
            return datetime.fromtimestamp(value).strftime('%Y-%m-%d %H:%M') if value else EMPTY
        if cid in ('call', 'locator', 'port'):
            return str(value) if value not in (None, '') else EMPTY
        if value is None:
            return EMPTY
        if cid == 'distance':
            return EMPTY if value < 0 else f'{units.to_display_distance(value, cfg):.1f}'
        if cid == 'temp':
            return f'{units.to_display_temperature(value, cfg):.1f}'
        if cid == 'pressure':
            disp = units.to_display_pressure(value, cfg)
            return f'{disp:.2f}' if units.is_imperial(cfg) else f'{disp:.1f}'
        if cid in ('wind', 'gust'):
            return f'{units.to_display_wind(value, cfg):.1f}'
        if cid in ('rain_1h', 'rain_24h'):
            disp = units.to_display_rain(value, cfg)
            return f'{disp:.2f}' if units.is_imperial(cfg) else f'{disp:.1f}'
        if cid == 'wind_dir':
            return f'{value:.0f} {compass(value)}'
        if cid == 'humidity':
            return f'{value:.0f}'
        return str(value)

    def matches(self, row) -> bool:
        call = str(row[_ROW_INDEX['call']])
        if self.search and self.search.upper() not in call.upper():
            return False
        is_inet = str(row[_ROW_INDEX['port']]) == APRS_INET_PORT_ID
        if self.source == 'rf' and is_inet:
            return False
        if self.source == 'is' and not is_inet:
            return False
        return True

    def list_rows(self, table) -> list:
        """ provider table -> [(iid, values, tags)] for SortableTree.set_rows (filtered) """
        out = []
        for row in (table.rows if table is not None else []):
            if not self.matches(row):
                continue
            call = str(row[_ROW_INDEX['call']])
            out.append((call, [self._cell(cid, row) for cid, *_rest in LIST_COLUMNS], ()))
        return out

    @staticmethod
    def station_row(table, call: str):
        for row in (table.rows if table is not None else []):
            if str(row[_ROW_INDEX['call']]) == call:
                return row
        return None

    def station_info(self, row, now: float) -> dict:
        """ texts of the graph header: call, locator, distance, comment, last time and age """
        if row is None:
            return {}
        last = row[_ROW_INDEX['last']]
        dist = row[_ROW_INDEX['distance']]
        return {
            'call': str(row[_ROW_INDEX['call']]),
            'locator': str(row[_ROW_INDEX['locator']] or ''),
            'distance': units.fmt_distance(dist, self.unit_cfg) if dist is not None and dist >= 0 else '',
            'comment': str(row[_ROW_INDEX['comment']] or ''),
            'last': datetime.fromtimestamp(last).strftime('%Y-%m-%d %H:%M') if last else '',
            'age_min': int(max(0.0, now - last) // 60) if last else None,
        }

    # ---------------------------------------------------------------- plot
    def _convert(self, metric_id, value):
        if value is None:
            return None
        cfg = self.unit_cfg
        if metric_id == 'wx_temp':
            return units.to_display_temperature(value, cfg)
        if metric_id == 'wx_pressure':
            return units.to_display_pressure(value, cfg)
        if metric_id in ('wx_wind', 'wx_gust'):
            return units.to_display_wind(value, cfg)
        if metric_id.startswith('wx_rain'):
            return units.to_display_rain(value, cfg)
        return value

    def plot_lines(self, result) -> dict:
        """ SeriesSet of one station -> {metric id: (times [datetime], values [float, NaN = gap])} plus
        'dewpoint'. Buckets without any packet are skipped (the line connects the packets) unless the
        pause is longer than GAP_FACTOR x the usual interval; a packet without the value is a gap. """
        if result is None or not result.series:
            return {}
        values = {s.metric_id: s.values for s in result.series}
        buckets = list(result.buckets)
        present = [i for i in range(len(buckets))
                   if any(i < len(v) and v[i] is not None for v in values.values())]
        if not present:
            return {}
        step = STEP.get(result.resolution, 86400)
        diffs = sorted(buckets[b] - buckets[a] for a, b in zip(present, present[1:]))
        usual = diffs[len(diffs) // 2] if diffs else step
        limit = max(GAP_FACTOR * usual, 1.5 * step)
        temp, hum = values.get('wx_temp'), values.get('wx_humidity')
        if temp and hum:
            values['dewpoint'] = [dew_point(t, h) for t, h in zip(temp, hum)]
        out = {}
        for mid, vals in values.items():
            times, ys = [], []
            prev = None
            for i in present:
                if prev is not None and buckets[i] - buckets[prev] > limit:
                    times.append(datetime.fromtimestamp((buckets[i] + buckets[prev]) / 2.0))
                    ys.append(math.nan)
                value = vals[i] if i < len(vals) else None
                conv = self._convert('wx_temp' if mid == 'dewpoint' else mid, value)
                times.append(datetime.fromtimestamp(buckets[i]))
                ys.append(math.nan if conv is None else float(conv))
                prev = i
            if any(not math.isnan(y) for y in ys):
                out[mid] = (times, ys)
        return out

    @staticmethod
    def stats(line) -> tuple:
        """ (min, max, mean) of a plot line; None when it holds no value """
        vals = [y for y in line[1] if not math.isnan(y)]
        if not vals:
            return None
        return min(vals), max(vals), sum(vals) / len(vals)

    def unit_label(self, panel: str) -> str:
        return {
            'temp': self.header('temperature'),
            'pressure': self.header('pressure'),
            'wind': self.header('wind'),
            'rain': self.header('rain'),
            'humidity': '%',
            'lum': 'W/m²',
        }.get(panel, '')
