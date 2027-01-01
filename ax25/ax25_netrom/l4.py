# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
NET/ROM transport layer (L4) – circuits, behaviour as TheNetNode-CB shows it on the air
(foreign_protocols_netrom.md §2, PoPT additions in netrom_popt_deviations.md 3.8–3.12).

Timers run in seconds like TNN (trasrv is called once per second, l4rest/l4tx
on every worker loop). All methods run in the routing worker thread except
`queue_user_data()` / `request_disconnect()` which only touch thread-safe deques.
"""
from __future__ import annotations
import random
import time
from collections import deque

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.codec import norm_call
from ax25.ax25_netrom.l2_queue import l2_progress, l2_queue, l2_unacked
from cfg.logger_config import logger
from core.routing.constants import (
    DG, L4_ACKDEL, L4_BSYDEL, L4_GRACE_GAP, L4_ALPHA1, L4_ALPHA2, L4_IRTT, L4_RETRY, L4_MAX_CIRCUITS,
    L4_MAX_TXQUEUE, L4_GONE_KEEP, L4_L2_WAIT_MAX, L4_L2_PROGRESS, L4_NODE_GONE,
)

# circuit states (TNN: L4SDSCED, L4SLKSUP, L4SIXFER, L4SDSCRQ)
DISCONNECTED = 0
LINK_SETUP = 1
CONNECTED = 2
DISC_REQUEST = 3
STATE_NAMES = {DISCONNECTED: 'Disc', LINK_SETUP: 'Setup', CONNECTED: 'Conn', DISC_REQUEST: 'DiscReq'}


class Circuit:
    def __init__(self, index: int):
        self.index = index
        self.my_id = 0
        self.part_idx = 0
        self.part_id = 0
        self.state = DISCONNECTED
        self.outgoing = False
        self.l3node = ''            # L3 partner node (frames go there)
        self.local_call = ''        # our side: node call or local station call (destca)
        self.user_call = ''         # upcall: user at the far end / our user
        self.origin_node = ''       # downca: node of the user
        self.uplink = ''            # upnod
        self.uplink_via = []        # upnodv
        self.window = 0
        self.session = None
        self.attach_pending = False  # PoPT: incoming, session built in the core thread (engine)
        self.created = time.time()
        self.tx_in = deque()        # user data from other threads
        self.disc_wanted = False
        self.downlink = ''          # external local (L/L+) station this circuit is converted to (destca)
        self.end_cause = ''         # PoPT route check: 'node_lost' = ended because the node vanished
        self.port_ok = None         # PoPT: port filter of the user's uplink port (Telnet link_ports)
        self.node_seen = False      # PoPT (R42): l3node was in the node table while this circuit lived
        self.node_gone_at = 0.0     # PoPT (R42): monotonic time l3node was first missed, 0 = present
        self.stats = dict(tx_frames=0, rx_frames=0, tx_bytes=0, rx_bytes=0, retries=0, naks=0, chokes=0)
        self.clear()

    def clear(self):
        """clrcir()"""
        self.txq: list[list] = []   # [data(bytes), more(bool), seq, time_left, tries]
        self.rx_os: dict[int, tuple] = {}   # out of sequence: seq -> (data, more)
        self.fragment = bytearray()
        self.vs = 0                 # next tx seq
        self.rxvs = 0               # oldest unacked
        self.vr = 0                 # next expected rx seq
        self.last_ack_nr = 0        # ll4txNR
        self.rs = 0                 # 0 ack, 1 nak pending, 2 nak sent
        self.tries = 0
        self.busy = False           # we are choked (L4FBUSY)
        self.peer_busy = False      # partner choked (L4FPBUSY)
        self.dsle = False           # disconnect when tx is empty (L4FDSLE)
        self.dimm = False           # immediate abort (L4FDIMM)
        self.acktim = 0
        self.traout = 0
        self.tranoa = 0
        self.srtt = L4_IRTT
        self.rtt = 0
        self.rttvs = 0
        self.last_peer = None       # PoPT (PRIO 64 A2): neighbour of the last INFO frame
        self.rx_peer = None         # PoPT (FT-F2, R42): neighbour the last frame of this circuit came from
        self.sent_via = {}          # PoPT (PRIO 64 A2): seq -> neighbour of the frame's first send
        self.grace_at = None        # monotonic time of the last retry grace
        self.l2_mark = {}           # PoPT (NR-F1 b): seq -> [neighbour, its L3 enqueue count after the frame,
                                    #   seconds waited, (NR-F5) tic10 it was first seen in the L2 window]
        self.l2_capped = set()      # PoPT (NR-F1): seqs that hit params l4_l2_wait: their repeats run T1 at once
        self.ack_mark = None        # PoPT (NR-F6): last INFOACK sent: (neighbour, its L3 enqueue count after
                                    #   the ack, N(R), choke)

    @property
    def numtx(self) -> int:
        return len(self.txq)

    @property
    def unacked(self) -> int:
        return (self.vs - self.rxvs) & 0x7F

    def snapshot(self) -> dict:
        return dict(
            index=self.index, my_id=self.my_id, part_idx=self.part_idx, part_id=self.part_id,
            state=STATE_NAMES.get(self.state, '?'), outgoing=self.outgoing, l3node=self.l3node,
            local_call=self.local_call, user_call=self.user_call, origin_node=self.origin_node,
            uplink=self.uplink, downlink=self.downlink, window=self.window, vs=self.vs, vr=self.vr, rxvs=self.rxvs,
            unacked=self.unacked, txq=self.numtx, rx_os=len(self.rx_os), busy=self.busy,
            peer_busy=self.peer_busy, srtt=self.srtt, timeout=self.tranoa, created=self.created,
            session=str(getattr(self.session, 'uid', '') or ''),
            # AX.25 connection linked with the session (node CLI uplink, L/L+ downlink, L2 bridge)
            link=str(getattr(getattr(self.session, 'LINK_Connection', None), 'uid', '') or ''),
            ch=int(getattr(self.session, 'ch_index', 0) or 0), stats=dict(self.stats),
        )


class NetRomL4:
    def __init__(self, engine):
        self.e = engine
        self.circuits = [Circuit(i) for i in range(L4_MAX_CIRCUITS)]
        self._rand = random.Random()
        # PoPT (NR-F2): ended circuits, (node, our index, our id) -> (partner index, partner id, until)
        self._gone: dict[tuple, tuple] = {}
        self._rr = 0                # PoPT (NR-F1): start of the fast_service round (circuits in turn)

    # ---- helpers -----------------------------------------------------
    @property
    def p(self) -> dict:
        return self.e.params

    def active(self) -> list[Circuit]:
        return [c for c in self.circuits if c.state != DISCONNECTED]

    def _start_srtt(self, cir: Circuit):
        """PoPT (NR-F1 c): start SRTT of a new circuit, params['l4_irtt'] (default L4_IRTT as TNN)."""
        try:
            cir.srtt = int(self.p.get('l4_irtt', L4_IRTT) or L4_IRTT)
        except (TypeError, ValueError):
            cir.srtt = L4_IRTT

    l2_queue = staticmethod(l2_queue)

    def _l2_full(self, cir: Circuit) -> bool:
        """PoPT (NR-F1 a, back pressure): the link to the next hop already holds params['l4_l2_queue']
        frames or more; new frames of the circuit wait in the L4 instead (TNN fills its L3 queue)."""
        limit = int(self.p.get('l4_l2_queue', 0) or 0)
        if limit <= 0:
            return False
        _node, peer, _q = self.e.db.iscall(cir.l3node, DG, cir.port_ok)
        return peer is not None and self.l2_queue(peer) >= limit

    def _waits_on_l2(self, cir: Circuit, seq: int) -> bool:
        """PoPT (NR-F1 b), once per second for an open frame: the frame may still wait in the L2 queue of the
        neighbour it went to. The queue is FIFO: the frame has left it once at least as many L3 frames went into
        it after this one as it holds now (peer.l3_enq counts them, netrom_l3/flexnet_l3).
        NR-F5 (R42): the count goes on through the L2 window (numbered I frames not yet acknowledged by L2): a frame
        there holds its T1 too, but only while the link's L2 made progress (or the frame entered the window) within
        L4_L2_PROGRESS s (on a slow link
        with REJ and repeats a frame needs minutes through the window; TNN ran T1 there and ended the circuit after
        L4_RETRY tries although L2 delivered). Without progress T1 runs this second, the mark stays. Once the frame
        left the window (acknowledged by L2), the mark is gone for good.
        Upper limit for queue and window together (review DEV-Plan-Protokoll): a link that keeps up but does not
        drain (RNR, a DAMA master that does not poll) holds a frame at most params l4_l2_wait (at least L4_RETRY x
        T1), then its T1 runs as in TNN."""
        mark = cir.l2_mark.get(seq)
        if mark is None:
            return False
        peer, count = mark[0], mark[1]
        behind = getattr(peer, 'l3_enq', 0) - count     # L3 frames queued after this one
        queued = self.l2_queue(peer)
        if behind < queued:
            waits = True                                # still in the L3 queue (NR-F1)
        elif behind < queued + l2_unacked(peer):        # in the L2 window, not acknowledged by L2 (NR-F5)
            tic = self.e.tic10()
            if len(mark) < 4:
                mark.append(tic)                        # entered the window now: counts as progress
            last = max(l2_progress(peer, tic), mark[3])
            if tic - last >= L4_L2_PROGRESS * 100:
                return False                            # L2 stands still: T1 runs, the mark stays
            waits = True
        else:
            waits = False
        if waits:
            mark[2] += 1
            if mark[2] <= max(self.p.get('l4_l2_wait', L4_L2_WAIT_MAX), L4_RETRY * self._t1(cir, 0)):
                return True
            cir.l2_capped.add(seq)
            logger.warning(f'NetRom L4: circuit {cir.index} frame {seq} waited {mark[2] - 1} s in the L2 queue '
                           f'to {getattr(peer, "call", "?")}, its timer runs now')
        del cir.l2_mark[seq]
        return False

    def _free(self) -> Circuit | None:
        for cir in self.circuits:
            if cir.state == DISCONNECTED and cir.session is None:
                return cir
        return None

    def _to_l3(self, l3node: str, transport: bytes, port_ok=None) -> bool:
        ok = self.e.l3.send_l4(l3node, transport, port_ok)
        if not ok:
            self.e.stat('l4_no_route')
        return ok

    def _new_state(self, cir: Circuit, state: int):
        if state != cir.state:
            self.e.db.log_change('l4', f'cir {cir.index:02x}/{cir.my_id:02x} {cir.user_call}<>{cir.l3node}: '
                                       f'{STATE_NAMES.get(cir.state)} -> {STATE_NAMES.get(state)}')
        cir.state = state

    def _t1(self, cir: Circuit, tries: int) -> int:
        """l4setT1"""
        value = (cir.srtt // 100 + 1) * self.p['l4_retrans'] * (2 if tries > 1 else 1)
        return max(30, value)

    def _t3(self, cir: Circuit, busy=False):
        """l4setT3"""
        if busy:
            cir.traout = L4_BSYDEL
        else:
            cir.traout = max(30, (cir.srtt // 100 + 1) * self.p['l4_bsytim'])

    def _t2(self, cir: Circuit):
        """l4setT2"""
        frack = max(10, (cir.srtt // 100 + 1) * self.p['l4_acktim'])
        if cir.acktim > frack:
            cir.acktim = frack

    def _rtt(self, cir: Circuit, what: str):
        if what == 'start':
            cir.rtt = 1
            cir.rttvs = cir.vs
            return
        if what == 'stop':
            rtt, srtt = cir.rtt, cir.srtt
            if rtt > srtt:
                srtt = (L4_ALPHA1 * srtt + rtt * 100) // (L4_ALPHA1 + 1)
            else:
                srtt = (L4_ALPHA2 * srtt + rtt * 100) // (L4_ALPHA2 + 1)
            cir.srtt = max(L4_IRTT // 10, min(L4_IRTT * 10, srtt))
        cir.rtt = 0
        cir.rttvs = 0

    # ---- frame builders --------------------------------------------------
    def _ack_flags(self, cir: Circuit) -> tuple[bool, bool]:
        """ackhdr(): choke when busy, NAK once."""
        cir.last_ack_nr = cir.vr & 0xFF
        cir.acktim = 0
        if cir.busy:
            return True, False
        if cir.rs == 1:
            cir.rs = 2
            return False, True
        return False, False

    def _sconrq(self, cir: Circuit):
        data = bytearray(codec.l4_header(cir.index, cir.my_id, 0, 0, codec.OP_CONNECT_REQUEST))
        data.append(self.p['t_window'] & 0x7F)
        data += codec.encode_ax25call(cir.user_call)
        data += codec.encode_ax25call(self.e.node_call)
        data += codec.encode_ax25call(cir.uplink or self.e.node_call)
        for call in cir.uplink_via:
            data += codec.encode_ax25call(call)
        data.append(0)
        self._to_l3(cir.l3node, bytes(data), port_ok=cir.port_ok)
        self._t3(cir)

    def _sdisrq(self, cir: Circuit):
        self._to_l3(cir.l3node, codec.l4_header(cir.part_idx, cir.part_id, 0, 0, codec.OP_DISCONNECT_REQUEST),
                    port_ok=cir.port_ok)
        self._t3(cir)

    def _sndack(self, cir: Circuit):
        choke, nak = self._ack_flags(cir)
        nr = cir.vr & 0xFF
        if not nak and self._ack_queued(cir, nr, choke):
            self.e.stat('l4_ack_held')
            return
        opcode = codec.encode_opcode(codec.OP_INFO_ACK, choke=choke, nak=nak)
        if self._to_l3(cir.l3node, codec.l4_header(cir.part_idx, cir.part_id, 0, nr, opcode), port_ok=cir.port_ok):
            peer = getattr(self.e.l3, 'last_l4_peer', None)
            cir.ack_mark = None if peer is None else (peer, getattr(peer, 'l3_enq', 0), nr, choke)

    def _ack_queued(self, cir: Circuit, nr: int, choke: bool) -> bool:
        """PoPT (NR-F6, R42, not in TNN): the last INFOACK of this circuit with the same N(R) and choke flag
        still waits unnumbered in the L2 queue of its neighbour (FIFO count as in NR-F1: fewer L3 frames went
        into the queue after it than it holds now). A second one would say the same and only lengthen the queue:
        on a slow link every repeat of the partner caused one more INFOACK, they piled up for minutes in front of
        the newer ones and the partner's T1 ran out for frames that had long arrived. A new N(R), another choke
        flag or a NAK always goes out. Only over the same neighbour (review DEV-Plan-Protokoll): after a change of
        the route the new ack goes out on the new way."""
        mark = cir.ack_mark
        if mark is None or mark[2] != nr or mark[3] != choke:
            return False
        _node, peer, _q = self.e.db.iscall(cir.l3node, DG, cir.port_ok)
        if peer is not mark[0]:
            return False
        return getattr(peer, 'l3_enq', 0) - mark[1] < self.l2_queue(peer)

    def _sndfrm(self, cir: Circuit, item: list):
        """sndfrm(): item = [data, more, seq, time_left, tries]"""
        data, more, seq = item[0], item[1], item[2]
        choke, nak = self._ack_flags(cir)
        opcode = codec.encode_opcode(codec.OP_INFO, choke=choke, nak=nak, more=more)
        transport = codec.l4_header(cir.part_idx, cir.part_id, seq & 0xFF, cir.vr & 0xFF, opcode) + data
        if self._to_l3(cir.l3node, transport, port_ok=cir.port_ok):
            cir.last_peer = getattr(self.e.l3, 'last_l4_peer', None)
            if not item[4]:
                cir.sent_via[seq & 0xFF] = cir.last_peer
            if cir.last_peer is not None and (seq & 0xFF) not in cir.l2_capped:
                cir.l2_mark[seq & 0xFF] = [cir.last_peer, getattr(cir.last_peer, 'l3_enq', 0), 0]
        item[3] = self._t1(cir, item[4])
        cir.stats['tx_frames'] += 1
        cir.stats['tx_bytes'] += len(data)

    def _retry_grace(self, cir: Circuit):
        """PoPT (PRIO 64 A2, not in TNN), once per second for a connected circuit with open frames: the best
        neighbour to the circuit's node is no longer the one its frames went to (the old way failed or a
        better one came up). Give the circuit a fresh start on the new way: retry counters of the open frames
        to 0, they go out again at the next second, the running RTT measurement is dropped (it measured the
        old way). Only when a frame was already repeated, at most once per L4_GRACE_GAP and circuit, so a
        flapping route cannot keep a dead circuit alive (TNN would end it after L4_RETRY tries)."""
        open_frames = cir.txq[:cir.unacked]
        repeated = [entry for entry in open_frames if entry[4]]
        if not repeated:
            return
        _node, peer, quality = self.e.db.iscall(cir.l3node, DG, cir.port_ok)
        if peer is None or not quality:
            return
        # the way of a frame is the one of its first send: a repeat may already have gone the new way
        # (the route changed before the first repeat), its tries still count from the old one
        olds = [cir.sent_via.get(entry[2] & 0xFF, cir.last_peer) for entry in repeated]
        old = next((p for p in olds if p is not None and p is not peer), None)
        if old is None:
            return
        now = time.monotonic()
        if cir.grace_at is not None and now - cir.grace_at < L4_GRACE_GAP:
            return
        cir.grace_at = now
        cir.last_peer = peer
        cir.sent_via = {entry[2] & 0xFF: peer for entry in open_frames}
        for entry in open_frames:
            entry[3] = 1
            entry[4] = 0
        self._rtt(cir, 'clear')
        self.e.db.log_change('l4', f'cir {cir.index:02x}/{cir.my_id:02x} {cir.user_call}<>{cir.l3node}: '
                                   f'route {old.call}>{peer.call}, retries reset')

    # ---- user API (thread safe parts) -------------------------------------
    @staticmethod
    def queue_user_data(cir: Circuit, data: bytes) -> bool:
        if cir is None or cir.state not in (LINK_SETUP, CONNECTED) or cir.disc_wanted:
            return False
        cir.tx_in.append(bytes(data))
        return True

    @staticmethod
    def request_disconnect(cir: Circuit):
        if cir is not None:
            cir.disc_wanted = True

    # ---- connect (worker thread) -------------------------------------------
    def connect(self, session, dest_node: str, user_call: str, uplink: str = '', uplink_via=None,
                port_ok=None) -> Circuit | None:
        """newcir(). port_ok (PoPT): port filter of the user's uplink port, kept for every frame."""
        node, best, _q = self.e.db.iscall(dest_node, port_ok=port_ok)
        if node is None or best is None:
            return None
        cir = self._free()
        if cir is None:
            return None
        cir.clear()
        self._start_srtt(cir)
        cir.session = session
        cir.outgoing = True
        cir.created = time.time()
        cir.l3node = node.call
        cir.node_seen = True        # R42 (3.12): the node is in the table (iscall found it)
        cir.local_call = self.e.node_call
        cir.user_call = norm_call(user_call)
        cir.origin_node = self.e.node_call
        cir.uplink = norm_call(uplink) or self.e.node_call
        cir.uplink_via = [norm_call(c) for c in (uplink_via or [])][:8]
        cir.my_id = self._rand.randrange(256)
        cir.window = self.p['t_window']
        cir.disc_wanted = False
        cir.port_ok = port_ok
        cir.tx_in.clear()
        self._new_state(cir, LINK_SETUP)
        self._sconrq(cir)
        return cir

    # ---- RX (l4rx) -----------------------------------------------------------
    def rx_frame(self, peer, origin: str, dest: str, payload: bytes):
        if len(payload) < 20:
            return
        idx, cid, b2, b3, opbyte = payload[15], payload[16], payload[17], payload[18], payload[19]
        opcode = opbyte & codec.OP_MASK
        choke = bool(opbyte & codec.FLAG_CHOKE)
        data = payload[20:]
        if opcode == codec.OP_CONNECT_REQUEST:
            self._rx_conreq(origin, dest, idx, cid, data, peer=peer)
            return
        cir = None
        if idx < len(self.circuits):
            cand = self.circuits[idx]
            if cand.state != DISCONNECTED and cand.my_id == cid:
                cir = cand
        if cir is None:
            if not choke and opcode in (codec.OP_INFO, codec.OP_INFO_ACK):
                # unknown circuit: tell the partner it is gone. NR-F2, deviation from TNN: TNN answers to index/id
                # b2/b3, which in INFO/INFOACK are the sequence numbers, so its DISREQ never reaches the partner's
                # circuit (or hits a foreign one). PoPT answers only for a circuit it ended lately, to the partner
                # address it kept; otherwise it sends nothing.
                partner = self._gone_partner(origin, idx, cid)
                if partner is not None:
                    self._to_l3(origin, codec.l4_header(partner[0], partner[1], 0, 0, codec.OP_DISCONNECT_REQUEST))
            return
        cir.rx_peer = peer
        if opcode == codec.OP_CONNECT_ACK:
            if cir.state == LINK_SETUP:
                if not choke and data:
                    # CORE-340 (foreign_protocols_netrom.md 2): the smaller window of both sides, 7 bits as in the
                    # CONREQ; 0 is no window (the circuit could neither send nor end, it hung until the no-activity
                    # timeout): 1. Before: the byte as it came (20 or 200 open frames, 0 = hang)
                    cir.window = max(1, min(data[0] & 0x7F, self.p['t_window']))
                    cir.part_id = b3
                    cir.part_idx = b2
                    sess, outgoing, l3node = cir.session, cir.outgoing, origin
                    keep = (cir.user_call, cir.uplink, cir.uplink_via, cir.local_call, cir.origin_node)
                    cir.clear()
                    self._start_srtt(cir)
                    cir.user_call, cir.uplink, cir.uplink_via, cir.local_call, cir.origin_node = keep
                    cir.session, cir.outgoing, cir.l3node = sess, outgoing, l3node
                    cir.tranoa = self.p['timeout']
                    self._new_state(cir, CONNECTED)
                    self.e.l4_event(cir, 'connected')
                else:
                    self._end(cir, 'busy')
            return
        if opcode == codec.OP_DISCONNECT_REQUEST:
            self._to_l3(cir.l3node, codec.l4_header(cir.part_idx, cir.part_id, 0, 0, codec.OP_DISCONNECT_ACK),
                        port_ok=cir.port_ok)
            self._end(cir, 'disc')
            return
        if opcode == codec.OP_DISCONNECT_ACK:
            if cir.state == DISC_REQUEST:
                self._end(cir, 'disc')
            return
        if opcode == codec.OP_INFO:
            if cir.state != CONNECTED:
                return
            self._chksts(cir, b3, opbyte)
            offset = (b2 - cir.vr) & 0x7F
            more = bool(opbyte & codec.FLAG_MORE)
            if offset < cir.window and not cir.busy:
                if offset == 0:
                    self._takfrm(cir, data, more)
                    while 0 in self._shift_os(cir):
                        item = cir.rx_os.pop(0)
                        self._takfrm(cir, item[0], item[1])
                    cir.rs = 0
                    cir.acktim = L4_ACKDEL
                else:
                    if offset not in cir.rx_os:
                        cir.rx_os[offset] = (data, more)
                    if cir.rs == 0:
                        cir.rs = 1
                        cir.acktim = L4_ACKDEL
                        cir.stats['naks'] += 1
            else:
                cir.acktim = L4_ACKDEL
            return
        if opcode == codec.OP_INFO_ACK:
            if cir.state == CONNECTED:
                self._chksts(cir, b3, opbyte)
            return
        if opcode == codec.OP_PID_CHANGE:
            return  # PID is not used for user sessions (L4 always PID F0)

    @staticmethod
    def _shift_os(cir: Circuit) -> dict:
        """After one frame was taken, out-of-sequence offsets move down by one."""
        if cir.rx_os:
            cir.rx_os = {k - 1: v for k, v in cir.rx_os.items() if k - 1 >= 0}
        return cir.rx_os

    def _rx_conreq(self, origin: str, dest: str, idx: int, cid: int, data: bytes, peer=None):
        if len(data) < 15:
            return
        window = data[0] & 0x7F
        user_call, _ = codec.decode_ax25call(data[1:8])
        org_node, _ = codec.decode_ax25call(data[8:15])
        if window == 0 or user_call == 'INVALID' or org_node == 'INVALID':
            return
        uplink, via = org_node, []
        rest = data[15:]
        if len(rest) >= 7:
            call, _ = codec.decode_ax25call(rest[:7])
            if call != 'INVALID':
                uplink = call
                pos = 7
                while pos + 7 <= len(rest) and len(via) < 8:
                    call, _ = codec.decode_ax25call(rest[pos:pos + 7])
                    if call == 'INVALID':
                        break
                    via.append(call)
                    pos += 7
        # duplicate CONREQ ?
        for cir in self.circuits:
            if (cir.state != DISCONNECTED and cir.part_idx == idx and cir.part_id == cid
                    and cir.user_call == user_call and cir.origin_node == org_node):
                if cir.downlink and cir.state == LINK_SETUP:
                    return          # TNN CONL3LOCAL: repeated CONREQ while the downlink is set up
                self._send_conack(cir)
                return
        cir = self._free()
        target = None if self.e.is_local_station(dest) else self.e.downlink_route(dest)
        local_call = dest if self.e.is_local_station(dest) else self.e.node_call
        accept = (cir is not None and codec.is_valid_call(user_call)
                  and self.e.accept_l4(local_call, user_call, port_id=getattr(peer, 'port_id', None), station=dest))
        if not accept:
            refuse = codec.l4_header(idx, cid, 0, 0, codec.encode_opcode(codec.OP_CONNECT_ACK, choke=True))
            self._to_l3(origin, refuse)
            return
        cir.clear()
        self._start_srtt(cir)
        cir.outgoing = False
        cir.port_ok = None          # incoming circuit: no uplink port filter
        cir.created = time.time()
        cir.user_call, cir.origin_node, cir.uplink, cir.uplink_via = user_call, org_node, uplink, via
        cir.part_idx, cir.part_id = idx, cid
        cir.my_id = self._rand.randrange(256)
        cir.l3node = origin
        cir.node_seen = self._node_known(origin)
        cir.rx_peer = peer
        cir.local_call = local_call
        cir.window = min(window, self.p['t_window'])
        cir.tranoa = self.p['timeout']
        cir.disc_wanted = False
        cir.tx_in.clear()
        cir.downlink = ''
        if target is not None:
            # TNN CONL3LOCAL: no CONACK yet, first set up the AX.25 link to the local station
            # (or to the FlexNet destination via the FlexNet neighbour)
            cir.downlink = target['call']
            self._new_state(cir, LINK_SETUP)
            self.e.l4_event(cir, 'downlink')
            return
        self._send_conack(cir)
        self._new_state(cir, CONNECTED)
        self.e.l4_event(cir, 'incoming')

    def downlink_result(self, cir: Circuit, ok: bool):
        """AX.25 link to the local station is up (CONACK) or failed (refuse / end)."""
        if not cir.downlink:
            return
        if cir.state == LINK_SETUP:
            if ok:
                self._send_conack(cir)
                self._new_state(cir, CONNECTED)
            else:
                refuse = codec.l4_header(cir.part_idx, cir.part_id, 0, 0,
                                         codec.encode_opcode(codec.OP_CONNECT_ACK, choke=True))
                self._to_l3(cir.l3node, refuse, port_ok=cir.port_ok)
                self._end(cir, 'busy')
        elif cir.state == CONNECTED and not ok:
            self.request_disconnect(cir)

    def _send_conack(self, cir: Circuit):
        transport = codec.l4_header(cir.part_idx, cir.part_id, cir.index, cir.my_id, codec.OP_CONNECT_ACK)
        self._to_l3(cir.l3node, transport + bytes([cir.window & 0xFF]), port_ok=cir.port_ok)

    def _chksts(self, cir: Circuit, nr: int, opbyte: int):
        fropen = cir.unacked
        if fropen:
            frofs = (nr - cir.rxvs) & 0x7F
            if frofs and frofs <= fropen:
                while frofs:
                    frofs -= 1
                    if cir.txq:
                        cir.txq.pop(0)
                    if (cir.rxvs & 0xFF) == (cir.rttvs & 0xFF) and cir.rtt:
                        self._rtt(cir, 'stop')
                    cir.rxvs = (cir.rxvs + 1) & 0xFF
        if not opbyte & codec.FLAG_CHOKE:
            cir.peer_busy = False
            cir.traout = 0
            if opbyte & codec.FLAG_NAK and cir.vs != cir.rxvs and cir.txq:
                if (cir.rttvs & 0xFF) == (cir.rxvs & 0xFF):
                    self._rtt(cir, 'clear')
                cir.stats['retries'] += 1
                self._sndfrm(cir, cir.txq[0])
        else:
            if not cir.peer_busy:
                cir.stats['chokes'] += 1
            cir.peer_busy = True
            cir.vs = cir.rxvs
            self._t3(cir, busy=True)

    def _takfrm(self, cir: Circuit, data: bytes, more: bool):
        """Reassemble fragments and deliver to the session."""
        if not cir.dsle:
            cir.fragment += data
            if not more:
                payload, cir.fragment = bytes(cir.fragment), bytearray()
                if payload:
                    cir.stats['rx_bytes'] += len(payload)
                    self.e.l4_deliver(cir, payload)
            elif len(cir.fragment) > 65536:
                cir.fragment = bytearray()
        cir.stats['rx_frames'] += 1
        cir.vr = (cir.vr + 1) & 0xFF
        cir.tranoa = self.p['timeout']
        self._t2(cir)

    # ---- disconnect ------------------------------------------------------------
    def _endcir(self, cir: Circuit):
        """endcir(): send DISREQ and wait for DISACK"""
        cir.clear()
        cir.tries = 0
        self._sdisrq(cir)
        self._new_state(cir, DISC_REQUEST)

    def _remember_gone(self, cir: Circuit):
        """PoPT (NR-F2): keep the partner's circuit address of an ended circuit for L4_GONE_KEEP s, so a late
        INFO/INFOACK of the partner can be answered with a DISREQ that reaches its circuit."""
        if cir.state not in (CONNECTED, DISC_REQUEST):
            return              # no partner address yet (set-up) or already gone
        now = time.monotonic()
        if len(self._gone) >= L4_MAX_CIRCUITS:
            self._gone = {k: v for k, v in self._gone.items() if v[2] > now}
        while len(self._gone) >= 4 * L4_MAX_CIRCUITS:   # full: drop the oldest, late frames come for the newest
            del self._gone[next(iter(self._gone))]
        key = (cir.l3node, cir.index, cir.my_id)
        self._gone.pop(key, None)                       # re-insert at the end (insertion order = age)
        self._gone[key] = (cir.part_idx, cir.part_id, now + L4_GONE_KEEP)

    def _gone_partner(self, node: str, idx: int, cid: int):
        """(partner index, partner id) of a recently ended circuit, else None."""
        entry = self._gone.get((node, idx, cid))
        if entry is None:
            return None
        if entry[2] <= time.monotonic():
            del self._gone[(node, idx, cid)]
            return None
        return entry[0], entry[1]

    def _detach(self, cir: Circuit):
        """Circuit is gone: free it, return the session it belonged to (not told yet)."""
        self._remember_gone(cir)
        self._new_state(cir, DISCONNECTED)
        cir.clear()
        cir.port_ok = None
        cir.attach_pending = False
        cir.node_seen = False
        cir.node_gone_at = 0.0
        cir.tx_in.clear()
        session, cir.session = cir.session, None
        return session

    def _give_up(self, cir: Circuit):
        """ K2 (interop R82, Xnet): an INFO unanswered after L4_RETRY tries ends the circuit. Before, it ended without
        a word, and the partner kept its circuit (Xnet: sessions 'con' via us) until it sent something itself. Now
        one DISREQ goes to the partner's circuit first, without waiting for its DISACK (the way may be dead) """
        try:
            self._sdisrq(cir)
        except Exception as ex:     # noqa: BLE001  the circuit ends in any case
            logger.warning(f'NetRom L4: circuit {cir.index} DISREQ after the last retry failed: {ex}')
        self.e.stat('l4_fail_disreq')
        self._end(cir, 'failure')

    def _end(self, cir: Circuit, reason: str):
        """l4nsta(): circuit is gone, report to the session."""
        session = self._detach(cir)
        self.e.l4_event(cir, reason, session=session)

    def abort(self, cir: Circuit):
        """PoPT shutdown (engine.l4_shutdown_force): end the circuit here and now. The other node
        gets one DISREQ without waiting for its DISACK (like a hard DISC on L2).
        Caller holds db.lock. The session is NOT told here: it is returned, and the caller calls
        session.on_netrom_disconnect('aborted') after releasing the lock (review R21c/R22a).
        'aborted' is no route check signal, so nothing else is skipped. None: nobody to tell."""
        if cir.state == DISCONNECTED:
            return None
        if cir.state in (CONNECTED, DISC_REQUEST):
            try:
                self._sdisrq(cir)
            except Exception as ex:
                logger.warning(f'NetRom L4: circuit {cir.index} DISREQ at shutdown failed: {ex}')
        cir.end_cause = 'shutdown'
        return self._detach(cir)

    def node_lost(self, call: str):
        """l3tol4(): destination node removed from the node table. PoPT (R42): with params l4_node_gone set,
        node_gone_service() ends them after that term instead (every cause of the removal alike)."""
        if self._node_gone_term():
            return
        for cir in self.active():
            if cir.l3node == call:
                cir.end_cause = 'node_lost'     # route check: no new failure signal
                self._end(cir, 'failure')

    def _node_gone_term(self) -> int:
        try:
            return int(self.p.get('l4_node_gone', L4_NODE_GONE))
        except (TypeError, ValueError, AttributeError):
            return L4_NODE_GONE     # foreign or broken params: the factory value

    def _node_known(self, call: str) -> bool:
        """R42 (3.12): call is in the node table now (foreign engines without db.nodes: no)."""
        return call in (getattr(getattr(self.e, 'db', None), 'nodes', None) or ())

    def node_gone_service(self):
        """PoPT (R42, doc/protokolle 3.12), once per second: a circuit whose node left the node table (link loss,
        negative INP update, obsolescence, deleted by the sysop) ends after params l4_node_gone s unless the node
        came back (over any neighbour). DiscReq ends at once (nothing left to deliver). Nothing is sent: there is
        no route; the ended circuit is kept for the late-frame DISREQ (3.9). 0 = off (node_lost as before)."""
        term = self._node_gone_term()
        nodes = getattr(getattr(self.e, 'db', None), 'nodes', None)
        if not term or nodes is None:
            return
        now = time.monotonic()
        ended = {}
        for cir in self.active():
            if cir.l3node in nodes:
                cir.node_seen = True
                cir.node_gone_at = 0.0
                continue
            if not cir.node_seen:
                continue            # never known here (e.g. CONREQ of a node not in our table): L4 as before
            if cir.state == DISC_REQUEST:
                cir.end_cause = 'node_lost'     # route check: no new failure signal
                self._end(cir, 'disc')
                continue
            if not cir.node_gone_at:
                cir.node_gone_at = now
                continue
            if now - cir.node_gone_at >= term:
                cir.end_cause = 'node_lost'
                ended[cir.l3node] = ended.get(cir.l3node, 0) + 1
                self.e.stat('l4_node_gone')
                self._end(cir, 'node_gone')
        for node, count in ended.items():
            logger.info(f'Routing: {node} gone for {term} s, {count} circuit(s) ended')

    # ---- periodic --------------------------------------------------------------
    def fast_service(self):
        """l4rest() + l4tx(): every worker loop. PoPT (NR-F1, review DEV-Plan-Protokoll): the start of the round
        moves on each time, so with the L2 back pressure the circuits on one link get the free places in turn."""
        circuits = self.active()
        if circuits:
            self._rr = (getattr(self, '_rr', 0) + 1) % len(circuits)
            circuits = circuits[self._rr:] + circuits[:self._rr]
        for cir in circuits:
            self._pull_user_data(cir)
            if cir.disc_wanted and cir.state in (LINK_SETUP, CONNECTED):
                cir.disc_wanted = False
                if cir.state == LINK_SETUP:
                    self._end(cir, 'aborted')
                    continue
                cir.rx_os.clear()
                cir.fragment = bytearray()
                cir.dsle = True
            if cir.dimm:
                self._end(cir, 'aborted')
                continue
            if cir.state != CONNECTED:
                continue
            if cir.dsle and not cir.txq:
                self._endcir(cir)
                continue
            rx_unack = ((cir.vr | 0x100) - cir.last_ack_nr) & 0x7F
            if not cir.busy and cir.acktim > 1 and rx_unack >= cir.window // 2:
                self._sndack(cir)
            self._l4tx(cir)

    def _pull_user_data(self, cir: Circuit):
        while cir.tx_in:
            try:
                data = cir.tx_in.popleft()
            except IndexError:
                break
            for chunk, more in codec.split_info(data):
                cir.txq.append([chunk, more, 0, 0, 0])
            if len(cir.txq) >= L4_MAX_TXQUEUE:
                cir.dimm = True
            cir.tranoa = self.p['timeout']

    def _l4tx(self, cir: Circuit):
        if cir.peer_busy:
            return
        unack = cir.unacked
        sent = False
        while unack < len(cir.txq) and unack < cir.window:
            if self._l2_full(cir):
                break               # NR-F1 (a): the link does not take them yet, the T1 would run idle
            item = cir.txq[unack]
            item[2] = cir.vs & 0xFF
            item[4] = 0
            self._sndfrm(cir, item)
            cir.vs = (cir.vs + 1) & 0xFF
            unack += 1
            sent = True
        if sent and not cir.rtt:
            cir.rtt = 1
            cir.rttvs = (cir.vs - 1) & 0xFF

    def second_tick(self):
        """trasrv(): once per second."""
        for cir in self.active():
            if cir.rtt:
                cir.rtt += 1
            if cir.traout:
                cir.traout -= 1
                if cir.traout == 0:
                    if cir.state == CONNECTED:
                        cir.peer_busy = False
                    else:
                        cir.tries += 1
                        if cir.tries < L4_RETRY:
                            if cir.state == LINK_SETUP:
                                self._sconrq(cir)
                            else:
                                self._sdisrq(cir)
                        else:
                            self._end(cir, 'failure')
                            continue
            elif cir.state == CONNECTED and cir.unacked:
                self._retry_grace(cir)
                # NR-F1 (b): the T1 of a frame still waiting in the L2 queue does not run - it is not sent
                # yet, a repeat would only queue up behind it (TNN starts T1 when handing it to L3). It is set
                # anew each second from the current SRTT, so it starts in full when the frame leaves the queue.
                open_seqs = {entry[2] & 0xFF for entry in cir.txq[:cir.unacked]}
                for seq in [s for s in cir.l2_mark if s not in open_seqs]:
                    del cir.l2_mark[seq]            # acknowledged
                cir.l2_capped &= open_seqs
                for item in cir.txq[:cir.unacked]:
                    if self._waits_on_l2(cir, item[2] & 0xFF):
                        item[3] = self._t1(cir, item[4])
                        continue
                    item[3] -= 1
                    if item[3] <= 0:
                        item[4] += 1
                        if item[4] < L4_RETRY:
                            if (cir.rttvs & 0xFF) == item[2]:
                                self._rtt(cir, 'clear')
                            cir.stats['retries'] += 1
                            self._sndfrm(cir, item)
                        else:
                            self._give_up(cir)
                            break
                if cir.state != CONNECTED:
                    continue
            if cir.state == CONNECTED:
                if cir.acktim:
                    cir.acktim -= 1
                    if cir.acktim == 0:
                        self._sndack(cir)
                if cir.tranoa:
                    cir.tranoa -= 1
                    if cir.tranoa == 0:
                        logger.info(f'NetRom L4: circuit {cir.index} no-activity timeout')
                        self._endcir(cir)
