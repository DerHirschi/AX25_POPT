"""
l3_replay - feed raw NET/ROM L3 payloads (NODES UI, INP RIF, L3 I frames) into a routing engine without
Tk, PoPT core or threads, and see what became of every reported destination.

    from tests.l3_replay import Replay
    rp = Replay(node='MD1NOD', peers=[('MD2NBR', 'I')])        # I = INP, N = NET/ROM, N+ = TNN, N- = THENET
    res = rp.feed('MD2NBR', payload, kind='i')                  # 'i': L3 I frame (INP RIF), 'ui': NODES UI
    res.rows     -> one per reported destination: dict(dest, alias, reported, hops, result, reason, route)
    res.table()  -> routing table afterwards (text, like ROUTING NODES)
    rp.table()   -> same at any time

result: 'accepted' (route as reported), 'limited' (route kept, value changed: alias cut/cleaned, hops set),
'dropped' (no usable route from this report) with a reason. Only for tests and offline analysis of a capture
(the capture itself stays outside the repository).
"""
from ax25.ax25_netrom import codec
from core.routing.constants import (DEFAULT_PARAMS, DEFAULT_LT, HORIZON, INP, NETROM, THENET, TNN, LEARNQUAL,
                                    qual2rtt)
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer

TYPES = {'I': INP, 'N': NETROM, 'N+': TNN, 'N-': THENET}


class Result:
    def __init__(self, replay, rows):
        self._replay = replay
        self.rows = rows

    def table(self) -> str:
        return self._replay.table()

    def by_dest(self, dest: str) -> dict:
        return next(r for r in self.rows if r['dest'] == dest)


class Replay:
    def __init__(self, node: str = 'MD1NOD', alias: str = 'NODE', peers=(('MD2NBR', 'I'),), params=None,
                 local=()):
        eng = RoutingEngine(popt_handler=None)
        eng.enabled = True
        eng.node_call, eng.alias = node, alias
        eng.params = dict(DEFAULT_PARAMS, **(params or {}))
        eng._local_calls = frozenset(local)
        peer_objs = []
        for call, typ in peers:
            peer = Peer(dict(call=call, port_id=0, typ=TYPES[typ]))
            peer._apply_type(TYPES[typ])     # typ, secured and options as the routing DB sets them (TESTBBS B2)
            peer.link_state = 'up'
            peer.quality = peer.my_quality = peer.his_quality = 100
            peer_objs.append(peer)
        eng.db.set_peers(peer_objs)
        eng.send_nodes_ui = lambda *_a, **_k: None
        eng.l3._send_i = lambda *_a, **_k: True            # nothing leaves the replay
        self.e = eng

    def peer(self, call: str):
        return self.e.db.find_peer(call)

    # ------------------------------------------------------------------ feeding
    def feed(self, peer_call: str, payload: bytes, kind: str = 'i') -> Result:
        peer = self.peer(peer_call)
        if peer is None:
            raise KeyError(peer_call)
        payload = bytes(payload)
        before = self._snapshot(peer)
        with self.e.db.lock:
            if kind == 'ui':
                reports = self._nodes_reports(payload[7:], peer) if len(payload) >= 7 else []
                self.e.l3.rx_ui_broadcast(peer, payload)
            elif kind == 'i':
                reports = self._inp_reports(payload, peer) if codec.is_rif(payload) else []
                self.e.l3.rx_frame(peer, payload)
            else:
                raise ValueError(kind)
        return Result(self, [self._judge(peer, r, before) for r in reports])

    def _nodes_reports(self, data: bytes, peer) -> list:
        out = []
        for entry in codec.decode_nodes_entries(data):
            out.append(dict(dest=entry['dest_call'], alias=entry['dest_id'], reported=int(entry['qual']),
                            hops=None, via=entry['best_neighbor_call'], kind='nodes', raw_alias=entry['dest_id']))
        return out

    def _inp_reports(self, payload: bytes, peer) -> list:
        out = []
        for item in codec.decode_RIF(payload):
            rip = item['rif_data']
            out.append(dict(dest=rip.get('call', 'INVALID'), alias=rip.get('alias', ''),
                            reported=int(rip['transport_time']), hops=int(rip['hop_count']), via='',
                            kind='inp', error=rip.get('error', '')))
        return out

    def _snapshot(self, peer) -> dict:
        return {call: (entry.quality, entry.lt) for call, entry in peer.routes.items()}

    # ------------------------------------------------------------------ judging
    def _reason(self, peer, r) -> str:
        """Why a report gives no route (mirrors the checks of rx_broadcast / rx_inp_broadcast)."""
        e, dest = self.e, r['dest']
        if dest == 'INVALID' or not codec.is_valid_call(dest):
            return 'invalid call'
        if dest == e.node_call or e.is_own_call(dest):
            return 'own call'
        if r['kind'] == 'nodes':
            if peer.typ == INP:
                return 'NODES from an INP neighbour ignored'
            if r['via'] == e.node_call:
                return 'poison reverse (best neighbour is us)'
            if r['reported'] == LEARNQUAL:
                return 'learn quality'
            if r['alias'].startswith('#'):
                return 'hidden alias'
            if peer.typ in (NETROM, THENET) and r['reported'] < e.params['min_quality']:
                return 'quality below min_quality'
            if r['reported'] == 0:
                return 'quality 0 (unreachable)'
            return 'not usable'
        if r.get('error'):
            return f"option error ({r['error']})"
        if dest == peer.call:
            return 'neighbour itself (set to 1 hop, 10 ms)'
        if r['hops'] + 1 > e.params['l3_max_lt']:
            return f"hops {r['hops']} > l3_max_lt"
        if r['reported'] == 0 or r['reported'] >= HORIZON:
            return f"transport time {r['reported']} = unreachable"
        return 'not usable'

    def _judge(self, peer, r, before) -> dict:
        entry = peer.routes.get(codec.norm_call(r['dest'])) if r['dest'] != 'INVALID' else None
        route = (entry.quality, entry.lt) if entry is not None else None
        node = self.e.db.nodes.get(codec.norm_call(r['dest'])) if r['dest'] != 'INVALID' else None
        row = dict(dest=r['dest'], alias=r['alias'], reported=r['reported'], hops=r['hops'], route=route,
                   node_alias=node.alias if node is not None else None)
        if entry is None or not entry.quality:
            row.update(result='dropped', reason=self._reason(peer, r))
            return row
        notes = []
        if r['kind'] == 'nodes':
            if entry.quality != qual2rtt(r['reported']):
                notes.append(f'quality {r["reported"]} -> rtt {entry.quality}')
        else:
            if r['dest'] == peer.call and (entry.quality, entry.lt) == (1, 1):
                notes.append('neighbour itself: 1 hop, 10 ms')
            elif entry.quality != r['reported']:
                notes.append(f'transport time {r["reported"]} -> {entry.quality}')
            hops = DEFAULT_LT if r['hops'] == 0 else r['hops'] + 1
            if r['dest'] != peer.call and entry.lt != hops:
                notes.append(f'hops {r["hops"]} -> lt {entry.lt}')
        if r['alias'] and any(not (32 < ord(c) < 127) for c in r['alias'].strip()):
            notes.append(f'alias with blank/control character {r["alias"]!r} not taken')
        elif node is not None and r['alias'] and node.alias != r['alias'].strip()[:6]:
            notes.append(f'alias {r["alias"]!r} -> {node.alias!r}')
        row.update(result='limited' if notes else 'accepted', reason='; '.join(notes))
        return row

    # ------------------------------------------------------------------ table
    def table(self) -> str:
        lines = []
        for call in sorted(self.e.db.nodes):
            node = self.e.db.nodes[call]
            ways = []
            for peer in self.e.db.peers:
                entry = peer.routes.get(call)
                if entry is not None and entry.quality:
                    ways.append(f'{peer.call} q={entry.quality} lt={entry.lt} '
                                f'best={self.e.db.getquality(entry.quality, peer)}')
            lines.append(f'{node.alias or "":6} {call:9} ' + (' | '.join(ways) or '-'))
        return '\n'.join(lines)


# ---------------------------------------------------------------------- frame builders for tests
def rip(call: str, hops: int, ttime: int, alias: str = '', raw_alias: bytes = None, raw_hops: int = None,
        raw_ttime: int = None) -> bytes:
    """one INP RIP; raw_* write values outside the range the encoder would clamp to"""
    data = bytearray(codec.encode_ax25call(call))
    data.append((raw_hops if raw_hops is not None else max(0, min(255, hops))) & 0xFF)
    data += ((raw_ttime if raw_ttime is not None else max(0, min(65535, ttime))) & 0xFFFF).to_bytes(2, 'big')
    if raw_alias is not None:
        data += bytes([len(raw_alias) + 2, codec.INP_OPT_ALIAS]) + raw_alias
    elif alias:
        data += bytes([len(alias) + 2, codec.INP_OPT_ALIAS]) + alias.encode('ascii')
    data.append(codec.INP_EOP)
    return bytes(data)


def rif(*rips: bytes) -> bytes:
    return bytes([codec.NODES_SIGNATURE]) + b''.join(rips)


def nodes_ui(alias: str, *entries) -> bytes:
    """entries: (dest, alias or raw 6 bytes, best neighbour, quality 0..255)"""
    data = bytearray(codec.encode_nodes_header(alias))
    for dest, dalias, via, quality in entries:
        raw = dalias if isinstance(dalias, bytes) else codec.encode_alias(dalias)
        data += codec.encode_ax25call(dest) + raw[:6].ljust(6, b' ') + codec.encode_ax25call(via) \
            + bytes([quality & 0xFF])
    return bytes(data)
