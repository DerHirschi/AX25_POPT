"""PRIO 49 D1: detail schema 'routing circuits' (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md §4) - Tk-free.

Data: the published routing snapshot (parts status, peers, nodes, circuits; the same as the tab Routing ›
Circuits, ax25/ax25_netrom/l4.py Circuit.snapshot()). Three columns: the local end of each circuit (the user who
set it up here, or the local station a remote user reached), the own node, the neighbour the circuit runs over
(bundled: one line per neighbour with the number of circuits) and the L3 partner node behind it.
"""
from typing import Optional

from gui.schema.detail_view import ACTIVE, ERROR, OK, WARN, DetailEdge, DetailNode, DetailView, spread

PARTS = ('status', 'peers', 'nodes', 'circuits')
STATE = {'Conn': ACTIVE, 'Setup': WARN, 'DiscReq': WARN}
X_LOCAL, X_OWN, X_NBR, X_DEST = 0.08, 0.36, 0.64, 0.92


def circuit_state(cir: dict) -> str:
    if cir.get('busy') or cir.get('peer_busy'):
        return WARN
    return STATE.get(cir.get('state'), ERROR)


def circuit_label(cir: dict) -> str:
    """'Conn w4/1 Choke' - state, window/unacked, choke (busy or peer busy)"""
    label = f"{cir.get('state', '?')} w{cir.get('window', 0)}/{cir.get('unacked', 0)}"
    return label + (' Choke' if cir.get('busy') or cir.get('peer_busy') else '')


def neighbour_of(cir: dict, peers: set, best: dict) -> str:
    """the link the circuit runs over: its L3 partner when that is a neighbour, else the best way to it"""
    node = str(cir.get('l3node') or '')
    if node in peers:
        return node
    return str(best.get(node) or '?')


def circuit_detail(cir: dict, nbr: str, tr) -> str:
    st = cir.get('stats') or {}
    lines = [f"Circuit {_hex(cir.get('index'))}/{_hex(cir.get('my_id'))} {_hex(cir.get('part_idx'))}/"
             f"{_hex(cir.get('part_id'))}",
             f"{tr('rt_col_setup')}: {tr('rt_dir_out') if cir.get('outgoing') else tr('rt_dir_in')}",
             f"{tr('rt_col_state')}: {cir.get('state', '?')}",
             f"User: {cir.get('user_call', '')}  {tr('rt_col_local')}: {cir.get('local_call', '')}",
             f"{tr('rt_col_l3_partner')}: {cir.get('l3node', '')}  Link: {nbr}",
             f"Uplink: {cir.get('uplink', '') or '-'}  Downlink: {cir.get('downlink', '') or '-'}",
             f"{tr('rt_col_window')}: {cir.get('window', 0)}  vs/vr/unack: {cir.get('vs', 0)}/{cir.get('vr', 0)}/"
             f"{cir.get('unacked', 0)}  TXQ/OOS: {cir.get('txq', 0)}/{cir.get('rx_os', 0)}",
             f"{tr('rt_col_choke')}: {'+' if cir.get('busy') else '-'}/{'+' if cir.get('peer_busy') else '-'}"
             f"  SRTT {cir.get('srtt', 0)}",
             f"RX/TX Bytes: {st.get('rx_bytes', 0)}/{st.get('tx_bytes', 0)}  Retry/NAK/Choke: "
             f"{st.get('retries', 0)}/{st.get('naks', 0)}/{st.get('chokes', 0)}"]
    return '\n'.join(lines)


def _hex(value) -> str:
    try:
        return f'{int(value):02X}'
    except (TypeError, ValueError):
        return '??'


def build(snap: Optional[dict], tr=lambda k: k) -> DetailView:
    view = DetailView(tr('sy_d_cir_title'))
    if not isinstance(snap, dict) or 'circuits' not in snap:
        view.empty = tr('sy_no_data')
        return view
    circuits = sorted((c for c in snap.get('circuits') or () if isinstance(c, dict)),
                      key=lambda c: c.get('index', 0))
    status = snap.get('status') or {}
    own = str(status.get('node_call') or '?')
    if not circuits:
        view.empty = tr('sy_d_cir_none')
        return view
    peers = {str(p.get('call')) for p in snap.get('peers') or () if isinstance(p, dict)}
    best = {str(n.get('call')): n.get('best_peer', '') for n in snap.get('nodes') or () if isinstance(n, dict)}
    view.add(DetailNode('own', [own, 'Node'], OK, X_OWN, 0.5, kind='own'))
    groups = {}                                  # neighbour -> circuits over it
    for cir in circuits:
        groups.setdefault(neighbour_of(cir, peers, best), []).append(cir)
    for cir, y in zip(circuits, spread(len(circuits))):
        nid = f"c:{cir.get('index')}"
        nbr = neighbour_of(cir, peers, best)
        if cir.get('outgoing'):
            lines = [str(cir.get('user_call') or '?'), 'User']
        else:
            lines = [str(cir.get('local_call') or '?'), tr('sy_d_cir_local')]
        view.add(DetailNode(nid, lines, circuit_state(cir), X_LOCAL, y), circuit_detail(cir, nbr, tr))
        view.edges.append(DetailEdge(nid, 'own', circuit_label(cir), circuit_state(cir),
                                     arrow='b' if cir.get('outgoing') else 'a'))
        view.goto[nid] = ('routing', 'operation', 'circuits', str(cir.get('index')))
    dests = {}
    for (nbr, members), y in zip(sorted(groups.items()), spread(len(groups))):
        nid = f'n:{nbr}'
        state = WARN if any(circuit_state(c) != ACTIVE for c in members) else ACTIVE
        view.add(DetailNode(nid, [nbr, f'{len(members)} Circuits'], state, X_NBR, y, kind='link'),
                 '\n'.join(f"{_hex(c.get('index'))}: {c.get('user_call', '')} → {c.get('l3node', '')} "
                           f"({c.get('state', '?')})" for c in members))
        view.edges.append(DetailEdge('own', nid, f'{len(members)}×', state, width=min(1 + len(members), 6)))
        for cir in members:
            node = str(cir.get('l3node') or '')
            if node and node != nbr:
                dests.setdefault((nbr, node), []).append(cir)
    for ((nbr, node), members), y in zip(sorted(dests.items()), spread(len(dests))):
        nid = f'd:{nbr}:{node}'
        state = WARN if any(circuit_state(c) != ACTIVE for c in members) else ACTIVE
        view.add(DetailNode(nid, [node], state, X_DEST, y),
                 '\n'.join(f"{_hex(c.get('index'))}: {c.get('user_call', '')}@{c.get('origin_node', '') or '-'}"
                           for c in members))
        view.edges.append(DetailEdge(f'n:{nbr}', nid, f'{len(members)}×' if len(members) > 1 else '', state))
    view.summary = tr('sy_d_cir_summary').format(len(circuits), len(groups))
    return view
