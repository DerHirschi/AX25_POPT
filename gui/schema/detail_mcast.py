"""PRIO 49 D2: detail schema 'MCast server' (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §5), Tk-free.

Data (DEV-Multicast, MULTICAST>GUI-4, sysop view): mcast_snapshot() (counters), mcast_channel_rows() (ch_id, name,
private, rx_feed, members, active) and mcast_member_rows() (call, ch_id, idle_s, active, fixed). The server in the
top middle, one box per channel below it, the members of a channel in one or two columns below it (one line
down each column: no line crosses a box).
Never shown, also not in the detail text: host (dropped when read, see member_rows()), addresses, ports, the AXIP
list. New keys may come: every field is read with .get().
"""
from typing import Optional

from gui.schema.detail_view import ACTIVE, OFF, OK, DetailEdge, DetailNode, DetailView, spread

SHOWN_MEMBER_KEYS = ('call', 'ch_id', 'idle_s', 'active', 'fixed')     # everything else is dropped when read
SHOWN_CHANNEL_KEYS = ('ch_id', 'name', 'private', 'rx_feed', 'members', 'active')
MAX_MEMBERS = 12                        # per channel; the rest is counted in the channel box
Y_SERVER, Y_CHANNEL, Y_MEMBER0, Y_MEMBER1 = 0.08, 0.36, 0.6, 0.94


def yes(value) -> bool:
    """bool of the server, or 'ja'/'nein' of an older view"""
    if isinstance(value, str):
        return value.strip().lower() in ('ja', 'yes', 'true', '1', 'on')
    return bool(value)


def member_rows(rows) -> list:
    """only the allowed fields (MULTICAST>GUI-4 (3)): the masked host never leaves the reader"""
    return [{k: r.get(k) for k in SHOWN_MEMBER_KEYS} for r in rows or () if isinstance(r, dict)]


def channel_rows(rows) -> list:
    return [{k: r.get(k) for k in SHOWN_CHANNEL_KEYS} for r in rows or () if isinstance(r, dict)]


def read(server) -> Optional[dict]:
    """In the schema's background thread (never the Tk thread: the server lock). {'off': True} without a server;
    an exception goes up (sources.Background gives None, the window keeps the last picture)."""
    if server is None:
        return {'off': True}
    snap = server.mcast_snapshot()
    return {'snap': dict(snap) if isinstance(snap, dict) else {},
            'channels': channel_rows(server.mcast_channel_rows()),
            'members': member_rows(server.mcast_member_rows())}


def channel_key(ch_id):
    """channel 2 before channel 10 (number), anything else after the numbers"""
    try:
        return 0, int(ch_id), ''
    except (TypeError, ValueError):
        return 1, 0, str(ch_id)


def _idle(idle_s) -> str:
    if idle_s is None:
        return '–'
    idle = int(float(idle_s))
    return f'{idle} s' if idle < 120 else (f'{idle // 60} min' if idle < 7200 else f'{idle // 3600} h')


def build(data: Optional[dict], tr=lambda k: k) -> DetailView:
    view = DetailView(tr('sy_d_mc_title'))
    if not isinstance(data, dict):
        view.empty = tr('sy_no_data')
        return view
    snap = data.get('snap') or {}
    if data.get('off') or not snap.get('active', True):
        view.empty = tr('sy_d_mc_off')
        return view
    channels = sorted(data.get('channels') or (), key=lambda c: channel_key(c.get('ch_id')))
    members = data.get('members') or []
    by_ch = {}
    for row in members:
        by_ch.setdefault(str(row.get('ch_id')), []).append(row)
    for ch_id in sorted(set(by_ch) - {str(c.get('ch_id')) for c in channels}, key=channel_key):
        channels.append({'ch_id': ch_id, 'name': '', 'members': len(by_ch[ch_id])})   # member of an unknown channel
    view.add(DetailNode('server', ['MCast', f"{snap.get('members', len(members))} {tr('sy_members')}"], ACTIVE,
                        0.5, Y_SERVER, kind='own'),
             '\n'.join(f'{key}: {snap.get(key, 0)}' for key in ('members', 'members_active', 'learned', 'rx_pkts',
                                                               'tx_pkts', 'dups', 'spoofed', 'notices')))
    view.summary = tr('sy_d_mc_summary').format(snap.get('rx_pkts', 0), snap.get('tx_pkts', 0),
                                                snap.get('dups', 0), snap.get('spoofed', 0))
    if data.get('stale'):           # the read hangs (server lock): the last picture, marked
        view.summary += '  ' + tr('sy_d_stale').format(data['stale'])
    if not channels:
        return view
    xs = spread(len(channels), 0.08, 0.92)
    width = 0.84 / max(1, len(channels))
    for ch, x in zip(channels, xs):
        cid = str(ch.get('ch_id'))
        nid = f'ch:{cid}'
        rows = sorted(by_ch.get(cid, []), key=lambda r: (not yes(r.get('active')), str(r.get('call'))))
        active = sum(1 for r in rows if yes(r.get('active')))
        title = f"{tr('sy_d_mc_channel')} {cid}" + (' 🔒' if yes(ch.get('private')) else '')
        lines = [title, str(ch.get('name') or ''), f"{active}/{ch.get('members', len(rows))} {tr('sy_lg_active')}"]
        state = ACTIVE if active else OK
        view.add(DetailNode(nid, [line for line in lines if line], state, x, Y_CHANNEL, kind='link'),
                 '\n'.join([f"{tr('sy_d_mc_channel')} {cid}: {ch.get('name') or '-'}",
                            f"{tr('sy_d_mc_private')}: {tr('sy_yes') if yes(ch.get('private')) else tr('sy_no')}",
                            f"RX-Feed: {tr('sy_yes') if yes(ch.get('rx_feed')) else tr('sy_no')}"]))
        view.edges.append(DetailEdge('server', nid, '', state, width=2 if active else 1))
        shown = rows[:MAX_MEMBERS]
        if len(rows) > len(shown):
            view.nodes[nid].lines.append(f'+{len(rows) - len(shown)}')
        cols = 1 if len(shown) <= 4 else 2
        per_col = -(-len(shown) // cols) if shown else 0
        above = {}                      # column -> node above (the channel, then the last member): one spine each
        for index, row in enumerate(shown):
            col, pos = divmod(index, per_col)
            mx = x + (col - (cols - 1) / 2) * min(width * 0.9, 0.17)
            my = spread(per_col, Y_MEMBER0, Y_MEMBER1)[pos]
            mid = f"m:{cid}:{row.get('call')}"
            on = yes(row.get('active'))
            fixed = yes(row.get('fixed'))
            view.add(DetailNode(mid, [str(row.get('call') or '?') + (' ■' if fixed else '')],
                                ACTIVE if on else OFF, mx, my),
                     '\n'.join([f"{tr('sy_lg_active')}: {tr('sy_yes') if on else tr('sy_no')}",
                                f"{tr('sy_d_mc_fixed')}: {tr('sy_yes') if fixed else tr('sy_no')}",
                                f"{tr('sy_d_mc_idle')}: {_idle(row.get('idle_s'))}"]))
            view.edges.append(DetailEdge(above.get(col, nid), mid, '', ACTIVE if on else OFF))
            above[col] = mid
    return view
