"""
    PoPT - statistics provider 'bbs': mail forward per partner BBS.

    Only from what the BBS already keeps (bbs/bbs_main.BBS, DEV-BBS), read through its public getters:
      bbs.get_bbsQ_vars()       {partner: {bbs_fwd_statistic {key: n}, bbs_fwd_q {bid: ..}, bbs_fwd_error_c}}
                                bbs_fwd_statistic = cfg/default_config.getNew_fwdStatistic_cfg(), kept in the
                                config since the last reset (survives a restart): mail_pn_rx/tx, mail_bl_rx/tx,
                                mail_rx/tx_hold, mail_rx/tx_rej, mail_rx/tx_error, mail_bytes_rx/tx, bytes_rx/tx,
                                connect_c (sessions), connect_e (sessions ended by an error = aborts)
                                optional (counting patch): mail_rx_no, mail_tx_no (NO / already have),
                                connect_fail (no connection to the partner), sessions_fbb, sessions_w0rli
      bbs.get_fwdCfg(partner)   optional 'fwd_mode' ('auto' / 'fbb' / 'w0rli', W0RLI work of DEV-BBS)
      bbs.get_fwd_connections() active forward sessions (get_dest_bbs_call())
      bbs.fwd_hourly            optional core.statistics.hourly.HourlyCounters, fed by set_bbs_statistic
                                with add('<key>:<partner>', n) (counting patch); without it: no history
    Sysop area (public = False): partner calls and traffic of the own BBS.
    Hub thread only. Spec: doc/specs/statistics_provider.txt
"""
import time
from datetime import datetime

from core.statistics.audit import ring_events
from core.statistics.periods import bucket_of, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Kpi, MetricDef, PanelDef, Series, SeriesSet, Snapshot, Table,
                                   TableDef, ViewDef)

NOW_SLACK_S = 120.0
# metric id -> statistic keys summed (hourly ring '<key>:<partner>' and totals)
METRIC_KEYS = {
    'mails_tx': ('mail_pn_tx', 'mail_bl_tx'),
    'mails_rx': ('mail_pn_rx', 'mail_bl_rx'),
    'no': ('mail_tx_no', 'mail_rx_no'),
    'rej': ('mail_tx_rej', 'mail_rx_rej'),
    'hold': ('mail_tx_hold', 'mail_rx_hold'),
    'errors': ('mail_tx_error', 'mail_rx_error'),
    'sessions': ('connect_c',),
    'aborts': ('connect_e',),
    'connect_fail': ('connect_fail',),
    'bytes_tx': ('bytes_tx',),
    'bytes_rx': ('bytes_rx',),
}
MODES = {'fbb': 'FBB', 'w0rli': 'W0RLI', 'auto': 'auto'}


def _n(stat: dict, *keys) -> int:
    total = 0
    for key in keys:
        try:
            total += int(stat.get(key) or 0)
        except (TypeError, ValueError):
            pass
    return total


class BbsStatProvider(StatProvider):
    id = 'bbs'
    title_key = 'stat_area_bbs'
    order = 35
    public = False

    def __init__(self, get_bbs, clock=time.time):
        """ get_bbs() -> BBS object or None (BBS off) """
        self._get_bbs = get_bbs
        self._clock = clock

    # ---------------------------------------------------------------- sources
    def _bbs(self):
        try:
            return self._get_bbs()
        except Exception:
            return None

    def _partners(self, entity_ids=None) -> dict:
        """ {partner call: queue vars} in call order """
        bbs = self._bbs()
        if bbs is None:
            return {}
        try:
            q = dict(bbs.get_bbsQ_vars() or {})
        except Exception:
            return {}
        return {c: (q[c] or {}) for c in sorted(q) if not entity_ids or c in entity_ids}

    def _ring(self):
        ring = getattr(self._bbs(), 'fwd_hourly', None)
        return ring if callable(getattr(ring, 'hours', None)) else None

    def _mode(self, bbs, call: str, stat: dict) -> str:
        try:
            cfg = bbs.get_fwdCfg(call) or {}
        except Exception:
            cfg = {}
        mode = MODES.get(str(cfg.get('fwd_mode') or '').lower(), '')
        fbb, w0rli = _n(stat, 'sessions_fbb'), _n(stat, 'sessions_w0rli')
        used = '/'.join(name for name, n in (('FBB', fbb), ('W0RLI', w0rli)) if n)
        if mode == 'auto' and used:
            return f'auto ({used})'
        return mode or used

    def _active(self, bbs) -> set:
        out = set()
        try:
            conns = list(bbs.get_fwd_connections() or [])
        except Exception:
            return out
        for conn in conns:
            try:
                out.add(str(conn.get_dest_bbs_call()))
            except Exception:
                continue
        return out

    def _is_now(self, end) -> bool:
        return not end or end >= self._clock() - NOW_SLACK_S

    # ---------------------------------------------------------------- description
    def available(self):
        if self._bbs() is None:
            return False, 'stat_no_bbs'
        if not self._partners():
            return False, 'stat_no_bbs_partner'
        return True, ''

    def metrics(self):
        res = ['hour', 'day']

        def m(mid, unit='count', label=''):
            return MetricDef(mid, f'stat_m_bbs_{mid}', unit, 'counter', 'partner', res, cli_label=label or mid)
        return [m('mails_tx', label='Mails TX'), m('mails_rx', label='Mails RX'), m('no', label='NO'),
                m('rej', label='REJ'), m('hold', label='Hold'), m('errors', label='Errors'),
                m('sessions', label='Sessions'), m('aborts', label='Aborts'), m('connect_fail', label='Conn fail'),
                m('bytes_tx', 'bytes', 'Bytes TX'), m('bytes_rx', 'bytes', 'Bytes RX')]

    def tables(self):
        def c(cid, unit='count', label=''):
            return ColumnDef(cid, f'stat_c_bbs_{cid}', unit, cli_label=label or cid)
        return [
            TableDef('mails', 'stat_t_bbs_mails', [
                c('partner', 'text', 'Partner'), c('pn_tx', label='PN TX'), c('bl_tx', label='BL TX'),
                c('pn_rx', label='PN RX'), c('bl_rx', label='BL RX'), c('no_tx', label='NO TX'),
                c('no_rx', label='NO RX'), c('rej_tx', label='REJ TX'), c('rej_rx', label='REJ RX'),
                c('hold', label='Hold'), c('errors', label='Err'),
            ], default_sort='pn_tx', entity_type='partner'),
            TableDef('links', 'stat_t_bbs_links', [
                c('partner', 'text', 'Partner'), c('mode', 'text', 'Mode'), c('state', 'key', 'State'),
                c('queued', label='Queue'), c('sessions', label='Sessions'), c('aborts', label='Aborts'),
                c('connect_fail', label='Conn fail'), c('bytes_tx', 'bytes', 'Bytes TX'),
                c('bytes_rx', 'bytes', 'Bytes RX'),
            ], default_sort='queued', entity_type='partner'),
        ]

    def views(self):
        views = self._views()
        if self._ring() is None:
            # the BBS does not feed fwd_hourly yet (CLEANUP>STATISTIK-11): no history charts that stay empty
            for view in views:
                view.panels = [p for p in view.panels if p.type != 'timeseries']
        return views

    @staticmethod
    def _views():
        return [
            ViewDef('mails', 'stat_v_bbs_mails', [
                PanelDef('kpi', ['partners', 'queued', 'mails']),
                PanelDef('bar', ['mails_tx'], {'by_entity': True}),
                PanelDef('bar', ['mails_rx'], {'by_entity': True}),
                PanelDef('timeseries', ['no', 'rej', 'errors']),
                PanelDef('table', ['mails']),
            ]),
            ViewDef('links', 'stat_v_bbs_links', [
                PanelDef('kpi', ['partners', 'active', 'aborts']),
                PanelDef('bar', ['sessions'], {'by_entity': True}),
                PanelDef('timeseries', ['aborts', 'connect_fail']),
                PanelDef('timeseries', ['bytes_tx', 'bytes_rx']),
                PanelDef('table', ['links']),
            ]),
        ]

    def entities(self, entity_type='partner', start=0.0, end=0.0):
        if entity_type != 'partner':
            return []
        return [Entity(c, c) for c in self._partners()]

    def coverage(self) -> dict:
        ring = self._ring()
        hours = ring.hours() if ring is not None else []
        if not hours:
            return {}
        return {'minute': self._clock(), 'hour': hours[0][0], 'day': hours[0][0]}

    # ---------------------------------------------------------------- series
    def series(self, query):
        ring = self._ring()
        if ring is None:
            return None
        res = 'hour' if query.resolution == 'minute' else query.resolution
        buckets = bucket_starts(query.start, query.end, res)
        index = {b: i for i, b in enumerate(buckets)}
        partners = list(self._partners(query.entity_ids))
        wanted = [m for m in query.metric_ids if m in METRIC_KEYS]
        values = {(m, p): [None] * len(buckets) for m in wanted for p in partners}
        hours = ring.hours(query.start, query.end)
        for hour, counts in hours:
            idx = index.get(bucket_of(datetime.fromtimestamp(hour), res))
            if idx is None:
                continue
            for m in wanted:
                for p in partners:
                    v = float(sum(counts.get(f'{k}:{p}', 0) for k in METRIC_KEYS[m]))
                    cur = values[(m, p)][idx]
                    values[(m, p)][idx] = v if cur is None else cur + v
        out = [Series(m, values[(m, p)], p) for m in wanted for p in partners]
        return SeriesSet(res, buckets, out, source='BBS forward (memory, 48 h)')

    # ---------------------------------------------------------------- tables / KPIs
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if not self._is_now(end):
            return None                 # counters since the last reset: no past periods
        bbs = self._bbs()
        partners = self._partners(entity_ids)
        if bbs is None or table_id not in ('mails', 'links'):
            return None
        active = self._active(bbs) if table_id == 'links' else set()
        rows = []
        for call, q in partners.items():
            st = dict(q.get('bbs_fwd_statistic') or {})
            if table_id == 'mails':
                rows.append([call, _n(st, 'mail_pn_tx'), _n(st, 'mail_bl_tx'), _n(st, 'mail_pn_rx'),
                             _n(st, 'mail_bl_rx'), _n(st, 'mail_tx_no'), _n(st, 'mail_rx_no'),
                             _n(st, 'mail_tx_rej'), _n(st, 'mail_rx_rej'), _n(st, 'mail_tx_hold', 'mail_rx_hold'),
                             _n(st, 'mail_tx_error', 'mail_rx_error')])
            else:
                state = 'stat_bbs_state_active' if call in active else (
                    'stat_bbs_state_error' if _n(q, 'bbs_fwd_error_c') else 'stat_bbs_state_idle')
                rows.append([call, self._mode(bbs, call, st), state, len(q.get('bbs_fwd_q') or {}),
                             _n(st, 'connect_c'), _n(st, 'connect_e'), _n(st, 'connect_fail'), _n(st, 'bytes_tx'),
                             _n(st, 'bytes_rx')])
        first_num = 1 if table_id == 'mails' else 3
        total = None
        if len(rows) > 1:
            total = ['Total'] + [''] * (first_num - 1) + [sum(r[i] for r in rows)
                                                          for i in range(first_num, len(rows[0]))]
        return Table(table_id, rows[:limit], total=total)

    def kpis(self, start, end):
        partners = self._partners()
        if not partners:
            return []
        out = [Kpi('partners', 'stat_k_bbs_partners', float(len(partners)), 'count', cli_label='Partners')]
        stats = [dict(q.get('bbs_fwd_statistic') or {}) for q in partners.values()]
        if self._is_now(end):
            out.append(Kpi('queued', 'stat_k_bbs_queued', float(sum(len(q.get('bbs_fwd_q') or {})
                                                                     for q in partners.values())), 'count',
                           cli_label='Queue'))
            bbs = self._bbs()
            out.append(Kpi('active', 'stat_k_bbs_active', float(len(self._active(bbs) & set(partners))), 'count',
                           cli_label='Active'))
        ring = self._ring()
        if ring is not None:
            hours = ring.hours(start, end)

            def total(keys):
                return float(sum(v for _h, c in hours for k, v in c.items() if k.split(':', 1)[0] in keys))
            out.append(Kpi('mails', 'stat_k_bbs_mails', total(METRIC_KEYS['mails_tx'] + METRIC_KEYS['mails_rx']),
                           'count', cli_label='Mails'))
            out.append(Kpi('aborts', 'stat_k_bbs_aborts', total(METRIC_KEYS['aborts']), 'count', cli_label='Aborts'))
        elif self._is_now(end):             # no ring: since the last reset
            out.append(Kpi('mails', 'stat_k_bbs_mails_reset',
                           float(sum(_n(s, *(METRIC_KEYS['mails_tx'] + METRIC_KEYS['mails_rx'])) for s in stats)),
                           'count', cli_label='Mails'))
            out.append(Kpi('aborts', 'stat_k_bbs_aborts_reset', float(sum(_n(s, 'connect_e') for s in stats)),
                           'count', cli_label='Aborts'))
        return out

    def snapshot(self):
        partners = self._partners()
        if not partners:
            return None
        state = {c: {k: _n(dict(q.get('bbs_fwd_statistic') or {}), k)
                     for k in sorted({k for keys in METRIC_KEYS.values() for k in keys})}
                 for c, q in partners.items()}
        return Snapshot(ts=self._clock(), kpis=[], state={'bbs': state})


    # ---------------------------------------------------------------- events (PRIO 71 A3)
    EVENT_SPEC = (('connect_e', None, 'fwd_abort', 'stat_e_bbs_abort', 'warn'),
                  ('connect_fail', None, 'fwd_connect_fail', 'stat_e_bbs_connect_fail', 'warn'),
                  ('mail_tx_error', None, 'fwd_error', 'stat_e_bbs_error', 'warn'),
                  ('mail_rx_error', None, 'fwd_error', 'stat_e_bbs_error', 'warn'),
                  ('mail_tx_rej', None, 'fwd_rej', 'stat_e_bbs_rej', 'info'),
                  ('mail_rx_rej', None, 'fwd_rej', 'stat_e_bbs_rej', 'info'))

    def events(self, start, end, kinds=None):
        """ per hour and partner: aborted sessions, failed connects, errors, rejected mails """
        ring = self._ring()
        if ring is None:
            return []
        evs = ring_events(ring.hours(), start, end, self.EVENT_SPEC)
        return [e for e in evs if not kinds or e.kind in kinds]


def make(popt_core):
    if popt_core is None or not callable(getattr(popt_core, 'get_bbs', None)):
        return None
    return BbsStatProvider(get_bbs=popt_core.get_bbs)
