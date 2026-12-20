"""
    PoPT - statistics provider 'routing': round trip times and availability of the routing links
    (DEV-Statistik SKIZZE_LINK_LAUFZEIT.md §3/§4, released 2026-12-20).

    History: hour records of data/routing (core/routing/history.py, R2/R3) read with load_history()
    and evaluated with history_stats - file I/O, runs in the statistics hub thread.
    State NOW: the snapshot the routing worker publishes (engine.latest_snapshot(), no lock) and the
    last RECENT_RTT round trips per link (history.recent_rtts(), memory only).
    Never waits for the routing db.lock (NETROM-50): nothing here takes it.

    Units: round trips in ms (stored in 10 ms). his_quality_* is the transport time the neighbour
    reported in its L3RTT (TNN srtt, half round trip) in ms. quality is the NET/ROM quality
    0..255 derived from rtt_mean (rtt2qual), nothing extra is stored for it.
"""
import json
import os
import time
from datetime import datetime

from core.routing import history_stats as hs
from core.routing.constants import rtt2qual
from core.routing.history import load_history
from core.statistics.periods import bucket_of, bucket_seconds, bucket_starts
from core.statistics.provider import StatProvider
from core.statistics.types import (ColumnDef, Entity, Event, Kpi, MetricDef, PanelDef, Series, SeriesSet,
                                   Snapshot, Table, TableDef, ViewDef)

HOUR_RES = ['hour', 'day']
EVENT_KINDS = ('link_down', 'link_up', 'rtt_timeout')
CLASS_LABELS = ('<0.1s', '<0.2s', '<0.5s', '<1s', '<2s', '<5s', '<10s', '>=10s')   # rtt_h classes
# metric id -> (unit, kind); evaluated per bucket by history_stats.value()
_HISTORY = {
    'rtt_mean': ('ms', 'gauge'),
    'rtt_max': ('ms', 'peak'),
    'rtt_min': ('ms', 'gauge'),
    'rtt_p90': ('ms', 'gauge'),
    'link_up_pct': ('percent', 'ratio'),
    'rtt_timeouts': ('count', 'counter'),
    'flaps': ('count', 'counter'),
    'his_quality_min': ('ms', 'gauge'),
    'his_quality_max': ('ms', 'gauge'),
}
_LABELS = {'rtt_mean': 'RTT avg', 'rtt_max': 'RTT max', 'rtt_min': 'RTT min', 'rtt_p90': 'RTT p90',
           'link_up_pct': 'Up%', 'rtt_timeouts': 'Timeouts', 'flaps': 'Flaps', 'quality': 'Qual',
           'his_quality_min': 'Rep min', 'his_quality_max': 'Rep max', 'rtt_recent': 'RTT'}
LINK_COLUMNS = ('link', 'typ', 'port', 'rtt_now', 'rtt_mean', 'rtt_p90', 'rtt_max', 'up_pct', 'timeouts',
                'flaps', 'trend_pct')
_COLUMN_UNITS = {'link': 'text', 'typ': 'text', 'port': 'text', 'up_pct': 'percent', 'timeouts': 'count',
                 'flaps': 'count', 'trend_pct': 'percent'}
_COLUMN_LABELS = {'link': 'Link', 'typ': 'Typ', 'port': 'Port', 'rtt_now': 'now', 'rtt_mean': 'avg',
                  'rtt_p90': 'p90', 'rtt_max': 'max', 'up_pct': 'Up%', 'timeouts': 'T/O', 'flaps': 'Flaps',
                  'trend_pct': 'Trend%'}


def _bucket_records(hours: list, res: str) -> dict:
    """{bucket start: one merged record of all hour records in the bucket}."""
    groups = {}
    for rec in hours:
        groups.setdefault(bucket_of(datetime.fromtimestamp(rec.get('t', 0)), res), []).append(rec)
    out = {}
    for bucket, recs in groups.items():
        # merge_hours() merges records with the same 'hour' key: one key per bucket
        merged = hs.merge_hours([dict(r, hour='bucket') for r in recs])
        if merged:
            out[bucket] = dict(merged[0], _hours=len({r.get('hour') for r in recs}))
    return out


def _value(rec: dict, metric: str, link: str):
    if rec is None:
        return None
    if metric == 'quality':
        mean = hs.value(rec, 'rtt_mean', link)          # ms
        return None if mean is None else float(rtt2qual(int(mean / 10.0) // 2))
    value = hs.value(rec, metric, link)
    return None if value is None else round(value, 3)


class RoutingStatProvider(StatProvider):
    id = 'routing'
    title_key = 'stat_area_routing'
    order = 30
    public = False                  # call signs of the neighbours

    def __init__(self, get_engine, clock=time.time, loader=load_history):
        """get_engine() -> RoutingEngine or None; loader(path, since, until, events) -> dict."""
        self._get_engine = get_engine
        self._clock = clock
        self._load = loader

    # ---------------------------------------------------------------- helpers
    def _engine(self):
        try:
            return self._get_engine()
        except Exception:
            return None

    def _history(self):
        engine = self._engine()
        return getattr(engine, 'history', None) if engine is not None else None

    def _peers(self) -> list:
        """Links of the last published worker snapshot (no lock); asks for the next one."""
        engine = self._engine()
        if engine is None:
            return []
        try:
            engine.want_snapshot('peers')
            snap = engine.latest_snapshot() or {}
        except Exception:
            return []
        return [p for p in snap.get('peers', []) or [] if not p.get('internal')]

    def _hours(self, start: float, end: float, events: bool = False) -> dict:
        history = self._history()
        if history is None:
            return dict(hours=[], events=[])
        data = self._load(history.path, start, end, events=events)
        # periods are [start, end): a record at `end` belongs to the next period (trend, buckets)
        return dict(data, hours=[r for r in data.get('hours', []) if r.get('t', 0) < end],
                    events=[e for e in data.get('events', []) if e.get('t', 0) < end])

    # ---------------------------------------------------------------- description
    def available(self):
        history = self._history()
        if history is None:
            return False, 'stat_no_routing'
        if not getattr(history, 'enabled', False):
            return False, 'stat_no_routing_history'
        return True, ''

    def metrics(self):
        out = [MetricDef(mid, f'stat_m_routing_{mid}', unit, kind, 'link', resolutions=list(HOUR_RES),
                         cli_label=_LABELS[mid])
               for mid, (unit, kind) in _HISTORY.items()]
        out.append(MetricDef('quality', 'stat_m_routing_quality', 'count', 'gauge', 'link',
                             resolutions=list(HOUR_RES), cli_label=_LABELS['quality']))
        out.append(MetricDef('rtt_recent', 'stat_m_routing_rtt_recent', 'ms', 'gauge', 'link',
                             resolutions=['minute'], cli_label=_LABELS['rtt_recent']))
        return out

    def tables(self):
        return [TableDef('links', 'stat_t_routing_links',
                         [ColumnDef(c, f'stat_c_routing_{c}', _COLUMN_UNITS.get(c, 'ms'), cli_label=_COLUMN_LABELS[c])
                          for c in LINK_COLUMNS],
                         default_sort='rtt_mean', entity_type='link', public=False),
                TableDef('rtt_classes', 'stat_t_routing_rtt_classes',
                         [ColumnDef('link', 'stat_c_routing_link', 'text', cli_label='Link')] +
                         [ColumnDef(f'c{i}', f'stat_c_routing_class_{i}', 'count', cli_label=label)
                          for i, label in enumerate(CLASS_LABELS)],
                         entity_type='link', public=False)]

    def views(self):
        """Panel options as in doc/specs/statistics_provider.txt section 7 (by_entity, events,
        single_entity; histogram = table with one row per link and the classes as columns)."""
        return [
            ViewDef('rtt', 'stat_v_routing_rtt', [
                PanelDef('timeseries', ['rtt_mean'], {'by_entity': True, 'events': list(EVENT_KINDS)}),
                PanelDef('table', ['links']),
            ]),
            ViewDef('availability', 'stat_v_routing_availability', [
                PanelDef('timeseries', ['link_up_pct'], {'by_entity': True, 'events': ['link_down']}),
                PanelDef('bar', ['rtt_timeouts']),
            ]),
            ViewDef('profile', 'stat_v_routing_profile', [
                PanelDef('heatmap', ['rtt_mean'], {'x': 'hour', 'y': 'weekday', 'single_entity': True}),
            ]),
            ViewDef('distribution', 'stat_v_routing_distribution', [
                PanelDef('histogram', ['rtt_classes']),
            ]),
        ]

    def entities(self, entity_type='link', start=0.0, end=0.0):
        """Links of the worker snapshot and of the history in the period, the one with the
        highest mean round trip first (the window preselects the first 5), then by call."""
        if entity_type != 'link':
            return []
        labels = {}
        for peer in self._peers():
            call = peer.get('call', '')
            alias = peer.get('alias', '')
            labels[call] = f'{alias}:{call}' if alias else call
        means = {}
        if start and end:
            rec, hours = self._period_record(start, end)
            for link in hs.links_in(hours):
                labels.setdefault(link, link)
                mean = _value(rec, 'rtt_mean', link) if rec else None
                if mean is not None:
                    means[link] = mean
        order = sorted(labels, key=lambda c: (-means.get(c, -1.0), c))
        return [Entity(call, labels[call]) for call in order]

    # ---------------------------------------------------------------- history
    def coverage(self):
        history = self._history()
        out = {}
        if history is None:
            return out
        try:
            months = sorted(n for n in os.listdir(history.path) if n.startswith('hours_') and n.endswith('.jsonl'))
        except OSError:
            months = []
        if months:
            first = os.path.join(history.path, months[0])
            try:
                with open(first, encoding='utf-8') as file:
                    oldest = float(json.loads(file.readline()).get('t', 0))
                out['hour'] = out['day'] = oldest
            except (OSError, ValueError, AttributeError):
                pass
        recent = [t for ring in history.recent_rtts().values() for t, _v in ring]
        if recent:
            out['minute'] = min(recent)
        return out

    def series(self, query):
        res = query.resolution if query.resolution in ('minute', 'hour', 'day') else 'hour'
        recent_only = all(m == 'rtt_recent' for m in query.metric_ids)
        if res == 'minute' and not recent_only:
            res = 'hour'            # history has hour records only (the window shows the resolution)
        if res != 'minute' and recent_only:
            res = 'minute'
        buckets = bucket_starts(query.start, query.end, res)
        if res == 'minute':
            return self._recent_series(query, buckets)
        hours = hs.merge_hours(self._hours(query.start, query.end)['hours'])
        per_bucket = _bucket_records(hours, res)
        links = list(query.entity_ids or hs.links_in(hours))
        result = SeriesSet(resolution=res, buckets=buckets, source='data/routing')
        for link in links:
            for metric in query.metric_ids:
                if metric == 'rtt_recent':
                    continue
                values = [_value(per_bucket.get(b), metric, link) for b in buckets]
                series = Series(metric, values, entity_id=link)
                if metric == 'rtt_mean':
                    # band min..max of the bucket (spec section 7); R2 hours have no min -> None
                    series.vmin = [_value(per_bucket.get(b), 'rtt_min', link) for b in buckets]
                    series.vmax = [_value(per_bucket.get(b), 'rtt_max', link) for b in buckets]
                result.series.append(series)
        result.coverage = [round(min(1.0, per_bucket[b]['_hours'] * 3600.0 / bucket_seconds(b, res)), 4)
                           if b in per_bucket else 0.0 for b in buckets]
        return result

    def _recent_series(self, query, buckets):
        history = self._history()
        rings = history.recent_rtts() if history is not None else {}
        result = SeriesSet(resolution='minute', buckets=buckets, source='memory')
        index = {b: i for i, b in enumerate(buckets)}
        for link in list(query.entity_ids or sorted(rings)):
            values = [None] * len(buckets)
            for ts, rtt in rings.get(link, []):
                if query.start <= ts < query.end:
                    i = index.get(bucket_of(datetime.fromtimestamp(ts), 'minute'))
                    if i is not None:
                        values[i] = 10.0 * rtt
            result.series.append(Series('rtt_recent', values, entity_id=link))
        return result

    def _link_row(self, link: str, rec: dict, before: dict, peer: dict) -> list:
        mean = _value(rec, 'rtt_mean', link)
        old = _value(before, 'rtt_mean', link) if before else None
        trend = round((mean - old) / old * 100.0, 1) if mean is not None and old else None
        last = peer.get('last_rtt') if peer else None
        return [link, (peer or {}).get('type_name', ''), str((peer or {}).get('port_id', '')),
                10.0 * last if last else None, mean, _value(rec, 'rtt_p90', link), _value(rec, 'rtt_max', link),
                _value(rec, 'link_up_pct', link), _value(rec, 'rtt_timeouts', link) or 0.0,
                _value(rec, 'flaps', link) or 0.0, trend]

    def _period_record(self, start: float, end: float):
        hours = hs.merge_hours(self._hours(start, end)['hours'])
        if not hours:
            return None, hours
        merged = hs.merge_hours([dict(r, hour='period') for r in hours])
        return merged[0], hours

    def table(self, table_id, start, end, entity_ids=None, limit=200):
        if table_id == 'rtt_classes':
            return self._classes_table(start, end, entity_ids)
        if table_id != 'links':
            return None
        rec, hours = self._period_record(start, end)
        before, _ = self._period_record(start - (end - start), start)
        peers = {p.get('call'): p for p in self._peers()}
        links = list(entity_ids or sorted(set(hs.links_in(hours)) | set(peers)))
        rows = [self._link_row(link, rec or {}, before, peers.get(link)) for link in links]
        rows.sort(key=lambda r: -(r[4] if r[4] is not None else -1.0))
        return Table('links', rows[:limit])

    def _classes_table(self, start, end, entity_ids):
        """rtt_h of the period added up per link (R3; R2 hours have no classes): one row per
        link [link, n0 .. n7], worst link (highest mean) first."""
        hours = self._hours(start, end)['hours']
        per_link = {}
        for rec in hours:
            for link, hist in rec.get('rtt_h', {}).items():
                if not entity_ids or link in entity_ids:
                    per_link.setdefault(link, []).append(hist)
        order = [e.id for e in self.entities('link', start, end)]
        links = sorted(per_link, key=lambda l: (order.index(l) if l in order else len(order), l))
        rows = [[link] + hs.sum_hists(per_link[link]) for link in links]
        total = ['Total'] + hs.sum_hists(r[1:] for r in rows) if rows else None
        return Table('rtt_classes', rows, total=total)

    def kpis(self, start, end):
        peers = self._peers()
        rec, hours = self._period_record(start, end)
        means = [(link, _value(rec, 'rtt_mean', link)) for link in hs.links_in(hours)] if rec else []
        means = [m for m in means if m[1] is not None]
        worst = max(means, key=lambda m: m[1]) if means else None
        out = [Kpi('links_up', 'stat_k_routing_links_up', float(sum(1 for p in peers if p.get('link_state') == 'up')),
                   'count', cli_label='Links up'),
               Kpi('worst_rtt', 'stat_k_routing_worst_rtt', worst[1] if worst else None, 'ms',
                   cli_label='Worst RTT', public=False),
               Kpi('availability', 'stat_k_routing_availability', _value(rec, 'link_up_pct', '') if rec else None,
                   'percent', cli_label='Avail%')]
        return out

    def events(self, start, end, kinds=None):
        """Link state changes and L3RTT timeouts of the routing change log (events_*.jsonl)."""
        wanted = set(kinds or EVENT_KINDS)
        out = []
        for item in self._hours(start, end, events=True).get('events', []):
            kind, text = item.get('k', ''), item.get('x', '')
            if kind == 'link':
                words = text.split()
                if 'down' in words:
                    ev_kind, severity = 'link_down', 'alarm'
                elif 'up' in words:
                    ev_kind, severity = 'link_up', 'info'
                else:
                    continue            # link on demand, ignored ... : no state change
            elif kind == 'rtt':
                ev_kind, severity = 'rtt_timeout', 'warn'
            else:
                continue
            if ev_kind not in wanted:
                continue
            link = item.get('l') or ''
            out.append(Event(float(item.get('t', 0)), ev_kind, f'stat_e_routing_{ev_kind}',
                             {'link': link, 'text': text}, entity_id=link or None, severity=severity))
        return out

    # ---------------------------------------------------------------- now
    def snapshot(self):
        history = self._history()
        if history is None:
            return None
        peers = self._peers()
        links = {}
        for peer in peers:
            last = peer.get('last_rtt')
            links[peer.get('call', '')] = {
                'alias': peer.get('alias', ''), 'typ': peer.get('type_name', ''), 'port': peer.get('port_id'),
                'up': peer.get('link_state') == 'up', 'rtt_ms': 10.0 * last if last else None,
                'quality': peer.get('quality'), 'my_quality': peer.get('my_quality'),
                'his_quality': peer.get('his_quality'),
            }
        recent = {link: [[ts, 10.0 * rtt] for ts, rtt in ring] for link, ring in history.recent_rtts().items()}
        kpis = [Kpi('links_up', 'stat_k_routing_links_up', float(sum(1 for v in links.values() if v['up'])),
                    'count', cli_label='Links up')]
        return Snapshot(ts=self._clock(), kpis=kpis, state={'links': links, 'links_total': len(links),
                                                           'recent_rtt': recent})


def make(popt_core):
    if popt_core is None:
        return None
    return RoutingStatProvider(get_engine=lambda: popt_core.get_routing_engine())
