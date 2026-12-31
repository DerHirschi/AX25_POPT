"""
    PoPT - statistics provider 'filetransfer': transfers per protocol, bytes and aborts.

    Source: core/statistics/ft_stats.FT_STATS, fed by the file transfer at the end of every transfer
    (FileTransport.ft_end, DEV-FileTransfer). Memory only: hourly series 48 h, totals since start.
    Entities = protocols (Text, Bin, AutoBin, YAPP, YAPP-C, DIDADIT, ...). No file names, no calls.
    Hub thread only. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.audit import ring_events
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.ft_stats import OVERFLOW_REASON
from core.statistics.types import (ROW_REST, ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet, Table,
                                   TableDef, ViewDef)

NOW_SLACK_S = 120.0
# metric id -> hourly counter prefix (ft_stats)
SERIES = {'transfers': 'n', 'done': 'done', 'aborted': 'abort', 'errors': 'error',
          'bytes_rx': 'bytes_rx', 'bytes_tx': 'bytes_tx'}


class FtStatProvider(StatProvider):
    id = 'filetransfer'
    title_key = 'stat_area_ft'
    order = 55
    public = True                   # counts per protocol only

    def __init__(self, stats=None, clock=time.time):
        if stats is None:
            from core.statistics.ft_stats import FT_STATS
            stats = FT_STATS
        self._stats = stats
        self._clock = clock

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    # ---------------------------------------------------------------- description
    def available(self):
        return True, ''             # the area shows 'no data' until the first transfer

    def metrics(self):
        res = ['hour', 'day']
        return [
            MetricDef('transfers', 'stat_m_ft_transfers', 'count', 'counter', 'protocol', res, cli_label='Transfers'),
            MetricDef('done', 'stat_m_ft_done', 'count', 'counter', 'protocol', res, cli_label='Done'),
            MetricDef('aborted', 'stat_m_ft_aborted', 'count', 'counter', 'protocol', res, cli_label='Aborted'),
            MetricDef('errors', 'stat_m_ft_errors', 'count', 'counter', 'protocol', res, cli_label='Errors'),
            MetricDef('bytes_rx', 'stat_m_ft_bytes_rx', 'bytes', 'counter', 'protocol', res, cli_label='RX'),
            MetricDef('bytes_tx', 'stat_m_ft_bytes_tx', 'bytes', 'counter', 'protocol', res, cli_label='TX'),
        ]

    def tables(self):
        return [
            TableDef('protocols', 'stat_t_ft_protocols', [
                ColumnDef('protocol', 'stat_c_ft_protocol', 'text', cli_label='Protocol'),
                ColumnDef('dir', 'stat_c_ft_dir', 'text', cli_label='Dir'),
                ColumnDef('n', 'stat_c_ft_transfers', 'count', cli_label='Transfers'),
                ColumnDef('done', 'stat_c_ft_done', 'count', cli_label='Done'),
                ColumnDef('abort', 'stat_c_ft_aborted', 'count', cli_label='Aborted'),
                ColumnDef('error', 'stat_c_ft_errors', 'count', cli_label='Errors'),
                ColumnDef('bytes', 'stat_c_ft_bytes', 'bytes', cli_label='Bytes'),
            ], default_sort='n', entity_type='protocol'),
            TableDef('reasons', 'stat_t_ft_reasons', [
                ColumnDef('reason', 'stat_c_ft_reason', 'text', cli_label='Reason'),
                ColumnDef('n', 'stat_c_ft_count', 'count', cli_label='Count'),
            ], default_sort='n'),
        ]

    def views(self):
        return [
            ViewDef('transfers', 'stat_v_ft_transfers', [
                PanelDef('kpi', ['transfers', 'aborted', 'bytes']),
                PanelDef('bar', ['transfers'], {'by_entity': True}),
                PanelDef('bar', ['done', 'aborted', 'errors']),
                PanelDef('timeseries', ['bytes_rx', 'bytes_tx']),
                PanelDef('table', ['protocols']),
                PanelDef('table', ['reasons']),
            ]),
        ]

    def entities(self, entity_type='protocol', start=0.0, end=0.0):
        if entity_type != 'protocol':
            return []
        return [Entity(p, p) for p in self._stats.protocols()]

    def coverage(self) -> dict:
        hours = self._stats.hourly.hours()
        if not hours:
            return {}
        return {'minute': self._clock(), 'hour': hours[0][0], 'day': hours[0][0]}    # no minutes

    # ---------------------------------------------------------------- series
    def series(self, query):
        hours = self._stats.hourly.hours(query.start, query.end)
        if not hours:
            return None
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        protos = query.entity_ids or self._stats.protocols()
        wanted = [m for m in query.metric_ids if m in SERIES]
        values = {(m, p): [None] * len(buckets) for m in wanted for p in protos}
        for hour, counts in hours:
            idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
            if idx is None:
                continue
            for m in wanted:
                for p in protos:
                    v = float(counts.get(f'{SERIES[m]}:{p}', 0))
                    cur = values[(m, p)][idx]
                    values[(m, p)][idx] = v if cur is None else cur + v
        out = [Series(m, values[(m, p)], p) for m in wanted for p in protos]
        return SeriesSet(res, buckets, out, source='file transfer (memory, since start)')

    # ---------------------------------------------------------------- tables / KPIs
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if not self._is_now(end):
            return None                 # totals since start: no past periods
        if table_id == 'protocols':
            rows = []
            for (proto, direction), tot in sorted(self._stats.totals().items()):
                if entity_ids and proto not in entity_ids:
                    continue
                rows.append([proto, direction, tot['n'], tot['done'], tot['abort'], tot['error'], tot['bytes']])
            total = ['Total', ''] + [sum(r[i] for r in rows) for i in range(2, 7)] if len(rows) > 1 else None
            return Table('protocols', rows[:limit], total=total)
        if table_id == 'reasons':
            # WEB-76: the overflow key of ft_stats ('…', more than MAX_REASONS reasons) as a labelled row
            rows = sorted(([ROW_REST if r == OVERFLOW_REASON else r, n] for r, n in self._stats.reasons().items()),
                          key=lambda r: -r[1])
            return Table('reasons', rows[:limit])
        return None

    def kpis(self, start, end):
        hours = self._stats.hourly.hours(start, end)

        def total(prefix):
            return float(sum(v for _h, c in hours for k, v in c.items() if k.startswith(prefix + ':')))
        return [
            Kpi('transfers', 'stat_k_ft_transfers', total('n'), 'count', cli_label='Transfers'),
            Kpi('aborted', 'stat_k_ft_aborted', total('abort') + total('error'), 'count', cli_label='Aborted'),
            Kpi('bytes', 'stat_k_ft_bytes', total('bytes_rx') + total('bytes_tx'), 'bytes', cli_label='Bytes'),
        ]


    # ---------------------------------------------------------------- events (PRIO 71 A3)
    EVENT_SPEC = (('abort', None, 'ft_abort', 'stat_e_ft_abort', 'warn'),
                  ('error', None, 'ft_error', 'stat_e_ft_error', 'warn'))

    def events(self, start, end, kinds=None):
        """ per hour and protocol: aborted and failed transfers """
        evs = ring_events(self._stats.hourly.hours(), start, end, self.EVENT_SPEC)
        return [e for e in evs if not kinds or e.kind in kinds]


def make(popt_core):
    if popt_core is None:
        return None
    return FtStatProvider()
