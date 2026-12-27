"""NETMAP-LEER (R73, live: a station with core rounds up to 2.5 s): the routing window asked routing.health once
over query_async (local wait 0.5 s). A timeout gave _health_done(False, ...), that set _present False for good, and
the tasker never asked anything again - every tab stayed empty, without a traceback.

  * ok False (timeout, refusal, no connection) is 'unknown' (_present None): asked again after HEALTH_RETRY_S[0],
    the wait doubling up to HEALTH_RETRY_S[1]; a later answer present True brings the data
  * only a real answer present False is for good (rt_no_engine, nothing asked any more)
  * has_routing() without an answer says False but keeps it unknown
Tk-free (the window by __new__, as tests/test_gui_routing_async); calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui.routing import routing_window as rw
from test_gui_routing_async import FakeMonitor, FakeTab

SNAP = {'time': 5.0, 'parts': ['status', 'nodes'], 'nodes': [{'call': 'MD2ABC'}]}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t

    def strftime(self, fmt):
        return '12:00:00'


class Base(unittest.TestCase):
    def setUp(self):
        self.asked = []

        def ask(owner, name, done, /, **args):
            self.asked.append((name, args, done))
            return len(self.asked)
        self.clock = Clock()
        self.sync = []
        patches = [mock.patch.object(rw, 'core_query_async', side_effect=ask),
                   mock.patch.object(rw, 'core_query', side_effect=lambda o, n, **a: self.sync.append(n)),
                   mock.patch.object(rw, 'core_query_cancel'),
                   mock.patch.object(rw, 'time', self.clock)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.tab = FakeTab()
        win = rw.RoutingWindow.__new__(rw.RoutingWindow)
        win._quit = False
        win._getTabStr = str
        win.status = []
        win.set_status = lambda text, tag='': win.status.append(text)
        win._present, win._health_ticket = None, 0
        win._health_again_at, win._health_wait_s = 0.0, rw.HEALTH_RETRY_S[0]
        win.runner = SimpleNamespace(poll=lambda: False)
        win.monitor = FakeMonitor()
        win._next_trace = win._next_data = 0.0
        win._tab_snap_time, win._pending_select, win.snap = {}, {}, None
        win._snap_ticket = win._frames_ticket = 0
        win.visible_tab = lambda: self.tab
        self.win = win
        win._ask_health()                               # what __init__ does

    def names(self):
        return [n for n, _a, _d in self.asked]

    def answer(self, name, value, ok=True):
        done = [d for n, _a, d in self.asked if n == name][-1]
        done(ok, '' if ok else 'QueryTimeout: no answer', freeze(value) if value is not None else None)

    def later(self, seconds):
        self.clock.t += seconds
        self.win.tasker()


class TestHealthRetry(Base):
    def test_timeout_then_present_brings_the_data(self):
        self.answer('routing.health', None, ok=False)           # the 0.5 s ran out
        self.assertIsNone(self.win._present)
        self.later(0.5)
        self.assertEqual(self.names(), ['routing.health'])     # not yet: the wait is 2 s
        self.later(2.0)
        self.assertEqual(self.names(), ['routing.health'] * 2)  # asked again
        self.answer('routing.health', {'present': True})
        self.assertIs(self.win._present, True)
        self.later(0.5)
        self.assertIn('routing.snapshot', self.names())
        self.answer('routing.snapshot', SNAP)
        self.assertEqual(self.tab.shown[-1]['nodes'][0]['call'], 'MD2ABC')     # the data appear
        self.assertEqual(self.win.status, [])                   # never 'no engine'

    def test_refusal_and_lost_connection_are_unknown_too(self):
        for error_value in (None, 'not a mapping'):
            self.answer('routing.health', error_value, ok=False)
            self.assertIsNone(self.win._present)
            self.later(60)
        self.answer('routing.health', 'garbage')                # ok but no mapping: unknown as well
        self.assertIsNone(self.win._present)

    def test_wait_doubles_up_to_the_limit(self):
        waits = []
        for _i in range(7):
            self.answer('routing.health', None, ok=False)
            n, start = len(self.asked), self.clock.t
            for _step in range(200):                    # bounded: the old code never asks again
                if len(self.asked) > n:
                    break
                self.later(0.5)
            waits.append(self.clock.t - start)
        self.assertEqual(waits, [2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0])

    def test_one_ask_at_a_time(self):
        self.later(60)
        self.assertEqual(self.names(), ['routing.health'])     # the first one still open: nothing more

    def test_present_false_is_for_good(self):
        self.answer('routing.health', {'present': False})
        self.assertIs(self.win._present, False)
        self.assertEqual(self.win.status, ['rt_no_engine'])
        for _i in range(10):
            self.later(60)
        self.assertEqual(self.names(), ['routing.health'])     # never asked again, no snapshot either

    def test_has_routing_without_answer_stays_unknown(self):
        self.win._health_ticket = 0
        self.assertFalse(self.win.has_routing())                # core_query gave None
        self.assertIsNone(self.win._present)
        with mock.patch.object(rw, 'core_query', return_value=freeze({'present': True})):
            self.assertTrue(self.win.has_routing())
        self.assertIs(self.win._present, True)


if __name__ == '__main__':
    unittest.main()
