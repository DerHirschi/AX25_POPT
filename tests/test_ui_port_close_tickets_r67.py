"""
KOORDINATION>CORE-120 (fern_gui.md 5.1a): LocalClient.close() ends every open query_async ticket with exactly one
done(False, 'no connection to the core') inside close(), in the closing thread; a late answer of the core is
dropped after that. Before, the tickets were cleared without done (routing window frozen, a statistics request on
its way forever). Real LocalClient with the fake core of the facade tests.
"""
import threading
import unittest
from unittest.mock import patch

from core.ui_port import QUERIES, LocalClient
from core.ui_port.async_tickets import NO_CONNECTION
from core.ui_port.queries import query
from test_ui_port_query_async_r66 import Rec
from test_ui_port_s2_facade import fake_core

SLOW = 'test.close_slow'
GATE = threading.Event()


def setUpModule():
    query(SLOW, role='viewer', local_only=False, slow=True, args={'n': (int, 0)})(
        lambda core, n=0: (GATE.wait(5), {'n': n})[1])


def tearDownModule():
    QUERIES.pop(SLOW, None)
    GATE.set()


class TestCloseEndsTickets(unittest.TestCase):
    def setUp(self):
        from cfg import log_helpers
        p = patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60.0))
        p.start()
        self.addCleanup(p.stop)
        GATE.clear()
        self.addCleanup(GATE.set)
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_open_tickets_get_one_done_false_in_close(self):
        c = LocalClient(self.core)
        recs = [Rec() for _ in range(3)]
        tickets = [c.query_async(SLOW, {'n': i}, done=r) for i, r in enumerate(recs)]
        self.assertTrue(all(tickets))
        self.assertEqual([r.got for r in recs], [[], [], []])
        c.close()
        for r in recs:
            self.assertEqual(r.got, [(False, NO_CONNECTION, None)])
            self.assertEqual(r.threads, [threading.current_thread()])
        GATE.set()                                  # the jobs end now: their late answers are dropped
        self.core.ui_jobs.stop(2.0)
        self.assertEqual(c.poll(), 0)
        for r in recs:
            self.assertEqual(len(r.got), 1)

    def test_answered_but_not_polled_keeps_its_answer(self):
        """ an answer that came before close is delivered as it is (the first answer counts) """
        c = LocalClient(self.core)
        r = Rec()
        t = c.query_async(SLOW, {'n': 1}, done=r)
        c._tickets.answer(t, True, '', {'n': 1})
        c.close()
        self.assertEqual(r.got, [(True, '', {'n': 1})])

    def test_cancelled_ticket_gets_nothing(self):
        c = LocalClient(self.core)
        r = Rec()
        c.cancel(c.query_async(SLOW, {}, done=r))
        c.close()
        self.assertEqual(r.got, [])

    def test_a_raising_done_does_not_stop_close(self):
        c = LocalClient(self.core)
        ok = Rec()

        def bad(*_a):
            raise RuntimeError('window gone')
        c.query_async(SLOW, {'n': 1}, done=bad)
        c.query_async(SLOW, {'n': 2}, done=ok)
        with self.assertLogs(level='ERROR'):
            c.close()
        self.assertEqual(ok.got, [(False, NO_CONNECTION, None)])
        self.assertEqual(len(c._tickets), 0)

    def test_second_close_calls_nothing(self):
        c = LocalClient(self.core)
        r = Rec()
        c.query_async(SLOW, {}, done=r)
        c.close()
        c.close()
        self.assertEqual(len(r.got), 1)


if __name__ == '__main__':
    unittest.main()
