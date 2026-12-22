"""
Spec findings S4-S6 of DEV-Plan-Protokoll (KOORDINATION>AX25-43, befunde_2026-12-22 B.md), calls MD<n>xxx:
S4 foreign_protocols_ax25_kernel §2 L1: the interface call is compared with the PoPT stations WITHOUT the SSID.
S5 TX_BESTAETIGUNG rule 2 / AX-HT1: T1 from the end of transmission keeps the random part once a sample exists
   (before: 3 x srtt_end exactly, two hidden stations with 'ptt' counted in lock step again).
S6 axip_agwpe G5: a server that answered 'y' before and is silent now is held at most AGW_Y_HOLD_MAX_S; then the
   connection counts as hung and is opened anew (no hold without a limit; still no burst, flow control stays on).
"""
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l2 import ax25AGWPE
from ax25.ax25_l2.ax25AGWPE import AGW_Y_SILENT_S, AGWPEHandler
from ax25.ax25_ports import ax25Port_AX25Kernel as kernel_mod
from ax25.ax25Error import AX25DeviceERROR
from device_fakes import agw_frame
from log_assert import assert_no_logs

LOGGER = 'PoPT'
AGW_Y_HOLD_MAX_S = getattr(ax25AGWPE, 'AGW_Y_HOLD_MAX_S', 60.0)    # (old code: the red check runs)


class TestS4InterfaceCall(unittest.TestCase):
    def check(self, interface_call, stations):
        port = SimpleNamespace(port_id=7, _port_param=('ax0', 0), _interface_call=lambda: interface_call)
        with mock.patch.object(kernel_mod.POPT_CFG, 'get_stat_CFG_keys', return_value=stations):
            kernel_mod.AX25KernelDEV._check_interface_call(port)
        return getattr(port, '_if_call_warned', '')

    def test_other_ssid_warns(self):
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertEqual(self.check('MD1ABC-2', ['MD1ABC']), 'MD1ABC-2')
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertEqual(self.check('MD1ABC', ['MD1ABC-7', 'MD2XYZ']), 'MD1ABC')

    def test_same_ssid_warns(self):
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertEqual(self.check('MD1ABC-1', ['MD1ABC-1']), 'MD1ABC-1')

    def test_other_call_no_warning(self):
        with assert_no_logs(self, LOGGER, 'WARNING'):
            self.assertEqual(self.check('MD1ABC-2', ['MD1ABD', 'MD2XYZ-2']), '')

    def test_base(self):
        self.assertEqual([kernel_mod._base(c) for c in ('md1abc-0', 'MD1ABC-15', ' MD1ABC ', '', None)],
                         ['MD1ABC', 'MD1ABC', 'MD1ABC', '', ''])


class TestS5JitterFromTheEnd(unittest.TestCase):
    def conn(self, jitter, peer='MD3CCC'):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        c = AX25Conn.__new__(AX25Conn)
        c.__dict__.update(my_call_str='MD1AAA', to_call_str=peer, _parm_T1_jitter=jitter, _parm_T1_min=3.0,
                          _parm_T1_max=60.0, n2=0, IRTT=1000, tx_buf_unACK={}, tx_buf_ctl=[], tx_buf_2send=[],
                          diag=None)
        c._get_rtt = lambda: 1000
        c._eax_on_air = lambda: False
        c.own_port = SimpleNamespace(port_id=0)
        c._srtt_end = 2.0                                   # 3 x 2 s = 6 s from the end of transmission
        return c

    def test_random_part_with_a_sample(self):
        c = self.conn(0.5)
        values = []
        for _ in range(30):
            c.set_T1()
            self.assertAlmostEqual(c._t1_from_end_s(), 6.0 * c._t1_jit, places=6)   # the factor of this start
            values.append(c._t1_from_end_s())
        self.assertTrue(all(6.0 - 1e-9 <= v <= 9.0 + 1e-9 for v in values))
        self.assertGreater(max(values) - min(values), 0.5)

    def test_two_hidden_stations_not_in_lock_step(self):
        a, b = self.conn(0.25, peer='MD3CCC'), self.conn(0.25, peer='MD4DDD')
        a.set_T1()
        b.set_T1()
        self.assertNotAlmostEqual(a._t1_from_end_s(), b._t1_from_end_s(), places=3)

    def test_no_jitter_unchanged(self):
        c = self.conn(0.0)
        c.set_T1()
        self.assertAlmostEqual(c._t1_from_end_s(), 6.0, places=6)


class TestS6AgwHoldLimit(unittest.TestCase):
    def setUp(self):
        self.agw = AGWPEHandler(dict(parm_agw_flow=True, parm_agw_outstanding=2))
        self.agw.outstanding = 3
        self.agw.y_query(100.0)
        self.agw.decode_tnc(agw_frame('y', data=struct.pack('<I', 8)))                     # answered once
        self.agw.y_query(101.0)

    def test_held_until_the_limit_then_hung(self):
        with self.assertLogs(LOGGER, 'WARNING'):
            self.assertTrue(self.agw.y_query_due(101.0 + AGW_Y_SILENT_S))
        self.agw.y_query(101.0 + AGW_Y_SILENT_S)
        self.assertFalse(self.agw.server_hung)
        with self.assertLogs(LOGGER, 'WARNING') as cm:
            self.assertFalse(self.agw.y_query_due(101.0 + AGW_Y_HOLD_MAX_S))
        self.assertIn('opened anew', cm.output[0])
        self.assertTrue(self.agw.server_hung)
        self.assertTrue(self.agw.flow, 'flow control stays on: no burst')
        self.assertFalse(self.agw.tx_ready())
        with assert_no_logs(self, LOGGER, 'WARNING'):
            self.assertFalse(self.agw.y_query_due(101.0 + AGW_Y_HOLD_MAX_S + 5))     # one warning
        self.agw.reset_link()                               # the reopen of the device port
        self.assertFalse(self.agw.server_hung)

    def test_port_opens_the_connection_anew(self):
        from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
        port = SimpleNamespace(tnc_protocol=self.agw, port_id=0)
        device = mock.Mock()
        self.agw.server_hung = True
        with mock.patch.object(ax25AGWPE.time, 'monotonic', return_value=101.0 + AGW_Y_HOLD_MAX_S + 1), \
                self.assertRaises(AX25DeviceERROR):
            AGWPE_TCP._flow_poll(port, device)
        device.sendall.assert_not_called()


if __name__ == '__main__':
    unittest.main()
