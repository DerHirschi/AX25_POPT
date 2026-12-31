"""
    PoPT - statistics provider 'logs': warnings and errors of the log (PRIO 71 A2).

    Reads the log ring (core/statistics/log_ring.py) that cfg/logger_config.py installs at the root logger.
    The texts in the ring are already cleaned (no secrets, masked addresses); this provider only passes
    them on. Events go to the events area of the statistics window, series/KPIs/table to its own area.
    Memory only, since the start of PoPT (ring: RING_MAX entries, counters: 48 hours).
    Core module: no Tk, Python >= 3.8.
"""
import logging
import time
from datetime import datetime

from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider, log_source_error
from core.statistics.types import (ColumnDef, Event, Kpi, MetricDef, PanelDef, Series, SeriesSet, Table, TableDef,
                                   ViewDef)

METRICS = ('warn', 'alarm')                 # hourly counter names of log_ring: WARNING, ERROR and worse
EVENT_KINDS = ('log_warn', 'log_error')
SOURCE_PREFIX = 'src:'


class LogProvider(StatProvider):
    id = 'logs'
    title_key = 'stat_area_logs'
    order = 95
    public = False

    def __init__(self, get_ring, clock=time.time):
        self._get_ring = get_ring
        self._clock = clock

    def _ring(self):
        try:
            return self._get_ring()
        except Exception:
            log_source_error(self.id, 'log ring')
            return None

    def available(self):
        return (True, '') if self._ring() is not None else (False, 'stat_logs_no_ring')

    # ---------------------------------------------------------------- description
    def metrics(self):
        return [MetricDef('warn', 'stat_m_logs_warn', 'count', 'counter', resolutions=['hour', 'day'],
                          cli_label='Log warn', public=False),
                MetricDef('alarm', 'stat_m_logs_error', 'count', 'counter', resolutions=['hour', 'day'],
                          cli_label='Log error', public=False)]

    def tables(self):
        return [TableDef('sources', 'stat_t_logs_sources',
                         [ColumnDef('source', 'stat_c_logs_source', 'text', cli_label='Source'),
                          ColumnDef('warn', 'stat_m_logs_warn', 'count', cli_label='Warn'),
                          ColumnDef('alarm', 'stat_m_logs_error', 'count', cli_label='Error')], public=False)]

    def views(self):
        return [ViewDef('logs', 'stat_v_logs', [
            PanelDef('kpi', ['warn', 'alarm']),
            PanelDef('stacked', ['alarm', 'warn'], options={'colors': {'alarm': 'down', 'warn': 'wait'}}),
            PanelDef('table', ['sources'])])]

    def coverage(self):
        ring = self._ring()
        if ring is None:
            return {}
        first = ring.oldest()
        return {'minute': self._clock(), 'hour': first, 'day': first}

    # ---------------------------------------------------------------- data
    def series(self, query):
        ring = self._ring()
        if ring is None:
            return None
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        wanted = [m for m in query.metric_ids if m in METRICS]
        values = {m: [0.0] * len(buckets) for m in wanted}
        for hour, counts in ring.hourly.hours(query.start, query.end):
            idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
            if idx is not None:
                for m in wanted:
                    values[m][idx] += float(counts.get(m, 0))
        return SeriesSet(res, buckets, [Series(m, values[m]) for m in wanted], source='log (memory, 48 h)')

    def _per_source(self, start, end) -> dict:
        """ {source: [warn, alarm]} from the ring entries in the range (repeats counted) """
        out = {}
        for ts, level, src, _text, repeat in self._ring().entries(start, end):
            row = out.setdefault(src, [0, 0])
            row[1 if level >= logging.ERROR else 0] += repeat
        return out

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != 'sources' or self._ring() is None:
            return None
        per = self._per_source(start, end)
        rows = [[src, w, a] for src, (w, a) in sorted(per.items(), key=lambda kv: (-sum(kv[1]), kv[0]))]
        # WEB-76 (user): no total row - the KPI boxes of the view show the same sums (warn / alarm)
        return Table('sources', rows[:limit])

    def kpis(self, start, end):
        ring = self._ring()
        if ring is None:
            return []
        warn = ring.hourly.total('warn', start, end)
        alarm = ring.hourly.total('alarm', start, end)
        return [Kpi('warn', 'stat_m_logs_warn', float(warn), 'count', severity='warn' if warn else 'ok',
                    cli_label='Log warn', public=False),
                Kpi('alarm', 'stat_m_logs_error', float(alarm), 'count', severity='alarm' if alarm else 'ok',
                    cli_label='Log error', public=False)]

    def events(self, start, end, kinds=None):
        ring = self._ring()
        if ring is None:
            return []
        wanted = set(kinds or EVENT_KINDS)
        out = []
        for ts, level, src, text, repeat in ring.entries(start, end):
            kind = 'log_error' if level >= logging.ERROR else 'log_warn'
            if kind not in wanted:
                continue
            args = {'src': src, 'level': logging.getLevelName(level), 'text': text or '–',
                    'n': f' (×{repeat})' if repeat > 1 else ''}
            out.append(Event(ts, kind, 'stat_e_log', args, entity_id=src,
                             severity='alarm' if kind == 'log_error' else 'warn'))
        return out


def make(popt_core=None):
    from core.statistics.log_ring import get_ring
    return LogProvider(get_ring)
