"""
Testwache R69 (KOORDINATION: smoke since R68 'UI queries: <name> of local1 refused: too many open queries').
Analysis: the whole local GUI is one LocalClient (local1). query_async has two counters of open queries, both
MAX_OPEN_ASYNC['local'] = 32: the client's tickets and the core's ClientRecord (take_async / async_done). A job query
the client gave up on (deadline: R73 ASYNC_DEADLINE_S; the window keeps its last answer) frees the client's ticket at
once, but the core's place only when the job ran. When the core's job queue is slow (load, start, many windows),
the core counts more open queries than the client knows of and refuses: the window then falls back to the old
way (asks and waits in the Tk thread) - what PRIO 98 wanted to end.
Test: the core's job runner does not run for a while (busy), the GUI asks a job query again and again as a window
does (one open at a time, given up after its deadline). Expected: the client never has more than its limit open,
so no refusal. Red on R69 HEAD.
"""
import cli  # noqa: F401
import time
import unittest
from unittest import mock

from core.ui_port import LocalClient
from core.ui_port.clients import MAX_OPEN_ASYNC
from core.ui_port.queries import ASYNC_DEADLINE_S, QUERIES, query
from test_ui_port_s2_facade import fake_core

Q = 'tw_r69.slowjob'


def setUpModule():
    query(Q, role='viewer', local_only=True)(lambda core: 1)


def tearDownModule():
    QUERIES.pop(Q, None)


class TestOpenQueriesCountedAlike(unittest.TestCase):
    def test_given_up_queries_do_not_fill_the_core(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        c = LocalClient(core)
        self.addCleanup(c.close)
        refused = 0
        for _ in range(MAX_OPEN_ASYNC['local'] + 8):      # the job runner is busy: nothing runs
            t = c.query_async(Q, None, done=lambda *a: None)
            if not t:
                refused += 1
            # R73: the async deadline is ASYNC_DEADLINE_S now (20 s); here as short as before (the case is the same)
            with mock.patch.object(c._tickets, '_clock', lambda: time.monotonic() + ASYNC_DEADLINE_S):
                c.poll()                                    # the window gives up after the deadline
        self.assertEqual(refused, 0, f'{refused} refused, the client had none open any more')

    def test_baseline_runner_running(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        c = LocalClient(core)
        self.addCleanup(c.close)
        got = []
        for _ in range(MAX_OPEN_ASYNC['local'] + 8):
            self.assertGreater(c.query_async(Q, None, done=lambda *a: got.append(a)), 0)
            core.ui_jobs.run_fast()
            c.poll()
        self.assertEqual(len(got), MAX_OPEN_ASYNC['local'] + 8)


if __name__ == '__main__':
    unittest.main()
