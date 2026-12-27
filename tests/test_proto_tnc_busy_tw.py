"""
Testwache P99 B (KOORDINATION): blind spec tests for TX_BESTAETIGUNG.md 5c, port part port.channel_busy_s()
(feature/tnc-p99-busy dea399bc1). The spec: a pull from the link, stored state only, no I/O; None without a
tracker, on error or when the method is missing; None means today's behaviour. Cases: no source, the 120 s cap
through the real tracker, a port without Dire Wolf (parm_tx_confirm off, no instance, no '-d o', full duplex),
the question during a port restart (reconnect), after the port closed, and no I/O while asking.
"""
import cli  # noqa: F401
from unittest import mock
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin
from core.ext_process.tx_confirm import TxConfirm

NAME = 'dw1'


class Manager:
    def __init__(self, argv=('direwolf', '-d', 'o')):
        self.inst = SimpleNamespace(name=NAME, spec=SimpleNamespace(argv=list(argv)))
        self.listeners = []

    def get_instance(self, name):
        return self.inst if name == NAME else None

    def add_log_listener(self, cb):
        self.listeners.append(cb)

    def remove_log_listener(self, cb):
        self.listeners.remove(cb)

    def log(self, line):
        for cb in list(self.listeners):
            cb(NAME, line)      # the real listener of attach(): stamps with time.monotonic()


class Base:
    def close_device(self):
        self.closed = True


class Port(TxConfirmPortMixin, Base):
    def __init__(self, manager=None, **cfg):
        self.port_id = 3
        self._port_cfg = dict(dict(parm_tx_confirm='ptt', parm_ext_instance=NAME, parm_kiss_channel=0), **cfg)
        self._popt_handler = SimpleNamespace(get_ext_process=lambda: manager)
        self.io = 0

    def is_multi_ch_slave(self):
        return False

    def _send(self, *a):                # any I/O would count here
        self.io += 1


class Clock:
    """ virtual clock for the tracker AND for attach(), which stamps lines with time.monotonic() """
    def __init__(self):
        self.now = 5000.0

    def __call__(self):
        return self.now



class PortBusy(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patcher = mock.patch('core.ext_process.tx_confirm.time.monotonic', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def started(self, **cfg):
        m = Manager()
        p = Port(m, **cfg)
        p._txc_start()
        p._txc._clock = self.clock
        return m, p

    def test_no_source(self):
        p = Port(None)
        self.assertIsNone(p.channel_busy_s())
        p._txc_start()                  # no manager: no tracker
        self.assertIsNone(p.channel_busy_s())

    def test_tracker_without_method_or_with_error(self):
        p = Port(None)
        p._txc = SimpleNamespace()
        self.assertIsNone(p.channel_busy_s())
        p._txc = SimpleNamespace(channel_busy=lambda: 1 / 0)
        self.assertIsNone(p.channel_busy_s())
        p._txc = SimpleNamespace(channel_busy='2.0')
        self.assertIsNone(p.channel_busy_s(), 'not callable')

    def test_value_is_float(self):
        p = Port(None)
        p._txc = SimpleNamespace(channel_busy=lambda: 3)
        got = p.channel_busy_s()
        self.assertIsInstance(got, float)
        self.assertEqual(got, 3.0)

    def test_odd_values_never_raise(self):
        p = Port(None)
        for v in ('x', object(), [1]):
            p._txc = SimpleNamespace(channel_busy=lambda v=v: v)
            self.assertIsNone(p.channel_busy_s())

    def test_real_tracker_edges_and_cap(self):
        m, p = self.started()
        clock = self.clock
        self.assertIsNone(p.channel_busy_s())
        m.log('DCD 0 = 1')
        clock.now += 2.0
        self.assertAlmostEqual(p.channel_busy_s(), 2.0, places=3)
        clock.now += 118.0
        self.assertAlmostEqual(p.channel_busy_s(), 120.0, places=3)
        clock.now += 1.0
        self.assertIsNone(p.channel_busy_s(), 'stuck DCD past the cap is not trusted')
        m.log('DCD 0 = 0')
        m.log('DCD 0 = 1')
        clock.now += 1.0
        self.assertAlmostEqual(p.channel_busy_s(), 1.0, places=3)

    def test_other_channel_of_the_instance(self):
        m, p = self.started(parm_kiss_channel=1)
        m.log('DCD 0 = 1')
        self.clock.now += 1
        self.assertIsNone(p.channel_busy_s())
        m.log('DCD 1 = 1')
        self.clock.now += 1
        self.assertAlmostEqual(p.channel_busy_s(), 1.0, places=3)

    def test_port_without_direwolf(self):
        for cfg, mgr in ((dict(parm_tx_confirm='off'), Manager()), (dict(parm_ext_instance=''), Manager()),
                         (dict(parm_kiss_F_Duplex=1), Manager()), ({}, Manager(argv=('direwolf',))),
                         (dict(parm_ext_instance='other'), Manager())):
            with self.subTest(cfg=cfg):
                p = Port(mgr, **cfg)
                p._txc_start()
                mgr.log('DCD 0 = 1')
                self.assertIsNone(p._txc)
                self.assertIsNone(p.channel_busy_s())

    def test_during_reconnect(self):
        """ port restart (init again, _txc_start on the same tracker): the busy start is gone """
        m, p = self.started()
        clock = self.clock
        m.log('DCD 0 = 1')
        clock.now += 1
        self.assertIsNotNone(p.channel_busy_s())
        p._txc_start()
        self.assertIsNone(p.channel_busy_s(), 'restart clears')
        m.log('DCD 0 = 1')
        clock.now += 0.5
        self.assertAlmostEqual(p.channel_busy_s(), 0.5, places=3, msg='after the restart the lines count again')

    def test_after_close(self):
        m, p = self.started()
        m.log('DCD 0 = 1')
        p.close_device()
        self.assertIsNone(p.channel_busy_s())
        self.assertEqual(m.listeners, [], 'detached from the log')
        m.log('DCD 0 = 1')
        self.assertIsNone(p.channel_busy_s())

    def test_closed_between_read_and_call(self):
        """ the port thread may close while the link asks: a tracker reference taken once, no AttributeError """
        m, p = self.started()

        class T:
            def channel_busy(inner):
                p._txc_stop()
                return 1.5
        p._txc = T()
        self.assertEqual(p.channel_busy_s(), 1.5)

    def test_no_io(self):
        m, p = self.started()
        m.log('DCD 0 = 1')
        for _ in range(50):
            p.channel_busy_s()
        self.assertEqual(p.io, 0)


if __name__ == '__main__':
    unittest.main()
