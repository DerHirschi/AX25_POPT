"""PRIO 49 D3: detail schema 'converse host network' (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §6),
Tk-free.

Data (DEV-Converse, all public already): LocalConverse.link_rows() (configured partners: state, locked, reason),
snapshot()['links'] (running host links: peer = partner name, host, rev, users, lines) and snapshot()['dests']
(known converse hosts: name, rtt, via = name of the link). Own host in the middle, the partners on the first ring,
the hosts behind each partner on the second ring. Host names and numbers only, no user calls.
Also the page 'Network plan' of the converse window (N140, KOORDINATION>CONVERSE-44), one model for both:
the kind of link on its line (L2, L4, TCP, accept; 'in' for an accepted link without an entry), per host the
channels with users there (snapshot()['users'] / ['remote_users']: only host -> channels), an optional channel
filter (hosts without users in it grey, their lines keep their state). Switched off (off, held) and dead
(idle: waiting for the next try) partners in red; switched off with a dashed line. A partner is one box, never
once more as a destination behind itself.
"""
import math
from typing import Optional

from gui.schema.detail_view import ACTIVE, ERROR, OFF, WARN, DetailEdge, DetailNode, DetailView

# user N140: switched off and dead in red; off/held dashed, dead (idle, retrying) solid
PARTNER_STATE = {'up': ACTIVE, 'connecting': WARN, 'idle': ERROR, 'off': ERROR, 'held': ERROR}
SWITCHED_OFF = ('off', 'held')
MODE_LABEL = {'l2': 'L2', 'l4': 'L4', 'tcp': 'TCP', 'accept': 'accept'}
R_PARTNER, R_DEST = 0.27, 0.46
MAX_DESTS = 60                          # more would only be a cloud; the rest is counted in the summary


def host_channels(data: dict) -> dict:
    """ host name -> set of channels with users there (own users under the own host name). Counts only,
    never user calls in the picture. """
    out = {}
    own = str(data.get('hostname') or '')
    for u in data.get('users') or ():
        if isinstance(u, dict):
            out.setdefault(own, set()).update(u.get('channels') or ([u['channel']] if 'channel' in u else []))
    for r in data.get('remote_users') or ():
        if isinstance(r, dict):
            out.setdefault(str(r.get('host') or ''), set()).update(r.get('channels') or ())
    return out


def _chan_line(chans, tr) -> str:
    if not chans:
        return tr('cw_schema_no_users')
    shown = sorted(chans)
    text = ' · '.join(str(c) for c in shown[:5]) + (' …' if len(shown) > 5 else '')
    return f"{tr('cw_schema_chan_short')} {text}"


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


def build(data: Optional[dict], tr=lambda k: k, channel=None) -> DetailView:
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
    chans = host_channels(data)

    def dim(host, state):
        """ channel filter: a host without users in the channel is drawn grey (its line keeps its state) """
        return OFF if channel is not None and channel not in chans.get(host, ()) else state
    view.add(DetailNode('own', [own, 'Converse', _chan_line(chans.get(own), tr)], dim(own, ACTIVE), 0.5, 0.5,
                        kind='own'))
    angle_of, node_of = {}, {}
    for index, (row, link) in enumerate(items):
        name = str(row.get('name')) if row is not None else link_name(link)
        nid = f'p:{name}'
        angle = 2 * math.pi * index / max(1, len(items)) - math.pi / 2
        state = _partner_state(row, link)
        host = str(link.get('host') or name) if link is not None else name
        if link is not None:
            sub = f"{link.get('users', 0)} {tr('sy_users')}"
            third = _chan_line(chans.get(host), tr)
        else:
            sub = tr(f"sy_conv_st_{row.get('state')}") if row.get('state') in PARTNER_STATE else str(row.get('state'))
            third = str(row.get('call') or '')
        x, y = _ring(angle, R_PARTNER)
        view.add(DetailNode(nid, [name, sub, third], dim(host, state) if link is not None else state, x, y,
                            kind='link'), _partner_detail(row, link, tr))
        label = MODE_LABEL.get(row.get('mode'), str(row.get('mode') or '')) if row is not None else 'in'
        off = row is not None and row.get('state') in SWITCHED_OFF
        view.edges.append(DetailEdge('own', nid, label, state, width=2 if link is not None else 1,
                                     dash=row is None or off,
                                     arrow=('b' if link.get('outgoing') else 'a') if link is not None else ''))
        view.goto[nid] = ('converse', name) if row is not None else ('converse',)
        angle_of[nid] = angle
        for key in {name, link_name(link) if link is not None else ''} - {''}:
            node_of[key] = nid
    groups = {}
    # a partner is its own box already: not once more as a destination (it is in DEST too)
    dests = [d for d in dests if str(d.get('name')) not in node_of and str(d.get('name')) != own]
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
            dname = str(dest.get('name'))
            view.add(DetailNode(nid, [dname, f'rtt {rtt}' if rtt else '–', _chan_line(chans.get(dname), tr)],
                                dim(dname, ACTIVE if rtt else ERROR), x, y),
                     f"via {dest.get('via', '') or '-'}  rev {dest.get('rev', '')}  rtt {rtt if rtt else '-'}")
            view.edges.append(DetailEdge(parent, nid, '', ACTIVE if rtt else ERROR, dash=parent == 'own'))
    up = sum(1 for row, link in items if link is not None)
    view.summary = tr('sy_d_conv_summary').format(up, len(items), len(dests))
    if channel is not None:
        view.summary += '  ·  ' + tr('cw_schema_filter_sum').format(
            channel, sum(1 for h, cs in chans.items() if channel in cs))
    if len(dests) > MAX_DESTS:
        view.summary += f'  (+{len(dests) - MAX_DESTS})'
    return view
