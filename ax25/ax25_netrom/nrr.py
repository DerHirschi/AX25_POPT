# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
NET/ROM Record Route (NRR) - route tracing like TNN 'NODES <call>' (foreign_protocols_netrom.md §5).

A request travels hop by hop to the destination; every node appends its own id
with its remaining lifetime. The destination (or a node that cannot forward)
sets the echo flag and sends the list back to the origin. Error reasons are
coded in the SSID byte of the returning node (no route / local / flexgate / loop).

Runs in the routing worker thread (db.lock held by the caller).
"""
from __future__ import annotations
import time
from collections import deque

from ax25.ax25_netrom import codec
from core.routing.constants import DG, VC, VC_FAR, FLEXNET, LEARN, is_netrom_class

NOTKNOWN, ISLOCAL, VIAFLEX, DIRECT, LOOPED = 1, 2, 3, 4, 5
MAX_ENTRIES = 29
REQUEST_TIMEOUT = 120       # s, pending requests without answer are reported as timeout
RESULT_KEEP = 200
# Answers that came back but did not reach the destination (reason of the echo hop).
# 'local' / 'flexgate' end at a node that delivers further itself: the way works.
FAILED_REASONS = {'no route': 'no_route', 'loop': 'loop'}


def answer_status(hops: list, dest: str = '', origin: str = '') -> str:
    """Result status of a returned NRR answer: 'ok', 'no_route', 'loop' or 'not_reached' (no node turned it
    with '*': it never reached the destination, KOORDINATION>NETROM-108).
    dest (Testwache H48-NRR-2): a '*' without reason ('direct') counts only at the destination itself - a '*' on
    another node (e.g. on our own entry) is no proof that the destination was reached.
    origin (KOORDINATION, H48-NRR-2): the L3 origin of the answer - the destination turns it as dest>us."""
    for hop in hops:
        if hop.get('echo'):
            reason = hop.get('reason', '')
            if not reason and dest and (hop.get('call') != dest or (origin and origin != dest)):
                return 'not_reached'
            return FAILED_REASONS.get(reason, 'ok')
    return 'not_reached'


def _not_reached(hops: list, dest: str) -> str:
    """mark the hop where the request turned (the last one before our own call) and name it in the text"""
    turn = next((hop for hop in reversed(hops[:-1]) if not hop.get('missing')), None)
    if turn is None:
        return f' - {dest} not reached'
    turn['turn'] = True
    return f" - {dest} not reached, turned at {turn['call']} (loop)"


class NetRomNRR:
    def __init__(self, engine):
        self.e = engine
        self._uid = 0
        self.timeout = REQUEST_TIMEOUT          # s, PoPT: config check.timeout
        self.pending = {}                       # uid -> dict(dest, started, requester)
        self.results = deque(maxlen=RESULT_KEEP)
        self._seq = 0

    @property
    def db(self):
        return self.e.db

    def _own(self, call: str) -> bool:
        is_own = getattr(self.e, 'is_own_call', None)
        return is_own(call) if is_own is not None else call == self.e.node_call

    # ------------------------------------------------------------------ RX
    def rx(self, rxpeer, origin: str, dest: str, ttl: int, payload: bytes):
        """TNN nrr_rx(). ttl is already decremented."""
        if not ttl:
            return
        myid = self.e.node_call
        tome = 0
        topp = None
        if dest == myid:
            tome = DIRECT
        else:
            _node, topp, _q = self.db.iscall(dest, DG | VC | VC_FAR)
            if topp is not None:
                if topp.options & VC:
                    tome = ISLOCAL
                elif topp.options & VC_FAR:
                    tome = VIAFLEX
        dec = codec.decode_nrr(payload)
        entries = list(dec['entries'])
        if self._own(origin) and not self._own(dest) and entries and codec.nrr_entry_call(entries[0][0]) == myid \
                and not any(lt & codec.NRR_ECHO_FLAG for _raw, lt in entries):
            # KOORDINATION>NETROM-108/109: our own request came back on its way out (a node behind the first hop
            # routes the destination over us): L3 origin is one of our calls, the destination is not, and the list
            # starts with us without any '*'. A real answer comes as dest>us with the turning node marked '*'.
            # Testwache H48-NRR-1: an answer WE turned for someone else (origin us, foreign destination) starts with
            # the foreign requester and carries a '*' - it is no request of ours and goes on as before.
            # Ended here, never sent on again (no circling until the TTL runs out)
            self._looped_back(dec['uid'], entries, ttl, dest)
            return
        looped = False
        back = False
        for raw, lt in entries:
            if lt & codec.NRR_ECHO_FLAG:
                back = True
                looped = False
            if not back and codec.nrr_entry_call(raw) == myid:
                looped = True
        if not entries or rxpeer is topp:
            self.e.stat('nrr_dropped')
            return
        if codec.nrr_entry_call(entries[0][0]) == myid and self._own(dest):
            self._answer(dec['uid'], entries, ttl, origin)
            return
        if back and (topp is None or tome == VIAFLEX):
            self.e.stat('nrr_dropped')
            return
        ret = 0
        if topp is None and not tome:
            ret = NOTKNOWN
        elif looped:
            ret = LOOPED
        elif tome:
            ret = tome
        if ret:
            dest, origin = origin, myid
        if len(entries) < MAX_ENTRIES:
            raw = bytearray(codec.encode_ax25call(myid))
            lt = ttl + 1
            if ret:
                raw[6] &= 0x1F
                raw[6] |= ((ret - 1) << 5) & 0xE0
                lt |= codec.NRR_ECHO_FLAG
            entries.append((bytes(raw), lt & 0xFF))
        if not self._send(origin, dest, ttl, payload[15:20], entries, rxpeer=rxpeer):
            return
        self.e.stat('nrr_forwarded' if not ret else 'nrr_returned')

    def _send(self, origin: str, dest: str, ttl: int, l4head: bytes, entries: list, rxpeer=None,
              via=None, port_ok=None) -> bool:
        """TNN send_nrr_frame(): only via a datagram (DG) route. via: PoPT first-hop test –
        the frame goes to this neighbour instead of the best one (own requests only).
        port_ok: request of a user with a port filter (Telnet link_ports): allowed ports only."""
        if via is not None:
            peer = via
        else:
            _node, peer, _q = self.db.iscall(dest, DG, port_ok)
        if peer is None:
            return False
        if self.e.transit_blocked(rxpeer, peer, origin, dest):
            self.e.stat('nrr_transit_blocked')
            return False
        frame = codec.encode_nrr(origin, dest, ttl, l4head, entries)
        if self.e.l3.send_i(peer, frame):
            peer.stats['tx_l3'] += 1
            return True
        return False

    # ------------------------------------------------------------------ requests
    def request(self, dest: str, requester: str = 'GUI', via: str = '', probe: bool = False,
                port_ok=None) -> tuple[int, str]:
        """TNN request_nrr(). Returns (uid, error_text).
        via (PoPT): first hop test – the unchanged NRR frame goes to this neighbour instead of
        the best one. Every following hop routes it by its own best way (TNN nrr_rx()).
        probe (route check): via may be a neighbour whose way is locked locally.
        port_ok (PoPT): requester with a port filter (Telnet link_ports) - first hop on an
        allowed port only, else no request."""
        node = self.db.find_node(dest) or self.db.find_alias(dest)
        if node is None:
            return 0, f'No entry for: {dest}'
        if via:
            peer, err = self.first_hop(node.call, via, probe=probe)
            if peer is None:
                return 0, err
            if port_ok is not None and not port_ok(peer.port_id):
                return 0, f'{peer.call}: port {peer.port_id} not allowed'
            return self._start(node, peer, requester, forced=True)
        _n, peer, quality = self.db.iscall(node.call, DG, port_ok)
        if peer is None or not quality:
            return self._flex_request(node, requester, port_ok)
        return self._start(node, peer, requester, port_ok=port_ok)

    def first_hop(self, dest: str, via: str, probe: bool = False):
        """Neighbour usable for a first hop test to dest: (peer, '') or (None, reason).
        It must report dest itself with a quality: otherwise its best way may lead back to us
        and it drops the frame silently (nrr_rx(): rxpp == topp). probe: the way is locked
        locally (quality 0); what the neighbour still reports counts (RoutingDB.route_blocks)."""
        via = str(via or '').upper()
        peer = next((p for p in self.db.peers if p.call == via and p.is_up), None)
        if peer is None:
            return None, f'{via}: no active link'
        if not is_netrom_class(peer.typ):
            return None, f'{via}: no NET/ROM link'
        entry = peer.routes.get(dest)
        quality = entry.quality if entry is not None else 0
        if probe and entry is not None and not quality:
            quality = self.db.route_blocks.get((dest, peer.call), 0)
        if entry is None or not quality or quality == LEARN:
            return None, f'{dest} is not reported by {via}'
        return peer, ''

    def _start(self, node, peer, requester: str, forced: bool = False, port_ok=None) -> tuple[int, str]:
        self._uid = self._uid % 0xFFFF + 1
        uid = self._uid
        ttl = int(self.e.params['lifetime'])
        myid = self.e.node_call
        entries = [(codec.encode_ax25call(myid), (ttl + 1) & codec.NRR_LT_MASK)]
        l4head = bytes([0x00, 0x01, uid >> 8, uid & 0xFF, 0x00])
        if not self._send(myid, node.call, ttl, l4head, entries, via=peer if forced else None, port_ok=port_ok):
            return 0, f'NRR to {node.call} not sent'
        self.pending[uid] = dict(dest=node.call, alias=node.alias, started=time.time(), requester=requester,
                                 via=peer.call, forced=forced)
        self.e.stat('nrr_requests')
        entry = peer.routes.get(node.call)
        self.e.check.on_request(uid, node.call, peer.call, entry.lt if entry is not None else 1,
                                auto=requester == 'AUTO')
        return uid, ''

    def _flex_request(self, node, requester: str, port_ok=None) -> tuple[int, str]:
        """TNN: best way is FlexNet -> FlexNet route test ('6' frame)."""
        _n, peer, quality = self.db.iscall(node.call, VC_FAR, port_ok)
        if peer is None or not quality or peer.typ != FLEXNET:
            return 0, f'No route to {node.call}'
        if port_ok is not None:
            # the '6' frame takes the best FlexNet way (route_query()): it must be allowed too
            _n, first, _q = self.db.iscall(node.call, VC | VC_FAR)
            if first is None or not port_ok(first.port_id):
                return 0, f'No route to {node.call}'
        self._uid = self._uid % 9999 + 1        # '%5u' with the 0x60 flag in its first digit
        uid = self._uid
        self.pending[uid] = dict(dest=node.call, alias=node.alias, started=time.time(), requester=requester,
                                 via=peer.call, flex=True)
        self.e.flex.start_route_test(uid, node.call)
        self.e.stat('flex_route_tests')
        return uid, ''

    def flex_answer(self, uid: int, path: str):
        """flex_route_reply() for us: '7' frame of our own route test."""
        req = self.pending.pop(uid, None)
        if req is None:
            return
        hops = [part for part in path.split(' ') if part]
        self._store(uid, req, 'ok', 'Route (VC): ' + path, hops)

    def _answer(self, uid: int, entries: list, ttl: int, origin: str = ''):
        """TNN nrr2usr(): our own request came back."""
        req = self.pending.pop(uid, None)
        if req is None:
            # H48F-CORE-6: unknown or timed out uid - no result (before: a green 'ok' row with destination '?')
            self.e.stat('nrr_dropped')
            return
        text, hops = codec.format_nrr(entries, ttl, self.e.node_call)
        status = answer_status(hops, (req or {}).get('dest', ''), origin)
        if status == 'not_reached':
            text += _not_reached(hops, (req or {}).get('dest', '?'))
        self._store(uid, req, status, 'Route (DG):' + text, hops)

    def _looped_back(self, uid: int, entries: list, ttl: int, dest: str):
        """NETROM-108: our own request reached us again on its way to `dest`: status 'not_reached', the hop that
        sent it back is marked (turn)."""
        self.e.stat('nrr_looped_back')
        req = self.pending.get(uid)
        if req is None or req.get('dest') != dest:
            # H48-NRR-1 (KOORDINATION): only a pending request of ours with this uid AND this destination is matched;
            # an old (timed out) or unknown one is dropped quietly and touches no pending check
            return
        del self.pending[uid]
        text, hops = codec.format_nrr(entries, ttl, self.e.node_call)
        self._store(uid, req, 'not_reached', 'Route (DG):' + text + _not_reached(hops, dest), hops)

    def second_tick(self):
        now = time.time()
        for uid, req in list(self.pending.items()):
            if now - req['started'] > self.timeout:
                del self.pending[uid]
                kind = 'VC' if req.get('flex') else 'DG'
                self._store(uid, req, 'timeout', f"Route ({kind}): {req['dest']} - no answer", [])

    def _store(self, uid, req, status, text, hops):
        self._seq += 1
        req = req or {}
        self.results.append(dict(
            seq=self._seq, uid=uid, status=status, text=text, hops=hops, dest=req.get('dest', '?'),
            alias=req.get('alias', ''), via=req.get('via', ''), forced=bool(req.get('forced')),
            flex=bool(req.get('flex')), requester=req.get('requester', ''),
            started=req.get('started', 0.0), finished=time.time(),
            # NETROM-108: a request that never reached its destination has no round trip time
            rtt=(time.time() - req['started']) if req.get('started') and status != 'not_reached' else 0.0,
        ))
        self.db.log_change('nrr', f"{req.get('dest', '?')}: {text}")
        self.e.check.nrr_result(self.results[-1])

    def get_results(self, after_seq: int = 0) -> list:
        return [dict(r) for r in self.results if r['seq'] > after_seq]
