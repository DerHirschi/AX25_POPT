"""
PRIO 101 (c), BBS part (sketch DEV-BBS SKIZZE_PRIO101_BBS section 4, spec bbs_forward.md 3.20): the forward
network of the 58c network data (bbs_net_node / bbs_net_edge_day / bbs_net_origin_day) summed up over some days,
for the network view of the route audit. Read only, Tk-free, no DB access here: bbs_main.get_fwd_net reads the rows
and the partner values and calls build().

Only BBS calls, H addresses and numbers go out: the 58c tables hold nothing else (no BID, subject, user call).
"""
import json
from datetime import datetime, timezone

import re

from bbs.bbs_net_data import region_of
from bbs.bbs_submit import is_call

DAYS_DEFAULT = 30
DAYS_MAX = 90               # the 58c tables keep NET_KEEP_DAYS (90) days
NODES_MAX = 400
EDGES_MAX = 1200
ORIGINS_MAX = 600
RESULT_BUDGET = 176 * 1024  # bytes of the JSON form: below RESULT_MAX_BYTES (192 KiB) of the facade with room
CALL_MAX = 9                # NET_CALL_MAX of db_bbs_net
ADDRESS_MAX = 60
# R71 (KOORDINATION, Fund fwd_net nodes[].address): the key is 'haddr' - an address key ('address', leaks.ADDR_KEY)
# is redacted for a network client below admin. The key alone redacts nothing then, so the value must be an H
# address: BBS call first, then labels of A-Z 0-9 # -, no IP. Anything else becomes ''.
HADDR_RE = re.compile(r'[A-Z0-9-]{1,9}(\.#?[A-Z0-9-]{1,32}){0,8}')
IPV4_RE = re.compile(r'(?<![0-9])[0-9]{1,3}(\.[0-9]{1,3}){3}(?![0-9])')


def haddr_of(value) -> str:
    """ the H address of a node row for the answer, or '' when it is none (an IP, a host name, junk) """
    text = str(value or '').strip().upper()[:ADDRESS_MAX]
    call = text.split('.')[0]
    if not text or not HADDR_RE.fullmatch(text) or IPV4_RE.search(text) or not is_call(call) \
            or not any(c.isdigit() for c in call):          # an amateur call has a digit (BOX.EXAMPLE.ORG has none)
        return ''
    return text


def _call(value) -> str:
    return str(value or '').upper().split('-')[0][:CALL_MAX]


def _int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _epoch(text):
    """ UTC text 'YYYY-MM-DD HH:MM:SS' of the 58c tables -> epoch, None if unreadable """
    try:
        return datetime.strptime(str(text or '')[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def weighted_median(pairs):
    """ [(value, weight)] -> the value at half of the weight (the lower one on a tie), None without weight """
    pairs = sorted((int(v), w) for v, w in pairs if v is not None and w > 0)
    total = sum(w for _v, w in pairs)
    if not total:
        return None
    seen = 0
    for value, weight in pairs:
        seen += weight
        if seen * 2 >= total:
            return value
    return pairs[-1][0]


def sum_edges(rows) -> list:
    """ day rows -> [{src, dst, n, n_bl, med_s, last_day}], most mails first """
    acc = {}
    for row in rows or ():
        key = (_call(row.get('src_call')), _call(row.get('dst_call')))
        if not all(key):
            continue
        a = acc.setdefault(key, {'n': 0, 'n_bl': 0, 'meds': [], 'last_day': ''})
        n = _int(row.get('n'))
        a['n'] += n
        a['n_bl'] += _int(row.get('n_bl'))
        a['meds'].append((row.get('med_s'), n))
        a['last_day'] = max(a['last_day'], str(row.get('day') or '')[:10])
    out = [{'src': s, 'dst': d, 'n': a['n'], 'n_bl': a['n_bl'], 'med_s': weighted_median(a['meds']),
            'last_day': a['last_day']} for (s, d), a in acc.items()]
    out.sort(key=lambda e: (-e['n'], e['src'], e['dst']))
    return out


def sum_origins(rows) -> list:
    """ day rows -> [{origin, via, n, med_hops}], most mails first """
    acc = {}
    for row in rows or ():
        key = (_call(row.get('origin_call')), _call(row.get('via_call')))
        if not all(key):
            continue
        a = acc.setdefault(key, {'n': 0, 'hops': []})
        n = _int(row.get('n'))
        a['n'] += n
        a['hops'].append((row.get('med_hops'), n))
    out = [{'origin': o, 'via': v, 'n': a['n'], 'med_hops': weighted_median(a['hops'])}
           for (o, v), a in acc.items()]
    out.sort(key=lambda e: (-e['n'], e['origin'], e['via']))
    return out


def _size(value) -> int:
    return len(json.dumps(value, separators=(',', ':')))


def build(own: str, days: int, node_rows, edge_rows, origin_rows, partners: dict, reachable=None,
          partner: str = '') -> dict:
    """ {own, days, more, nodes, edges, origins, partners} (spec 3.20). partners: {call: values} of the own forward
        partners (bbs_main). reachable(call) -> '' / 'netrom' / 'mh' / 'beacon', asked only for the nodes sent.
        partner: only what touches this partner (edges from/to it, origins via it, their nodes). """
    partner = _call(partner)
    edges, origins = sum_edges(edge_rows), sum_origins(origin_rows)
    own_partners = {_call(c) for c in (partners or {})}
    if partner:
        edges = [e for e in edges if partner in (e['src'], e['dst'])]
        origins = [o for o in origins if o['via'] == partner]
        partners = {c: v for c, v in (partners or {}).items() if _call(c) == partner}
    more = len(edges) > EDGES_MAX or len(origins) > ORIGINS_MAX
    edges, origins = edges[:EDGES_MAX], origins[:ORIGINS_MAX]
    wanted = None
    if partner:
        wanted = {partner} | {e['src'] for e in edges} | {e['dst'] for e in edges} | {o['origin'] for o in origins}
    nodes = []
    for row in node_rows or ():
        call = _call(row.get('callsign'))
        if not call or (wanted is not None and call not in wanted):
            continue
        haddr = haddr_of(row.get('address'))
        nodes.append({'call': call, 'haddr': haddr, 'region': region_of(haddr),
                      'first': _epoch(row.get('first_seen')), 'last': _epoch(row.get('last_seen')),
                      'partner': call in own_partners, 'reachable': '', 'passive': row.get('src') == 'passive'})
    nodes.sort(key=lambda n: (not n['partner'], -(n['last'] or 0), n['call']))
    more = more or len(nodes) > NODES_MAX
    nodes = nodes[:NODES_MAX]
    if callable(reachable):
        for node in nodes:
            try:
                node['reachable'] = str(reachable(node['call']) or '')
            except Exception:       # noqa: BLE001 - one box that cannot be looked up stays ''
                node['reachable'] = ''
    out = {'own': _call(own), 'days': int(days), 'more': more, 'nodes': nodes, 'edges': edges, 'origins': origins,
           'partners': {_call(c): dict(v) for c, v in (partners or {}).items()}}
    # the byte budget: the weakest edges go first, then origins, then the oldest nodes (never the partners)
    for key in ('edges', 'origins', 'nodes'):
        while _size(out) > RESULT_BUDGET and out[key]:
            cut = max(1, len(out[key]) // 10)
            out[key] = out[key][:-cut]
            out['more'] = True
    return out
