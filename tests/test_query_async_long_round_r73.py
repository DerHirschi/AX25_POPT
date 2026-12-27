"""
R73 PRIO (KOORDINATION, user: "no data from the core at the GUI must not happen"): the routing window stayed empty in
a live run. routing.health by query_async ran out locally after JOB_WAIT_S = 0.5 s, the limit of a blocking wait in
the Tk thread, while one core tasker round took 2.5 s. An async answer has nobody waiting blocked: its deadline is
ASYNC_DEADLINE_S now (local), and the network client's is never shorter.
Test: a core tasker whose round takes 2 s (the job runs only at its end); query_async still gives ok True with data.
"""
import inspect
import threading
import time
import unittest
from types import SimpleNamespace

import core.ui_port  # noqa: F401  (registers the queries)
import core.routing.routing_ui_port  # noqa: F401  (routing.health)
from core.ui_port import queries
from core.ui_port.client import LocalClient
from core.ui_port.events import UiEvents
from core.ui_port.jobs import JobRunner
from core.ui_port.queries import Snapshots

ROUND_S = 2.0


def fake_core():
    events = UiEvents()
    core = SimpleNamespace(ui_events=events, ui_jobs=JobRunner(events), ui_tasker_thread=None)
    core.get_all_connections = dict
    engine = SimpleNamespace(enabled=True, want_snapshot=lambda part: None,
                             latest_snapshot=lambda: {'status': {'links_up': 2, 'links_total': 3, 'problem': None}})
    core.get_routing_engine = lambda: engine
    core.ui_snapshots = Snapshots(core, events)
    return core


class TestLongCoreRound(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.client = LocalClient(self.core)
        self.addCleanup(self.client.close)
        self.addCleanup(self.core.ui_jobs.stop)

    def slow_core_round(self):
        """ the core tasker: this round takes ROUND_S, its jobs run at the end """
        def run():
            self.core.ui_tasker_thread = threading.current_thread()
            time.sleep(ROUND_S)
            self.core.ui_jobs.run_fast()
        th = threading.Thread(target=run, name='core_tasker_test', daemon=True)
        th.start()
        self.addCleanup(th.join, 5)
        return th

    def test_answer_after_a_2_s_round(self):
        got = []
        ticket = self.client.query_async('routing.health', done=lambda ok, error, value: got.append((ok, error, value)))
        self.assertGreater(ticket, 0)
        self.slow_core_round()
        end = time.monotonic() + ROUND_S + 3.0
        while not got and time.monotonic() < end:           # the Tk thread polls (GUI: every 50-100 ms)
            self.client.poll()
            time.sleep(0.05)
        self.assertEqual(len(got), 1)
        ok, error, value = got[0]
        self.assertTrue(ok, error)
        self.assertEqual((value['level'], value['links_up'], value['links_total']), ('ok', 2, 3))

    def test_deadlines(self):
        self.assertGreaterEqual(queries.ASYNC_DEADLINE_S, 10 * queries.JOB_WAIT_S)
        self.assertGreater(queries.ASYNC_DEADLINE_S, 2.5 * 2)            # the live round, with room
        from core.ui_port.net import client as net_client
        src = inspect.getsource(net_client.NetClient.query_async)
        self.assertIn('max(REQUEST_TIMEOUT_S, queries.ASYNC_DEADLINE_S)', src)
        self.assertIn('queries.ASYNC_DEADLINE_S', inspect.getsource(LocalClient.query_async))


if __name__ == '__main__':
    unittest.main()
