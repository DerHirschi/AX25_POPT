"""
R41 (user): the KISS parameters of a PoPT port arrive at a real Dire Wolf, correct value, unit and channel.
Integration test (skipped without direwolf in PATH; nothing is installed). No radio: see tests/direwolf_live.py.
Dire Wolf logs every parameter: "KISS protocol set TXDELAY = 30 (*10mS units = 300 mS), chan 0".
The wire format itself (fake TNC) is checked in test_kiss_params_wire.py.
"""
import unittest

from tests.direwolf_live import DireWolfLive, HAS_DIREWOLF, NO_DIREWOLF, HOST
from tests.test_kiss_params_wire import make_port, port_cfg, HAS_SERIAL, HAS_LIVE
from types import SimpleNamespace
from unittest import mock
from core import port_manager as pm_mod
from core.port_manager import PortManager
from ax25.ax25_ports.ax25Port_KISS import KissTCP, KISSSerial

NAMES = ('TXDELAY', 'Persistence', 'SlotTime', 'TXtail', 'FullDuplex')


def expect(ch, txd=30, pers=63, slot=10, tail=5, duplex=0):
    return [(name, val, ch) for name, val in zip(NAMES, (txd, pers, slot, tail, duplex))]


@unittest.skipUnless(HAS_DIREWOLF, NO_DIREWOLF)
class TestDireWolfKissParams(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dw = DireWolfLive(channels=2, pty=HAS_SERIAL)

    @classmethod
    def tearDownClass(cls):
        cls.dw.close()

    def tcp(self, **kw):
        since = self.dw.mark()
        port = make_port(KissTCP, port_cfg('KISSTCP', (HOST, self.dw.kiss_port), **kw))
        self.addCleanup(port.close_device)
        self.assertTrue(port.device_is_running, self.dw.snapshot()[-5:])
        return port, since

    def test_tcp_channel_0(self):
        _port, since = self.tcp()
        self.assertEqual(self.dw.wait_kiss_sets(5, since), expect(0), self.dw.snapshot()[-12:])

    def test_tcp_channel_1(self):
        _port, since = self.tcp(parm_kiss_channel=1)
        self.assertEqual(self.dw.wait_kiss_sets(5, since), expect(1), self.dw.snapshot()[-12:])

    def test_tcp_limits(self):
        _port, since = self.tcp(parm_kiss_TXD=0, parm_kiss_Pers=255, parm_kiss_Slot=192, parm_kiss_Tail=219,
                                parm_kiss_F_Duplex=1)
        self.assertEqual(self.dw.wait_kiss_sets(5, since), expect(0, 0, 255, 192, 219, 1), self.dw.snapshot()[-12:])

    def test_tcp_overflow_clamped(self):
        with self.assertLogs(level='WARNING'):
            _port, since = self.tcp(parm_kiss_TXD=300, parm_kiss_Pers=-5, parm_kiss_Tail=256, parm_kiss_F_Duplex=2)
        self.assertEqual(self.dw.wait_kiss_sets(5, since), expect(0, 255, 0, 10, 255, 1), self.dw.snapshot()[-12:])

    def test_tcp_again_after_reopen(self):
        port, since = self.tcp(parm_kiss_TXD=44)
        self.dw.wait_kiss_sets(5, since)
        since = self.dw.mark()
        port._device_reopen()
        self.assertEqual(self.dw.wait_kiss_sets(5, since), expect(0, txd=44), self.dw.snapshot()[-12:])

    def test_dama_access(self):
        port, since = self.tcp(parm_kiss_channel=1)
        self.dw.wait_kiss_sets(5, since)
        since = self.dw.mark()
        self.assertTrue(port.set_kiss_access(255, 0))
        self.assertEqual(self.dw.wait_kiss_sets(2, since), [('Persistence', 255, 1), ('SlotTime', 0, 1)],
                         self.dw.snapshot()[-12:])

    @unittest.skipUnless(HAS_LIVE, 'needs R41-1 of DEV-TNC (KissTCP.reconfigure)')
    def test_tcp_change_goes_live(self):
        """ R41-1: a changed value reaches Dire Wolf on the same connection, no reconnect """
        port, since = self.tcp()
        self.dw.wait_kiss_sets(5, since)
        since = self.dw.mark()
        new_cfg = dict(port._port_cfg, parm_kiss_TXD=50, parm_kiss_Pers=200)
        pm = SimpleNamespace(ax25_ports={1: port}, _apply_display_keys=PortManager._apply_display_keys)
        with mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFG_fm_id', return_value=dict(new_cfg)):
            self.assertEqual(PortManager.apply_port_cfg(pm, 1), 'live')
        port._rx()                                          # one round of the port loop sends them
        got = self.dw.wait_kiss_sets(2, since)
        self.assertEqual(got[:2], [('TXDELAY', 50, 0), ('Persistence', 200, 0)], self.dw.snapshot()[-8:])
        self.assertEqual(self.dw.count('Attached to KISS TCP client', since), 0)     # same connection

    @unittest.skipUnless(HAS_SERIAL, 'needs pyserial')
    def test_pty(self):
        since = self.dw.mark()
        port = make_port(KISSSerial, port_cfg('KISSSER', (self.dw.pty, 9600), parm_kiss_channel=1,
                                              parm_kiss_TXD=255, parm_kiss_Pers=192, parm_kiss_F_Duplex=1))
        self.addCleanup(port.close_device)
        self.assertEqual(self.dw.wait_kiss_sets(5, since), expect(1, 255, 192, 10, 5, 1), self.dw.snapshot()[-12:])


if __name__ == '__main__':
    unittest.main()
