"""
R73 PRIO (KOORDINATION, user: "no data from the core at the GUI must not happen"): the routing window stayed empty in
a live run. routing.health by query_async ran out locally after JOB_WAIT_S = 0.5 s, the limit of a blocking wait in
the Tk thread, while one core tasker round took 2.5 s. An async answer has nobody waiting blocked: its deadline is
ASYNC_DEADLINE_S now (local), and the network client's is never shorter.
Test: a core tasker whose round takes 2 s (the job runs only at its end); query_async still gives ok True with data.
(2) the routing queries that only copy the engine's published snapshot (queries.ANY_THREAD_QUERIES) answer a local
caller at once in its own thread - also while the core tasker stands; every other query stays a job; from the net
the job way stays.
"""
import inspect
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers the queries)
import core.routing.routing_ui_port  # noqa: F401  (routing.health)
from core.ui_port import queries
from core.ui_port.client import LocalClient
from core.ui_port.events import UiEvents
from core.ui_port.jobs import JobRunner
from core.ui_port.queries import Snapshots
from core.routing.routing_ui_port import _routing_health

ROUND_S = 2.0
JOB_Q = 'test.r73_job_health'       # routing.health's data as a plain job query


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
        """ a job query (not any_thread): its answer comes at the end of the 2 s round and still counts """
        queries.query(JOB_Q, role='operator')(lambda core: _routing_health(core))
        self.addCleanup(queries.QUERIES.pop, JOB_Q, None)
        got = []
        ticket = self.client.query_async(JOB_Q, done=lambda ok, error, value: got.append((ok, error, value)))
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


class TestAnyThread(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()                 # nobody runs the core tasker: a job would never be answered
        self.client = LocalClient(self.core)
        self.addCleanup(self.client.close)
        self.addCleanup(self.core.ui_jobs.stop)

    def test_the_names_and_nothing_else(self):
        flagged = {n for n, q in queries.QUERIES.items() if getattr(q, 'any_thread', False)}
        self.assertEqual(flagged, set(queries.ANY_THREAD_QUERIES))
        self.assertEqual(set(queries.ANY_THREAD_QUERIES),
                         {'routing.status', 'routing.health', 'routing.snapshot', 'routing.link_addresses'})
        with self.assertRaises(ValueError):
            queries.query('test.r73_slow_any', slow=True, any_thread=True)(lambda core: None)
        self.assertNotIn('test.r73_slow_any', queries.QUERIES)

    def test_answer_at_once_while_the_core_stands(self):
        got = []
        t = self.client.query_async('routing.health', done=lambda *a: got.append(a))
        self.assertGreater(t, 0)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)                 # no job queued
        self.client.poll()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0][0])
        self.assertEqual(got[0][2]['links_up'], 2)
        self.assertEqual(self.client.query('routing.health')['links_total'], 3)    # the blocking one too

    def test_failure_is_a_failed_answer_not_an_exception(self):
        def broken():
            raise RuntimeError('engine gone')
        self.core.get_routing_engine = broken
        got = []
        with self.assertLogs('PoPT', 'ERROR'):
            t = self.client.query_async('routing.health', done=lambda *a: got.append(a))
        self.assertGreater(t, 0)
        self.client.poll()
        self.assertEqual(got, [(False, 'RuntimeError: engine gone', None)])

    def test_other_queries_stay_jobs(self):
        t = self.client.query_async('routing.ports', done=lambda *a: None)
        self.assertGreater(t, 0)
        self.assertEqual(self.core.ui_jobs.waiting(), 1)

    def test_net_keeps_the_job_way(self):
        from core.ui_port.clients import registry
        rec = registry(self.core).register('net', 'admin', account='MD2ADM')
        with mock.patch('core.ui_port.net_admin.refusal', return_value=''):
            way, _ = queries.submit_query(self.core, 'net', 'admin', 'routing.health', {}, client=rec.id)
        self.assertEqual(way, 'job')

    def test_rate_bucket_applies(self):
        from core.ui_port.clients import registry
        rec = registry(self.core).get(self.client.client_id)
        with mock.patch.object(type(rec), 'take_rate', lambda self: 'too many queries'):
            with self.assertRaises(queries.QueryRefused):
                queries.run_query(self.core, 'local', 'admin', 'routing.health', {}, client=self.client.client_id)


if __name__ == '__main__':
    unittest.main()
