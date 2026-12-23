"""
Multi-channel TNC: a slave port that restarts alone (DEV-Core CORE>AX25-8). The slave's close() must take
its entry off the master (keyed by TNC channel), and a new slave object on that channel is accepted.
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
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
        second = port(5, 2, master=1)
        second.multi_ch_tnc = MultiChannelTNC(second, self.handler)
        with self.assertLogs(level='ERROR'):
            # L10 (gap audit r42 part 2): refused means not started, no longer True
            self.assertFalse(second.multi_ch_tnc.init_multi_channel_tnc())
        self.assertIs(self.table()[2], first)


if __name__ == '__main__':
    unittest.main()


class TestMasterRxDispatch(unittest.TestCase):
    """ PRIO 39 M1: the master hands frames of other TNC channels to the slave of that channel """
    def setUp(self):
        self.master = port(1, 0)
        self.master.multi_ch_tnc = MultiChannelTNC(self.master, None)
        self.got = []
        slave = port(4, 2, master=1)
        slave.multi_ch_process_rx_buf = self.got.append
        self.master.multi_ch_tnc.init_multi_channel_slave(2, slave)

    @staticmethod
    def buf(channel):
        from ax25.ax25_ports.ax25Port_Classes import RxBuf
        b = RxBuf()
        b.tnc_channel, b.raw_data = channel, b'x'
        return b

    def test_frame_reaches_slave(self):
        b = self.buf(2)
        self.assertTrue(self.master.multi_ch_tnc.multi_ch_rx(b))
        self.assertEqual(self.got, [b])

    def test_channel_without_slave_dropped(self):
        self.assertFalse(self.master.multi_ch_tnc.multi_ch_rx(self.buf(5)))
        self.assertEqual(self.got, [])

    def test_slave_and_plain_port_do_not_dispatch(self):
        handler = SimpleNamespace(get_port_by_index=lambda i: self.master)
        s = port(5, 3, master=1)
        s.multi_ch_tnc = MultiChannelTNC(s, handler)
        self.assertFalse(s.multi_ch_tnc.multi_ch_rx(self.buf(2)))
        plain = port(6, 0)
        plain.port_get_port_cfg = lambda: {}
        plain.multi_ch_tnc = MultiChannelTNC(plain, None)
        self.assertFalse(plain.multi_ch_tnc.multi_ch_rx(self.buf(2)))
        self.assertEqual(self.got, [])

