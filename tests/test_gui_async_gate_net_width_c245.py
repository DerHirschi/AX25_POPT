"""
KOORDINATION>CORE-245 (P176 menu:linkprobe red on ws2, 3 of 5 runs, 'result not delivered: 2 earlier results not
read yet'): the async gate sent up to 4 queries of a remote GUI at once (MAX_OPEN_ASYNC['net'] less KEEP_FREE), the
core keeps at most RESULTS_WAITING_MAX unread results per subscription. The link probe window asks five reads when
it opens: two were dropped, and when the collector was slow (load) the gate's sends again ran out - the window showed
'No answer from the core'. Now the gate keeps a remote GUI at RESULTS_WAITING_MAX open queries; locally the width
stays. Counter-check: with the old width (4) test_linkprobe_open_loses_nothing is red.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from core.ui_port.events import RESULTS_WAITING_MAX
from gui.guiMain import async_gate

LOST = 'JobFailed: result not delivered: 2 earlier results not read yet'
READS = ('linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings', 'ports')


class _NetCore:
    """ a remote client: every sent query's result waits unread at the core until collect(); one beyond
        RESULTS_WAITING_MAX is dropped as events.py does """
    origin = 'net'

    def __init__(self):
        self.open, self.sent, self._n = {}, [], 0
        self.waiting = []           # (done, ok, error, value) the collector has not read yet
        self.peak = 0

    def query_async(self, name, args, done, owner=None):
        self._n += 1
        self.sent.append(name)
        ok = len(self.waiting) < RESULTS_WAITING_MAX
        self.waiting.append((done, ok, '' if ok else LOST, name if ok else None))
        self.peak = max(self.peak, len(self.open) + 1)
        self.open[self._n] = done
        return self._n

    def collect(self):
        """ the collector reads what waits (in order) """
        got, self.waiting = self.waiting, []
        for done, ok, error, value in got:
            for ticket, fnc in list(self.open.items()):
                if fnc is done:
                    self.open.pop(ticket)
                    break
            done(ok, error, value)

    def cancel(self, ticket):
        self.open.pop(ticket, None)


class TestGateNetWidth(unittest.TestCase):
    def test_width_of_a_remote_gui(self):
        self.assertEqual(async_gate.width('net'), min(RESULTS_WAITING_MAX, 8 - async_gate.KEEP_FREE))
        self.assertLessEqual(async_gate.width('net'), RESULTS_WAITING_MAX)
        self.assertLessEqual(async_gate.width(''), RESULTS_WAITING_MAX)        # unknown origin: as small
        self.assertEqual(async_gate.width('local'), 32 - async_gate.KEEP_FREE)  # unchanged

    def test_linkprobe_open_loses_nothing(self):
        now = [100.0]
        g = async_gate.AsyncGate(clock=lambda: now[0], known=lambda name: True)
        core, got = _NetCore(), {}
        for name in READS:
            g.ask(core, None, 'LinkProbeWin', name, {}, lambda ok, e, v, n=name: got.setdefault(n, (ok, e)))
        for _ in range(20):         # a slow collector: one read per round of the Tk tasker
            core.collect()
            now[0] += 0.05
            g.pump()
        self.assertEqual(sorted(got), sorted(READS))
        self.assertEqual({n: r for n, r in got.items() if not r[0]}, {})
        self.assertLessEqual(core.peak, RESULTS_WAITING_MAX)
        self.assertEqual(len(core.sent), len(READS))                          # nothing had to be sent again


if __name__ == '__main__':
    unittest.main()
