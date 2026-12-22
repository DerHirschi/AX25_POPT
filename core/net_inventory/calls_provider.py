"""
Statistics provider 'calls' (area 'calls'): the call audit (R41 S5 / D2, owner DEV-UserDB;
DEV-UserDB/berichte/SKIZZE_MH_USERDB_GUI.md section 2). Where and when was a call seen - per day, source and port,
from the network inventory (net_seen_day through DEV-DB's net_seen_call). The GUI (D3) and later the CLI read it
through the hub like every provider. Its own area: the statistics window shows only area 'stats' and has no call
input, so a 'stats' area would always be empty there (STATISTIK>USERDB-5).

    query.entity_ids = ['MD1ABC']      the base call with every SSID
    query.entity_ids = ['MD1ABC-7']    exactly this call

Rules:
  * sysop only (public False): calls of other stations, APRS-IS included (only a place seen, never an alarm, F2);
  * read only, hub thread, one indexed DB query per call and request (DEV-DB: < 1 ms on 150 000 rows);
  * day resolution only: net_seen_day counts UTC days, a UTC day goes into the local day bucket of its noon;
  * without a call (entity_ids) there is nothing to show: the inventory has no list of all calls for the window.
Tk-free. Spec: doc/specs/statistics_provider.txt
"""
import calendar
import time
from datetime import datetime

from core.net_inventory import catalog as cat
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider, log_source_error
from core.statistics.types import (ColumnDef, MetricDef, PanelDef, Series, SeriesSet, Table, TableDef, ViewDef)

ENTITY = 'call'
DAY_S = 86400
MAX_CALLS = 10              # calls per request (a window asks for one; the CLI maybe a few)
# sources shown, in this order; metric 'win_<src>' = counted 10-min windows per day (catalog.WINDOW_S)
SOURCES = ('MH', 'ARF', 'AIS', 'NR', 'BBS', 'CON')
TABLE_PORTS = 'ports_sources'
COLUMNS = (('src', 'stat_calls_col_src', 'key'), ('port', 'stat_calls_col_port', 'text'),
           ('first', 'stat_calls_col_first', 'time'), ('last', 'stat_calls_col_last', 'time'),
           ('days', 'stat_calls_col_days', 'count'), ('windows', 'stat_calls_col_windows', 'count'),
           ('frames', 'stat_calls_col_frames', 'count'))


def src_key(src: str) -> str:
    return f'stat_calls_src_{src}'


def _norm_call(call):
    call = str(call or '').strip().upper()
    if not call or len(call) > cat.CALL_MAX or ' ' in call:
        return None
    return call


def _day_bucket(day: str):
    """ local day bucket of a UTC day 'YYYY-MM-DD' (its noon), None for a bad day """
    try:
        noon = calendar.timegm(time.strptime(day, '%Y-%m-%d')) + DAY_S // 2
    except (TypeError, ValueError):
        return None
    return bucket_of(datetime.fromtimestamp(noon), 'day')


class CallsStatProvider(StatProvider):
    id = 'calls'
    title_key = 'stat_area_calls'
    order = 60
    public = False
    area = 'calls'              # not in the statistics window (it cannot enter a call); hub + entity_ids only

    def __init__(self, get_db, clock=time.time):
        self._get_db = get_db
        self._clock = clock

    # ---------------------------------------------------------------- data
    def _db(self):
        try:
            db = self._get_db()
        except Exception:
            log_source_error(self.id, 'database')
            return None
        return db if callable(getattr(db, 'net_seen_call', None)) else None

    def _rows(self, call: str, since: float) -> list:
        db = self._db()
        if db is None:
            return []
        try:
            return db.net_seen_call(call, since=max(0.0, since - DAY_S), base='-' not in call) or []
        except Exception:
            log_source_error(self.id, 'net_seen_call')
            return []

    @staticmethod
    def _calls(entity_ids) -> list:
        out = []
        for raw in entity_ids or ():
            call = _norm_call(raw)
            if call and call not in out:
                out.append(call)
        return out[:MAX_CALLS]

    # ---------------------------------------------------------------- description
    def available(self):
        return (True, '') if self._db() is not None else (False, 'stat_calls_no_db')

    def metrics(self):
        out = [MetricDef(f'win_{src}', src_key(src), unit='count', kind='counter', entity_type=ENTITY,
                         resolutions=['day'], cli_label=src, public=False) for src in SOURCES]
        out.append(MetricDef('frames', 'stat_calls_col_frames', unit='count', kind='counter', entity_type=ENTITY,
                             resolutions=['day'], cli_label='Frames', public=False))
        return out

    def tables(self):
        return [TableDef(TABLE_PORTS, 'stat_calls_tab_ports',
                         [ColumnDef(cid, key, unit) for cid, key, unit in COLUMNS],
                         default_sort='last', entity_type=ENTITY, public=False)]

    def views(self):
        return [ViewDef('seen', 'stat_area_calls', [
            PanelDef('stacked', [f'win_{src}' for src in SOURCES], title_key='stat_calls_view_days'),
            PanelDef('table', [TABLE_PORTS], title_key='stat_calls_tab_ports')])]

    def coverage(self) -> dict:
        return {'day': self._clock() - cat.DEFAULTS['keep_seen_day_d'] * DAY_S} if self._db() is not None else {}

    # ---------------------------------------------------------------- series and table
    def series(self, query):
        if query.resolution not in ('day', 'auto'):
            return None
        calls = self._calls(query.entity_ids)
        buckets = bucket_starts(query.start, query.end, 'day')
        out = SeriesSet('day', buckets, source='net_seen_day')
        if not calls or not buckets:
            return out
        index = {b: i for i, b in enumerate(buckets)}
        wanted = set(query.metric_ids or ())
        for call in calls:
            vals = {}
            for row in self._rows(call, query.start):
                i = index.get(_day_bucket(row.get('day')))
                if i is None:
                    continue
                src = row.get('src')
                for mid, value in ((f'win_{src}', row.get('n')), ('frames', row.get('frames'))):
                    if mid in wanted and value is not None:
                        vals.setdefault(mid, [None] * len(buckets))
                        vals[mid][i] = (vals[mid][i] or 0) + int(value)
            for mid in sorted(vals):
                out.series.append(Series(mid, vals[mid], entity_id=call))
        return out

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != TABLE_PORTS:
            return None
        rows = {}
        for call in self._calls(entity_ids):
            for row in self._rows(call, start):
                last = row.get('last_ts')
                if last is not None and last < start:
                    continue
                key = (row.get('src'), row.get('port_id'))
                agg = rows.setdefault(key, {'first': None, 'last': None, 'days': set(), 'windows': 0, 'frames': None})
                first = row.get('first_ts')
                if first is not None and (agg['first'] is None or first < agg['first']):
                    agg['first'] = first
                if last is not None and (agg['last'] is None or last > agg['last']):
                    agg['last'] = last
                agg['days'].add(row.get('day'))
                agg['windows'] += int(row.get('n') or 0)
                if row.get('frames') is not None:
                    agg['frames'] = (agg['frames'] or 0) + int(row['frames'])
        out = []
        for (src, port), agg in rows.items():
            port_txt = '' if port in (None, cat.NO_PORT) else str(port)
            out.append([src_key(src), port_txt, agg['first'], agg['last'], len(agg['days']), agg['windows'],
                        agg['frames']])
        out.sort(key=lambda r: -(r[3] or 0))
        return Table(TABLE_PORTS, out[:max(int(limit), 0)])


def make(popt_core):
    if popt_core is None or not callable(getattr(popt_core, 'get_database', None)):
        return None
    return CallsStatProvider(get_db=popt_core.get_database)
