"""
Node connection matrix, U-6 (decision KOORDINATION, 22.12.; report DEV-Plan-Protokoll/berichte/NODE_VERBINDUNGSMATRIX.md):
on a port with auto routing an incoming connection to the node call gets identification, C-text and prompt only
when the first I-frame shows a person (PID other than 0xCF/0xCE), or after engine.ctext_hold() seconds without a
claim (0 = at once). Default by port (U-6a, KOORDINATION): IP ports (AXIP, KISS-TCP, telnet link) 3 s, radio up to
1200 Bd 15 s, faster radio 6 s; per port, 0 = off. PoPT calling a routing link sends its first L3 frame right
after the UA (no wait for T1, U-6a (2), DEV-NetRom). A node (first I-frame PID 0xCF/0xCE) never gets the text, claimed or refused;
neither does a caller that leaves (DISC) within the hold time. Ports without auto routing: at once, as before.

Routing side: DEV-NetRom (engine.ctext_hold, feature/netrom a58a5fae). Hold point in the AX.25 connection:
DEV-AX25 (AX25Conn.start_cli / _ctext_first_i / _ctext_hold_cron, dc07a378). Black box on layer 2: the real AX25Conn state machine and _process_recv_data in the
two-station simulation (tests/test_ax25_l2_two_station_sim.py), a real RoutingEngine for ctext_hold; observed
is when exec_cli (C-text/prompt, then the input) is called. Calls are free inventions (MD<n>xxx).
"""
import unittest
from unittest import mock

from core.routing.config import normalize_auto_cfg
from core.routing.engine import RoutingEngine
from tests import test_ax25_l2_two_station_sim as simmod

NODE = 'MD2BBB'             # the called station (B in the simulation) is the node call
CALLER = 'MD1AAA'
PORT = 0                    # simulation port
BAUD = 19200               # caller's first I-frame of a person waits for T1 (L12): at 19200 Bd well inside the hold
_CLOCK = [None]             # the running simulation's clock


def make_engine(auto_ports=None, hold=3):
    """hold: the simulation port's hold time. U-6 (a58a5fae) had one value for all ports, U-6a (DEV-NetRom) has
    {port_id: s} with a default by port type and baud rate; given here as the port's own value either way."""
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = NODE
    per_port = isinstance(normalize_auto_cfg({}).get('ctext_hold'), dict)
    eng.auto.configure({'ports': {PORT: 2} if auto_ports is None else auto_ports,
                        'ctext_hold': {PORT: hold} if per_port else hold})
    return eng


class NodeSideConn(simmod.SimConn):
    """B: the real AX25Conn receive path down to exec_cli (only the application hooks without a core are
    stubbed); exec_cli calls are recorded with the virtual time."""
    engine = None
    claim_result = None

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.cli_calls = []         # (virtual time, input)
        self.claims = []
        self.app_bind = None
        self.rx_buf_rawData = b''
        self.rx_buf_last_data = b''
        engine = NodeSideConn.engine
        claim_result = NodeSideConn.claim_result

        def claim(conn, pid, data=b''):
            self.claims.append(pid)
            return engine if claim_result == 'claimed' else claim_result
        if engine is not None:
            engine.claim_auto_link = claim
        self._popt_handler = mock.Mock(get_routing_engine=lambda: engine)

    _process_recv_data = simmod.AX25Conn._process_recv_data

    def exec_cli(self, inp=b''):
        if self.l3_link is not None:
            return False
        self.cli_calls.append((_CLOCK[0].now, bytes(inp)))
        return True

    # application hooks of the receive path (no core in the simulation)
    def _l3_rx(self, pid, data):
        return None

    def _bbsFwd_rx(self, data):
        return False

    def _ft_check_incoming_ft(self, data):
        return None

    def _ft_handle_rx(self, data):
        return False

    def _prp_rx(self, data):
        return data

    def _send_gui_QSO_rx(self, data):
        return None

    def _set_dest_call_fm_data_inp(self, data):
        return None


class TestCtextHoldMatrix(unittest.TestCase):

    def _sim(self, engine, claim_result=None, caller_routing=False):
        """caller_routing: the caller is a node that calls us as a routing link (l3_link set before the SABM): it
        sends its first L3 frame right after the UA (U-6a (2)); a person caller keeps L12 (first I-frame after T1)"""
        NodeSideConn.engine = engine
        NodeSideConn.claim_result = claim_result
        p = mock.patch.object(simmod, 'SimConn', NodeSideConn)
        p.start()
        self.addCleanup(p.stop)
        sim = simmod.Sim(baud=BAUD)
        if caller_routing:
            sim.a.l3_link = object()
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        _CLOCK[0] = sim.clock
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5
                                      and sim.a.l3_state_id == 5))
        self.t_up = sim.clock.now
        # the hold time the engine gives this connection (per port since U-6a); the cases below use it
        self.hold = float(engine.ctext_hold(sim.b)) if engine is not None else 0.0
        return sim

    @staticmethod
    def _run_for(sim, seconds):
        end = sim.clock.now + seconds
        sim.run_until(lambda: sim.clock.now >= end)

    @staticmethod
    def _send(sim, data, pid):
        sim.a._tx_buf_l3.append((pid, data))

    # --- at once (as before): pass today
    def test_port_without_auto_routing_at_once(self):
        sim = self._sim(make_engine(auto_ports={}))
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])

    def test_hold_zero_at_once(self):
        sim = self._sim(make_engine(hold=0))
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])

    def test_routing_off_at_once(self):
        eng = make_engine()
        eng.enabled = False
        sim = self._sim(eng)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])

    # --- hold point (DEV-AX25, dc07a378)
    def test_person_first_i_frame_releases_text_then_input(self):
        """A person (PoPT as caller keeps L12: its first I-frame comes after T1, 3.2 s after the UA at 19200 Bd).
        Hold 6 s = U-6a default for radio above 1200 Bd, the simulation's port; with 3 s (IP ports) the time
        would run out first and the text would come before the input as well."""
        sim = self._sim(make_engine(hold=6))
        self._send(sim, b'N\r', 0xF0)
        self.assertTrue(sim.run_until(lambda: len(sim.b.cli_calls) >= 2 or sim.clock.now > self.t_up + self.hold + 2))
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b'', b'N\r'])
        times = {t for t, _inp in sim.b.cli_calls}
        self.assertEqual(len(times), 1, 'text released by the I-frame, together with its input')
        self.assertLess(times.pop(), self.t_up + self.hold, 'released by the frame, not by the hold time')

    def test_node_claimed_gets_no_text(self):
        """The node calls as a routing link: first L3 frame right after the UA, inside the 3 s hold."""
        sim = self._sim(make_engine(), claim_result='claimed', caller_routing=True)
        self._send(sim, b'\xffNBR   ', 0xCF)
        self._run_for(sim, self.hold + 2)
        self.assertEqual(sim.b.claims, [0xCF])
        self.assertIsNotNone(sim.b.l3_link)
        self.assertEqual(sim.b.cli_calls, [])

    def test_flexnet_refused_gets_no_text(self):
        sim = self._sim(make_engine(), claim_result=False, caller_routing=True)
        self._send(sim, b'0', 0xCE)
        self._run_for(sim, self.hold + 2)
        self.assertEqual(sim.b.claims, [0xCE])
        self.assertEqual(sim.b.cli_calls, [])

    def test_l3_segment_first_keeps_the_text_held(self):
        """A first I-frame with PID 0x08 (segment of an L3 frame, TNN pid8frag) says nothing about the caller and is
        no user input: the text stays held, the segment does not reach the CLI; the next frame decides."""
        sim = self._sim(make_engine(), claim_result='claimed', caller_routing=True)
        self._send(sim, b'\x01\x02segment', 0x08)
        self._run_for(sim, 0.8)
        self.assertEqual(sim.b.cli_calls, [])
        self._send(sim, b'\xffNBR   ', 0xCF)
        self._run_for(sim, self.hold + 1)
        self.assertEqual(sim.b.claims, [0xCF])
        self.assertEqual(sim.b.cli_calls, [])

    def test_no_i_frame_text_after_the_hold_time(self):
        sim = self._sim(make_engine())
        self.assertGreater(self.hold, 0)
        self._run_for(sim, self.hold - 0.5)
        self.assertEqual(sim.b.cli_calls, [])
        self._run_for(sim, 1.5)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])
        self.assertGreaterEqual(sim.b.cli_calls[0][0] - self.t_up, self.hold - 0.3)

    def test_disc_within_the_hold_time_no_text(self):
        sim = self._sim(make_engine())
        self._run_for(sim, 1.0)
        sim.a.send_DISC_ctlBuf()
        self._run_for(sim, self.hold + 2)
        self.assertEqual(sim.b.cli_calls, [])


class TestRoutingCallerFirstFrame(unittest.TestCase):
    """U-6a (2): PoPT calling a routing link sends its first L3 frame right after the UA, without waiting for T1
    (L12: S2 takes the UA without stopping T1; at 1200 Bd the first I-frame comes 8.8 s later, after any hold
    time of the called node). Black box: the caller is an outgoing AX25Conn marked as routing link (l3_link)
    with an L3 frame queued."""

    def _first_i_after_ua(self, baud, l3_link):
        with simmod.Sim(baud=baud) as sim:
            sim.a.l3_link = l3_link
            sim.a._tx_buf_l3.append((0xCF, b'\xffNBR   '))
            sim.run_until(lambda: any(m.startswith('I') for m in sim.chan.mon('A')), max_ticks=400)
            ua = next(t for t, src, mon, _d in sim.chan.log if src == 'B' and mon.startswith('UA'))
            first_i = next((t for t, src, mon, _d in sim.chan.log if src == 'A' and mon.startswith('I')), None)
            return None if first_i is None else (first_i - ua) * simmod.TICK

    def test_routing_caller_sends_first_l3_frame_after_ua(self):
        for baud in (1200, 9600):
            with self.subTest(baud=baud):
                delay = self._first_i_after_ua(baud, l3_link=object())
                self.assertIsNotNone(delay)
                self.assertLess(delay, 1.0)

    def test_person_caller_sends_first_data_after_ua(self):
        """R41c (L12, AX.25 2.2, decision DEV-Koordination 22.12.): every caller, not only a routing link, sends
        its first I-frame right after the UA. Before a person's link waited for T1 (8.8 s at 1200 Bd)."""
        for baud in (1200, 9600):
            with self.subTest(baud=baud):
                delay = self._first_i_after_ua(baud, l3_link=None)
                self.assertIsNotNone(delay)
                self.assertLess(delay, 1.0)


if __name__ == '__main__':
    unittest.main()
