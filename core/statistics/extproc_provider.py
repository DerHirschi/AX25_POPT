"""
    PoPT - statistics provider 'extproc': external programs PoPT runs (Dire Wolf, ...), DEV-Direwolf.

    Reads popt_core.get_ext_process() (core/ext_process/manager.ExtProcessManager), attributes only:
      .snapshot()             [{name, profile, state, own, uptime, restarts (automatic, since PoPT start),
                               last_rc, ...}] - last_error is never shown (may hold paths, like EXTPROC)
      .get_instance(n).generation   started processes since PoPT start (manual and automatic)
      .stat_hourly            optional core.statistics.hourly.HourlyCounters (counting patch to DEV-Direwolf):
                                start:<name>    process started (not after a crash)
                                restart:<name>  automatic restart after a crash
                                crash:<name>    ended with an error while starting/running
                                fail:<name>     start not possible (program missing, ...)
                                up_s:<name>     seconds an own process was starting/running
                              without it: state now and the counters since PoPT start only.
    Sysop area (public = False). Hub thread only. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.audit import ring_events
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet, Snapshot, Table,
                                   TableDef, ViewDef)

NOW_SLACK_S = 120.0
STATES = ('stopped', 'starting', 'running', 'stopping', 'exited', 'crashed', 'given_up', 'foreign', 'failed')
UP_STATES = ('starting', 'running')
# metric id -> ring prefix
METRICS = {'starts': 'start', 'restarts': 'restart', 'crashes': 'crash', 'failures': 'fail', 'uptime': 'up_s'}


def _num(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class ExtProcStatProvider(StatProvider):
    id = 'extproc'
    title_key = 'stat_area_extproc'
    order = 85
    public = False

    def __init__(self, get_manager, clock=time.time):
        """ get_manager() -> ExtProcessManager or None (no external programs configured) """
        self._get = get_manager
        self._clock = clock

    # ---------------------------------------------------------------- sources
    def _mgr(self):
        try:
            return self._get()
        except Exception:
            return None

    def _snap(self) -> dict:
        """ {name: snapshot dict} in configuration order """
        try:
            items = self._mgr().snapshot()
        except Exception:
            return {}
        return {str(s['name']): s for s in items or [] if isinstance(s, dict) and s.get('name') is not None}

    def _generation(self, name):
        try:
            return int(self._mgr().get_instance(name).generation)
        except Exception:
            return None

    def _ring(self):
        ring = getattr(self._mgr(), 'stat_hourly', None)
        return ring if callable(getattr(ring, 'hours', None)) else None

    def _hours(self, start=None, end=None) -> list:
        ring = self._ring()
        if ring is None:
            return []
        try:
            return ring.hours(start, end) if start is not None else ring.hours()
        except Exception:
            return []

    def _names(self, hours=None) -> list:
        out = list(self._snap())
        extra = set()
        prefixes = set(METRICS.values())
        for _h, counts in (self._hours() if hours is None else hours):
            for key in counts:
                prefix, _, name = key.partition(':')
                if prefix in prefixes and name and name not in out:
                    extra.add(name)
        return out + sorted(extra)

    @staticmethod
    def _sum(hours, prefix, name=None) -> float:
        total = 0.0
        for _h, counts in hours:
            for key, n in counts.items():
                p, _, k = key.partition(':')
                if p == prefix and (name is None or k == name):
                    total += n
        return total

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    # ---------------------------------------------------------------- description
    def available(self):
        if self._mgr() is None:
            return False, 'stat_no_extproc'
        if not self._names():
            return False, 'stat_no_extproc'
        return True, ''

    def metrics(self):
        res = ['hour', 'day']
        labels = {'starts': 'Starts', 'restarts': 'Restarts', 'crashes': 'Crashes', 'failures': 'Start failed',
                  'uptime': 'Runtime'}
        return [MetricDef(mid, f'stat_m_ext_{mid}', 's' if mid == 'uptime' else 'count', 'counter', 'instance',
                          res, cli_label=labels[mid])
                for mid in METRICS]

    def tables(self):
        def c(cid, unit='count', label=''):
            return ColumnDef(cid, f'stat_c_ext_{cid}', unit, cli_label=label or cid)
        return [TableDef('instances', 'stat_t_ext_instances', [
            c('instance', 'text', 'Program'), c('profile', 'text', 'Profile'), c('state', 'key', 'State'),
            c('uptime_now', 's', 'Up now'), c('starts', label='Starts'), c('restarts', label='Restarts'),
            c('crashes', label='Crashes'), c('failures', label='Start failed'), c('runtime', 's', 'Runtime'),
            c('last_rc', 'text', 'Last exit'),
        ], default_sort='crashes', entity_type='instance')]

    def views(self):
        return [ViewDef('overview', 'stat_v_ext_overview', [
            PanelDef('kpi', ['instances', 'running', 'crashes', 'restarts']),
            PanelDef('bar', ['uptime'], {'by_entity': True}),
            PanelDef('bar', ['crashes'], {'by_entity': True}),
            PanelDef('timeseries', ['starts', 'restarts', 'failures']),
            PanelDef('table', ['instances']),
        ])]

    def entities(self, entity_type='instance', start=0.0, end=0.0):
        if entity_type != 'instance':
            return []
        return [Entity(n, n) for n in self._names()]

    def coverage(self) -> dict:
        hours = self._hours()
        if not hours:
            return {}
        return {'minute': self._clock(), 'hour': hours[0][0], 'day': hours[0][0]}

    # ---------------------------------------------------------------- series
    def series(self, query):
        if self._ring() is None:
            return None
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        hours = self._hours(query.start, query.end)
        names = [n for n in self._names() if not query.entity_ids or n in query.entity_ids]
        out = []
        for mid in query.metric_ids:
            prefix = METRICS.get(mid)
            if prefix is None:
                continue
            values = {n: [None] * len(buckets) for n in names}
            for hour, counts in hours:
                idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
                if idx is None:
                    continue
                for n in names:
                    v = float(counts.get(f'{prefix}:{n}', 0))
                    cur = values[n][idx]
                    values[n][idx] = v if cur is None else cur + v
            out.extend(Series(mid, values[n], n) for n in names)
        return SeriesSet(res, buckets, out, source='external programs (memory, 48 h)')

    # ---------------------------------------------------------------- tables / KPIs
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id != 'instances' or self._mgr() is None:
            return None
        now = self._is_now(end)
        has_ring = self._ring() is not None
        if not now and not has_ring:
            return None
        hours = self._hours(start, end)
        snap = self._snap()
        rows = []
        for name in self._names():
            if entity_ids and name not in entity_ids:
                continue
            s = snap.get(name, {})
            state = str(s.get('state') or '')
            state_key = f'stat_ext_state_{state}' if state in STATES else ('stat_ext_state_removed' if not s else '')
            up_now = round(float(s.get('uptime') or 0)) if now and state in UP_STATES else ''
            if has_ring:
                counts = [round(self._sum(hours, METRICS[m], name)) for m in ('starts', 'restarts', 'crashes',
                                                                              'failures', 'uptime')]
            else:                       # since PoPT start, from the snapshot
                gen = self._generation(name)
                restarts = _num(s.get('restarts'))
                counts = ['' if gen is None else max(0, gen - restarts), restarts, '', '', '']
            last_rc = s.get('last_rc')
            rows.append([name, str(s.get('profile') or ''), state_key, up_now] + counts
                        + ['' if last_rc is None else str(last_rc)])
        total = None
        if len(rows) > 1:
            total = ['Total', '', '', ''] + [
                sum(r[i] for r in rows) if all(isinstance(r[i], int) for r in rows) else ''
                for i in range(4, 9)] + ['']
        return Table(table_id, rows[:limit], total=total)

    def kpis(self, start, end):
        if self._mgr() is None:
            return []
        out = []
        snap = self._snap()
        if self._is_now(end):
            out.append(Kpi('instances', 'stat_k_ext_instances', float(len(snap)), 'count', cli_label='Programs'))
            out.append(Kpi('running', 'stat_k_ext_running',
                           float(sum(1 for s in snap.values() if s.get('state') in ('running', 'foreign'))),
                           'count', cli_label='Running'))
        if self._ring() is not None:
            hours = self._hours(start, end)
            out.append(Kpi('crashes', 'stat_k_ext_crashes', self._sum(hours, 'crash'), 'count', cli_label='Crashes'))
            out.append(Kpi('restarts', 'stat_k_ext_restarts', self._sum(hours, 'restart'), 'count',
                           cli_label='Restarts'))
        elif self._is_now(end) and snap:
            out.append(Kpi('restarts', 'stat_k_ext_restarts_start',
                           float(sum(_num(s.get('restarts')) for s in snap.values())), 'count', cli_label='Restarts'))
        return out

    def snapshot(self):
        snap = self._snap()
        if not snap:
            return None
        state = {n: {'state': s.get('state'), 'restarts': _num(s.get('restarts'))} for n, s in snap.items()}
        return Snapshot(ts=self._clock(), kpis=[], state={'extproc': state})


    # ---------------------------------------------------------------- events (PRIO 71 A3)
    EVENT_SPEC = (('crash', None, 'ext_crash', 'stat_e_ext_crash', 'alarm'),
                  ('fail', None, 'ext_fail', 'stat_e_ext_fail', 'alarm'),
                  ('restart', None, 'ext_restart', 'stat_e_ext_restart', 'info'))

    def events(self, start, end, kinds=None):
        """ per hour and instance: crashes, start failures, restarts """
        evs = ring_events(self._hours(), start, end, self.EVENT_SPEC)
        return [e for e in evs if not kinds or e.kind in kinds]


def make(popt_core):
    if popt_core is None or not callable(getattr(popt_core, 'get_ext_process', None)):
        return None
    return ExtProcStatProvider(get_manager=popt_core.get_ext_process)
