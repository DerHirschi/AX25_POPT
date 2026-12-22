"""
PRIO 39 G4: AGWPE port choice (parm_agw_port), flow control with 'y' (parm_agw_flow, parm_agw_outstanding),
'G'/'g' answers logged, N1. Defaults change nothing: TX on AGW port 0, RX from every AGW port, no flow control.
Unit tests on AGWPEHandler, the port against FakeAgwpe (tests/device_fakes.py), and the TX hook of the base
class (_device_tx_ready in _tx_handler).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2 import ax25AGWPE
from ax25.ax25_l2.ax25AGWPE import (AGWPEHandler, AGW_PORT_ALL, AGW_OUTSTANDING_DEFAULT, AGW_Y_POLL_S,
                                    AGW_Y_SILENT_S, AGW_Y_HOLD_POLL_S)
from ax25.ax25_ports.ax25Port import AX25Port
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from cfg.default_config import getNew_port_cfg

from device_fakes import FakeAgwpe, agw_frame, drain_rx, make_port, port_cfg, tx_frame, ui_frame_bytes, wait_for

AX25 = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'g4 test')
LOGGER = ax25AGWPE.logger


def k_from(port, raw=AX25):
    return agw_frame('K', port=port, data=b'\x00' + raw)


class TestDefaults(unittest.TestCase):
    def test_config_defaults_are_todays_behaviour(self):
        cfg = getNew_port_cfg()
        self.assertEqual((cfg['parm_agw_port'], cfg['parm_agw_flow'], cfg['parm_agw_outstanding']),
                         (AGW_PORT_ALL, False, AGW_OUTSTANDING_DEFAULT))

    def test_default_sends_on_port_0_and_takes_every_port(self):
        agw = AGWPEHandler(getNew_port_cfg())
        self.assertEqual(agw.encode_tnc(AX25)[0], 0)
        for port in (0, 1, 3):
            self.assertEqual(bytes(agw.decode_tnc(k_from(port))), AX25, port)
        self.assertEqual(agw.rx_other_port, 0)
        self.assertTrue(agw.tx_ready())

    def test_start_sequence(self):
        kinds = [chr(f[4]) for f in AGWPEHandler({}).device_start()]
        self.assertEqual(kinds, ['R', 'G', 'k', 'g'])
        kinds = [chr(f[4]) for f in AGWPEHandler({'parm_agw_flow': True}).device_start()]
        self.assertEqual(kinds, ['R', 'G', 'k', 'g', 'y'])

    def test_bad_values_fall_back(self):
        for value in (None, 'x', -5, 256, 3.7):
            with self.subTest(value=value):
                expected = 3 if value == 3.7 else AGW_PORT_ALL
                self.assertEqual(AGWPEHandler({'parm_agw_port': value}).agw_port, expected)
        self.assertEqual(AGWPEHandler({'parm_agw_outstanding': 0}).outstanding_max, 1)
        self.assertEqual(AGWPEHandler({'parm_agw_outstanding': 999}).outstanding_max, 64)
        self.assertEqual(AGWPEHandler({'parm_agw_outstanding': 'x'}).outstanding_max, AGW_OUTSTANDING_DEFAULT)


class TestPortChoice(unittest.TestCase):
    def setUp(self):
        self.agw = AGWPEHandler({'parm_agw_port': 1})

    def test_tx_and_queries_on_the_port(self):
        self.assertEqual(self.agw.encode_tnc(AX25)[0], 1)
        self.assertEqual({f[0] for f in self.agw.device_start()}, {1})

    def test_rx_only_from_the_port(self):
        self.assertIsNone(self.agw.decode_tnc(k_from(0)))
        self.assertIsNone(self.agw.decode_tnc(k_from(2)))
        self.assertEqual(bytes(self.agw.decode_tnc(k_from(1))), AX25)
        self.assertEqual(self.agw.rx_other_port, 2)

    def test_port_not_offered_warns(self):
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            self.agw.decode_tnc(agw_frame('G', data=b'1;Port1 soundmodem;\x00'))
        self.assertEqual(self.agw.server_ports, ['Port1 soundmodem'])
        self.assertIn('parm_agw_port 1 is not offered', logs.output[-1])

    def test_port_offered_no_warning(self):
        with self.assertLogs(LOGGER, 'INFO') as logs:
            self.agw.decode_tnc(agw_frame('G', data=b'2;Port1 a;Port2 b;\x00'))
        self.assertEqual(self.agw.server_ports, ['Port1 a', 'Port2 b'])
        self.assertFalse([line for line in logs.output if 'WARNING' in line])


class TestAnswers(unittest.TestCase):
    def test_g_capabilities_one_line(self):
        agw = AGWPEHandler({})
        with self.assertLogs(LOGGER, 'INFO') as logs:
            agw.decode_tnc(agw_frame('g', port=0, data=bytes([3, 0, 30, 15, 63, 10, 7, 2]) + bytes(4)))
        self.assertEqual(agw.port_info, dict(port=0, baud=9600, txdelay=30, txtail=15, persist=63, slottime=10,
                                             maxframe=7, connections=2))
        self.assertEqual(len(logs.output), 1)

    def test_r_version_one_line(self):
        with self.assertLogs(LOGGER, 'INFO') as logs:
            AGWPEHandler({}).decode_tnc(agw_frame('R', data=struct.pack('<II', 2005, 127)))
        self.assertEqual(len(logs.output), 1)
        self.assertIn('version 2005.127', logs.output[0])

    def test_short_or_broken_answers_give_no_frame(self):
        agw = AGWPEHandler({})
        for raw in (agw_frame('g', data=b'\x01'), agw_frame('G', data=b'x;\x00'), agw_frame('y', data=b'\x01'),
                    agw_frame('K', data=b''), agw_frame('R', data=b'')):
            self.assertIsNone(agw.decode_tnc(raw), raw[4])
        self.assertIsNone(agw.port_info)

    def test_n1_k_is_the_raw_frame_switch(self):
        self.assertIn('raw AX.25 frames', AGWPEHandler._k_frame.__doc__)


class TestFlowControl(unittest.TestCase):
    def setUp(self):
        self.agw = AGWPEHandler({'parm_agw_flow': True, 'parm_agw_outstanding': 3})
        self.agw.reset_link()

    def test_off_never_blocks(self):
        agw = AGWPEHandler({'parm_agw_outstanding': 1})
        for _ in range(10):
            agw.encode_tnc(AX25)
        self.assertTrue(agw.tx_ready())
        self.assertFalse(agw.y_query_due())

    def test_blocks_at_the_limit_until_y_says_less(self):
        for _ in range(2):
            self.agw.encode_tnc(AX25)
        self.assertTrue(self.agw.tx_ready())
        self.agw.encode_tnc(AX25)
        self.assertFalse(self.agw.tx_ready())
        self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 3)))
        self.assertFalse(self.agw.tx_ready())
        self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 2)))
        self.assertTrue(self.agw.tx_ready())

    def test_query_pace(self):
        self.agw.outstanding = 3
        self.assertTrue(self.agw.y_query_due(100.0))
        self.assertEqual(self.agw.y_query(100.0)[4], ord('y'))
        self.assertFalse(self.agw.y_query_due(100.0 + AGW_Y_POLL_S / 2))
        self.assertTrue(self.agw.y_query_due(100.0 + AGW_Y_POLL_S + 0.001))

    def test_silent_server_switches_flow_control_off(self):
        self.agw.outstanding = 3
        self.agw.y_query(100.0)
        self.assertTrue(self.agw.y_query_due(100.0 + AGW_Y_SILENT_S - 0.5))
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertFalse(self.agw.y_query_due(100.0 + AGW_Y_SILENT_S))
        self.assertTrue(self.agw.tx_ready())
        self.assertFalse(self.agw.flow)

    def test_answer_resets_the_silence(self):
        self.agw.outstanding = 3
        self.agw.y_query(100.0)
        self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 5)))
        self.agw.y_query(100.0 + AGW_Y_SILENT_S)
        self.assertTrue(self.agw.y_query_due(100.0 + AGW_Y_SILENT_S + 1.0))
        self.assertTrue(self.agw.flow)

    def test_hanging_server_is_held(self):
        # R40-A1: answered 'y' before, then silent (stopped): no burst, flow control stays on, slower queries
        self.agw.outstanding = 3
        self.agw.y_query(100.0)
        self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 8)))
        self.agw.y_query(101.0)
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertTrue(self.agw.y_query_due(101.0 + AGW_Y_SILENT_S))
        self.agw.y_query(101.0 + AGW_Y_SILENT_S)
        self.assertFalse(self.agw.y_query_due(101.0 + AGW_Y_SILENT_S + AGW_Y_POLL_S * 2))
        self.assertTrue(self.agw.y_query_due(101.0 + AGW_Y_SILENT_S + AGW_Y_HOLD_POLL_S))
        self.assertTrue(self.agw.flow)
        self.assertFalse(self.agw.tx_ready())
        with self.assertLogs(LOGGER, 'INFO'):
            self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 0)))
        self.assertTrue(self.agw.tx_ready())

    def test_reset_link_forgets_the_answer(self):
        self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 0)))
        self.agw.reset_link()
        self.agw.outstanding = 3
        self.agw.y_query(100.0)
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertFalse(self.agw.y_query_due(100.0 + AGW_Y_SILENT_S))
        self.assertFalse(self.agw.flow)

    def test_reset_link(self):
        self.agw.outstanding = 3
        self.agw.y_query(100.0)
        self.agw.reset_link()
        self.assertTrue(self.agw.tx_ready())


class TestTxHook(unittest.TestCase):
    """ base class: _tx_handler asks the device first; while it says no, nothing leaves the L2 buffers
        (tx_buf_ctl / tx_buf_2send of a connection stay as they are, tx() is not called) """

    def _port(self, ready):
        port = object.__new__(AX25Port)
        port._device_tx_ready = lambda: ready
        port._group_hold = []
        port._dama_m_step = mock.Mock()
        port._dama_may_send = mock.Mock(return_value=True)
        port._dama_m_may_send = mock.Mock(return_value=True)
        port.tx = mock.Mock()
        self.ctl, self.data = mock.Mock(name='RR'), mock.Mock(name='I')
        self.conn = SimpleNamespace(t2=0.0, tx_buf_ctl=[self.ctl], tx_buf_2send=[self.data], REJ_is_set=False,
                                    digi_call='')
        port.connections = {1: self.conn}
        return port

    def test_blocked_sends_nothing(self):
        port = self._port(False)
        self.assertFalse(AX25Port._tx_handler(port))
        port.tx.assert_not_called()
        port._dama_m_step.assert_not_called()
        self.assertEqual((self.conn.tx_buf_ctl, self.conn.tx_buf_2send), ([self.ctl], [self.data]))

    def test_ready_sends(self):
        port = self._port(True)
        self.assertTrue(AX25Port._tx_handler(port))
        self.assertEqual([c.kwargs['frame'] for c in port.tx.call_args_list], [self.ctl, self.data])
        self.assertEqual((self.conn.tx_buf_ctl, self.conn.tx_buf_2send), ([], []))

    def test_base_device_is_always_ready(self):
        self.assertTrue(AX25Port._device_tx_ready(object.__new__(AX25Port)))


class TestPortAgainstFake(unittest.TestCase):
    def _port(self, agw, **cfg):
        port = make_port(AGWPE_TCP, port_cfg(7, 'AGWPE-TCP', agw.address, **cfg))
        self.addCleanup(port.close_device)
        return port

    def _fake(self, **kw):
        agw = FakeAgwpe(0, ports=('Port1 a', 'Port2 b'), **kw)
        self.addCleanup(agw.close)
        return agw

    def test_default_unchanged(self):
        agw = self._fake()
        port = self._port(agw)
        self.assertTrue(wait_for(lambda: len(agw.requests) >= 4))
        self.assertEqual(agw.asked[:4], [('R', 0), ('G', 0), ('k', 0), ('g', 0)])
        port._tx_device(tx_frame(AX25))
        self.assertTrue(wait_for(lambda: agw.k_frames))
        self.assertEqual(agw.k_frames[0], (0, AX25))
        agw.hear(AX25, port=1)
        self.assertEqual(drain_rx(port), [AX25])

    def test_agw_port_1(self):
        agw = self._fake()
        port = self._port(agw, parm_agw_port=1)
        self.assertTrue(wait_for(lambda: port.tnc_protocol.port_info is not None or len(agw.requests) >= 4))
        port._tx_device(tx_frame(AX25))
        self.assertTrue(wait_for(lambda: agw.k_frames))
        self.assertEqual(agw.k_frames[0], (1, AX25))
        other = ui_frame_bytes('MD3OTH', 'MD2XYZ', b'other port')
        agw.hear(other, port=0)
        agw.hear(AX25, port=1)
        self.assertEqual(drain_rx(port), [AX25])
        self.assertEqual(port.tnc_protocol.rx_other_port, 1)

    def test_flow_control_waits_for_the_server(self):
        agw = self._fake(outstanding=4)
        port = self._port(agw, parm_agw_flow=True, parm_agw_outstanding=4)
        # the 'y' answer of the start sequence may still be on the way: read like the port loop
        self.assertTrue(wait_for(lambda: (drain_rx(port, timeout=0.05, want=1) or True)
                                 and not port._device_tx_ready(), timeout=2.0))
        agw.outstanding = 1
        self.assertTrue(wait_for(lambda: (drain_rx(port, timeout=0.05, want=1) or True)
                                 and port._device_tx_ready(), timeout=2.0))
        self.assertGreaterEqual(sum(1 for kind, _p in agw.asked if kind == 'y'), 2)

    def test_server_without_y(self):
        agw = self._fake(outstanding=None)
        port = self._port(agw, parm_agw_flow=True, parm_agw_outstanding=1)
        port._tx_device(tx_frame(AX25))
        self.assertFalse(port._device_tx_ready())
        with mock.patch.object(ax25AGWPE, 'AGW_Y_SILENT_S', 0.2):
            self.assertTrue(wait_for(lambda: (drain_rx(port, timeout=0.05, want=1) or True)
                                     and port._device_tx_ready(), timeout=3.0))
        self.assertFalse(port.tnc_protocol.flow)


if __name__ == '__main__':
    unittest.main()
