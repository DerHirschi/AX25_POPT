"""
P182 layer A, the port part (DIREWOLF>CORE-17, Core's design): ax25Port._radio_out asks the TX lock between ports
(core/ext_process/tx_lock) after the port group; held frames wait in _txlock_hold of the sending port, drained by
its own loop; is_frame_pending True only while held; close / device restart drop them and release the claims; a
rule change releases the claims; without a rule the TX path asks nothing (Gegenprobe). Dire Wolf's PTT / DCD lines
are a source (tx_confirm_port). No radio, no process: bare port objects, the clock injected.
Calls are free inventions (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports.ax25Port import AX25Port, TXLOCK_HOLD_MAX
from ax25.ax25_ports.tx_confirm_port import TxConfirmPortMixin
from core.ext_process import tx_lock
from core.ext_process.tx_confirm import TxConfirm


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class KissLike(TxConfirmPortMixin, AX25Port):
    """ as KissTCP / KISSSerial: the TX confirmation mixin before AX25Port """


def make_port(pid, sent, master=None, tnc_channel=0):
    p = object.__new__(KissLike)
    p.port_id = pid
    p._logTag = ''
    p.tnc_channel = tnc_channel
    p.port_group = None
    p.portGroup_ports = {}
    p.dualPort_primaryPort = None
    p._group_hold = deque()
    p._group_tx_lock = threading.RLock()
    p._port_cfg = {'parm_baud': 1200, 'parm_kiss_TXD': 30, 'parm_kiss_Tail': 15}
    p.tx_out = lambda frame, ch=0, pid=pid: sent.append((pid, ch, frame.name))
    p.is_multi_ch_slave = lambda: master is not None
    p.multi_ch_tnc = SimpleNamespace(multi_ch_master_port=master)
    return p


def frame(name):
    return SimpleNamespace(name=name, data_bytes=b'x' * 20)


class Base(unittest.TestCase):
    def setUp(self):
        tx_lock.ACTIVE = None
        self.addCleanup(setattr, tx_lock, 'ACTIVE', None)
        self.clock = Clock()
        self.sent = []

    def install(self, *rules):
        self.assertEqual(tx_lock.install([tx_lock.new_rule(**r) for r in rules], clock=self.clock), [])
        return tx_lock.ACTIVE


class TestFactory(Base):
    def test_no_rule_asks_nothing(self):
        """ factory: no lock, no queue, no guard - tx() goes straight out """
        p = make_port(1, self.sent)
        p._group_guard = mock.Mock(side_effect=AssertionError('guard taken'))
        with mock.patch.object(tx_lock.TxLock, 'claim', side_effect=AssertionError('claim asked')), \
                mock.patch.object(port_mod, 'deque', side_effect=AssertionError('queue made')):
            for n in range(5):
                p.tx(frame(f'f{n}'))
            p._txlock_drop('port closed', gone=True)
        self.assertEqual([s[2] for s in self.sent], ['f0', 'f1', 'f2', 'f3', 'f4'])
        self.assertIsNone(p._txlock_hold)
        self.assertIsNone(p.txlock_pending(None))

    def test_gegenprobe_with_a_rule_the_probe_fires(self):
        """ the probe above sees a claim: with a rule the same tx() asks it """
        self.install(dict(ports=[1, 2]))
        p = make_port(1, self.sent)
        with mock.patch.object(tx_lock.TxLock, 'claim', side_effect=AssertionError('claim asked')):
            with self.assertRaises(AssertionError):
                p.tx(frame('f'))

    def test_install_empty_or_off_is_factory(self):
        self.install(dict(ports=[1, 2]))
        self.assertEqual(tx_lock.install([]), [])
        self.assertIsNone(tx_lock.ACTIVE)
        self.install(dict(ports=[1, 2]))
        self.assertEqual(tx_lock.install([tx_lock.new_rule(ports=[1, 2], on=False)]), [])
        self.assertIsNone(tx_lock.ACTIVE)
        lock = self.install(dict(ports=[1, 2]))
        self.assertTrue(tx_lock.install([{'ports': [1]}]))         # an error: the old rules stay
        self.assertIs(tx_lock.ACTIVE, lock)


class TestHold(Base):
    def setUp(self):
        super().setUp()
        self.lock = self.install(dict(ports=[1, 2], hold_ms=300))
        self.p1, self.p2 = make_port(1, self.sent), make_port(2, self.sent)

    def busy_2(self):
        self.lock.note(2, 'tx', True, self.clock())

    def test_held_while_the_other_sends_then_in_order(self):
        self.busy_2()
        a, b = frame('a'), frame('b')
        self.p1.tx(a)
        self.p1.tx(b)
        self.assertEqual(self.sent, [])
        self.assertEqual(a.tx_frame_id[0], 'txlock')
        self.assertIs(self.p1.is_frame_pending(a.tx_frame_id), True, 'T1 waits while held')
        self.p1._txlock_drain()
        self.assertEqual(self.sent, [], 'still busy')
        self.lock.note(2, 'tx', False, self.clock())
        self.clock.t += 0.2
        self.p1._txlock_drain()
        self.assertEqual(self.sent, [], 'hold_ms after PTT-off')
        self.clock.t += 0.2
        self.p1._txlock_drain()
        self.assertEqual(self.sent, [(1, 0, 'a'), (1, 0, 'b')])
        self.assertIsNone(a.tx_frame_id, 'the write gives its own id')
        self.assertFalse(self.p1._txlock_hold)

    def test_order_kept_behind_held_frames(self):
        self.busy_2()
        self.p1.tx(frame('a'))
        self.lock.note(2, 'tx', False, self.clock())
        self.clock.t += 1.0                                        # free again
        self.p1.tx(frame('b'))                                     # the lock is free, but 'a' waits
        self.assertEqual(self.sent, [])
        self.p1._txlock_drain()
        self.assertEqual([s[2] for s in self.sent], ['a', 'b'])

    def test_tx_handler_drains_first_and_stays_busy(self):
        self.busy_2()
        self.p1.tx(frame('a'))
        self.p1._device_tx_ready = lambda: True
        self.p1._tx_connection_buf = mock.Mock(side_effect=AssertionError('links asked while frames held'))
        self.assertTrue(self.p1._tx_handler())
        self.assertEqual(self.sent, [])

    def test_cap_drops_the_oldest(self):
        self.busy_2()
        frames = [frame(f'f{n}') for n in range(TXLOCK_HOLD_MAX + 1)]
        with self.assertLogs(port_mod.logger, 'WARNING') as logs:
            for f in frames:
                self.p1.tx(f)
        self.assertEqual(len(self.p1._txlock_hold), TXLOCK_HOLD_MAX)
        self.assertIs(self.p1.is_frame_pending(frames[0].tx_frame_id), False, 'dropped: T1 runs')
        self.assertIs(self.p1.is_frame_pending(frames[-1].tx_frame_id), True)
        self.assertIn('oldest dropped', logs.output[0])

    def test_restart_drops_and_releases(self):
        self.p1.tx(frame('x'))                         # claimed: port 1 is on air
        self.assertIn(1, self.lock._claim)
        self.busy_2()
        a = frame('a')
        self.p1.tx(a)
        self.assertTrue(self.p1._txlock_hold)
        with self.assertLogs(port_mod.logger, 'INFO') as logs:
            self.p1._txlock_drop('device lost')
        self.assertFalse(self.p1._txlock_hold)
        self.assertIs(self.p1.is_frame_pending(a.tx_frame_id), False)
        self.assertNotIn(1, self.lock._claim)
        self.assertIn('device lost, 1 frames held by the TX lock dropped', logs.output[0])

    def test_close_is_gone(self):
        self.busy_2()
        self.p2._txlock_drop('port closed', gone=True)
        self.p1.tx(frame('a'))
        self.assertEqual(self.sent, [(1, 0, 'a')], 'a stopped port locks nothing')

    def test_rule_change_releases_claims(self):
        self.p2.tx(frame('x'))
        self.assertIn(2, self.lock._claim)
        self.install(dict(ports=[1, 2], hold_ms=0))
        self.assertEqual(self.lock._claim, {})
        self.p1.tx(frame('a'))
        self.assertEqual(self.sent[-1], (1, 0, 'a'))

    def test_hold_from_another_thread(self):
        self.busy_2()
        threads = [threading.Thread(target=lambda n=n: self.p1.tx(frame(f't{n}'))) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.p1._txlock_hold), 8)
        self.assertEqual(len(self.p1._txlock_ids), 8)


class TestPaths(Base):
    def test_multi_channel_slave_asks_with_its_own_id(self):
        """ DIREWOLF>CORE-17 a: the slave goes through its master's tx_out on its tnc_channel, the lock is asked
            for the slave (the radio channel it sends on), not for the master """
        lock = self.install(dict(ports=[2, 3]))
        master = make_port(1, self.sent)
        slave = make_port(2, self.sent, master=master, tnc_channel=1)
        lock.note(3, 'tx', True, self.clock())
        slave.tx(frame('s'))
        master.tx(frame('m'))
        self.assertEqual(self.sent, [(1, 0, 'm')])
        self.assertTrue(slave._txlock_hold)
        self.assertFalse(master._txlock_hold)
        lock.gone(3)
        slave._txlock_drain()
        self.assertEqual(self.sent[-1], (1, 1, 's'), "through the master's tx_out on the slave's channel")

    def test_group_first_then_the_lock(self):
        lock = self.install(dict(ports=[1, 2]))
        member = make_port(1, self.sent)
        member.port_group = SimpleNamespace(tx_claim=mock.Mock(return_value=True))
        lock.note(2, 'tx', True, self.clock())
        self.assertTrue(member._group_tx_now(frame('g')), 'the group took it')
        member.port_group.tx_claim.assert_called_once()
        self.assertEqual(self.sent, [])
        self.assertEqual(len(member._txlock_hold), 1, "in the member's TX lock hold")
        member.port_group.tx_claim.return_value = False
        self.assertFalse(member._group_tx_now(frame('h')), 'the group holds it: the lock is not asked')
        self.assertEqual(len(member._txlock_hold), 1)

    def test_is_frame_pending_of_other_frames_unchanged(self):
        p = make_port(1, self.sent)
        self.assertIsNone(p.is_frame_pending(None))
        self.assertIsNone(p.is_frame_pending(7), 'no tracker: as before')
        p._txc = SimpleNamespace(is_waiting=lambda fid: fid == 7)
        self.assertIs(p.is_frame_pending(7), True)
        self.assertIs(p.is_frame_pending(('txlock', 1)), False, 'never held here')


class TestSource(Base):
    def test_dire_wolf_lines_feed_the_lock(self):
        lock = self.install(dict(ports=[1, 2], events='both'))
        p2 = make_port(2, self.sent)
        tracker = TxConfirm(channel=0, name='port 2', clock=self.clock)
        p2._txc_lock_source(tracker)
        tracker.feed('PTT 0 = 1', t=self.clock())
        self.assertTrue(lock.state(1)['locked'])
        tracker.feed('PTT 0 = 0', t=self.clock())
        self.clock.t += 1.0
        tracker.feed('DCD 0 = 1', t=self.clock())
        self.assertEqual(lock.state(1)['by'][0][1], 'rx')
        tracker.instance_gone()
        self.assertFalse(lock.state(1)['locked'], 'its Dire Wolf stopped: nothing locks through it')

    def test_no_rule_no_cost_and_broken_listener(self):
        p2 = make_port(2, self.sent)
        tracker = TxConfirm(channel=0, name='port 2', clock=self.clock)
        p2._txc_lock_source(tracker)
        tracker.feed('PTT 0 = 1', t=self.clock())               # ACTIVE None: nothing
        tracker.on_sig = mock.Mock(side_effect=RuntimeError('broken'))
        tracker.feed('PTT 0 = 0', t=self.clock())
        self.assertEqual(tracker.signals()['ptt'][0], False, 'the tracker goes on')


if __name__ == '__main__':
    unittest.main()
