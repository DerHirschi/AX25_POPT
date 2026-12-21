"""
Node connection matrix, U-6 (decision KOORDINATION, 22.12.; report DEV-Plan-Protokoll/berichte/NODE_VERBINDUNGSMATRIX.md):
on a port with auto routing an incoming connection to the node call gets identification, C-text and prompt only
when the first I-frame shows a person (PID other than 0xCF/0xCE), or after engine.ctext_hold() seconds without a
claim (default 3 s, 0 = at once). A node (first I-frame PID 0xCF/0xCE) never gets the text, claimed or refused;
neither does a caller that leaves (DISC) within the hold time. Ports without auto routing: at once, as before.

Routing side: DEV-NetRom (engine.ctext_hold, feature/netrom a58a5fae). Hold point in the AX.25 connection:
DEV-AX25, not built yet -> the hold cases are expectedFailure; they go in the same step as the merge of the hold
point (KOORDINATION). Black box on layer 2: the real AX25Conn state machine and _process_recv_data in the
two-station simulation (tests/test_ax25_l2_two_station_sim.py), a real RoutingEngine for ctext_hold; observed
is when exec_cli (C-text/prompt, then the input) is called. Calls are free inventions (MD<n>xxx).
"""
import unittest
from unittest import mock

from core.routing.engine import RoutingEngine
from tests import test_ax25_l2_two_station_sim as simmod

NODE = 'MD2BBB'             # the called station (B in the simulation) is the node call
CALLER = 'MD1AAA'
PORT = 0                    # simulation port
HOLD = 3.0
BAUD = 19200               # caller's first I-frame waits for T1 (L12): at 19200 Bd well inside the hold time
_CLOCK = [None]             # the running simulation's clock


def make_engine(auto_ports=None, hold=3):
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call = NODE
    eng.auto.configure({'ports': {PORT: 2} if auto_ports is None else auto_ports, 'ctext_hold': hold})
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

    def _pipe_rx(self, data):
        return False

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

    def _sim(self, engine, claim_result=None):
        NodeSideConn.engine = engine
        NodeSideConn.claim_result = claim_result
        p = mock.patch.object(simmod, 'SimConn', NodeSideConn)
        p.start()
        self.addCleanup(p.stop)
        sim = simmod.Sim(baud=BAUD)
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        _CLOCK[0] = sim.clock
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5
                                      and sim.a.l3_state_id == 5))
        self.t_up = sim.clock.now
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

    # --- hold point (DEV-AX25): expectedFailure until it is merged
    @unittest.expectedFailure
    def test_person_first_i_frame_releases_text_then_input(self):
        sim = self._sim(make_engine())
        self._send(sim, b'N\r', 0xF0)
        self.assertTrue(sim.run_until(lambda: len(sim.b.cli_calls) >= 2 or sim.clock.now > self.t_up + HOLD + 2))
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b'', b'N\r'])
        times = {t for t, _inp in sim.b.cli_calls}
        self.assertEqual(len(times), 1, 'text released by the I-frame, together with its input')
        self.assertLess(times.pop(), self.t_up + HOLD, 'released by the frame, not by the hold time')

    @unittest.expectedFailure
    def test_node_claimed_gets_no_text(self):
        sim = self._sim(make_engine(), claim_result='claimed')
        self._send(sim, b'\xffNBR   ', 0xCF)
        self._run_for(sim, HOLD + 2)
        self.assertEqual(sim.b.claims, [0xCF])
        self.assertIsNotNone(sim.b.l3_link)
        self.assertEqual(sim.b.cli_calls, [])

    @unittest.expectedFailure
    def test_flexnet_refused_gets_no_text(self):
        sim = self._sim(make_engine(), claim_result=False)
        self._send(sim, b'0', 0xCE)
        self._run_for(sim, HOLD + 2)
        self.assertEqual(sim.b.claims, [0xCE])
        self.assertEqual(sim.b.cli_calls, [])

    @unittest.expectedFailure
    def test_no_i_frame_text_after_the_hold_time(self):
        sim = self._sim(make_engine())
        self._run_for(sim, HOLD - 0.5)
        self.assertEqual(sim.b.cli_calls, [])
        self._run_for(sim, 1.5)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])
        self.assertGreaterEqual(sim.b.cli_calls[0][0] - self.t_up, HOLD - 0.3)

    @unittest.expectedFailure
    def test_disc_within_the_hold_time_no_text(self):
        sim = self._sim(make_engine())
        self._run_for(sim, 1.0)
        sim.a.send_DISC_ctlBuf()
        self._run_for(sim, HOLD + 2)
        self.assertEqual(sim.b.cli_calls, [])


if __name__ == '__main__':
    unittest.main()
