"""
Analysis of the data/routing hour records (BERICHT_PHASE7.md 13): time line, hour-of-day
profile and day x hour heat map of one metric, optionally for one link. Pure functions,
no Tk: used by the GUI (Diagnostics > Statistics) and the tests.

Records of the same hour (PoPT restarted within an hour, 'partial') are merged first.
"""
from __future__ import annotations
import time

from core.routing.constants import RTT_CLASSES
from core.routing.traffic import OVERHEAD_KINDS

_LINK_TABLES = ('links', 'link_min', 'rtt', 'rtt_h', 'his_q')


def _is_link_key(key) -> bool:
    from core.routing.history import is_link_key        # history imports this module's users only: no cycle
    return is_link_key(key)


def _link_keys_only(rec: dict) -> dict:
    """R83: the per-link tables without keys that are no call (a 'routes' line of the 'clear' events before R83,
    'MD1AAA,' of a lock of several calls): the files stay as they are, the reader leaves them out"""
    if not any(not _is_link_key(k) for t in _LINK_TABLES for k in (rec.get(t) or {})):
        return rec
    return dict(rec, **{t: {k: v for k, v in rec[t].items() if _is_link_key(k)}
                        for t in _LINK_TABLES if isinstance(rec.get(t), dict)})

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
    'flaps':         (('flap',), True),     # R2; per link: flaps of the nodes reached over it
}
VALUE_METRICS = ('nodes', 'nodes_min', 'links_up', 'overhead_bytes', 'payload_bytes', 'port_load_max',
                 'link_up_pct', 'rtt_mean', 'rtt_max')
# R2 metrics (2026-12-19): rtt_mean / rtt_max in ms (stored in 10 ms), link_up_pct = minutes up /
# minutes seen * 100. Not yet in METRICS (GUI metric list, needs rt_metric_* strings from DEV-GUI).
R2_METRICS = ('flaps', 'link_up_pct', 'rtt_mean', 'rtt_max')
# R3 metrics (2026-12-20, per link or all links, ms): for the statistics provider
# (core/routing/stat_provider.py); not in the metric list of the routing window (no strings yet)
R3_METRICS = ('rtt_min', 'rtt_p90', 'his_quality_min', 'his_quality_max')
METRICS = tuple(m for m in tuple(COUNT_METRICS) + VALUE_METRICS if m not in R2_METRICS)
ALL_METRICS = tuple(COUNT_METRICS) + VALUE_METRICS
LINK_METRICS = tuple(k for k, (_kinds, per_link) in COUNT_METRICS.items() if per_link and k not in R2_METRICS)
ALL_LINK_METRICS = LINK_METRICS + R2_METRICS


def merge_hours(hours: list[dict]) -> list[dict]:
    """One record per hour: counters summed, values of the later record, traffic summed."""
    merged = {}
    for rec in sorted((_link_keys_only(r) for r in hours), key=lambda r: r.get('t', 0)):
        key = rec.get('hour') or time.strftime('%Y-%m-%d %H', time.localtime(rec.get('t', 0)))
        old = merged.get(key)
        if old is None:
            merged[key] = dict(rec, counts=dict(rec.get('counts', {})),
                               links={k: dict(v) for k, v in rec.get('links', {}).items()},
                               traffic={p: {k: list(v) for k, v in kinds.items()}
                                        for p, kinds in rec.get('traffic', {}).items()},
                               ports={p: dict(v) for p, v in rec.get('ports', {}).items()},
                               flaps=dict(rec.get('flaps', {})), flaps_rest=rec.get('flaps_rest', 0),
                               flaps_via=dict(rec.get('flaps_via', {})),
                               link_min={k: list(v) for k, v in rec.get('link_min', {}).items()},
                               rtt={k: list(v) for k, v in rec.get('rtt', {}).items()},
                               rtt_h={k: list(v) for k, v in rec.get('rtt_h', {}).items()},
                               his_q={k: list(v) for k, v in rec.get('his_q', {}).items()})
            continue
        for node, num in rec.get('flaps', {}).items():
            old['flaps'][node] = old['flaps'].get(node, 0) + num
        old['flaps_rest'] = old.get('flaps_rest', 0) + rec.get('flaps_rest', 0)
        old['flaps_via'].update(rec.get('flaps_via', {}))
        for link, pair in rec.get('link_min', {}).items():
            cur = old['link_min'].setdefault(link, [0, 0])
            cur[0] += pair[0]
            cur[1] += pair[1]
        for link, entry in rec.get('rtt', {}).items():
            cur = old['rtt'].get(link)
            if cur is None:
                old['rtt'][link] = list(entry)
                continue
            cur[0] += entry[0]
            cur[1] += entry[1]
            cur[2] = max(cur[2], entry[2])
            if len(cur) > 3 and len(entry) > 3:
                cur[3] = min(cur[3], entry[3])
            elif len(cur) > 3:
                del cur[3:]                 # an R2 part has no min: min of the hour unknown
        for link, hist in rec.get('rtt_h', {}).items():
            cur = old['rtt_h'].setdefault(link, [0] * len(hist))
            for i, num in enumerate(hist):
                cur[i] += num
        for link, pair in rec.get('his_q', {}).items():
            cur = old['his_q'].get(link)
            if cur is None:
                old['his_q'][link] = list(pair)
            else:
                cur[0] = min(cur[0], pair[0])
                cur[1] = max(cur[1], pair[1])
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
    if metric == 'link_up_pct':
        pairs = [rec.get('link_min', {}).get(link)] if link else list(rec.get('link_min', {}).values())
        up = sum(p[0] for p in pairs if p)
        seen = sum(p[1] for p in pairs if p)
        return 100.0 * up / seen if seen else None
    if metric in ('rtt_mean', 'rtt_max'):
        triples = [rec.get('rtt', {}).get(link)] if link else list(rec.get('rtt', {}).values())
        triples = [t for t in triples if t and t[1]]
        if not triples:
            return None
        if metric == 'rtt_max':
            return 10.0 * max(t[2] for t in triples)
        return 10.0 * sum(t[0] for t in triples) / sum(t[1] for t in triples)
    if metric == 'rtt_min':
        entries = [rec.get('rtt', {}).get(link)] if link else list(rec.get('rtt', {}).values())
        mins = [e[3] for e in entries if e and len(e) > 3 and e[1]]
        return 10.0 * min(mins) if mins else None
    if metric == 'rtt_p90':
        hists = [rec.get('rtt_h', {}).get(link)] if link else list(rec.get('rtt_h', {}).values())
        return hist_quantile(sum_hists(h for h in hists if h), 0.9)
    if metric in ('his_quality_min', 'his_quality_max'):
        pairs = [rec.get('his_q', {}).get(link)] if link else list(rec.get('his_q', {}).values())
        pairs = [p for p in pairs if p]
        if not pairs:
            return None
        return 10.0 * (min(p[0] for p in pairs) if metric == 'his_quality_min' else max(p[1] for p in pairs))
    raise KeyError(metric)


def sum_hists(hists) -> list:
    """Add up rtt_h class counts (hours, links)."""
    total = [0] * (len(RTT_CLASSES) + 1)
    for hist in hists:
        for i, num in enumerate(hist[:len(total)]):
            total[i] += num
    return total


def hist_quantile(hist: list, q: float) -> float | None:
    """Upper bound (ms) of the rtt_h class that holds quantile q; the open last class counts
    as 2 x its lower bound. None without measurements."""
    total = sum(hist)
    if not total:
        return None
    need = q * total
    run = 0
    for i, num in enumerate(hist):
        run += num
        if run >= need:
            bound = RTT_CLASSES[i] if i < len(RTT_CLASSES) else 2 * RTT_CLASSES[-1]
            return 10.0 * bound
    return 10.0 * 2 * RTT_CLASSES[-1]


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
    return sorted({link for rec in hours
                   for link in list(rec.get('links', {})) + list(rec.get('link_min', {})) + list(rec.get('rtt', {}))
                   if _is_link_key(link)})


def top_flapping(hours: list[dict], num: int = 20) -> list[dict]:
    """Nodes that flapped most over the given hours: [{node, flaps, hours, link}], most first.
    hours = number of hour records with flaps of that node; link = last known best link.
    Nodes outside the per-hour top list only count in rest_flaps() and are not listed."""
    total, seen, via = {}, {}, {}
    for rec in sorted(hours, key=lambda r: r.get('t', 0)):
        for node, n in rec.get('flaps', {}).items():
            total[node] = total.get(node, 0) + n
            seen[node] = seen.get(node, 0) + 1
        via.update({k: v for k, v in rec.get('flaps_via', {}).items() if v})
    ranked = sorted(total.items(), key=lambda item: (-item[1], item[0]))[:max(1, int(num))]
    return [dict(node=node, flaps=n, hours=seen[node], link=via.get(node, '')) for node, n in ranked]


def rest_flaps(hours: list[dict]) -> int:
    return sum(rec.get('flaps_rest', 0) for rec in hours)


def _rtt_triple(entry):
    """ (sum, count, max) of an hour's rtt entry, or None for a broken one. R2 records have 3 values, later
        ones 4 (min added): the routing window's statistics tab broke on the 4th (NETROM-105, operation 2.127.63) """
    try:
        total, num, high = entry[0], entry[1], entry[2]
        return int(total), int(num), int(high)
    except (TypeError, ValueError, IndexError, KeyError):
        return None


def _pair(entry):
    """ (up, seen) minutes of an hour's link_min entry, or None for a broken one """
    try:
        return int(entry[0]), int(entry[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None


def link_availability(hours: list[dict]) -> list[dict]:
    """Per link over the given hours: [{link, up_min, seen_min, pct, rtt_mean, rtt_max, rtt_num}],
    rtt in ms. Sums first, then one division (hours add up to days)."""
    result = {}
    for rec in hours:
        for link, pair in (rec.get('link_min') or {}).items():
            pair = _pair(pair)
            if pair is None:
                continue
            up, seen = pair
            entry = result.setdefault(link, dict(link=link, up_min=0, seen_min=0, rtt_sum=0, rtt_num=0, rtt_max=None))
            entry['up_min'] += up
            entry['seen_min'] += seen
        for link, triple in (rec.get('rtt') or {}).items():
            triple = _rtt_triple(triple)
            if triple is None:
                continue
            total, num, high = triple
            entry = result.setdefault(link, dict(link=link, up_min=0, seen_min=0, rtt_sum=0, rtt_num=0, rtt_max=None))
            entry['rtt_sum'] += total
            entry['rtt_num'] += num
            entry['rtt_max'] = high if entry['rtt_max'] is None else max(entry['rtt_max'], high)
    rows = []
    for link in sorted(result):
        e = result[link]
        rows.append(dict(link=link, up_min=e['up_min'], seen_min=e['seen_min'],
                         pct=100.0 * e['up_min'] / e['seen_min'] if e['seen_min'] else None,
                         rtt_mean=10.0 * e['rtt_sum'] / e['rtt_num'] if e['rtt_num'] else None,
                         rtt_max=10.0 * e['rtt_max'] if e['rtt_max'] is not None else None,
                         rtt_num=e['rtt_num']))
    return rows
