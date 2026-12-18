"""
Analysis of the data/routing hour records (BERICHT_PHASE7.md 13): time line, hour-of-day
profile and day x hour heat map of one metric, optionally for one link. Pure functions,
no Tk: used by the GUI (Diagnostics > Statistics) and the tests.

Records of the same hour (PoPT restarted within an hour, 'partial') are merged first.
"""
from __future__ import annotations
import time

from core.routing.traffic import OVERHEAD_KINDS

# metric -> (counter kinds summed, per link possible)
COUNT_METRICS = {
    'route_changes': (('route+', 'route-'), True),
    'node_changes':  (('node+', 'node-'), False),
    'link_events':   (('link',), True),
    'rtt_timeouts':  (('rtt',), True),
    'type_changes':  (('type', 'clear'), True),
    'l4_fail':       (('l4_fail',), True),
    'l4_ok':         (('l4_ok',), True),
    'nrr_fail':      (('nrr_fail',), True),
    'check_changes': (('check',), False),
}
VALUE_METRICS = ('nodes', 'nodes_min', 'links_up', 'overhead_bytes', 'payload_bytes', 'port_load_max')
METRICS = tuple(COUNT_METRICS) + VALUE_METRICS
LINK_METRICS = tuple(k for k, (_kinds, per_link) in COUNT_METRICS.items() if per_link)


def merge_hours(hours: list[dict]) -> list[dict]:
    """One record per hour: counters summed, values of the later record, traffic summed."""
    merged = {}
    for rec in sorted(hours, key=lambda r: r.get('t', 0)):
        key = rec.get('hour') or time.strftime('%Y-%m-%d %H', time.localtime(rec.get('t', 0)))
        old = merged.get(key)
        if old is None:
            merged[key] = dict(rec, counts=dict(rec.get('counts', {})),
                               links={k: dict(v) for k, v in rec.get('links', {}).items()},
                               traffic={p: {k: list(v) for k, v in kinds.items()}
                                        for p, kinds in rec.get('traffic', {}).items()},
                               ports={p: dict(v) for p, v in rec.get('ports', {}).items()})
            continue
        for kind, num in rec.get('counts', {}).items():
            old['counts'][kind] = old['counts'].get(kind, 0) + num
        for link, kinds in rec.get('links', {}).items():
            target = old['links'].setdefault(link, {})
            for kind, num in kinds.items():
                target[kind] = target.get(kind, 0) + num
        for port, kinds in rec.get('traffic', {}).items():
            target = old['traffic'].setdefault(port, {})
            for kind, pair in kinds.items():
                cur = target.setdefault(kind, [0, 0])
                cur[0] += pair[0]
                cur[1] += pair[1]
        for port, values in rec.get('ports', {}).items():
            cur = old['ports'].setdefault(port, {})
            for key2 in ('rx', 'tx'):
                cur[key2] = cur.get(key2, 0) + values.get(key2, 0)
            loads = [x for x in (cur.get('load_max'), values.get('load_max')) if x is not None]
            cur['load_max'] = max(loads) if loads else None
        for key2 in ('nodes', 'links_up', 'end', 'check'):
            old[key2] = rec.get(key2, old.get(key2))
        mins = [x for x in (old.get('nodes_min'), rec.get('nodes_min')) if x is not None]
        old['nodes_min'] = min(mins) if mins else None
        old['partial'] = old.get('partial') and rec.get('partial')
    return [merged[k] for k in sorted(merged)]


def value(rec: dict, metric: str, link: str = '') -> float | None:
    if metric in COUNT_METRICS:
        kinds, per_link = COUNT_METRICS[metric]
        source = rec.get('links', {}).get(link, {}) if (link and per_link) else rec.get('counts', {})
        return float(sum(source.get(k, 0) for k in kinds))
    if metric in ('nodes', 'nodes_min', 'links_up'):
        num = rec.get(metric)
        return None if num is None else float(num)
    if metric in ('overhead_bytes', 'payload_bytes'):
        kinds = OVERHEAD_KINDS if metric == 'overhead_bytes' else ('l4data', 'ip')
        return float(sum(sum(pair) for port in rec.get('traffic', {}).values()
                         for kind, pair in port.items() if kind in kinds))
    if metric == 'port_load_max':
        loads = [p.get('load_max') for p in rec.get('ports', {}).values() if p.get('load_max') is not None]
        return max(loads) if loads else None
    raise KeyError(metric)


def series(hours: list[dict], metric: str, link: str = '') -> list[tuple[float, float]]:
    return [(rec['t'], v) for rec in hours if (v := value(rec, metric, link)) is not None]


def hour_profile(hours: list[dict], metric: str, link: str = '') -> list[dict]:
    """Per hour of day 0..23: sum, mean over the days with data, number of hours with value > 0."""
    result = [dict(hour=h, sum=0.0, num=0, nonzero=0) for h in range(24)]
    for t, v in series(hours, metric, link):
        slot = result[time.localtime(t).tm_hour]
        slot['sum'] += v
        slot['num'] += 1
        slot['nonzero'] += 1 if v else 0
    for slot in result:
        slot['mean'] = slot['sum'] / slot['num'] if slot['num'] else None
    return result


def heatmap(hours: list[dict], metric: str, link: str = '') -> tuple[list[str], list[list]]:
    """Days (YYYY-MM-DD, oldest first) and a value per day and hour (None = no record)."""
    days = {}
    for t, v in series(hours, metric, link):
        lt = time.localtime(t)
        day = time.strftime('%Y-%m-%d', lt)
        days.setdefault(day, [None] * 24)[lt.tm_hour] = v
    names = sorted(days)
    return names, [days[d] for d in names]


def recurring_hours(hours: list[dict], metric: str, link: str = '', min_days: int = 3,
                    share: float = 0.5, factor: float = 2.0) -> list[int]:
    """Hours of day that stand out regularly: the metric was > 0 at that hour on at least
    `share` of the days (and at least min_days times) and its mean is at least `factor`
    times the mean over all hours. Candidates for recurring errors or changes."""
    days = {time.strftime('%Y-%m-%d', time.localtime(t)) for t, _v in series(hours, metric, link)}
    if len(days) < min_days:
        return []
    profile = hour_profile(hours, metric, link)
    means = [slot['mean'] for slot in profile if slot['mean'] is not None]
    overall = sum(means) / len(means) if means else 0.0
    if overall <= 0:
        return []
    return [slot['hour'] for slot in profile
            if slot['nonzero'] >= min_days and slot['nonzero'] >= share * len(days)
            and (slot['mean'] or 0) >= factor * overall]


def links_in(hours: list[dict]) -> list[str]:
    return sorted({link for rec in hours for link in rec.get('links', {})})
