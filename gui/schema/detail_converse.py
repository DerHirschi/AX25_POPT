"""PRIO 49 D3: detail schema 'converse host network' (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §6),
Tk-free.

Data (DEV-Converse, all public already): LocalConverse.link_rows() (configured partners: state, locked, reason),
snapshot()['links'] (running host links: peer = partner name, host, rev, users, lines) and snapshot()['dests']
(known converse hosts: name, rtt, via = name of the link). Own host in the middle, the partners on the first ring,
the hosts behind each partner on the second ring. Host names and numbers only, no user calls.
"""
import math
from typing import Optional

from gui.schema.detail_view import ACTIVE, ERROR, OFF, WARN, DetailEdge, DetailNode, DetailView

PARTNER_STATE = {'up': ACTIVE, 'connecting': WARN, 'idle': ERROR, 'off': OFF, 'held': OFF}
R_PARTNER, R_DEST = 0.27, 0.46
MAX_DESTS = 60                          # more would only be a cloud; the rest is counted in the summary


def _ring(angle: float, radius: float):
    return 0.5 + radius * math.cos(angle), 0.5 + radius * math.sin(angle)


def link_name(link: dict) -> str:
    """the name dests use in 'via' (converse/hostlink.py HostLink.name: host or peer)"""
    return str(link.get('host') or link.get('peer') or '')


def partner_items(data: dict) -> list:
    """[(row of link_rows or None, running link or None)]: configured partners first, then host links that
    came in without a configured partner"""
    rows = [r for r in data.get('partners') or () if isinstance(r, dict)]
    links = [lk for lk in data.get('links') or () if isinstance(lk, dict)]
    by_peer = {str(lk.get('peer')): lk for lk in links if lk.get('peer')}
    names = {str(r.get('name')) for r in rows}
    items = [(r, by_peer.get(str(r.get('name')))) for r in rows]
    items += [(None, lk) for lk in links if not lk.get('peer') or str(lk.get('peer')) not in names]
    return items


def _partner_state(row: Optional[dict], link: Optional[dict]) -> str:
    if row is None:
        return ACTIVE if link is not None else OFF
    state = PARTNER_STATE.get(row.get('state'), WARN)
    if row.get('locked') and state != OFF:
        return WARN
    return state


def _partner_detail(row: Optional[dict], link: Optional[dict], tr) -> str:
    lines = []
    if row is not None:
        lines.append(f"{row.get('call', '')}  {row.get('mode', '')}  Port {row.get('port_id', '')}"
                     + (f"  via {' '.join(row.get('via') or ())}" if row.get('via') else ''))
        state = row.get('state')
        lines.append(tr(f'sy_conv_st_{state}') if state in PARTNER_STATE else str(state))
        if row.get('locked'):
            lines.append(tr('sy_locked'))
        if row.get('reason'):
            lines.append(str(row.get('reason')))
    else:
        lines.append(tr('sy_d_conv_accepted'))
    if link is not None:
        lines.append(f"Host {link.get('host', '') or '-'}  rev {link.get('rev', '')}  {link.get('features', '')}")
        lines.append(f"{tr('sy_users')} {link.get('users', 0)}  RX/TX {link.get('lines_rx', 0)}/"
                     f"{link.get('lines_tx', 0)}  Bytes {link.get('bytes_rx', 0)}/{link.get('bytes_tx', 0)}")
    return '\n'.join(lines)


def build(data: Optional[dict], tr=lambda k: k) -> DetailView:
    view = DetailView(tr('sy_d_conv_title'))
    if not isinstance(data, dict):
        view.empty = tr('sy_no_data')
        return view
    items = partner_items(data)
    dests = [d for d in data.get('dests') or () if isinstance(d, dict) and d.get('name')]
    if not items and not dests:
        view.empty = tr('sy_conv_none')
        return view
    own = str(data.get('hostname') or '?')
    view.add(DetailNode('own', [own, 'Converse'], ACTIVE, 0.5, 0.5, kind='own'))
    angle_of, node_of = {}, {}
    for index, (row, link) in enumerate(items):
        name = str(row.get('name')) if row is not None else link_name(link)
        nid = f'p:{name}'
        angle = 2 * math.pi * index / max(1, len(items)) - math.pi / 2
        state = _partner_state(row, link)
        if link is not None:
            sub = f"rev {link.get('rev', '')} · {link.get('users', 0)} {tr('sy_users')}"
        else:
            sub = tr(f"sy_conv_st_{row.get('state')}") if row.get('state') in PARTNER_STATE else str(row.get('state'))
        x, y = _ring(angle, R_PARTNER)
        view.add(DetailNode(nid, [name, sub], state, x, y, kind='link'), _partner_detail(row, link, tr))
        view.edges.append(DetailEdge('own', nid, '', state, width=2 if link is not None else 1, dash=row is None,
                                     arrow=('b' if link.get('outgoing') else 'a') if link is not None else ''))
        view.goto[nid] = ('converse',)
        angle_of[nid] = angle
        for key in {name, link_name(link) if link is not None else ''} - {''}:
            node_of[key] = nid
    groups = {}
    for dest in dests[:MAX_DESTS]:
        groups.setdefault(node_of.get(str(dest.get('via') or ''), 'own'), []).append(dest)
    sector = 2 * math.pi / max(1, len(items))
    for parent, members in groups.items():
        # hosts behind no known link: in the gap after the first partner, not behind one of them
        base = angle_of.get(parent, -math.pi / 2 + sector / 2)
        step = min(0.4, sector * 0.8 / max(1, len(members)))
        for j, dest in enumerate(sorted(members, key=lambda d: str(d.get('name')))):
            angle = base + (j - (len(members) - 1) / 2) * step
            nid = f"d:{dest.get('name')}"
            rtt = dest.get('rtt')
            x, y = _ring(angle, R_DEST)
            view.add(DetailNode(nid, [str(dest.get('name')), f'rtt {rtt}' if rtt else '–'],
                                ACTIVE if rtt else OFF, x, y),
                     f"via {dest.get('via', '') or '-'}  rev {dest.get('rev', '')}  rtt {rtt if rtt else '-'}")
            view.edges.append(DetailEdge(parent, nid, '', ACTIVE if rtt else OFF, dash=parent == 'own'))
    up = sum(1 for row, link in items if link is not None)
    view.summary = tr('sy_d_conv_summary').format(up, len(items), len(dests))
    if len(dests) > MAX_DESTS:
        view.summary += f'  (+{len(dests) - MAX_DESTS})'
    return view
