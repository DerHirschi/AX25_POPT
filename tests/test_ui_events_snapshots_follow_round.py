"""
Live (v.100, KOORDINATION): "UI events: queue of 'snapshots' full (2000)" from 17:03 on, 737 events dropped by
20:09 (livepath, alarm). The snapshots' subscription belonged to the thread of the first core round; R81 moves the
beat between the Tk thread and the own core_tasker thread (close the GUI only, the GUI comes back), drain_owned
in the new thread skipped it - nobody drained it, its 2000 entries stayed, the snapshots marked dirty by those
events waited for their refresh_s.

Now the core round's own subscription follows the beating thread (follow_round). A client's subscription never
does (its collector owns it), and another subscriber never lost anything: every subscription has its own queue.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import queries
from core.ui_port.events import UiEvents


def fake_snapshot():
    return SimpleNamespace(dirty_on=frozenset({'alarm', 'livepath'}), refresh_s=3600.0, fnc=lambda core: {'n': 1},
                           local_only=True, role='viewer')


def in_thread(fnc, name):
    th = threading.Thread(target=fnc, name=name)
    th.start()
    th.join(5)
    return th


class FollowRound(unittest.TestCase):
    def setUp(self):
        self.bus = UiEvents(maxlen=50)
        p = mock.patch.dict(queries.SNAPSHOTS, {'zz_test': fake_snapshot()}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.snaps = queries.Snapshots(SimpleNamespace(), self.bus)

    def rounds(self, n, per_round=20):
        for _ in range(n):
            in_thread(lambda: [self.bus.publish('alarm', name='bell', on=True) for _ in range(per_round)], 'worker')
            self.bus.drain_owned()              # the core round, now in this thread
            self.snaps._dirty.discard('zz_test')

    def test_the_beat_moves_the_queue_follows(self):
        in_thread(self.snaps.refresh, 'tk_main')            # first round in the old thread (gone afterwards)
        sub = self.snaps._sub
        self.assertTrue(sub.follow_round)
        with self.assertLogs('PoPT', 'INFO'):
            self.rounds(10)                                  # 200 events, queue max 50
        self.assertIs(sub.owner, threading.current_thread())
        self.assertEqual((sub.dropped, sub.waiting()), (0, 0))
        self.assertEqual(sub.delivered, 200)

    def test_dirty_marks_arrive(self):
        in_thread(self.snaps.refresh, 'tk_main')
        self.snaps._dirty.clear()
        in_thread(lambda: self.bus.publish('livepath', ch_id=1), 'worker')
        self.bus.drain_owned()
        self.assertIn('zz_test', self.snaps._dirty)

    def test_a_client_subscription_never_follows(self):
        owner = in_thread(lambda: None, 'collector')
        sub = self.bus.subscribe(lambda k, f: None, name='net1:gui', owner=owner, client='net1', role='admin',
                                 follow_round=True)
        self.assertFalse(sub.follow_round)
        in_thread(lambda: self.bus.publish('alarm', name='bell', on=True), 'worker')
        self.bus.drain_owned()
        self.assertIs(sub.owner, owner)
        self.assertEqual(sub.waiting(), 1)

    def test_others_lose_nothing(self):
        """ the question of the coordination: a full snapshots queue never takes events of a live client """
        got = []
        live = self.bus.subscribe(lambda k, f: got.append(k), name='tk')
        stuck = self.bus.subscribe(lambda k, f: None, name='stuck', owner=in_thread(lambda: None, 'gone'))
        for _ in range(3):
            in_thread(lambda: [self.bus.publish('alarm', name='bell', on=True) for _ in range(40)], 'worker')
            live.drain(max_n=1000)
        self.assertGreater(stuck.dropped, 0)
        self.assertEqual((len(got), live.dropped), (120, 0))

    def test_skip_is_kept(self):
        in_thread(self.snaps.refresh, 'tk_main')
        sub = self.snaps._sub
        old = sub.owner
        self.bus.drain_owned(skip=(sub,))
        self.assertIs(sub.owner, old)


if __name__ == '__main__':
    unittest.main()
