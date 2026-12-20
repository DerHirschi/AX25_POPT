"""
Multi-channel TNC: a slave port that restarts alone (DEV-Core CORE>AX25-8). The slave's close() must take
its entry off the master (keyed by TNC channel), and a new slave object on that channel is accepted.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports.ax25Port_Classes import RxBuf
from ax25.ax25_ports.ax25Port_MultiCH_TNC import MultiChannelTNC


def port(port_id, channel, master=-1):
    cfg = dict(parm_kiss_multi_ch=True, parm_kiss_multi_master=master)
    p = SimpleNamespace(port_id=port_id, tnc_channel=channel, port_typ='KISSTCP', device_is_running=True,
                        ende=False, device=object(), port_get_port_cfg=lambda: dict(cfg),
                        set_kiss_parm=lambda: None)
    return p


class TestSlaveRestart(unittest.TestCase):
    def setUp(self):
        self.master = port(1, 0)
        self.master.multi_ch_tnc = MultiChannelTNC(self.master, None)
        handler = SimpleNamespace(get_port_by_index=lambda i: self.master)
        self.handler = handler

    def slave(self, port_id=4, channel=2):
        s = port(port_id, channel, master=1)
        s.multi_ch_tnc = MultiChannelTNC(s, self.handler)
        self.assertTrue(s.multi_ch_tnc.init_multi_channel_tnc())
        return s

    def table(self):
        return dict(self.master.multi_ch_tnc._multi_ch_slave_ports.items())

    def test_close_removes_the_slave_entry(self):
        s = self.slave()
        self.assertIs(self.table()[2], s)
        s.multi_ch_tnc.multi_ch_close_master()
        self.assertEqual(self.table(), {})

    def test_slave_restarts_alone(self):
        old = self.slave()
        old.multi_ch_tnc.multi_ch_close_master()
        new = self.slave()
        self.assertIs(self.table()[2], new)

    def test_closed_object_left_behind_is_replaced(self):
        old = self.slave()
        old.ende, old.device_is_running = True, False       # closed without telling the master
        new = self.slave()
        self.assertIs(self.table()[2], new)

    def test_old_close_does_not_remove_the_new_slave(self):
        old = self.slave()
        old.ende = True
        new = self.slave()
        old.multi_ch_tnc.multi_ch_close_master()             # late close of the old object
        self.assertIs(self.table()[2], new)

    def test_running_slave_on_same_channel_still_refused(self):
        first = self.slave()
        with self.assertLogs(level='ERROR'):
            self.slave(port_id=5)
        self.assertIs(self.table()[2], first)



class TestMasterHandsRxToSlaves(unittest.TestCase):
    """ Only the master reads the device: frames of a slave channel go to that slave (DEV-TNC M1) """
    def setUp(self):
        self.master = port(1, 0)
        self.master.multi_ch_tnc = MultiChannelTNC(self.master, None)
        self.got = []
        s = port(4, 2, master=1)
        s.multi_ch_process_rx_buf = self.got.append
        s.multi_ch_tnc = MultiChannelTNC(s, SimpleNamespace(get_port_by_index=lambda i: self.master))
        self.assertTrue(s.multi_ch_tnc.init_multi_channel_tnc())
        self.slave = s

    def test_slave_channel_reaches_the_slave(self):
        buf = RxBuf()
        buf.tnc_channel, buf.raw_data = 2, b'x'
        self.assertTrue(self.master.multi_ch_tnc.multi_ch_rx(buf))
        self.assertEqual(self.got, [buf])

    def test_slave_and_plain_port_do_not_dispatch(self):
        buf = RxBuf()
        buf.tnc_channel = 2
        self.assertFalse(self.slave.multi_ch_tnc.multi_ch_rx(buf))
        plain = port(2, 0)
        plain.port_get_port_cfg = lambda: dict(parm_kiss_multi_ch=False, parm_kiss_multi_master=-1)
        plain_tnc = MultiChannelTNC(plain, None)
        self.assertFalse(plain_tnc.multi_ch_rx(buf))
        self.assertEqual(self.got, [])


if __name__ == '__main__':
    unittest.main()
