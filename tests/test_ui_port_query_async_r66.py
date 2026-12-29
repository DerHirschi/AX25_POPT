"""
S3.4c query_async (fern_gui.md §5.1a): LocalClient and the network way ('async': true), the ticket book.
One done per ticket, only inside poll(), never an exception; ticket 0 when refused at once; cancel/cancel_owner;
order per name; limits; the same checks as query. Fake core as in test_ui_port_s2_facade.
"""
import threading
from unittest.mock import patch as _patch
import time
import unittest

from core.ui_port import QUERIES, LocalClient
from core.ui_port import async_tickets
from core.ui_port.async_tickets import AsyncTickets
from core.ui_port.client import NetSession
from core.ui_port.clients import MAX_OPEN_ASYNC
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import RESULT_MAX_BYTES, QueryRefused, query, submit_query
from log_assert import assert_no_logs
from test_ui_port_s2_facade import fake_core

FAST, SLOW, LOCAL = 'test.async_fast', 'test.async_slow', 'test.async_local'
GATE = threading.Event()


def _fast(core, mode='ok', n=0):
    if mode == 'fail':
        raise JobFailed('no such entry')
    if mode == 'broken':
        raise KeyError('/srv/secret/path')
    if mode == 'big':
        return 'x' * (RESULT_MAX_BYTES + 10)
    return {'n': n}


def _slow(core, n=0):
    GATE.wait(5)
    return {'slow': n}


def mock_patch(obj, name, value):
    return _patch.object(obj, name, value)


def setUpModule():
    query(FAST, role='viewer', local_only=False, args={'mode': (str, 'ok'), 'n': (int, 0)})(_fast)
    query(SLOW, role='viewer', local_only=False, slow=True, args={'n': (int, 0)})(_slow)
    query(LOCAL, role='viewer', local_only=True)(lambda core: 1)


def tearDownModule():
    for n in (FAST, SLOW, LOCAL):
        QUERIES.pop(n, None)


class Rec:
    def __init__(self):
        self.got, self.threads = [], []

    def __call__(self, ok, error, value):
        self.got.append((ok, error, value))
        self.threads.append(threading.current_thread())


class Base(unittest.TestCase):
    def setUp(self):
        from cfg import log_helpers
        p = _patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60.0))   # each test its own throttle
        p.start()
        self.addCleanup(p.stop)
        GATE.set()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.client = LocalClient(self.core)
        self.addCleanup(self.client.close)

    def run_core(self, until, timeout=5.0):
        """ the core tasker's fast jobs (another thread than the caller's poll in real life: here the same) """
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            self.client.poll()
            if until():
                return
            time.sleep(0.005)
        self.fail('no answer')


class TestLocal(Base):
    def test_snapshot_in_the_next_poll(self):
        rec = Rec()
        t = self.client.query_async('channels', None, rec)
        self.assertGreater(t, 0)
        self.assertEqual(rec.got, [])                       # never at once in the call
        self.client.poll()
        self.assertEqual(len(rec.got), 1)
        self.assertTrue(rec.got[0][0])
        self.client.poll()
        self.assertEqual(len(rec.got), 1)                   # exactly once

    def test_job_does_not_wait_and_answers_in_poll(self):
        rec = Rec()
        t0 = time.monotonic()
        t = self.client.query_async(FAST, {'n': 3}, rec)
        self.assertLess(time.monotonic() - t0, 0.05)        # the test stand: does not wait
        self.assertGreater(t, 0)
        self.core.ui_jobs.run_fast()
        self.assertEqual(rec.got, [])                       # not in the core's thread
        self.client.poll()
        self.assertEqual(rec.got, [(True, '', {'n': 3})])
        self.assertEqual(rec.threads, [threading.current_thread()])

    def test_slow_job(self):
        rec = Rec()
        self.assertGreater(self.client.query_async(SLOW, {'n': 2}, rec), 0)
        self.run_core(lambda: rec.got)
        self.assertEqual(rec.got, [(True, '', {'slow': 2})])

    def test_failures_come_as_done_false(self):
        recs = [Rec() for _ in range(3)]
        for rec, mode in zip(recs, ('fail', 'broken', 'big')):
            self.assertGreater(self.client.query_async(FAST, {'mode': mode}, rec), 0)
        self.run_core(lambda: all(r.got for r in recs))
        self.assertEqual(recs[0].got, [(False, 'no such entry', None)])
        self.assertFalse(recs[1].got[0][0])
        self.assertIn('KeyError', recs[1].got[0][1])        # local: the text for the sysop
        self.assertFalse(recs[2].got[0][0])
        self.assertIn('too large', recs[2].got[0][1])

    def test_refused_at_once_is_0_without_done(self):
        rec = Rec()
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.client.query_async('no.such.query', None, rec), 0)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.client.query_async(FAST, {'n': 'x'}, rec), 0)
        self.client.poll()
        self.assertEqual(rec.got, [])
        self.assertEqual(len(self.client._tickets), 0)

    def test_log_names_only_registered_queries(self):
        """ KOORDINATION>CORE-111 F2: an unregistered name never reaches the log; the core's limit one line """
        with self.assertLogs(level='WARNING') as cm:
            self.assertEqual(self.client.query_async('evil\nname\x1b[31m', None, Rec()), 0)
        self.assertNotIn('evil', '\n'.join(cm.output))
        from core.ui_port import clients
        rec = clients.registry(self.core).get(self.client.client_id)
        with mock_patch(clients, 'MAX_OPEN_ASYNC', {'local': 0, 'net': 0}), self.assertLogs(level='WARNING') as cm:
            self.client.query_async(FAST, None, Rec())
        self.assertEqual(len([r for r in cm.output if FAST in r]), 1, cm.output)
        self.assertEqual(rec.open_async, 0)

    def test_done_must_be_callable_owner_a_key(self):
        with self.assertRaises(TypeError):
            self.client.query_async(FAST, None, None)
        with self.assertRaises(TypeError):
            self.client.query_async(FAST, None, Rec(), owner=object())

    def test_cancel_before_and_after_the_answer(self):
        a, b = Rec(), Rec()
        ta = self.client.query_async(FAST, None, a)
        self.client.cancel(ta)
        tb = self.client.query_async(FAST, None, b)
        self.core.ui_jobs.run_fast()
        self.client.cancel(tb)                              # answer already there, not yet delivered
        self.client.poll()
        self.assertEqual((a.got, b.got), ([], []))

    def test_cancel_owner(self):
        mine, other = Rec(), Rec()
        self.client.query_async(FAST, None, mine, owner='win1')
        self.client.query_async(FAST, None, mine, owner='win1')
        self.client.query_async(FAST, None, other, owner=7)
        self.client.cancel_owner('win1')
        self.run_core(lambda: other.got)
        self.assertEqual(mine.got, [])

    def test_limit_32_and_logged_with_name(self):
        GATE.clear()
        rec = Rec()
        for _ in range(MAX_OPEN_ASYNC['local']):
            self.assertGreater(self.client.query_async(SLOW, None, rec), 0)
        with self.assertLogs(level='WARNING') as cm:
            self.assertEqual(self.client.query_async(SLOW, None, rec), 0)
        self.assertIn(SLOW, '\n'.join(cm.output))
        GATE.set()
        self.run_core(lambda: len(rec.got) == MAX_OPEN_ASYNC['local'], timeout=10)
        self.assertTrue(all(ok for ok, _, _ in rec.got))

    def test_open_count_free_after_the_end(self):
        rec = Rec()
        for _ in range(3):
            self.client.query_async(FAST, {'mode': 'fail'}, rec)
        self.run_core(lambda: len(rec.got) == 3)
        rec_core = self.core.ui_jobs and __import__('core.ui_port.clients', fromlist=['registry']).registry(
            self.core).get(self.client.client_id)
        self.assertEqual(rec_core.open_async, 0)

    def test_order_per_name(self):
        rec = Rec()
        order = []
        for n in range(5):
            self.client.query_async(FAST, {'n': n}, lambda ok, e, v: order.append(v['n']))
        self.run_core(lambda: len(order) == 5)
        self.assertEqual(order, [0, 1, 2, 3, 4])

    def test_done_raising_is_logged_not_raised(self):
        def bad(ok, error, value):
            raise RuntimeError('window gone')
        rec = Rec()
        self.client.query_async(FAST, None, bad)
        self.client.query_async(FAST, None, rec)
        self.core.ui_jobs.run_fast()
        with self.assertLogs(level='ERROR'):
            self.client.poll()
        self.assertEqual(len(rec.got), 1)

    def test_clean_run_no_logs(self):
        rec = Rec()
        with assert_no_logs(self, level='WARNING'):
            self.client.query_async(FAST, None, rec)
            self.client.query_async('channels', None, rec)
            self.run_core(lambda: len(rec.got) == 2)


class TestBook(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.book = AsyncTickets(4, clock=lambda: self.now[0])

    def test_head_of_queue_per_name(self):
        got = []
        t1 = self.book.new('a', lambda *x: got.append(('a1',) + x), deadline_s=1)
        t2 = self.book.new('a', lambda *x: got.append(('a2',) + x), deadline_s=1)
        t3 = self.book.new('b', lambda *x: got.append(('b1',) + x), deadline_s=1)
        self.book.answer(t2, True, '', 2)
        self.book.answer(t3, True, '', 3)
        self.book.poll()
        self.assertEqual([g[0] for g in got], ['b1'])        # a2 waits for a1, b does not wait
        self.book.answer(t1, True, '', 1)
        self.book.poll()
        self.assertEqual([g[0] for g in got], ['b1', 'a1', 'a2'])

    def test_deadline(self):
        got = []
        t = self.book.new('a', lambda *x: got.append(x), deadline_s=1)
        self.book.poll()
        self.now[0] += 1.5
        self.book.poll()
        self.assertEqual(got, [(False, async_tickets.TIMEOUT_TEXT, None)])
        self.book.answer(t, True, '', 1)                    # late
        self.book.poll()
        self.assertEqual(len(got), 1)

    def test_fail_all_and_late_job_done(self):
        got = []
        t = self.book.new('a', lambda *x: got.append(x))
        self.book.bind_job(t, 55)
        self.book.fail_all()
        self.assertFalse(self.book.answer_job(55, True, '', 1))
        self.book.poll()
        self.assertEqual(got, [(False, async_tickets.NO_CONNECTION, None)])

    def test_answer_job(self):
        got = []
        t = self.book.new('a', lambda *x: got.append(x))
        self.book.bind_job(t, 9)
        self.assertTrue(self.book.answer_job(9, False, 'x', 'ignored'))
        self.book.poll()
        self.assertEqual(got, [(False, 'x', None)])

    def test_full(self):
        for _ in range(4):
            self.assertGreater(self.book.new('a', print), 0)
        self.assertEqual(self.book.new('a', print), 0)


class TestNetCore(Base):
    """ the core side over the net: the same checks, job_done with result to this client only, limit 8 """
    def setUp(self):
        super().setUp()
        self.net = NetSession(self.core, 'viewer')
        self.addCleanup(self.net.close)
        self.events = []
        self.sub = self.net.subscribe(lambda k, f: self.events.append(f), kinds={'job_done'})

    def submit(self, name, args=None, client=None, role='viewer'):
        return submit_query(self.core, 'net', role, name, args, client=client or self.net.client_id)

    def test_job_done_with_result(self):
        kind, job_id = self.submit(FAST, {'n': 4})
        self.assertEqual(kind, 'job')
        self.core.ui_jobs.run_fast()
        self.sub.drain()
        self.assertEqual([(f['id'], f['ok'], f.get('result')) for f in self.events], [(job_id, True, {'n': 4})])

    def test_other_client_sees_nothing(self):
        other = NetSession(self.core, 'viewer')
        self.addCleanup(other.close)
        seen = []
        sub = other.subscribe(lambda k, f: seen.append(f), kinds={'job_done'})
        self.submit(FAST)
        self.core.ui_jobs.run_fast()
        sub.drain()
        self.assertEqual(seen, [])

    def test_net_error_text_as_local(self):
        """ S1 off (user decision 29.12., KOORDINATION>CORE-205): the error as the local user interface gets it """
        with self.assertLogs(level='ERROR'):
            self.submit(FAST, {'mode': 'broken'})
            self.core.ui_jobs.run_fast()
        self.sub.drain()
        self.assertFalse(self.events[0]['ok'])
        self.assertEqual(self.events[0]['error'], "KeyError: '/srv/secret/path'")

    def test_local_only_and_role_refused(self):
        with self.assertRaises(QueryRefused):
            self.submit(LOCAL)
        q = QUERIES[FAST]
        old, q.role = q.role, 'admin'
        try:
            with self.assertRaises(QueryRefused):
                self.submit(FAST)
        finally:
            q.role = old

    def test_limit_8(self):
        GATE.clear()
        for _ in range(MAX_OPEN_ASYNC['net']):
            self.submit(SLOW)
        with self.assertLogs(level='WARNING') as cm, self.assertRaises(QueryRefused) as ex:
            self.submit(SLOW)
        self.assertIn('too many open', str(ex.exception))
        self.assertIn(SLOW, '\n'.join(cm.output))
        GATE.set()

    def test_snapshot_value_at_once(self):
        kind, value = self.submit('channels')
        self.assertEqual(kind, 'value')



from test_gui_net_api_r66 import C2, C3, Env  # noqa: E402  (the wire: GuiApi with a fake core and a tasker)


class TestWire(Env):
    """ POST /gui/v1/query with 'async': true - job_id at once, job_done with result to this login only """
    def setUp(self):
        super().setUp()
        self.a = self.ok_login()
        self.t = self.a['token']
        self.req('events/attach', self.t, {'ticket': self.a['ticket']}, conn=C3)

    def test_job_id_then_job_done_with_result(self):
        status, b = self.req('query', self.t, {'name': FAST, 'args': {'n': 7}, 'async': True})
        self.assertEqual(status, 200, b)
        self.assertEqual(set(b), {'ok', 'job_id'})
        got = self.req('events', self.t, query={'seq': '0', 'wait': '5'}, conn=C3)[1]
        done = [e['f'] for e in got['events'] if e['kind'] == 'job_done']
        self.assertEqual([(f['id'], f['ok'], f.get('result')) for f in done], [(b['job_id'], True, {'n': 7})])

    def test_snapshot_async_answers_at_once(self):
        status, b = self.req('query', self.t, {'name': 'channels', 'async': True})
        self.assertEqual((status, set(b)), (200, {'ok', 'value', 'version', 'secret'}))

    def test_refusals_as_for_query(self):
        for body, want in (({'name': 'channel_states', 'async': True}, 403),       # local_only, fail-closed
                           ({'name': 'no.such', 'async': True}, None),
                           ({'name': FAST, 'args': {'n': 'x'}, 'async': True}, None),
                           ({'name': FAST, 'async': 1}, None)):                   # only true or false
            with self.subTest(body=body):
                status, b = self.req('query', self.t, body)
                self.assertEqual(b['error'], 'QueryRefused')
                if want:
                    self.assertEqual(status, want)
                else:
                    self.assertIn(status, (400, 403))

    def test_async_false_is_the_plain_query(self):
        status, b = self.req('query', self.t, {'name': FAST, 'args': {'n': 1}, 'async': False})
        self.assertEqual((status, b), (200, {'ok': True, 'value': {'n': 1}, 'secret': False}))


class TestServerLimits(unittest.TestCase):
    """ KOORDINATION>CORE-109, SECURITY>CORE-48 MUSS 1-3 on the server side """
    def setUp(self):
        GATE.set()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)

    def test_sync_limit_by_origin_local_4_net_2(self):
        from unittest import mock
        from core.ui_port import queries
        from core.ui_port.queries import QueryTimeout
        GATE.clear()
        self.addCleanup(GATE.set)
        for cls, n in ((LocalClient, 4), (NetSession, 2)):
            client = cls(self.core, 'viewer')
            self.addCleanup(client.close)
            with self.subTest(cls=cls.__name__):
                for _ in range(n):              # slow: held open until the gate opens
                    self.assertTrue(submit_or_slow(client))
                with self.assertRaises(QueryRefused) as ex:
                    submit_or_slow(client)
                self.assertIn('too many open', str(ex.exception))

    def test_timeout_frees_the_place_at_once(self):
        from unittest import mock
        from core.ui_port import queries
        from core.ui_port.clients import registry
        from core.ui_port.queries import QueryTimeout
        net = NetSession(self.core, 'viewer')
        self.addCleanup(net.close)
        rec = registry(self.core).get(net.client_id)
        with mock.patch.object(queries, 'JOB_WAIT_S', 0.01):       # the tasker does not run: every one times out
            for _ in range(5):
                with self.assertRaises(QueryTimeout):
                    net.query(FAST)
                self.assertEqual(rec.open_queries, 0)
        self.core.ui_jobs.run_fast()                                 # the core reaches them: dropped, not counted
        self.assertEqual(rec.open_queries, 0)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_timed_out_job_leaves_the_queue(self):
        """ KOORDINATION>CORE-112: a query that gave up is out of the (shared net) job queue at once """
        from unittest import mock
        from core.ui_port import queries
        from core.ui_port.queries import QueryTimeout
        net = NetSession(self.core, 'viewer', account='MD2ABC')
        self.addCleanup(net.close)
        with mock.patch.object(queries, 'JOB_WAIT_S', 0.01):
            for _ in range(30):                     # more than NET_JOBS_MAX: never 'queue full'
                with self.assertRaises(QueryTimeout):
                    net.query(FAST)
                self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_net_limit_per_account_over_logouts(self):
        from core.ui_port.clients import registry
        GATE.clear()
        self.addCleanup(GATE.set)
        a = NetSession(self.core, 'viewer', account='md2abc')
        for _ in range(MAX_OPEN_ASYNC['net']):
            submit_query(self.core, 'net', 'viewer', SLOW, None, client=a.client_id)
        a.close()                                                    # logout: the jobs still run
        b = NetSession(self.core, 'viewer', account='MD2ABC')        # new login of the same account
        self.addCleanup(b.close)
        with self.assertLogs(level='WARNING'), self.assertRaises(QueryRefused):
            submit_query(self.core, 'net', 'viewer', SLOW, None, client=b.client_id)
        other = NetSession(self.core, 'viewer', account='MD3XYZ')    # another account is not held up
        self.addCleanup(other.close)
        submit_query(self.core, 'net', 'viewer', FAST, None, client=other.client_id)
        GATE.set()
        end = time.monotonic() + 5
        while registry(self.core).get(b.client_id).open_async and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(registry(self.core).get(b.client_id).open_async, 0)

    def test_no_result_after_logout(self):
        """ MUSS 3: the login ended while the job ran - no result goes out """
        net = NetSession(self.core, 'viewer', account='MD2ABC')
        got = []
        sub = net.subscribe(lambda k, f: got.append(f), kinds={'job_done'})
        submit_query(self.core, 'net', 'viewer', FAST, {'n': 1}, client=net.client_id)
        from core.ui_port.clients import registry
        registry(self.core).drop(net.client_id)                      # logout before the core ran it
        self.core.ui_jobs.run_fast()
        sub.drain()
        self.assertTrue(all(f.get('result') is None and not f['ok'] for f in got))
        net.close()

    def test_job_done_never_to_another_login(self):
        """ MUSS 2: the tag is the server's client id; another login (also of the same account) never sees it """
        a = NetSession(self.core, 'viewer', account='MD2ABC')
        b = NetSession(self.core, 'viewer', account='MD2ABC')
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        seen_b = []
        sub_b = b.subscribe(lambda k, f: seen_b.append(f), kinds={'job_done'})
        submit_query(self.core, 'net', 'viewer', FAST, None, client=a.client_id)
        self.core.ui_jobs.run_fast()
        sub_b.drain()
        self.assertEqual(seen_b, [])


    # SECURITY>CORE-49 SOLL: role lowered / account off while the job runs - for async and for slow (no async)
    def _while_running(self, change, way):
        from core.ui_port.clients import registry
        from core.ui_port.queries import run_query
        GATE.clear()
        self.addCleanup(GATE.set)
        net = NetSession(self.core, 'operator', account='MD2ABC')
        self.addCleanup(net.close)
        got = []
        sub = net.subscribe(lambda k, f: got.append(f), kinds={'job_done'})
        q = QUERIES[SLOW]
        old_role, q.role = q.role, 'operator'
        self.addCleanup(setattr, q, 'role', old_role)
        if way == 'async':
            submit_query(self.core, 'net', 'operator', SLOW, None, client=net.client_id)
        else:
            run_query(self.core, 'net', 'operator', SLOW, None, client=net.client_id)
        rec = registry(self.core).get(net.client_id)
        change(rec)
        GATE.set()
        end = time.monotonic() + 5
        while not got and time.monotonic() < end:
            sub.drain()
            time.sleep(0.01)
        self.assertEqual(len(got), 1, way)
        self.assertFalse(got[0]['ok'])
        self.assertIsNone(got[0].get('result'))

    def test_role_lowered_while_running(self):
        for way in ('async', 'slow'):
            with self.subTest(way=way):
                self._while_running(lambda rec: setattr(rec, 'role', 'viewer'), way)

    def test_account_off_while_running(self):
        """ the account goes off: the server ends the login (its record goes) - no result """
        from core.ui_port.clients import registry
        for way in ('async', 'slow'):
            with self.subTest(way=way):
                self._while_running(lambda rec: registry(self.core).drop(rec.id), way)

    def test_masked_fields_as_for_query(self):
        """ SOLL 2: an async result is built by the same query function with the same client - the same fields
        are masked by role as for query """
        from core.ui_port.clients import registry
        from core.ui_port.roles import rank

        def masked(core, client):
            row = {'call': 'MD2ABC', 'note': 'n'}
            if rank(registry(core).get(client).role) >= rank('operator'):
                row['pw_hint'] = 'secret'
            return row
        query('test.async_masked', role='viewer', local_only=False, with_client=True)(masked)
        self.addCleanup(QUERIES.pop, 'test.async_masked', None)
        for role, has in (('viewer', False), ('operator', True)):
            net = NetSession(self.core, role, account=f'MD2{role[:3].upper()}')
            self.addCleanup(net.close)
            got = []
            sub = net.subscribe(lambda k, f: got.append(f), kinds={'job_done'})
            submit_query(self.core, 'net', role, 'test.async_masked', None, client=net.client_id)
            self.core.ui_jobs.run_fast()
            sub.drain()
            with self.subTest(role=role):
                self.assertEqual('pw_hint' in got[0]['result'], has)
                self.assertEqual(set(got[0]['result']) - {'pw_hint'}, {'call', 'note'})


def submit_or_slow(client):
    """ one more waiting place of the client: a slow query held by the gate """
    from core.ui_port.queries import run_query
    return run_query(client._core, client.origin, client.role, SLOW, None, client=client.client_id)


if __name__ == '__main__':
    unittest.main()
