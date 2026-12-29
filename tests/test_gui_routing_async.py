import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, KOORDINATION>GUI-197 1): the routing window asks routing.snapshot and routing.frames over
query_async - no wait in the Tk thread, one ticket each at a time, the answers go to the visible tab and the
monitor; a client without query_async keeps the old way; closing cancels the tickets."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui.routing import routing_window as rw


class FakeTab:
    parts = ('nodes',)

    def __init__(self):
        self.shown = []
        self.dirty = False

    def update_snapshot(self, snap):
        self.shown.append(snap)


class FakeMonitor:
    def __init__(self):
        self.seq = 7
        self.fed = []
        self.collected = 0

    def feed(self, trace, decode):
        self.fed.append((trace, decode))

    def collect(self, fetch, decode):
        self.collected += 1
        self.feed(fetch(self.seq), decode)


def window(tab):
    win = rw.RoutingWindow.__new__(rw.RoutingWindow)
    win._quit = False
    win._present = True
    win.runner = SimpleNamespace(poll=lambda: False)
    win.monitor = FakeMonitor()
    win._next_trace = win._next_data = 0.0
    win._tab_snap_time = {}
    win._pending_select = {}
    win.snap = None
    win._snap_ticket = win._frames_ticket = 0
    win.visible_tab = lambda: tab
    return win


SNAP = {'time': 5.0, 'parts': ['status', 'nodes'], 'nodes': []}
FRAME = {'seq': 8, 'time': 1.0, 'dir': 'RX', 'call': 'MD2ABC', 'port': 1, 'raw': '00'}


class TestRoutingAsync(unittest.TestCase):
    def setUp(self):
        self.asked = []

        def ask(owner, name, done, /, **args):
            self.asked.append((name, args, done))
            return len(self.asked)
        patches = [mock.patch.object(rw, 'core_query_async', side_effect=ask),
                   mock.patch.object(rw, 'core_query', side_effect=AssertionError('waits in the Tk thread')),
                   mock.patch.object(rw, 'core_queries_forget')]
        self.forget = patches[2].start()
        for p in patches[:2]:
            p.start()
        for p in patches:
            self.addCleanup(p.stop)
        self.tab = FakeTab()
        self.win = window(self.tab)

    def answer(self, name, value, ok=True):
        done = [d for n, _a, d in self.asked if n == name][-1]
        done(ok, '' if ok else 'timeout', value)

    def test_no_wait_and_one_ticket_each(self):
        self.win.tasker()
        self.assertEqual(sorted(n for n, _a, _d in self.asked), ['routing.frames', 'routing.snapshot'])
        self.assertEqual(dict((n, a) for n, a, _d in self.asked)['routing.frames'], {'since': 7})
        self.assertEqual(dict((n, a) for n, a, _d in self.asked)['routing.snapshot'], {'parts': ['nodes', 'status']})
        self.win._next_trace = self.win._next_data = 0.0
        self.win.tasker()                               # both still open: nothing asked again
        self.assertEqual(len(self.asked), 2)

    def test_answers_reach_tab_and_monitor(self):
        self.win.tasker()
        self.answer('routing.snapshot', dict(SNAP))
        self.assertEqual(len(self.tab.shown), 1)
        self.assertEqual(self.tab.shown[0]['parts'], frozenset({'status', 'nodes'}))
        self.answer('routing.frames', {'entries': [FRAME], 'seq': 8, 'more': True})
        self.assertEqual(self.win.monitor.fed, [([(8, 1.0, 'RX', 'MD2ABC', 1, b'\x00')], False)])
        self.assertEqual(self.win._next_trace, 0.0)     # more in the core: asked again at the next tick
        self.win.tasker()
        self.assertEqual([n for n, _a, _d in self.asked].count('routing.frames'), 2)
        self.assertEqual([n for n, _a, _d in self.asked].count('routing.snapshot'), 1)   # its interval not over

    def test_same_snapshot_not_drawn_twice_failed_answer_frees_the_ticket(self):
        self.win.tasker()
        self.answer('routing.snapshot', dict(SNAP))
        self.win._next_data = 0.0
        self.win.tasker()
        self.answer('routing.snapshot', dict(SNAP))
        self.assertEqual(len(self.tab.shown), 1)
        self.win._next_data = 0.0
        self.win.tasker()
        self.answer('routing.snapshot', None, ok=False)
        self.assertEqual(self.win._snap_ticket, 0)

    def test_frozen_answers_like_dicts(self):
        """ GUI-2>GUI-48: a frozen answer (MappingProxyType, tuples) is shown, never written into """
        self.win.tasker()
        frozen = freeze(dict(SNAP))
        self.answer('routing.snapshot', frozen)
        self.assertEqual(len(self.tab.shown), 1)
        self.assertEqual(self.tab.shown[0]['parts'], frozenset({'status', 'nodes'}))
        self.assertEqual(list(frozen['parts']), ['status', 'nodes'])       # the answer itself untouched
        self.answer('routing.frames', freeze({'entries': [FRAME], 'seq': 8, 'more': False}))
        self.assertEqual(self.win.monitor.fed, [([(8, 1.0, 'RX', 'MD2ABC', 1, b'\x00')], False)])

    def test_close_cancels_and_drops_late_answers(self):
        self.win.tasker()
        self.win._gui_root = SimpleNamespace(toplevel_manager=SimpleNamespace(routingTab_win=None),
                                             add_win_gc=lambda w: None)
        self.win._window = SimpleNamespace(withdraw=lambda: None)
        self.win.runner = SimpleNamespace(stop=lambda: None)
        self.win._tabs = {}
        self.win.close()
        self.forget.assert_called_once_with(self.win)
        self.answer('routing.snapshot', dict(SNAP))
        self.answer('routing.frames', {'entries': [FRAME], 'seq': 8})
        self.assertEqual((self.tab.shown, self.win.monitor.fed), ([], []))


class TestOldWay(unittest.TestCase):
    """ a client without query_async (core_query_async gives 0): the snapshot the old synchronous way; the frames
    no more (PRIO 167 / audit 122 C: up to 4 blocking pages of routing.frames per round in the Tk thread) """
    def test_sync_without_query_async(self):
        answers = {'routing.snapshot': dict(SNAP), 'routing.frames': {'entries': [FRAME], 'seq': 8}}
        asked = []
        tab = FakeTab()
        win = window(tab)
        with mock.patch.object(rw, 'core_query_async', return_value=0), \
                mock.patch.object(rw, 'core_query', side_effect=lambda _o, name, **_a: asked.append(name) or
                                  answers[name]):
            win.tasker()
        self.assertEqual(len(tab.shown), 1)
        self.assertEqual(win.monitor.collected, 0)
        self.assertNotIn('routing.frames', asked)


if __name__ == '__main__':
    unittest.main()
