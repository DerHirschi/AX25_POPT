"""
Port group (Dual-Port), fix round D0 (DEV-AX25/berichte/ANALYSE_DUALPORT.md §1.10, user decision N35).
Real AX25Port dual-port methods on port objects without device, thread or core (object.__new__);
time is a virtual clock. Frames are encoded with the real codec. Calls are fictional (MD<n>xxx).
"""
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port


class Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now


def make_port(pid):
    p = object.__new__(AX25Port)
    p.port_id = pid
    p._logTag = ''
    p.dualPort_primaryPort = p.dualPort_secondaryPort = None
    p.dualPort_cfg = {}
    p.dualPort_monitor_buf = []
    p.dualPort_monitor_lock = __import__('threading').Lock()
    p.port_group = None
    p.portGroup_ports = {}
    p._group_hold = deque()
    p._group_rx_queue = deque()
    p.tnc_channel = 0
    p.sent = []
    p.tx_out = lambda fr, ch=0, p=p: p.sent.append(bytes(fr.data_bytes))
    p.is_multi_ch_slave = lambda: False
    p._port_cfg = {'parm_TXD': 400 + 100 * pid, 'parm_baud': 1200, 'parm_kiss_TXD': 30, 'parm_kiss_Tail': 15}
    p._parm_digi_TXD = 1600
    p._TXD = p._digi_TXD = 0.0
    p.mh = []
    p.handled = []
    p._mh_input = lambda conf, tx, copy=False, p=p: p.mh.append((p.port_id, copy))
    p._update_monitor = lambda **kw: None
    p.rx_handler = lambda frame, p=p: p.handled.append(bytes(frame.data_bytes))
    return p


def frame(src, ctl='SABMcByte', info=b''):
    f = AX25Frame()
    f.from_call.call = src
    f.to_call.call = 'MD9DST'
    f.ctl_byte.cmd = True
    getattr(f.ctl_byte, ctl)()
    f.encode_ax25frame()
    out = AX25Frame()
    out.decode_ax25frame(bytes(f.data_bytes))
    return out


class GroupCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        # filters use time.monotonic (review AX25-18), TXD time.time: both on the virtual clock
        patch = mock.patch.object(port_mod, 'time', SimpleNamespace(time=self.clock.time, monotonic=self.clock.time))
        patch.start()
        self.addCleanup(patch.stop)
        self.prim, self.sec = make_port(1), make_port(2)
        self.prim.set_dualPort({'primary_port_id': 1, 'secondary_port_id': 2}, self.sec)
        self.prim.port_group._clock = self.clock.time       # D1: filters live in PortGroup

    def rx(self, port, fr, dt=0.0):
        self.clock.now += dt
        port._rx_dualPort_handler(fr)

    @property
    def handled(self):
        self.prim._group_rx_drain()          # D1-4: the primary processes frames of other members in its loop
        return self.prim.handled


class TestCopyFilter(GroupCase):
    def test_copy_from_other_port_is_dropped(self):
        a = frame('MD1ABC')
        self.rx(self.prim, a)
        self.rx(self.sec, a, 0.3)
        self.assertEqual(len(self.handled), 1)

    def test_b1_repeat_on_same_port_is_processed(self):
        """ B1: the peer repeats its SABM after T1; before, the repeat was dropped as 'double' """
        a = frame('MD1ABC')
        self.rx(self.prim, a)
        self.rx(self.prim, a, 0.2)
        self.assertEqual(len(self.handled), 2)

    def test_b2_interleaved_copy_is_dropped(self):
        """ B2: A(prim) B(prim) A(sec) - before, the late copy of A passed """
        a, b = frame('MD1ABC'), frame('MD2XYZ')
        self.rx(self.prim, a)
        self.rx(self.prim, b, 0.1)
        self.rx(self.sec, a, 0.4)
        self.rx(self.sec, b, 0.1)
        self.assertEqual(self.handled, [bytes(a.data_bytes), bytes(b.data_bytes)])

    def test_b5_copy_only_in_port_statistic(self):
        """ B5: the dropped copy goes to the port statistic only (copy=True), not into the MH list """
        a = frame('MD1ABC')
        self.rx(self.prim, a)
        self.rx(self.sec, a, 0.3)
        self.assertEqual(self.prim.mh + self.sec.mh, [(1, False), (2, True)])

    def test_copy_after_window_is_a_new_frame(self):
        a = frame('MD1ABC')
        self.rx(self.prim, a)
        self.rx(self.sec, a, 1.6)
        self.assertEqual(len(self.handled), 2)

    def test_window_from_config(self):
        self.prim.port_group.cfg['dedup_ms'] = 3000
        a = frame('MD1ABC')
        self.rx(self.prim, a)
        self.rx(self.sec, a, 2.5)
        self.assertEqual(len(self.handled), 1)

    def test_repeat_then_copy_of_the_repeat(self):
        """ peer repeats (same port), the other receiver hears the repeat too: 2 processed, 2 dropped """
        a = frame('MD1ABC')
        self.rx(self.prim, a)
        self.rx(self.sec, a, 0.2)
        self.rx(self.prim, a, 3.0)
        self.rx(self.sec, a, 0.2)
        self.assertEqual(len(self.handled), 2)

    def test_memory_is_bounded(self):
        for i in range(300):
            self.rx(self.prim, frame('MD1ABC', 'SABMcByte') if i == 0 else frame(f'MD{i % 9 + 1}A{i:02d}'[:6]), 0.01)
        self.clock.now += 2
        self.rx(self.prim, frame('MD1QQQ'))
        self.assertEqual(len(self.prim.port_group._seen), 1)
        from ax25.ax25_ports import port_group
        with mock.patch.object(port_group, 'SEEN_MAX', 10):
            for i in range(50):
                self.rx(self.prim, frame(f'MD{i % 9 + 1}B{i:02d}'[:6]))
        self.assertLessEqual(len(self.prim.port_group._seen), 10)



class TestEchoFilter(GroupCase):
    def tx(self, port, fr):
        port._tx_dualPort_handler(fr)

    def test_echo_on_other_port_dropped(self):
        a = frame('MD1ABC')
        self.tx(self.prim, a)
        self.rx(self.sec, a, 0.5)
        self.assertEqual(self.handled, [])

    def test_b3_tx_on_secondary_object_is_filtered(self):
        """ B3: tx() on the secondary port object (beacon/UI on its port id); before, its echo passed """
        a = frame('MD1ABC')
        self.tx(self.sec, a)
        self.rx(self.prim, a, 0.5)
        self.rx(self.sec, a, 0.1)
        self.assertEqual(self.handled, [])

    def test_b9_echo_after_many_frames_still_filtered(self):
        """ B9: before, only the last 7 TX frames were kept, without time """
        first = frame('MD1ABC')
        self.tx(self.prim, first)
        for i in range(10):
            self.tx(self.prim, frame(f'MD{i % 9 + 1}TX{i}'[:6]))
        self.rx(self.sec, first, 1.0)
        self.assertEqual(self.handled, [])

    def test_echo_window_ends(self):
        a = frame('MD1ABC')
        self.tx(self.prim, a)
        self.rx(self.sec, a, 5.5)        # 4 s after the estimated END of the TX (D1-1)
        self.assertEqual(len(self.handled), 1)



class TestGroupTxd(GroupCase):
    def test_b7_rx_on_secondary_delays_primary(self):
        """ B7: before, only the receiving port waited; the primary (which sends) could key at once """
        self.sec._set_rx_TXD()
        now = self.clock.now
        self.assertAlmostEqual(self.prim._TXD, now + 0.5)          # primary's own parm_TXD
        self.assertAlmostEqual(self.sec._TXD, now + 0.6)
        self.assertAlmostEqual(self.prim._digi_TXD, now + 1.6)

    def test_single_port_unchanged(self):
        alone = make_port(3)
        alone._set_rx_TXD()
        self.assertAlmostEqual(alone._TXD, self.clock.now + 0.7)
        self.assertEqual(self.prim._TXD, 0.0)


if __name__ == '__main__':
    unittest.main()
