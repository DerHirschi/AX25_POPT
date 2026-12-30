import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 200 (PRP-136: on a slow link a small query like routing.health stood 11.7 s behind the parts of large
results): the sender thread and the threads that fetch parts waited at the same condition of the control lock, and
chance decided. Now a part waits while a small query of the sender waits - main > small > part > low (CORE-229
yielding stays low); after SMALL_AHEAD small ones that a part had to let pass, the part goes (no starving). And of
the open query_async places SMALL_RESERVE stay free for the small ones (slow, reveal, probe take the rest; the
core's bound is the same). Counter-check: a part treated like any request (part flag off) - the order tests fail.
Tk-free, no socket, RFC 5737 address. """
import threading
import time
import unittest
from unittest import mock

import core.routing.routing_ui_port  # noqa: F401  (registers routing.health)
from core.ui_port import queries
from core.ui_port.net import client as nc
from tests.test_net_client_ctl_busy_web56 import LinkCtl, client


def _waiter(lock, order, tag, **kw):
    def run():
        lock.acquire(False, **kw)
        order.append(tag)
        time.sleep(0.01)
        lock.release()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


def _held(lock):
    gate = threading.Event()
    started = threading.Event()

    def run():
        lock.acquire(False)
        started.set()
        gate.wait(5)
        lock.release()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    started.wait(2)
    return gate, th


class Order(unittest.TestCase):
    def order_once(self, part=True):
        """ a part waits first, then a small query; the holder lets go: who takes the line first """
        lock = nc._CtlLock()
        gate, th = _held(lock)
        order = []
        tp = _waiter(lock, order, 'part', part=part)
        time.sleep(0.02)
        ts = _waiter(lock, order, 'small', small=True)
        time.sleep(0.02)
        gate.set()
        for t in (th, tp, ts):
            t.join(2)
        return order

    def test_small_before_a_waiting_part(self):
        self.assertEqual([self.order_once()[0] for _ in range(10)], ['small'] * 10)

    def test_counter_check_a_plain_part_is_chance(self):
        """ the part as any request (before PRIO 200): it waited first and often goes first - not always small """
        firsts = [self.order_once(part=False)[0] for _ in range(10)]
        self.assertIn('part', firsts)

    def test_main_before_small(self):
        lock = nc._CtlLock()
        gate, th = _held(lock)
        order = []
        ts = _waiter(lock, order, 'small', small=True)
        time.sleep(0.02)
        threading.Timer(0.05, gate.set).start()
        self.assertTrue(lock.acquire(True, 2))
        order.append('main')
        lock.release()
        for t in (th, ts):
            t.join(2)
        self.assertEqual(order, ['main', 'small'])

    def test_no_counter_left_after_all(self):
        lock = nc._CtlLock()
        gate, th = _held(lock)
        order = []
        ths = [_waiter(lock, order, f'p{i}', part=True) for i in range(3)]
        ths += [_waiter(lock, order, f's{i}', small=True) for i in range(2)]
        time.sleep(0.05)
        gate.set()
        for t in ths + [th]:
            t.join(3)
        self.assertEqual(len(order), 5)
        self.assertEqual((lock._small_waiting, lock._parts_waiting, lock.locked()), (0, 0, False))


class NoStarving(unittest.TestCase):
    def test_a_part_goes_after_small_ahead(self):
        """ small queries one after the other, with a part waiting all the time: it goes after SMALL_AHEAD """
        lock = nc._CtlLock()
        order = []
        stop = threading.Event()

        def sender():
            while not stop.is_set():
                lock.acquire(False, small=True)
                order.append('s')
                time.sleep(0.005)
                lock.release()
        gate, th = _held(lock)
        tp = _waiter(lock, order, 'part', part=True)
        ts = threading.Thread(target=sender, daemon=True)
        ts.start()
        time.sleep(0.02)
        gate.set()
        tp.join(3)
        stop.set()
        ts.join(2)
        th.join(2)
        self.assertIn('part', order)
        self.assertLessEqual(order.index('part'), nc.SMALL_AHEAD, order[:10])

    def test_a_restarted_sender_never_locks_the_parts(self):
        """ CORE>PRP-24 (4): a new sender (_ensure_sender, new login) while the old one's small query still waits:
        both go, the counters are back to 0, a part after them goes through """
        lock = nc._CtlLock()
        gate, th = _held(lock)
        order = []
        old = _waiter(lock, order, 'old', small=True)
        new = _waiter(lock, order, 'new', small=True)
        time.sleep(0.02)
        gate.set()
        for t in (th, old, new):
            t.join(2)
        self.assertEqual(sorted(order), ['new', 'old'])
        self.assertEqual(lock._small_waiting, 0)
        part = _waiter(lock, order, 'part', part=True)
        part.join(2)
        self.assertEqual(order[-1], 'part')


class Yielding(unittest.TestCase):
    def test_a_yielding_small_one_stays_low(self):
        """ CORE-229 wins: low with small waits YIELD_QUIET_S after a GUI request, like any low one """
        lock = nc._CtlLock()
        with mock.patch.object(nc, 'YIELD_QUIET_S', 0.4):
            lock.acquire(True, 1)
            lock.release()
            t0 = time.monotonic()
            lock.acquire(False, low=True, small=True)
            took = time.monotonic() - t0
            lock.release()
        self.assertGreater(took, 0.3)

    def test_the_request_of_a_yielding_thread_is_not_small(self):
        c = client(LinkCtl(part_s=0.0))
        seen = []
        orig = c._ctl_lock.acquire

        def spy(main=False, timeout=None, low=False, small=False, part=False):
            seen.append((low, small, part))
            return orig(main, timeout, low=low, small=small, part=part)
        with mock.patch.object(c._ctl_lock, 'acquire', spy):
            def run():
                with c.yielding():
                    c._ctl_request(c._gen, 'query', {'name': 'monitor', 'args': {}}, small=True)
                c._ctl_request(c._gen, 'query', {'name': 'monitor', 'args': {}}, small=True)
            th = threading.Thread(target=run, daemon=True)
            th.start()
            th.join(5)
        self.assertEqual(seen[:2], [(True, False, False), (False, True, False)])    # then the line tuning ('parts')

    def test_plain_acquire_as_before(self):
        """ neither flag: the WEB-56 / CORE-229 way (their tests stay as they are) - no counter is touched """
        lock = nc._CtlLock()
        self.assertTrue(lock.acquire(False))
        lock.release()
        self.assertTrue(lock.acquire(True, 1))
        lock.release()
        self.assertEqual((lock._small_waiting, lock._parts_waiting, lock._small_ahead), (0, 0, 0))


class SlowLine(unittest.TestCase):
    """ a large result fetched in parts (part_s on the line each), small queries of the sender meanwhile: each waits
    at most for the part on the line, never behind the rest of the transfer """

    def waits(self, part_s, n=6, part_flag=True):
        ctl = LinkCtl(part_s=part_s, rows=2000)
        c = client(ctl)
        result = {}

        def big():
            _status, answer = c._ctl_request(c._gen, 'query', {'name': 'big', 'args': {}})
            result['value'] = c._pull(c._gen, 'big', answer)
        real = c._ctl_request

        def flag(gen, way, body, sent_matters=False, small=False, part=False):
            return real(gen, way, body, sent_matters, small=small, part=part and part_flag)
        waits = []
        with mock.patch.object(c, '_ctl_request', flag):
            tb = threading.Thread(target=big, daemon=True)
            tb.start()
            time.sleep(part_s * 1.5)

            def sender():
                for _ in range(n):
                    t0 = time.monotonic()
                    c._ctl_request(c._gen, 'query', {'name': 'routing.health', 'args': {}}, small=True)
                    waits.append(time.monotonic() - t0 - ctl.small_s)
                    time.sleep(part_s * 0.3)
            ts = threading.Thread(target=sender, daemon=True)
            ts.start()
            ts.join(60)
            tb.join(120)
        self.assertEqual(len(result['value']['rows']), 2000, 'the large result is whole')
        return waits

    def check(self, part_s):
        waits = self.waits(part_s)
        self.assertLessEqual(max(waits), part_s * 1.6, [round(w, 2) for w in waits])

    def test_line_0_1_s(self):
        self.check(0.1)

    def test_line_0_4_s(self):
        self.check(0.4)

    def test_counter_check_without_the_part_flag(self):
        """ the parts as before: a small query waits behind more than one part at least once """
        waits = self.waits(0.1, n=10, part_flag=False)
        self.assertGreater(max(waits), 0.1 * 1.6, [round(w, 2) for w in waits])


class SenderFlag(unittest.TestCase):
    def sent_small(self, name, body, probe=False, slow_names=None):
        c = client(LinkCtl(part_s=0.0))
        if slow_names is not None:
            c._slow_listed, c.slow_names = True, frozenset(slow_names)
        seen = {}

        def spy(gen, way, b, sent_matters=False, small=False, part=False):
            seen['small'] = small
            return 200, {'value': {}}
        ticket = c._tickets.new(name, lambda *_a: None)
        with mock.patch.object(c, '_ctl_request', spy):
            c._send_query(c._gen, ticket, name, body, probe)
        return seen['small']

    def test_which_query_is_small(self):
        self.assertTrue(self.sent_small('routing.health', {'name': 'routing.health', 'args': {}}))
        self.assertFalse(self.sent_small('routing.health', {'name': 'routing.health', 'reveal': True}))
        self.assertFalse(self.sent_small('routing.health', {'name': 'routing.health'}, probe=True))
        self.assertFalse(self.sent_small('no.such.query', {'name': 'no.such.query'}))
        slow = next((n for n, q in queries.QUERIES.items() if q.slow), None)
        if slow is not None:
            self.assertFalse(self.sent_small(slow, {'name': slow}))

    def test_remote_gui_names_from_the_cores_slow_list(self):
        """ hunt R82: the remote GUI has no area modules - most names are not in its registry (mh.alarm_cfg,
        routing.health there). The core's slow list decides for them; without it never small (fail closed) """
        name = 'md.remote_only'
        self.assertNotIn(name, queries.QUERIES)
        self.assertTrue(self.sent_small(name, {'name': name}, slow_names=['bbs.msg_list']))
        self.assertFalse(self.sent_small(name, {'name': name}, slow_names=[name]), 'slow at the core')
        self.assertFalse(self.sent_small(name, {'name': name}), 'no slow list: as slow')
        self.assertFalse(self.sent_small(name, {'name': name, 'reveal': True}, slow_names=[]))
        self.assertFalse(self.sent_small(name, {'name': name}, probe=True, slow_names=[]))

    def test_registry_wins_over_the_list(self):
        slow = next((n for n, q in queries.QUERIES.items() if q.slow), None)
        if slow is not None:
            self.assertFalse(self.sent_small(slow, {'name': slow}, slow_names=[]))
        self.assertTrue(self.sent_small('routing.health', {'name': 'routing.health'}, slow_names=['routing.health']))


class Reserve(unittest.TestCase):
    def test_big_ones_leave_places_for_small_ones(self):
        c = client(LinkCtl(part_s=0.0))
        c._ensure_sender = lambda: None              # nothing goes out: the places stay taken
        c._sendq = mock.Mock()
        top = nc.MAX_OPEN_ASYNC[c.origin]
        big = [c.query_async('monitor', reveal=True, done=lambda *_a: None) for _ in range(top)]
        self.assertEqual(sum(1 for t in big if t), top - nc.SMALL_RESERVE)
        small = [c.query_async('monitor', done=lambda *_a: None) for _ in range(top)]
        self.assertEqual(sum(1 for t in small if t), nc.SMALL_RESERVE, 'the reserve, then full as before')
        self.assertEqual(len(c._tickets._tickets), top, 'the bound stays the same')


if __name__ == '__main__':
    unittest.main()
