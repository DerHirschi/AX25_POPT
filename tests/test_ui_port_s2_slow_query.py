"""
KOORDINATION>CORE-94 (CORE>KOORDINATION-240): a slow query with a result - query(..., slow=True) runs in the
JobRunner's worker thread, the caller gets the job id, the answer comes as job_done.result: only to the asking
client, plain data of at most RESULT_MAX_BYTES, JobFailed / errors as ok=False without a result. Fake core as in
test_ui_port_s2_facade.
"""
import threading
import time
import unittest

from core.ui_port import QUERIES, LocalClient, QueryRefused
from core.ui_port.client import NetSession
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import RESULT_MAX_BYTES, query
from test_ui_port_s2_facade import Rec, fake_core

try:
    from ui_port_roundtrip import RoundTripClient       # DEV-Testwache (test/testwache-r53-fern-s2-net)
except ImportError:                                     # pragma: no cover - not merged on this branch yet
    RoundTripClient = None

NAME = 'test.slow_echo'
SEEN = {}


def _echo(core, mode, size=0):
    """ test only: echoes, or fails, in the worker thread """
    SEEN['thread'] = threading.current_thread().name
    if mode == 'big':
        return 'x' * size
    if mode == 'refused':
        raise JobFailed('no such entry')
    if mode == 'broken':
        raise KeyError('/srv/secret/path')
    return {'rows': [[1, 'MD2ABC'], [2, 'MD3ABC']], 'mode': mode}


def setUpModule():
    query(NAME, role='operator', local_only=False, slow=True, args={'mode': str, 'size': (int, 0)})(_echo)


def tearDownModule():
    QUERIES.pop(NAME, None)


class Base(unittest.TestCase):

    def setUp(self):
        SEEN.clear()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()     # the caller is the core tasker (Tk)

    def wait_done(self, rec, job_id, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for sub in list(self.subs):
                sub.drain()
            for kind, fields in rec.got:
                if kind == 'job_done' and fields.get('id') == job_id:
                    return fields
            time.sleep(0.01)
        self.fail(f'no job_done for {job_id}')

    def client(self, cls=LocalClient, role='operator'):
        client = cls(self.core, role)
        self.addCleanup(client.close)
        rec = Rec()
        self.subs = getattr(self, 'subs', []) + [client.subscribe(rec, kinds={'job_done'})]
        return client, rec


class TestSlowQuery(Base):

    def test_registered_slow(self):
        self.assertTrue(QUERIES[NAME].slow)

    def test_result_only_to_the_asking_client_from_the_worker(self):
        a, rec_a = self.client()
        b, rec_b = self.client()
        raw = Rec()                                     # a subscription without a client (Tk collector, a log)
        self.subs.append(self.core.ui_events.subscribe(raw, name='raw', kinds={'job_done'}))
        job_id = a.query(NAME, mode='ok')
        self.assertIsInstance(job_id, int)
        self.assertGreater(job_id, 0)
        self.assertNotIn('thread', SEEN)                # not run in the caller's thread, not inline
        got = self.wait_done(rec_a, job_id)
        self.assertEqual((got['ok'], got['error'], got['result']),
                         (True, '', {'rows': [[1, 'MD2ABC'], [2, 'MD3ABC']], 'mode': 'ok'}))
        self.assertEqual(SEEN['thread'], 'ui_jobs')     # the JobRunner's worker
        time.sleep(0.05)
        for sub in self.subs:
            sub.drain()
        self.assertEqual([f for k, f in rec_b.got if k == 'job_done'], [])      # another client: nothing
        [plain_done] = [f for k, f in raw.got if k == 'job_done' and f['id'] == job_id]
        self.assertTrue(plain_done['ok'])
        self.assertNotIn('result', plain_done)          # no result without a client
        self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_open_queries_counted_until_the_end(self):
        from core.ui_port.commands import registry
        a, rec = self.client()
        record = registry(self.core).get(a.client_id)
        job_id = a.query(NAME, mode='ok')
        self.wait_done(rec, job_id)
        time.sleep(0.02)
        self.assertEqual(record.open_queries, 0)

    def test_size_limit(self):
        a, rec = self.client()
        got = self.wait_done(rec, a.query(NAME, mode='big', size=RESULT_MAX_BYTES - 2))     # "x...x": fits
        self.assertTrue(got['ok'])
        self.assertEqual(len(got['result']), RESULT_MAX_BYTES - 2)
        got = self.wait_done(rec, a.query(NAME, mode='big', size=RESULT_MAX_BYTES))
        self.assertEqual((got['ok'], got['result']), (False, None))
        self.assertIn('result too large', got['error'])

    def test_failures(self):
        a, rec = self.client()
        got = self.wait_done(rec, a.query(NAME, mode='refused'))
        self.assertEqual((got['ok'], got['error'], got['result']), (False, 'no such entry', None))
        with self.assertLogs('PoPT', level='ERROR'):
            got = self.wait_done(rec, a.query(NAME, mode='broken'))
        self.assertEqual((got['ok'], got['result']), (False, None))
        self.assertIn('KeyError', got['error'])         # the local sysop sees the reason

    def test_refused_before_anything_runs(self):
        viewer, _rec = self.client(role='viewer')
        with self.assertRaises(QueryRefused):
            viewer.query(NAME, mode='ok')
        a, _rec = self.client()
        with self.assertRaises(QueryRefused):
            a.query(NAME, mode=5)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)
        self.assertEqual(SEEN, {})

    def test_net_client_gets_the_local_text(self):
        """ S1 off (user decision 29.12., KOORDINATION>CORE-205): the error as the local user interface gets it """
        n, rec = self.client(NetSession)
        with self.assertLogs('PoPT', level='ERROR'):
            got = self.wait_done(rec, n.query(NAME, mode='broken'))
        self.assertEqual((got['ok'], got['result']), (False, None))
        self.assertEqual(got['error'], "KeyError: '/srv/secret/path'")
        got = self.wait_done(rec, n.query(NAME, mode='ok'))
        self.assertEqual(got['result']['mode'], 'ok')


class TestSlowQueryLimits(Base):
    """ SECURITY>KOORDINATION-261 S1-S3 """

    def _record(self, client):
        from core.ui_port.commands import registry
        return registry(self.core).get(client.client_id)

    def _wait_idle(self, record, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if record.open_queries == 0 and self.core.ui_jobs.waiting() == 0:
                return
            time.sleep(0.01)
        self.fail('slow queries did not end')

    def test_net_query_runs_in_its_own_worker(self):
        n, rec = self.client(NetSession)
        self.wait_done(rec, n.query(NAME, mode='ok'))
        self.assertEqual(SEEN['thread'], 'ui_jobs_net')

    def test_unread_results_capped(self):
        a, rec = self.client()
        record = self._record(a)
        ids = []
        for _ in range(3):                               # nobody drains: the results wait
            ids.append(a.query(NAME, mode='ok'))
            self._wait_idle(record)
        for sub in self.subs:
            sub.drain()
        done = {f['id']: f for k, f in rec.got if k == 'job_done'}
        self.assertEqual([done[i]['ok'] for i in ids], [True, True, False])
        self.assertIsNone(done[ids[2]]['result'])
        self.assertIn('result not delivered', done[ids[2]]['error'])
        self.wait_done(rec, a.query(NAME, mode='ok'))   # read now: the next one comes again
        self.assertTrue([f for k, f in rec.got if k == 'job_done'][-1]['ok'])

    def test_stop_frees_the_open_count_of_dropped_queries(self):
        a, _rec = self.client()
        record = self._record(a)
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.core.ui_jobs.submit('block', gate.wait, slow=True, notify=False)       # the local worker is busy
        a.query(NAME, mode='ok')                                                    # waits behind it
        self.assertEqual(record.open_queries, 1)
        with self.assertLogs('PoPT', level='INFO'):
            self.core.ui_jobs.stop(0.1)                 # the waiting query is dropped, never run
        self.assertEqual(record.open_queries, 0)
        self.assertNotIn('thread', SEEN)


@unittest.skipIf(RoundTripClient is None, 'tests/ui_port_roundtrip.py of DEV-Testwache not merged yet')
class TestSlowQueryRoundTrip(Base):
    """ through the JSON wire form: the job id as the answer, the result in the event """

    def test_round_trip(self):
        rt = RoundTripClient(self.core, role='operator')
        self.addCleanup(rt.close)
        rec = Rec()
        self.subs = [rt.subscribe(rec, kinds={'job_done'})]
        job_id = rt.query(NAME, mode='ok')
        self.assertIsInstance(job_id, int)
        got = self.wait_done(rec, job_id)
        self.assertEqual(got['result'], {'rows': [[1, 'MD2ABC'], [2, 'MD3ABC']], 'mode': 'ok'})
        self.assertIn('"result"', rt.last_event)
        got = self.wait_done(rec, rt.query(NAME, mode='big', size=RESULT_MAX_BYTES))
        self.assertEqual((got['ok'], got['result']), (False, None))


if __name__ == '__main__':
    unittest.main()
