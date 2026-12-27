"""
PoPT security: event groups shared by the security window (gui/security/model.py) and the statistics
provider (core/security/stat_provider.py). Tk-free, no gui imports.

R63 (Fern-GUI S2): the statistics tab's data (RANGES, hour_buckets, top_counts, load_stats) moved here from
gui/security/model.py - built in the core by the query security.stats (core/security/security_ui_window.py).
"""
import time

# Event groups of the watch strip and the statistics: (group, kinds). Kinds not listed: 'other'.
EVENT_GROUPS = (
    ('garbage', ('crc_error', 'decode_error', 'oversize', 'cmd_binary')),
    ('probe', ('protocol_probe', 'not_whitelisted', 'cmd_unknown', 'cmd_denied', 'http_bad', 'slow_client',
               'mqtt_cmd_denied')),
    ('login', ('login_fail', 'login_fail_series', 'prp_ui_bad_tag', 'fwd_refused', 'token_reuse', 'ticket_bad',
               'mqtt_auth_fail', 'mqtt_tls_fail')),
    ('flood', ('flood', 'mqtt_flood')),
    ('calls', ('call_blocked', 'call_not_allowed', 'own_call_foreign')),
    ('knock', ('banned_hit', 'tx_blocked', 'axip_block')),
)
KIND_GROUP = {kind: group for group, kinds in EVENT_GROUPS for kind in kinds}
GROUP_IDS = tuple(g[0] for g in EVENT_GROUPS)
# Kinds that are no incident: not counted as events in graphs and sums (tcp_connect counted apart)
NOT_COUNTED = ('tcp_connect', 'login_ok')


def group_of(kind: str) -> str:
    return KIND_GROUP.get(kind, 'other')


RANGES = {'24h': (86400, 3600), '7d': (7 * 86400, 6 * 3600), '30d': (30 * 86400, 86400),
          '180d': (180 * 86400, 86400)}           # range -> (span, bucket) in seconds


def hour_buckets(hours: list, since: float, until: float, bucket: int) -> list:
    """ Hour records (snapshot 'hours' + archive 'hours') -> buckets for the statistics graph:
        [{'t', 'groups': {group: n}, 'bans', 'alerts', 'connects'}] oldest first, no gaps. """
    start = since - since % bucket
    if bucket >= 86400:                       # local midnight for day buckets
        lt = time.localtime(since)
        start = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    count = int((until - start) // bucket) + 1
    buckets = [{'t': start + i * bucket, 'groups': dict.fromkeys(GROUP_IDS, 0), 'bans': 0, 'alerts': 0,
                'connects': 0} for i in range(count)]
    seen = set()
    for hour in hours:
        ts = hour.get('t', 0)
        if ts in seen or not since - 3600 < ts <= until:
            continue
        seen.add(ts)
        idx = int((ts - start) // bucket)
        if not 0 <= idx < count:
            continue
        b = buckets[idx]
        for key, num in (hour.get('events') or {}).items():
            kind = key.split(':', 1)[-1]
            if kind == 'tcp_connect':
                b['connects'] += num
            group = KIND_GROUP.get(kind)
            if group:
                b['groups'][group] += num
        b['bans'] += hour.get('bans', 0)
        b['alerts'] += hour.get('alerts', 0)
    return buckets


def top_counts(records: list, key: str, top: int = 10) -> list:
    """ Archive events (minute records with 'n') -> [(value, count)] """
    counts = {}
    for rec in records:
        val = rec.get(key)
        if val:
            counts[val] = counts.get(val, 0) + int(rec.get('n', 1))
    return sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:top]


def load_stats(sec, range_key: str, snap_hours: list, now=None) -> dict:
    """ Worker thread (query security.stats): archive hours + events for a range -> everything the statistics tab
        shows. sec: the security API (load_archive); snap_hours: the hours of its published snapshot """
    now = now or time.time()
    span, size = RANGES[range_key]
    since = now - span
    hours = list(snap_hours or [])
    if span > 86400:
        hours = sec.load_archive('hours', since, now + 1, None) + hours
    buckets = hour_buckets(hours, since, now, size)
    for bucket in buckets:
        bucket['total'] = sum(bucket['groups'].values())
    events = sec.load_archive('events', since, now + 1, None)
    actions = sec.load_archive('actions', since, now + 1, None)
    return {
        'range': range_key, 'size': size, 'buckets': buckets,
        'top_ips': top_counts([e for e in events if e.get('kind') not in ('tcp_connect', 'login_ok')], 'ip'),
        'top_kinds': top_counts(events, 'kind'),
        'bans': sum(1 for a in actions if a.get('action') == 'ban'),
        'alerts': sum(1 for a in actions if a.get('action') == 'alert'),
        'connects': sum(b['connects'] for b in buckets),
        'events': sum(b['total'] for b in buckets),
    }
