"""
DEV-Testwache R83, digipeater test (KOORDINATION>TESTWACHE-237, user point 3), against
doc/protokolle/digipeater.md 4.2: the L3 digi keeps one pair of links per digi connection and passes every frame
only inside its pair, in both directions - with several digi connections at the same time, callers and targets
that differ only in the SSID, and a connection set up from the other side. When one pair ends, only its links end.
Real port, AX25Conn and ConnectionManager of D (tests/node_e2e_sim.py); several plain L2 stations on the two
sides of D. Bank and simulator only. Calls MD<n>xxx.
"""
import unittest

from node_e2e_sim import NodeSim, STATION
from portgroup_sim import Radio, decode
from test_ax25_l2_two_station_sim import SimConn

# (radio of the caller, caller, target); target stations answer on the other radio
PAIRS = [
    ('A', 'MD1AAA', 'MD3CCC'),
    ('A', 'MD1AAA-7', 'MD3CCC'),        # same target, caller with another SSID
    ('A', 'MD1AAA', 'MD3CCC-2'),        # same caller, target with another SSID
    ('C', 'MD3CCC-5', 'MD1AAA-3'),      # set up from C's side
]


def _other(radio):
    return 'C' if radio == 'A' else 'A'


def _payload(i, side):
    return bytes(f'[{i}{side}:' + 'x' * 40 + ']', 'ASCII') * 6


class MultiSim(NodeSim):
    def __init__(self, pairs, **kw):
        super().__init__(mode='l3', ports=(0,), digi_ssid=0, **kw)
        self.a.closed = True            # the single A of NodeSim is not used
        self.callers = []
        self.conns = {'A': [], 'C': []}
        self.targets = {}
        for radio, caller, target in pairs:
            conn = SimConn(caller, target, incoming=False, **self.conn_kw)
            conn.via_calls = [STATION]
            self.callers.append(conn)
            self.conns[radio].append(conn)
            self.targets[target] = _other(radio)
        self.medium.sinks['A'] = lambda raw: self._rx('A', raw)
        self.medium.sinks['C'] = lambda raw: self._rx('C', raw)

    def _rx(self, radio, raw):
        frame = decode(raw)
        if not frame.via_calls or not frame.is_digipeated:
            return
        to, frm = frame.to_call.call_str, frame.from_call.call_str
        for conn in self.conns[radio]:
            if conn.my_call_str == to and conn.to_call_str == frm:
                if not conn.closed:
                    conn.handle_rx(frame)
                return
        if frame.ctl_byte.flag in ('SABM', 'SABME') and self.targets.get(to) == radio:
            conn = SimConn(to, frm, incoming=True, **self.conn_kw)
            conn.via_calls = [ca.call_str for ca in reversed(frame.via_calls)]
            conn.set_T1()
            conn.set_T3()
            self.conns[radio].append(conn)
            conn.handle_rx(frame)

    def step(self):
        for radio in ('A', 'C'):
            for conn in list(self.conns[radio]):
                for frame in self._frames(conn):
                    self.medium.radios[radio].send(bytes(frame.data_bytes))
        super().step()

    def peer(self, caller):
        radio = _other([r for r in ('A', 'C') if caller in self.conns[r]][0])
        for conn in self.conns[radio]:
            if conn.my_call_str == caller.to_call_str and conn.to_call_str == caller.my_call_str:
                return conn
        return None

    @staticmethod
    def up(conn):
        return conn is not None and not conn.closed and conn.l3_state_id >= 5


class TestSeveralDigiConnections(unittest.TestCase):
    def test_pairs_keep_their_data(self):
        with MultiSim(PAIRS) as sim:
            self.assertTrue(sim.run_until(lambda: all(sim.up(c) and sim.up(sim.peer(c)) for c in sim.callers),
                                          max_s=300))
            self.assertEqual(sim.digi_entries(), len(PAIRS))
            uids = [c.uid for c in sim.d_conns()]
            self.assertEqual(len(uids), 2 * len(PAIRS))
            self.assertEqual(len(set(uids)), len(uids), uids)
            for i, c in enumerate(sim.callers):
                c.tx_raw += _payload(i, 'a')
                sim.peer(c).tx_raw += _payload(i, 'c')
            want = {i: (_payload(i, 'a'), _payload(i, 'c')) for i in range(len(PAIRS))}
            self.assertTrue(sim.run_until(lambda: all(
                len(sim.peer(c).rx_data) >= len(want[i][0]) and len(c.rx_data) >= len(want[i][1])
                for i, c in enumerate(sim.callers)), max_s=1500))
            for i, c in enumerate(sim.callers):
                with self.subTest(pair=PAIRS[i]):
                    self.assertEqual(bytes(sim.peer(c).rx_data), want[i][0])
                    self.assertEqual(bytes(c.rx_data), want[i][1])
            self.assertEqual(sim.errors.lines, [])

            # one pair ends (the caller with the other SSID): only its two links end
            gone = sim.callers[1]
            gone_peer = sim.peer(gone)
            gone.conn_disco()
            self.assertTrue(sim.run_until(lambda: gone.closed and gone_peer.closed, max_s=300))
            sim.run_for(10)
            self.assertEqual(sim.digi_entries(), len(PAIRS) - 1)
            self.assertEqual(len(sim.d_conns()), 2 * (len(PAIRS) - 1))
            left = [c for c in sim.callers if c is not gone]
            for c in left:
                self.assertTrue(sim.up(c) and sim.up(sim.peer(c)), c.uid)
            # the others still carry data, both ways, each to its own peer
            for c in left:
                c.tx_raw += b'after:' + c.my_call_str.encode()
                sim.peer(c).tx_raw += b'back:' + sim.peer(c).my_call_str.encode()
            self.assertTrue(sim.run_until(lambda: all(
                bytes(sim.peer(c).rx_data).endswith(b'after:' + c.my_call_str.encode()) and
                bytes(c.rx_data).endswith(b'back:' + sim.peer(c).my_call_str.encode()) for c in left), max_s=600))
            for c in left:
                c.conn_disco()
            self.assertTrue(sim.run_until(lambda: not sim.d_conns(), max_s=600))
            self.assertEqual(sim.digi_entries(), 0)
            self.assertEqual(sim.errors.lines, [])

    def test_same_caller_two_ssids_at_once(self):
        # MD1AAA and MD1AAA-7 call MD3CCC in the same round
        pairs = [('A', 'MD1AAA', 'MD3CCC'), ('A', 'MD1AAA-7', 'MD3CCC')]
        with MultiSim(pairs) as sim:
            self.assertTrue(sim.run_until(lambda: all(sim.up(c) and sim.up(sim.peer(c)) for c in sim.callers),
                                          max_s=300))
            a0, a7 = sim.callers
            a0.tx_raw += b'zero'
            a7.tx_raw += b'seven'
            self.assertTrue(sim.run_until(lambda: len(sim.peer(a0).rx_data) >= 4 and
                                          len(sim.peer(a7).rx_data) >= 5, max_s=300))
            self.assertEqual((bytes(sim.peer(a0).rx_data), bytes(sim.peer(a7).rx_data)), (b'zero', b'seven'))
            sim.peer(a7).conn_disco()           # C ends the one with SSID 7
            self.assertTrue(sim.run_until(lambda: a7.closed, max_s=300))
            sim.run_for(10)
            self.assertTrue(sim.up(a0) and sim.up(sim.peer(a0)))
            self.assertEqual(sim.digi_entries(), 1)


if __name__ == '__main__':
    unittest.main()
