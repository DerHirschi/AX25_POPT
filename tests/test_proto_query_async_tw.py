"""
S3.4c query_async (doc/protokolle/fern_gui.md §5.1a, test list §13 9a): independent tests of DEV-Testwache from the
spec, not from the code. Fake core, loopback API only (GuiApi without sockets), no radio, no real data.

Built (Core 02294d0f2): LocalClient, the ticket book core/ui_port/async_tickets.py, the server side (GuiApi
"async": true, per account limits, delivery check). Not built: the NetClient of DEV-GUI - its cases skip
(skipUnless) until a NetClient with query_async exists.

Own test queries: zztw.* (removed again in tearDownModule). Calls MD<n>xxx only.
"""
import threading
import time
import unittest

from core.ui_port import QUERIES, LocalClient
from core.ui_port import async_tickets, clients, queries
from core.ui_port.async_tickets import AsyncTickets
from core.ui_port.clients import registry, MAX_OPEN_ASYNC, MAX_OPEN_QUERIES_BY_ORIGIN
from core.ui_port.commands import role_rank
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import RESULT_MAX_BYTES, query
from log_assert import assert_no_logs
from test_gui_net_api_r66 import Env as ApiEnv, CALL, VIEW, PW, C1, C2, C3
from test_ui_port_s2_facade import fake_core

try:
    from core.ui_port import net_client as _net_client      # DEV-GUI, not built yet
    NetClient = getattr(_net_client, 'NetClient', None)
except ImportError:
    NetClient = None

FAST, SLOW, BIG, LOCAL, FAIL, OP = 'zztw.fast', 'zztw.slow', 'zztw.big', 'zztw.local', 'zztw.fail', 'zztw.op'
GATE = threading.Event()
NO_CONN = 'no connection to the core'


def setUpModule():
    query(FAST, role='viewer', local_only=False, args={'n': (int, 0)})(lambda core, n: {'n': n})
    query(SLOW, role='viewer', local_only=False, slow=True, args={'n': (int, 0)})(
        lambda core, n: (GATE.wait(5), {'slow': n})[1])
    query(BIG, role='viewer', local_only=False)(lambda core: 'x' * (RESULT_MAX_BYTES + 1))
    query(LOCAL, role='viewer', local_only=True)(lambda core: 1)
    query(FAIL, role='viewer', local_only=False)(lambda core: (_ for _ in ()).throw(JobFailed('nope')))
    query(OP, role='operator', local_only=False)(lambda core: 'op')


def tearDownModule():
    for n in (FAST, SLOW, BIG, LOCAL, FAIL, OP):
        QUERIES.pop(n, None)
    GATE.set()


class Rec:
    def __init__(self):
        self.got, self.threads = [], []

    def __call__(self, ok, error, value):
        self.got.append((ok, error, value))
        self.threads.append(threading.current_thread())


# ============================================================================================ the ticket book
class Book(unittest.TestCase):
    """ order per name, cancel, deadline, fail_all: the book shared by LocalClient and NetClient """

    def setUp(self):
        self.t = 100.0
        self.book = AsyncTickets(8, clock=lambda: self.t)

    def test_order_per_name_head_of_queue_other_name_not_held(self):
        r1, r2, r3 = Rec(), Rec(), Rec()
        a = self.book.new('n1', r1, deadline_s=10)
        b = self.book.new('n1', r2, deadline_s=10)
        c = self.book.new('n2', r3, deadline_s=10)
        self.book.answer(b, True, '', 'new')
        self.book.answer(c, True, '', 'other')
        self.assertEqual(self.book.poll(), 1, 'only n2; n1 newer answer held')
        self.assertEqual((r1.got, r2.got, r3.got), ([], [], [(True, '', 'other')]))
        self.book.answer(a, True, '', 'old')
        self.assertEqual(self.book.poll(), 2)
        self.assertEqual((r1.got, r2.got), ([(True, '', 'old')], [(True, '', 'new')]))

    def test_head_past_deadline_ends_with_timeout_then_next(self):
        r1, r2 = Rec(), Rec()
        self.book.new('n', r1, deadline_s=5)
        b = self.book.new('n', r2, deadline_s=50)
        self.book.answer(b, True, '', 2)
        self.assertEqual(self.book.poll(), 0)
        self.t += 6
        self.assertEqual(self.book.poll(), 2)
        self.assertEqual((r1.got, r2.got), ([(False, 'timeout', None)], [(True, '', 2)]))

    def test_exactly_one_done(self):
        r = Rec()
        a = self.book.new('n', r, deadline_s=5)
        self.book.answer(a, True, '', 1)
        self.book.answer(a, False, 'late', None)
        self.book.poll()
        self.t += 10
        self.book.poll()
        self.book.answer(a, True, '', 3)
        self.book.poll()
        self.assertEqual(r.got, [(True, '', 1)])

    def test_cancel_and_cancel_owner_before_and_after_answer(self):
        for when in ('before', 'after'):
            for how in ('cancel', 'owner'):
                with self.subTest(when=when, how=how):
                    r, keep = Rec(), Rec()
                    a = self.book.new('n%s%s' % (when, how), r, owner='win7', deadline_s=5)
                    k = self.book.new('k%s%s' % (when, how), keep, owner='win8', deadline_s=5)
                    if when == 'after':
                        self.book.answer(a, True, '', 1)
                    self.book.cancel(a) if how == 'cancel' else self.book.cancel_owner('win7')
                    self.book.answer(a, True, '', 2)
                    self.book.answer(k, True, '', 'k')
                    self.t += 10
                    self.book.poll()
                    self.assertEqual(r.got, [], 'no done after cancel')
                    self.assertEqual(keep.got, [(True, '', 'k')], 'another owner stays')

    def test_cancel_frees_order_for_the_next_of_the_name(self):
        r1, r2 = Rec(), Rec()
        a = self.book.new('n', r1, deadline_s=50)
        b = self.book.new('n', r2, deadline_s=50)
        self.book.answer(b, True, '', 'b')
        self.book.cancel(a)
        self.assertEqual(self.book.poll(), 1)
        self.assertEqual(r2.got, [(True, '', 'b')])

    def test_fail_all_fixed_text_late_job_done_dropped(self):
        self.assertEqual(async_tickets.NO_CONNECTION, NO_CONN)
        r1, r2 = Rec(), Rec()
        a = self.book.new('n', r1, deadline_s=50)
        b = self.book.new('m', r2, deadline_s=50)
        self.book.bind_job(a, 41)
        self.book.bind_job(b, 42)
        self.book.fail_all()
        self.assertFalse(self.book.answer_job(41, True, '', 'late'), 'a job_done after that finds no ticket')
        self.book.poll()
        self.assertEqual((r1.got, r2.got), ([(False, NO_CONN, None)], [(False, NO_CONN, None)]))

    def test_full_book_gives_0_and_owner_must_be_a_key(self):
        for _ in range(8):
            self.assertGreater(self.book.new('n', Rec(), deadline_s=5), 0)
        self.assertEqual(self.book.new('n', Rec(), deadline_s=5), 0)
        book = AsyncTickets(4)
        for bad in (object(), [1], {'w': 1}, 1.5):
            with self.subTest(owner=bad):
                with self.assertRaises(TypeError):
                    book.new('n', Rec(), owner=bad)

    def test_done_raising_does_not_stop_others(self):
        r = Rec()
        a = self.book.new('n', lambda *x: 1 / 0, deadline_s=5)
        b = self.book.new('m', r, deadline_s=5)
        self.book.answer(a, True, '', 1)
        self.book.answer(b, True, '', 2)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(self.book.poll(), 2)
        self.assertEqual(r.got, [(True, '', 2)])


# ============================================================================================ LocalClient
class Local(unittest.TestCase):
    def setUp(self):
        GATE.set()
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.c = LocalClient(self.core)
        self.addCleanup(self.c.close)

    def drive(self, until, timeout=5.0, poll_thread=None):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.core.ui_jobs.run_fast()
            if poll_thread is None:
                self.c.poll()
            if until():
                return True
            time.sleep(0.005)
        return False

    def test_done_only_inside_poll_in_the_polling_thread(self):
        r = Rec()
        t = self.c.query_async(FAST, {'n': 3}, r)
        self.assertGreater(t, 0)
        self.core.ui_jobs.run_fast()                    # the job ran (core side) - nothing delivered yet
        time.sleep(0.05)
        self.assertEqual(r.got, [], 'never outside poll')
        th = threading.Thread(target=self.c.poll, name='tk-thread')
        th.start()
        th.join(2)
        self.assertEqual(r.got, [(True, '', {'n': 3})])
        self.assertEqual([x.name for x in r.threads], ['tk-thread'])

    def test_snapshot_in_the_next_poll(self):
        r = Rec()
        t = self.c.query_async('channels', None, r)
        self.assertGreater(t, 0)
        self.assertEqual(r.got, [])
        self.c.poll()
        self.assertEqual(len(r.got), 1)
        self.assertIs(r.got[0][0], True)

    def test_refused_at_once_ticket_0_no_done_no_exception(self):
        r = Rec()
        for name, args in (('zztw.nonesuch', None), (FAST, {'n': 'x'}), (FAST, {'zz': 1})):
            with self.subTest(name=name, args=args):
                self.assertEqual(self.c.query_async(name, args, r), 0)
        self.drive(lambda: False, timeout=0.1)
        self.assertEqual(r.got, [])

    def test_failure_and_too_large_come_as_done_false(self):
        r1, r2 = Rec(), Rec()
        self.assertGreater(self.c.query_async(FAIL, None, r1), 0)
        self.assertGreater(self.c.query_async(BIG, None, r2), 0)
        self.assertTrue(self.drive(lambda: r1.got and r2.got))
        self.assertEqual(r1.got[0][0::2], (False, None))
        self.assertEqual(r2.got[0][0::2], (False, None))
        self.assertIn('too large', r2.got[0][1])

    def test_does_not_wait(self):
        GATE.clear()
        self.addCleanup(GATE.set)
        t0 = time.monotonic()
        for n in range(3):
            self.assertGreater(self.c.query_async(SLOW, {'n': n}, Rec()), 0)
        self.assertLess(time.monotonic() - t0, 0.1)

    def test_cancel_before_and_after_answer_no_done(self):
        for when in ('before', 'after'):
            with self.subTest(when=when):
                r = Rec()
                t = self.c.query_async(FAST, {'n': 1}, r, owner='w1')
                if when == 'after':
                    self.core.ui_jobs.run_fast()
                self.c.cancel(t) if when == 'before' else self.c.cancel_owner('w1')
                self.drive(lambda: False, timeout=0.1)
                self.assertEqual(r.got, [])

    def test_order_two_of_one_name_other_name_free(self):
        got = []
        GATE.clear()
        self.addCleanup(GATE.set)
        a = self.c.query_async(SLOW, {'n': 1}, lambda *x: got.append(('a',) + x))
        b = self.c.query_async(SLOW, {'n': 2}, lambda *x: got.append(('b',) + x))
        f = self.c.query_async(FAST, {'n': 9}, lambda *x: got.append(('f',) + x))
        self.assertTrue(a and b and f)
        self.assertTrue(self.drive(lambda: any(g[0] == 'f' for g in got)), 'another name not held up')
        GATE.set()
        self.assertTrue(self.drive(lambda: len(got) == 3))
        self.assertEqual([g[0] for g in got if g[0] != 'f'], ['a', 'b'], 'two of one name in their order')

    def test_local_limits_async_32_waiting_4(self):
        self.assertEqual((MAX_OPEN_ASYNC['local'], MAX_OPEN_QUERIES_BY_ORIGIN['local']), (32, 4))
        GATE.clear()
        self.addCleanup(GATE.set)
        got = [self.c.query_async(SLOW, {'n': i}, Rec()) for i in range(33)]
        self.assertTrue(all(got[:32]))
        self.assertEqual(got[32], 0, 'the 33rd open ticket is refused')


# ============================================================================================ server (GuiApi)
class Server(ApiEnv):
    def setUp(self):
        GATE.set()
        super().setUp()
        self.addCleanup(GATE.set)

    def aq(self, a, name, args=None, conn=C1, **extra):
        body = {'name': name, 'args': args or {}, 'async': True}
        body.update(extra)
        return self.req('query', a['token'], body, conn=conn)

    def attach(self, a, conn):
        self.assertEqual(self.req('events/attach', a['token'], {'ticket': a['ticket']}, conn=conn)[0], 200)

    def events(self, a, conn, wait=0.3):
        status, b = self.req('events', a['token'], conn=conn, query={'seq': 0, 'wait': wait})
        self.assertEqual(status, 200, b)
        return [e for e in b.get('events', []) if e.get('kind', e.get('type')) == 'job_done' or 'job_done' in str(e)]

    def wait_done(self, a, conn, job_id, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for e in self.events(a, conn):
                if str(job_id) in str(e):
                    return e
        return None

    def test_async_answer_at_once_and_job_done_to_this_login_only(self):
        a = self.ok_login(conn=C1)
        # another login (Web S4 f9fed2eb3: one login per call, a second login of the same call replaces the first)
        b = self.ok_login(call=VIEW, conn=C3)
        self.attach(a, C2)
        st, ans = self.aq(a, FAST, {'n': 5})
        self.assertEqual(st, 200, ans)
        self.assertEqual(set(ans), {'ok', 'job_id'})
        e = self.wait_done(a, C2, ans['job_id'])
        self.assertIsNotNone(e, 'job_done with the result to the asking login')
        self.assertIn("'n': 5", str(e).replace('"', "'"))
        self.attach(b, 'conn-d')
        self.assertNotIn(str(ans['job_id']), str(self.events(b, 'conn-d')), 'another login never sees it')

    def test_async_must_be_true_or_false(self):
        a = self.ok_login()
        for bad in ('yes', 1, None, [True]):
            with self.subTest(bad=bad):
                self.assertEqual(self.aq(a, FAST, **{'async': bad})[0], 400)

    def test_net_async_limit_8_per_account_over_logout_and_new_login(self):
        self.assertEqual(MAX_OPEN_ASYNC['net'], 8)
        GATE.clear()
        a = self.ok_login(conn=C1)
        for i in range(8):
            self.assertEqual(self.aq(a, SLOW, {'n': i})[0], 200)
        self.assertEqual(self.aq(a, SLOW, {'n': 8})[0], 429, 'the 9th open one')
        self.assertEqual(self.req('logout', a['token'])[0], 200)
        b = self.ok_login(conn=C3)
        self.assertEqual(self.aq(b, SLOW, {'n': 9}, conn=C3)[0], 429, 'still counted after logout and a new login')
        v = self.ok_login(call=VIEW, conn='conn-v')
        self.assertEqual(self.aq(v, SLOW, {'n': 1}, conn='conn-v')[0], 200, 'another account has its own')
        GATE.set()
        end = time.monotonic() + 5
        while time.monotonic() < end and self.aq(b, FAST, {'n': 1}, conn=C3)[0] != 200:
            time.sleep(0.05)
        self.assertEqual(self.aq(b, FAST, {'n': 2}, conn=C3)[0], 200, 'free again after the jobs ended')

    def test_net_waiting_limit_2_per_account(self):
        self.assertEqual(MAX_OPEN_QUERIES_BY_ORIGIN['net'], 2)
        self._stop_tasker()                              # waiting queries stay open for JOB_WAIT_S
        a = self.ok_login(conn=C1)      # one login per call (Web S4): the two waiting ones of one login
        res = []
        ths = [threading.Thread(target=lambda tok=t, cn=cn: res.append(
            self.req('query', tok, {'name': FAST, 'args': {}}, conn=cn)[0])) for t, cn in
            ((a['token'], C1), (a['token'], C1))]
        for th in ths:
            th.start()
        time.sleep(0.1)
        st, ans = self.req('query', a['token'], {'name': FAST, 'args': {}}, conn=C1)
        for th in ths:
            th.join(3)
        self.assertEqual(st, 429, ans)
        v = self.ok_login(call=VIEW, conn='conn-v')     # per account: another one is not held by these two
        st_v = []
        tv = threading.Thread(target=lambda: st_v.append(
            self.req('query', v['token'], {'name': FAST, 'args': {}}, conn='conn-v')[0]))
        tv.start()
        for th in ths:
            th.join(3)
        tv.join(3)
        self.assertEqual(sorted(res), [504, 504])
        self.assertNotEqual(st_v, [429], 'another account is held by the waiting ones of this account')

    def test_same_call_new_login_replaces_old(self):
        """ Web S4: the second login of a call ends the first (401); the new one asks """
        a = self.ok_login(conn=C1)
        b = self.ok_login(conn=C3)
        self.assertEqual(self.aq(a, FAST, {'n': 1})[0], 401)
        self.assertEqual(self.aq(b, FAST, {'n': 1}, conn=C3)[0], 200)

    def test_abandoned_waiting_queries_do_not_fill_the_net_lane_of_other_accounts(self):
        """ review of CORE-109: a query that gave up frees its place at once, but its job stays in the shared net job
        queue until the tasker reaches it. One account must not fill that queue (and lock out other accounts'
        queries and commands) by asking again and again while the tasker is busy (SECURITY>CORE-48: per account) """
        self.acc.users['MD4OPR'] = ['operator', PW, 'h4', False]
        self._stop_tasker()                              # the tasker busy for a few seconds
        a = self.ok_login(conn=C1)
        other = self.ok_login(call='MD4OPR', conn='cv')

        def ask():
            for _ in range(13):
                self.req('query', a['token'], {'name': FAST, 'args': {}}, conn=C1)
        ths = [threading.Thread(target=ask) for _ in range(2)]
        for th in ths:
            th.start()
        for th in ths:
            th.join(30)
        st, ans = self.req('call', other['token'], {'name': 'zzgui.mark', 'args': {'n': 1}}, conn='cv')
        self.assertEqual(st, 200, 'another account is locked out of the net queue: %r' % (ans,))

    def test_too_large_result_ok_false_without_result(self):
        a = self.ok_login()
        self.attach(a, C2)
        st, ans = self.aq(a, BIG)
        self.assertEqual(st, 200)
        e = self.wait_done(a, C2, ans['job_id'])
        self.assertIsNotNone(e)
        s = str(e).replace('"', "'")
        self.assertRegex(s, r"'ok': False")
        self.assertNotIn('xxxx', s)

    def test_logout_before_the_end_job_done_ok_false_without_result(self):
        """ MUSS 3: at the delivery the login must still be there - else job_done ok false without a result
        (read at the core's event bus: after a logout no stream of that login is left to read it from) """
        from unittest import mock
        bus = self.core.ui_events
        sent = []
        orig = bus.publish
        GATE.clear()
        with mock.patch.object(bus, 'publish', side_effect=lambda kind, **f: (sent.append((kind, f)),
                                                                              orig(kind, **f))[1]):
            a = self.ok_login(conn=C1)
            st, ans = self.aq(a, SLOW, {'n': 7})
            self.assertEqual(st, 200)
            self.req('logout', a['token'])
            b = self.ok_login(conn=C3)
            self.attach(b, C2)
            GATE.set()
            end = time.monotonic() + 3
            while time.monotonic() < end and not any(k == 'job_done' and f.get('id') == ans['job_id']
                                                     for k, f in sent):
                time.sleep(0.02)
        done = [f for k, f in sent if k == 'job_done' and f.get('id') == ans['job_id']]
        self.assertEqual(len(done), 1, sent[-5:])
        self.assertIs(done[0].get('ok'), False)
        self.assertIsNone(done[0].get('result'))
        self.assertNotIn("'slow': 7", str(self.events(b, C2)).replace('"', "'"), 'and nobody else gets it')

    def test_rights_ratchet_over_all_names_with_async(self):
        """ every registered query, roles viewer/operator over the net (no admin account in the fakes): a name above
        the role or local_only -> 403 also with async; else never 403 """
        accounts = {'viewer': (VIEW, 'cv'), 'operator': (CALL, 'co')}
        logins = {r: self.ok_login(call=c, conn=cn) for r, (c, cn) in accounts.items()}
        checked = 0
        for name, q in sorted(QUERIES.items()):
            if name == SLOW:
                continue
            for role, a in logins.items():
                with self.subTest(name=name, role=role):
                    st, ans = self.aq(a, name, conn=accounts[role][1])
                    forbidden = q.local_only or role_rank(role) < role_rank(q.role)
                    if forbidden:
                        self.assertEqual(st, 403, ans)
                    else:
                        self.assertNotEqual(st, 403, ans)
                    checked += 1
        self.assertGreater(checked, 20)


# ============================================================================================ NetClient (DEV-GUI)
@unittest.skipUnless(NetClient is not None and hasattr(NetClient, 'query_async'),
                     'NetClient of DEV-GUI not built yet (S3.4c client side over the net)')
class NetClientSide(unittest.TestCase):
    def test_connection_lost_and_resync_end_open_tickets_with_the_fixed_text(self):
        self.skipTest('to write against the NetClient interface once it exists (§5.1a: fail_all on loss/resync)')


if __name__ == '__main__':
    unittest.main()
