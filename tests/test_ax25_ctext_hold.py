"""
U-6 hold point in the AX.25 connection (KOORDINATION 22.12., DEV-AX25): AX25Conn.start_cli after the UA asks
engine.ctext_hold(conn); with a hold the first I-frame decides (_ctext_first_i) or the time runs out
(_ctext_hold_cron). The black-box cases are those of tests/test_node_conn_matrix_ctext_hold.py (DEV-Plan-Protokoll),
run here with a hold of 6 s (U-6a, faster radio): the caller in the two-station simulation is PoPT, whose first
I-frame waits for T1 (L12), 3.2 s after the UA at 19200 Bd, so with 3 s the time would run out first.
Calls are free inventions (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l3.ax25Connection import AX25Conn
from tests import test_node_conn_matrix_ctext_hold as matrix

HOLD = 6


class TestHoldPoint(unittest.TestCase):
    """ the matrix cases with HOLD; called through the class so that its expectedFailure does not apply """

    def setUp(self):
        make = matrix.make_engine
        p = mock.patch.object(matrix, 'make_engine',
                              lambda auto_ports=None, hold=HOLD: make(auto_ports, HOLD if hold == 3 else hold))
        p.start()
        self.addCleanup(p.stop)
        self.m = matrix.TestCtextHoldMatrix()

    def _run(self, name):
        case = self.m
        case.addCleanup = self.addCleanup
        getattr(matrix.TestCtextHoldMatrix, name)(case)
        self.assertEqual(case.hold, HOLD)

    def test_person_gets_text_then_input_at_its_first_frame(self):
        self._run('test_person_first_i_frame_releases_text_then_input')

    def test_node_claimed_gets_no_text(self):
        self._run('test_node_claimed_gets_no_text')

    def test_node_refused_gets_no_text(self):
        self._run('test_flexnet_refused_gets_no_text')

    def test_no_frame_text_when_the_time_is_up(self):
        self._run('test_no_i_frame_text_after_the_hold_time')

    def test_disc_within_the_hold_no_text(self):
        self._run('test_disc_within_the_hold_time_no_text')


class TestFirstFrame(unittest.TestCase):
    """ PLAN-PROTOKOLL>AX25-13 SOLL 1: which first I-frame ends the hold """

    def _conn(self):
        conn = SimpleNamespace(_ctext_hold_until=1e12, calls=[])
        conn.exec_cli = lambda inp=b'': conn.calls.append(inp) or True
        return conn

    def test_segment_keeps_holding(self):
        conn = self._conn()
        AX25Conn._ctext_first_i(conn, 0x08)                 # segment of an L3 frame: no user input
        self.assertEqual((conn._ctext_hold_until, conn.calls), (1e12, []))
        AX25Conn._ctext_first_i(conn, 0xCF)                 # the frame is a node's: no text
        self.assertEqual((conn._ctext_hold_until, conn.calls), (None, []))

    def test_segment_does_not_reach_the_cli(self):
        """ PLAN-PROTOKOLL>AX25-14 SOLL 1b: the 0x08 segment itself is no input while the text is held """
        conn = AX25Conn.__new__(AX25Conn)
        conn.__dict__.update(rx_byte_count=0, rx_pack_count=0, app_bind=None, _ctext_hold_until=1e12,
                             _rx_pid=0x08, calls=[])
        conn.exec_cli = lambda inp=b'': conn.calls.append(inp) or True
        AX25Conn._process_recv_data(conn, bytearray(b'\x01\x02segment'))
        self.assertEqual((conn._ctext_hold_until, conn.calls, conn.rx_pack_count), (1e12, [], 1))

    def test_person_and_node(self):
        for pid, calls in ((0xF0, [b'']), (0xCF, []), (0xCE, [])):
            with self.subTest(pid=hex(pid)):
                conn = self._conn()
                AX25Conn._ctext_first_i(conn, pid)
                self.assertEqual((conn._ctext_hold_until, conn.calls), (None, calls))


class TestHoldSeconds(unittest.TestCase):
    """ start_cli without a usable engine: at once, as before """

    def _conn(self, handler):
        conn = SimpleNamespace(_popt_handler=handler, uid='MD1AAA:MD2BBB', calls=[])
        conn.exec_cli = lambda inp=b'': conn.calls.append(inp) or True
        conn._ctext_hold_s = lambda: AX25Conn._ctext_hold_s(conn)
        conn._lp_hold_s = lambda: AX25Conn._lp_hold_s(conn)         # PRIO 112: no incoming AX.25 link: 0
        return conn

    def test_without_engine_at_once(self):
        for handler in (None, SimpleNamespace(), SimpleNamespace(get_routing_engine=lambda: None),
                        SimpleNamespace(get_routing_engine=lambda: SimpleNamespace())):
            with self.subTest(handler=handler):
                conn = self._conn(handler)
                self.assertTrue(AX25Conn.start_cli(conn))
                self.assertEqual(conn.calls, [b''])

    def test_engine_error_at_once(self):
        def boom(_conn):
            raise RuntimeError('test')
        conn = self._conn(SimpleNamespace(get_routing_engine=lambda: SimpleNamespace(ctext_hold=boom)))
        with self.assertLogs('PoPT', 'ERROR'):
            AX25Conn.start_cli(conn)
        self.assertEqual(conn.calls, [b''])


if __name__ == '__main__':
    unittest.main()
