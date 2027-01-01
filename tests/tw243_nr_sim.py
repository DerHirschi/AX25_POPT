"""
TW-243 (DEV-Testwache, R83): small harness for the blind NET/ROM L4 tests (tests/test_tw243_nr_*.py).

Built on the synchronous routing simulation of tests/test_routing_sim.py (fake L2 interlinks, no core, no threads).
What it adds: any number of nodes and links, taps on a link direction (look at, drop, change, hold or double the
L3 frames that leave one node towards a neighbour) and injection of hand made L4 frames.

Expectations of the tests come from the NET/ROM L4 protocol (NET/ROM transport layer as described by Software 2000
and used by TNN) and doc/protokolle/foreign_protocols_netrom.md section 2, not from the code.
"""
import unittest

from ax25.ax25_netrom import codec
from core.routing.constants import INP
from tests import test_routing_sim as S

USER = 'MD5USR'
L4_HDR = 20                 # 15 byte L3 header + 5 byte L4 header


def parse(payload):
    """L3+L4 fields of a NET/ROM frame, None for RIF/NODES/L3RTT/short frames."""
    payload = bytes(payload)
    if len(payload) < L4_HDR or payload[0] == codec.NODES_SIGNATURE:
        return None
    l3 = codec.parse_l3(payload)
    if l3 is None or l3['destination'] == 'L3RTT':
        return None                                     # link measurement, no circuit
    op = payload[19]
    return dict(origin=l3['origin'], dest=l3['destination'], idx=payload[15], cid=payload[16],
                b2=payload[17], b3=payload[18], op=op & codec.OP_MASK, choke=bool(op & codec.FLAG_CHOKE),
                nak=bool(op & codec.FLAG_NAK), more=bool(op & codec.FLAG_MORE), info=payload[20:])


def with_flags(payload, choke=None, nak=None):
    data = bytearray(payload)
    if choke is not None:
        data[19] = (data[19] | codec.FLAG_CHOKE) if choke else (data[19] & ~codec.FLAG_CHOKE & 0xFF)
    if nak is not None:
        data[19] = (data[19] | codec.FLAG_NAK) if nak else (data[19] & ~codec.FLAG_NAK & 0xFF)
    return bytes(data)


class NetSim(unittest.TestCase):
    """NODES: calls in order; LINKS: pairs of calls (all INP). Node 0 is 'a', 1 'b', ..."""
    NODES = ('MD1NDA', 'MD2NDB', 'MD3NDC')
    LINKS = (('MD1NDA', 'MD2NDB'), ('MD2NDB', 'MD3NDC'))
    LEARN = 15

    def setUp(self):
        S.WIRE.clear()
        S.ENGINES.clear()
        neigh = {c: [] for c in self.NODES}
        for x, y in self.LINKS:
            neigh[x].append((y, INP))
            neigh[y].append((x, INP))
        self.eng = {}
        for n, call in enumerate(self.NODES):
            eng = S.make_engine(call, 'ND' + call[-1], neigh[call])
            eng._sim_t = 0
            eng.tic10 = (lambda e: (lambda: e._sim_t))(eng)
            self.eng[call] = eng
            S.ENGINES[call] = eng
            setattr(self, 'abcdefgh'[n], eng)
        self.all = tuple(self.eng[c] for c in self.NODES)
        self.conns = {}
        for x, y in self.LINKS:
            cx, cy = S.link(self.eng[x], self.eng[y])
            self.conns[(x, y)] = cx
            self.conns[(y, x)] = cy
        self.dead = set()
        self.log = []               # (src, dst, parsed) of every L4 frame that left a node
        for (src, dst), conn in self.conns.items():
            self._wrap(src, dst, conn)
        self.taps = {}
        S.pump()
        if self.LEARN:
            self.advance(self.LEARN)

    def tearDown(self):
        S.WIRE.clear()
        S.ENGINES.clear()

    # ---- wire ---------------------------------------------------------------------------------------
    def _wrap(self, src, dst, conn):
        orig = conn.send_l3_frame

        def send(payload, pid=0xCF):
            if (src, dst) in self.dead:
                return True                                     # link gone: frames vanish
            payload = bytes(payload)
            fr = parse(payload) if pid == 0xCF else None
            if fr is not None:
                self.log.append((src, dst, fr))
            tap = self.taps.get((src, dst))
            out = [payload] if tap is None or fr is None else tap(payload, fr)
            for item in out or ():
                orig(item, pid)
            return True
        conn.send_l3_frame = send

    def tap(self, src, dst, fn):
        """fn(payload, parsed) -> list of payloads to send instead (empty list drops). None removes the tap."""
        if fn is None:
            self.taps.pop((src, dst), None)
        else:
            self.taps[(src, dst)] = fn

    def inject(self, to, frm, payload):
        """hand a frame to node `to` as if neighbour `frm` sent it"""
        conn = self.eng[to].db.find_peer(frm).conn
        S.WIRE.append((self.eng[to], conn, 0xCF, bytes(payload)))
        S.pump()

    def kill_link(self, x, y):
        self.dead.add((x, y))
        self.dead.add((y, x))
        self.eng[x]._handle(('link_down', self.conns[(x, y)]))
        self.eng[y]._handle(('link_down', self.conns[(y, x)]))
        S.pump()

    # ---- time ---------------------------------------------------------------------------------------
    def advance(self, seconds, each=None):
        for sec in range(seconds):
            for eng in self.all:
                eng._sim_t += 100
            S.run_seconds(self.all, 1)
            for eng in self.all:
                eng.dispatch_sessions()
            if sec % 10 == 9:
                for eng in self.all:
                    for peer in eng.db.peers:
                        eng.l3.brosrv10(peer)
                S.pump()
            if sec % 60 == 59:
                for eng in self.all:
                    eng.l3.broadcast_bake()
                    eng.l3.obs_tick()
                S.pump()
            if each is not None and each(sec):
                return sec
        return None

    # ---- L4 helpers -------------------------------------------------------------------------------
    def connect(self, src, dst, user=USER, steps=3):
        session = S.FakeSession()
        cir = src.l4.connect(session, dst.node_call, user)
        self.assertIsNotNone(cir, 'no route for the connect')
        S.pump()
        self.advance(steps)
        return session, cir

    def remote(self, node, index=-1):
        return node.sessions[index]

    def far_circuit(self, node):
        act = node.l4.active()
        self.assertTrue(act, 'no circuit at the far end')
        return act[-1]

    def infos(self, src=None, dst=None, idx=None):
        return [fr for s, d, fr in self.log
                if fr['op'] == codec.OP_INFO and (src is None or s == src) and (dst is None or d == dst)
                and (idx is None or fr['idx'] == idx)]

    def frame_to(self, sender, receiver, cir_idx, cir_id, b2, b3, op, info=b''):
        """L3 frame from node `sender` to node `receiver` for the circuit (idx/id as the receiver knows it)"""
        return codec.build_l3(sender.node_call, receiver.node_call, 30,
                              codec.l4_header(cir_idx, cir_id, b2, b3, op) + bytes(info))


def chunks(n, size=codec.MAX_INFO_LEN, tag=0):
    """n frames worth of data with distinct contents"""
    out = bytearray()
    for i in range(n):
        block = bytes([(tag + i) & 0xFF]) * 2 + (b'%05d' % i) + b'.' * (size - 7)
        out += block
    return bytes(out)
