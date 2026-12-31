"""
fern_gui.md §5.3 (TW-P147, R75): large results in parts.
- TransferStore: limits per login and in all (a full login drops its own oldest), 410 Gone for unknown, ended,
  another login's and no longer allowed transfers, idle time only from the delivery (PLAN-PROTOKOLL>CORE-2 M2),
  a secret transfer at most SECRET_MAX_S (SECURITY>CORE-122 SOLL 2), cancel idempotent.
- assemble: every check before anything is kept (SECURITY>CORE-122 SOLL 1 a-d), length and sha256.
- over the line (real GuiListener + NetClient, loopback, port 0): a query answer and a slow query's job_done of
  several MiB arrive whole; an old client gets the reason; a command keeps ok when its result is lost (M1).
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import base64
import hashlib
import time
import unittest
from unittest import mock

from core.ui_port import commands, queries, wire
from core.ui_port.commands import COMMANDS
from core.ui_port.jobs import JobFailed
from core.ui_port.net import assemble, size_guard, transfers
from core.ui_port.net.errors import Gone
from core.ui_port.queries import QUERIES
from tests.log_assert import assert_no_logs

KIB = 1024
MIB = 1024 * 1024


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestStore(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        # PRIO 168: room for TRANSFERS_PER_LOGIN (8) small transfers of one login (test_limits)
        self.st = transfers.TransferStore(clock=self.clock, part_bytes=4 * KIB, bytes_max=128 * KIB)
        transfers.set_result_max(256 * KIB)
        self.addCleanup(transfers.set_result_max, transfers.RESULT_MAX_DEFAULT)

    def test_parts_whole_and_again(self):
        data = bytes(range(256)) * 41            # 10496 bytes: 3 parts of 4 KiB
        meta, p0 = self.st.offer('A', 'zz.q', data)
        self.assertEqual((meta['parts'], meta['bytes'], meta['sha256']), (3, len(data),
                                                                          hashlib.sha256(data).hexdigest()))
        got = {0: base64.b64decode(p0)}
        for n in (2, 1, 1):                      # any order, a part again
            d, of, secret = self.st.part('A', meta['id'], n)
            got[n] = base64.b64decode(d)
            self.assertEqual((of, secret), (3, False))
        self.assertEqual(got[0] + got[1] + got[2], data)
        self.assertEqual(self.st.count('A'), 1)
        self.assertTrue(self.st.cancel('A', meta['id']))
        self.assertFalse(self.st.cancel('A', meta['id']))           # idempotent
        self.assertEqual(self.st.held_bytes(), 0)

    def test_gone_for_all_that_is_not_ours(self):
        meta, _ = self.st.offer('A', 'zz.q', b'x' * 9000)
        for owner, tid, n in (('B', meta['id'], 1), ('A', 'nope' * 6, 1), ('A', meta['id'], 3),
                              ('A', meta['id'], True), ('A', None, 0)):
            with self.assertRaises(Gone):
                self.st.part(owner, tid, n)
        self.assertEqual(Gone.status, 410)
        with self.assertRaises(Gone):
            self.st.part('A', meta['id'], 1, may=lambda name: False)
        with self.assertRaises(Gone):                               # the transfer went with the refusal
            self.st.part('A', meta['id'], 1)

    def test_a_raising_check_refuses(self):
        meta, _ = self.st.offer('A', 'zz.q', b'x' * 9000)
        with self.assertRaises(Gone):
            self.st.part('A', meta['id'], 1, may=lambda name: 1 / 0)

    def test_limits(self):
        with self.assertRaises(JobFailed) as cm:
            self.st.offer('A', 'zz.q', b'x' * (257 * KIB))
        self.assertIn('result too large', str(cm.exception))
        ids = [self.st.offer('A', 'zz.q', b'x' * 9000)[0]['id'] for _ in range(transfers.TRANSFERS_PER_LOGIN + 1)]
        self.assertEqual(self.st.count('A'), transfers.TRANSFERS_PER_LOGIN)
        with self.assertRaises(Gone):                               # the own oldest made room (S1)
            self.st.part('A', ids[0], 0)
        self.st.part('A', ids[-1], 0)

    def test_busy_in_all_never_drops_another_login(self):
        st = transfers.TransferStore(clock=self.clock, part_bytes=4 * KIB, bytes_max=512 * KIB)
        a = st.offer('A', 'zz.q', b'x' * (250 * KIB))[0]
        b = st.offer('B', 'zz.q', b'x' * (250 * KIB))[0]
        with self.assertRaises(JobFailed) as cm:
            st.offer('C', 'zz.q', b'x' * (100 * KIB))
        self.assertIn('busy', str(cm.exception))
        from core.ui_port.net.api import _status_of
        self.assertEqual(_status_of(cm.exception), 429)
        st.part('A', a['id'], 0)
        st.part('B', b['id'], 0)

    def test_idle_counts_from_the_delivery(self):
        """ PLAN-PROTOKOLL>CORE-2 M2: the idle clock starts once the answer naming the transfer is written
        (delivered), never at the build; while a part is on its way there is none; PART_MAX_S always holds """
        idle = transfers.PART_IDLE_S
        served, _ = self.st.offer('A', 'zz.q', b'x' * 9000)                     # a query answer with part 0
        waiting, _ = self.st.offer('A', 'zz.q', b'x' * 9000, served=False)      # a job_done in the queue
        self.clock.t += idle + 5                     # the answer with part 0 still on a slow line, events late
        self.st.part('A', served['id'], 1)           # both still there
        self.st.part('A', waiting['id'], 0)
        self.st.delivered([served['id']])            # part 0 written ...
        self.st.delivered([served['id']])            # ... and part 1
        self.st.delivered([waiting['id']], sending=False)       # the job_done reached the client
        self.clock.t += idle - 1
        self.st.part('A', waiting['id'], 1)          # on its way: no idle time
        self.clock.t += idle + 5
        with self.assertRaises(Gone):
            self.st.part('A', served['id'], 0)       # idle since its last delivery
        self.st.delivered([waiting['id']])           # part 0 (asked before the job_done went out) ...
        self.st.delivered([waiting['id']])           # ... and part 1 written now
        self.st.part('A', waiting['id'], 2)
        self.clock.t = 1000.0 + transfers.PART_MAX_S + 1
        with self.assertRaises(Gone):
            self.st.part('A', waiting['id'], 2)

    def test_events_late_by_40_s(self):
        """ M2 / §13 test 26: the client reads its events 40 s late - the transfer of the job_done is still there """
        meta, _ = self.st.offer('A', 'zz.cmd', b'x' * 9000, served=False)
        self.clock.t += 40
        self.st.delivered([meta['id']], sending=False)
        self.clock.t += 5
        self.st.part('A', meta['id'], 0)

    def test_secret_is_held_briefly(self):
        meta, _ = self.st.offer('A', 'zz.q', b'x' * 9000, secret=True, served=False)
        self.assertTrue(meta['secret'])
        self.clock.t += transfers.SECRET_MAX_S - 1
        self.assertTrue(self.st.part('A', meta['id'], 1)[2])
        self.clock.t += 2
        with self.assertRaises(Gone):
            self.st.part('A', meta['id'], 1)
        self.assertEqual(self.st.held_bytes(), 0)

    def test_drop_login(self):
        self.st.offer('A', 'zz.q', b'x' * 9000)
        b = self.st.offer('B', 'zz.q', b'x' * 9000)[0]
        self.st.drop_login('A')
        self.assertEqual((self.st.count('A'), self.st.count('B')), (0, 1))
        self.st.part('B', b['id'], 0)

    def test_result_max_clamped(self):
        for value, want in ((1, 256 * KIB), (128 * MIB, 64 * MIB), ('x', transfers.RESULT_MAX_DEFAULT),
                            (True, transfers.RESULT_MAX_DEFAULT), (32 * MIB, 32 * MIB)):
            self.assertEqual(transfers.clamp_result_max(value), want)

    def test_web_cfg_key(self):
        from cfg import web_cfg
        self.assertEqual(web_cfg._AREA_DEFAULTS['gui']['result_max'], 16 * MIB)
        self.assertIn('result_max', web_cfg.GUI_CLAMPED)


class TestAssemble(unittest.TestCase):
    PB = 4 * KIB

    def make(self, value, secret=False):
        text = wire.dumps(value).encode('utf-8')
        st = transfers.TransferStore(part_bytes=self.PB)
        meta, p0 = st.offer('A', 'zz.q', text, secret=secret)
        return st, meta, {'n': 0, 'data': p0}

    def fetch(self, st, meta, change=None):
        def fetch(n):
            data, of, secret = st.part('A', meta['id'], n)
            got = {'ok': True, 'transfer': meta['id'], 'n': n, 'of': of, 'data': data}
            if secret:
                got['secret'] = True
            return change(n, got) if change else got
        return fetch

    def test_whole(self):
        value = {'rows': [{'call': f'MD{i % 9 + 1}A{i:04d}', 'n': i} for i in range(800)]}
        st, meta, p0 = self.make(value)
        self.assertGreater(meta['parts'], 3)
        self.assertEqual(assemble.assemble(meta, p0, self.fetch(st, meta), self.PB), value)
        self.assertEqual(assemble.assemble(meta, None, self.fetch(st, meta), self.PB), value)     # job_done

    def broken(self, meta, p0, fetch, limit=assemble.CLIENT_LIMIT, pb=None):
        with self.assertRaises(assemble.Broken) as cm:
            assemble.assemble(meta, p0, fetch, pb or self.PB, limit)
        self.assertIn('transfer broken', str(cm.exception))
        return str(cm.exception)

    def test_checks_before_any_buffer(self):
        st, meta, p0 = self.make('x' * 20000)
        never = mock.Mock(side_effect=AssertionError('fetched'))
        self.broken(meta, p0, never, limit=10000)                               # (a) own limit
        self.broken(dict(meta, parts=meta['parts'] + 1), p0, never)             # (a) parts do not match
        self.broken(dict(meta, bytes=10 ** 9, parts=-(-10 ** 9 // self.PB)), p0, never)    # never 1 GB
        self.broken(meta, p0, never, pb=300 * KIB)                              # part size of the login unusable
        self.broken(dict(meta, id=7), p0, never)
        never.assert_not_called()

    def test_part_answers_checked(self):
        st, meta, p0 = self.make('x' * 20000)
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: dict(g, n=n + 1)))           # (b) another n
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: dict(g, transfer='y' * 22)))  # (b) another id
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: dict(g, data=g['data'][:-8])))   # (b) length
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: dict(g, data=g['data'] + 'AAAA')))   # (c) more
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: dict(g, data='!' + g['data'][1:])))  # (c) strict
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: dict(g, secret=True)))       # (d) secret mixed
        self.broken(dict(meta, sha256='0' * 64), p0, self.fetch(st, meta))                    # checksum

    def test_secret_part_without_mark_is_broken(self):
        st, meta, p0 = self.make('s' * 20000, secret=True)
        self.broken(meta, p0, self.fetch(st, meta, lambda n, g: {k: v for k, v in g.items() if k != 'secret'}))
        self.assertEqual(assemble.assemble(meta, p0, self.fetch(st, meta), self.PB), 's' * 20000)

    def test_wire_loads_limit(self):
        with self.assertRaises(ValueError):
            wire.loads('"' + 'x' * 100 + '"', limit=50)
        self.assertEqual(wire.loads('"' + 'x' * (300 * KIB) + '"', limit=1 * MIB), 'x' * (300 * KIB))


class TestEvents(unittest.TestCase):
    def test_lost_result_of_a_command_keeps_ok(self):
        """ PLAN-PROTOKOLL>CORE-2 M1: a command ran - never ok False for a result that did not arrive """
        cmd = size_guard.result_lost({'name': 'net1:cfg.export', 'ok': True, 'error': ''}, 'transfer broken')
        self.assertEqual((cmd['ok'], cmd['result'], cmd['result_lost']), (True, None, 'transfer broken'))
        q = size_guard.result_lost({'name': 'net1:?zz.q:3', 'ok': True}, 'transfer broken')
        self.assertEqual((q['ok'], q['error']), (False, 'transfer broken'))

    def test_stand_in_of_a_command(self):
        with self.assertLogs('PoPT', 'WARNING'):
            got = size_guard.stand_in({'seq': 4, 'kind': 'job_done',
                                       'f': {'name': 'net1:cfg.export', 'id': 9, 'ok': True, 'result': 'x'}},
                                      10 ** 6)
        self.assertEqual((got['f']['ok'], got['f']['result']), (True, None))
        self.assertIn('result too large', got['f']['result_lost'])


class TestOverTheLine(unittest.TestCase):
    """ real GuiListener + NetClient (loopback), an operator; the core's transfers in small parts (64 KiB) """
    def setUp(self):
        from cfg.log_helpers import _THROTTLE
        _THROTTLE.reset()                   # the 'too large' lines are throttled per name across tests
        from test_gui_listener_loopback_r66 import Env
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        queries.query('zzgui.big', role='operator', local_only=False, args={'n': (int, 0)})(
            lambda core, n: 'b' * n)
        self.addCleanup(QUERIES.pop, 'zzgui.big', None)
        queries.query('zzgui.slow', role='operator', local_only=False, slow=True, args={'n': (int, 0)})(
            lambda core, n: {'rows': ['MD5ROW-%d' % (i % 16) for i in range(n)]})
        self.addCleanup(QUERIES.pop, 'zzgui.slow', None)
        commands.command('zzgui.export', role='operator', local_only=False, result=True, args={'n': (int, 0)})(
            lambda core, n: 'e' * n)
        self.addCleanup(COMMANDS.pop, 'zzgui.export', None)
        self.api = self.env.listener._api

    def client(self, parts=True):
        from core.ui_port.net.client import NetClient
        from test_gui_listener_loopback_r66 import LOCAL
        from test_gui_net_api_r66 import PW
        self.env.acc.users['MD4OPR'] = ['operator', PW, 'h-op', False]
        c = NetClient(LOCAL, self.env.port, tls=False)
        self.addCleanup(c.close)
        got = []
        with mock.patch.object(assemble, 'CAP', 'parts' if parts else 'none'):
            c.login_async('MD4OPR', PW, lambda ok, error, info: got.append((ok, error)))
            end = time.monotonic() + 5
            while time.monotonic() < end and not (got and c.state == 'connected'):
                c.poll()
                time.sleep(0.01)
        self.assertTrue(got and got[0][0], got)
        return c

    def wait_done(self, c, ticket_kind, start):
        done = []
        ticket = start(lambda ok, error, result: done.append((ok, error, result)))
        self.assertTrue(ticket)
        end = time.monotonic() + 30
        while time.monotonic() < end and not done:
            c.poll()
            time.sleep(0.01)
        self.assertTrue(done, ticket_kind)
        return done[0]

    def test_query_answer_in_parts(self):
        c = self.client()
        for n in (200 * KIB, 2 * MIB):
            with assert_no_logs(self, 'PoPT', 'WARNING'):
                self.assertEqual(c.query('zzgui.big', n=n), 'b' * n)
        self.assertEqual(self.api.transfers.count(), 0)            # the client cancelled: freed at once
        self.assertEqual(c.state, 'connected')

    def test_slow_job_done_in_parts(self):
        c = self.client()
        ok, error, result = self.wait_done(c, 'slow', lambda done: c.query_async('zzgui.slow', {'n': 200000},
                                                                                  done))
        self.assertTrue(ok, error)
        self.assertEqual(len(result['rows']), 200000)               # ~2.6 MiB, over RESULT_MAX_BYTES
        self.assertEqual(self.api.transfers.count(), 0)

    def test_old_client_gets_the_reason(self):
        c = self.client(parts=False)
        with self.assertLogs('PoPT', 'WARNING'):
            with self.assertRaises(JobFailed) as cm:
                c.query('zzgui.big', n=300 * KIB)
        self.assertIn('a newer PoPT GUI fetches it in parts', str(cm.exception))
        self.assertEqual(c.query('zzgui.big', n=200 * KIB), 'b' * (200 * KIB))   # fits one message: as before
        ok, error, result = self.wait_done(c, 'slow', lambda done: c.query_async('zzgui.slow', {'n': 200000},
                                                                                  done))
        self.assertFalse(ok)
        self.assertIn('result too large', error)                    # slow results stay at RESULT_MAX_BYTES

    def test_command_result_in_parts_and_lost(self):
        c = self.client()
        ok, error, result = self.wait_done(c, 'call', lambda done: c.call_async('zzgui.export', {'n': 1 * MIB},
                                                                                done))
        self.assertEqual((ok, len(result or '')), (True, MIB))
        with mock.patch.object(assemble, 'assemble', side_effect=assemble.Broken('transfer broken: test')), \
                self.assertLogs('PoPT', 'WARNING'):
            ok, error, result = self.wait_done(c, 'call', lambda done: c.call_async('zzgui.export',
                                                                                    {'n': 1 * MIB}, done))
        self.assertEqual((ok, result), (True, None))                # it ran: never ok False (M1)
        self.assertEqual(self.api.transfers.count(), 0)

    def test_idle_clock_starts_when_the_answer_is_written(self):
        """ M2 over the real listener: web/server.py calls resp.sent after the write - the transfer's clock runs
        from there and no part is still 'on its way' """
        c = self.client()
        status, answer = c._ctl_request(c._gen, 'query', {'name': 'zzgui.big', 'args': {'n': 200 * KIB}})
        self.assertEqual(status, 200)
        tid = answer['transfer']['id']

        def settled():
            end = time.monotonic() + 2
            while time.monotonic() < end:
                t = self.api.transfers._items.get(tid)
                if t is not None and t.sending == 0 and t.last is not None:
                    return True
                time.sleep(0.01)
            return False
        self.assertTrue(settled())
        status, answer = c._ctl_request(c._gen, 'part', {'transfer': tid, 'n': 1})
        self.assertEqual((status, answer.get('n')), (200, 1))
        self.assertTrue(settled())

    def test_gone_is_asked_once_again_only(self):
        """ PLAN-PROTOKOLL>CORE-3 N1, narrowed by WEB-151: a 410 on a part - a reading query is asked once again,
        a second 410 ends the call with 'transfer gone' (never a loop of large queries dropping each other) """
        c = self.client()
        calls = []
        queries.query('zzgui.counted', role='operator', local_only=False, args={'n': (int, 0)})(
            lambda core, n: calls.append(n) or 'c' * n)
        self.addCleanup(QUERIES.pop, 'zzgui.counted', None)
        with mock.patch.object(self.api.transfers, 'part', side_effect=Gone('transfer gone')):
            with self.assertRaises(JobFailed) as cm:
                c.query('zzgui.counted', n=300 * KIB)
        self.assertIn('transfer gone', str(cm.exception))
        self.assertEqual(len(calls), 2)
        self.assertEqual(c.state, 'connected')

    def test_slow_query_gone_asked_once_again(self):
        """ WEB-151: the job_done result transfer of a slow query is gone - the query once again (its ticket moves
        to the new job, AsyncTickets.rebind_job), the second result arrives; a second 410: the error """
        orig = QUERIES['zzgui.slow'].fnc          # taken once: a red subtest must not leave a wrapper to wrap again
        self.addCleanup(setattr, QUERIES['zzgui.slow'], 'fnc', orig)
        for gone_times, whole in ((1, True), (2, False)):
            with self.subTest(gone_times=gone_times):
                c = self.client()
                calls = []
                QUERIES['zzgui.slow'].fnc = lambda core, n, calls=calls: calls.append(n) or orig(core, n)
                real, left = self.api.transfers.part, [gone_times]

                def part(*a, **kw):
                    if left[0]:
                        left[0] -= 1
                        raise Gone('transfer gone')
                    return real(*a, **kw)
                with mock.patch.object(self.api.transfers, 'part', side_effect=part):
                    ok, error, result = self.wait_done(c, 'slow', lambda done: c.query_async(
                        'zzgui.slow', {'n': 200000}, done))
                self.assertEqual(ok, whole, error)
                if whole:
                    self.assertEqual(len(result['rows']), 200000)
                else:
                    self.assertIn('transfer gone', error)
                self.assertEqual(len(calls), 2)                     # once again, never a loop
                QUERIES['zzgui.slow'].fnc = orig

    def test_parts_of_an_ended_login_are_gone(self):
        c = self.client()
        meta, _ = self.api.transfers.offer('nobody', 'zzgui.big', b'x' * (300 * KIB))
        status, answer = c._ctl_request(c._gen, 'part', {'transfer': meta['id'], 'n': 1})
        self.assertEqual((status, answer.get('error')), (410, 'Gone'))
        login = self.api.store.logins()[0]
        self.api.transfers.offer(login.client_id, 'zzgui.big', b'x' * (300 * KIB))
        self.api.store.end(login, 'logout')
        self.assertEqual(self.api.transfers.count(login.client_id), 0)     # owner: the client id (resume)

    def test_old_core_too_large_stays_job_failed(self):
        """ a core without parts sends the oversized answer as it is: JobFailed, the connection stays """
        c = self.client()
        with mock.patch.object(size_guard, 'ANSWER_BYTES', 16 * MIB), \
                mock.patch.object(self.api, '_parts', set()), self.assertLogs('PoPT', 'WARNING'):
            with self.assertRaises(JobFailed):
                c.query('zzgui.big', n=300 * KIB)
        self.assertEqual(c.state, 'connected')
        self.assertEqual(c.query('zzgui.big', n=10), 'b' * 10)

    def test_sizes_x1_to_x50(self):
        """ the sizes of the live forms x1 .. x50 (KOORDINATION P131: MH, UserDB, fwd queue, routing): one result
            of each, timed """
        c = self.client()
        took = {}
        for factor in (1, 10, 20, 50):
            n = factor * 160 * KIB
            t0 = time.monotonic()
            self.assertEqual(len(c.query('zzgui.big', n=n)), n)
            took[factor] = time.monotonic() - t0
        self.assertLess(took[50], 20.0, took)



class TestResultLost(unittest.TestCase):
    """ TW-R77-2/-3 (fern_gui.md §5.3 M1): a command that ran but whose result cannot travel - ok stays,
    result_lost in job_done, the caller's done gets (True, 'ran, result not received: <why>', None) """
    def test_command_over_the_limit(self):
        from core.ui_port.jobs import ResultLost
        run = commands._with_result('zz.cmd', lambda: 'x' * 5000, limit=1000)
        with self.assertLogs('PoPT', 'WARNING'), self.assertRaises(ResultLost) as cm:
            run()
        self.assertIn('result too large', str(cm.exception))

    def test_runner_and_local_done(self):
        from core.ui_port.jobs import JobRunner, ResultLost, RESULT_LOST

        class Bus:
            got = []

            def publish(self, kind, **fields):
                self.got.append((kind, fields))
        ends = []

        def fnc():
            raise ResultLost('zz.cmd: result too large')
        bus = Bus()
        JobRunner(events=bus)._run('MD5XXX:zz.cmd', commands._with_end(fnc, lambda *a: ends.append(a), True),
                                   job_id=3, tag='t', with_result=True)
        kind, fields = bus.got[-1]
        self.assertEqual((kind, fields['ok'], fields['error'], fields['result']), ('job_done', True, '', None))
        self.assertIn('result too large', fields['result_lost'])
        self.assertEqual(ends, [(True, f'{RESULT_LOST}: zz.cmd: result too large', None)])

    def test_net_client_done_text(self):
        from core.ui_port.jobs import RESULT_LOST
        from core.ui_port.net.client import NetClient
        self.assertEqual(NetClient._job_end({'ok': True, 'error': '', 'result': None, 'result_lost': 'transfer gone'}),
                         (True, f'{RESULT_LOST}: transfer gone', None))
        self.assertEqual(NetClient._job_end({'ok': True, 'error': '', 'result': 5}), (True, '', 5))
        self.assertFalse(NetClient._job_end({'ok': False, 'error': 'x', 'result_lost': 'y'})[0])


class TestAfterSend(unittest.TestCase):
    """ PLAN-PROTOKOLL>CORE-3 N3: resp.sent is called on every way out of WebHandler._send """
    def handler(self, allow=True, write=None):
        from types import SimpleNamespace
        from web.server import WebHandler
        h = WebHandler.__new__(WebHandler)
        security = SimpleNamespace(allow_tx=lambda ip: allow, count=lambda *a, **kw: None)
        h.server = SimpleNamespace(listener=SimpleNamespace(security=security, security_headers=[], cfg={
            'body_timeout': 5}, send_min_rate=1000))
        h.ip, h.close_connection, h.st = '192.0.2.5', False, None
        h.wfile = mock.Mock()
        if write is not None:
            h.wfile.write.side_effect = write
        return h

    def send(self, h):
        from web.app import Response
        got = []
        resp = Response(200, b'{}')
        resp.sent = got.append
        h._send(resp)
        return got

    def test_every_way_out(self):
        self.assertEqual(self.send(self.handler()), [True])
        self.assertEqual(self.send(self.handler(allow=False)), [False])          # the tx limit
        self.assertEqual(self.send(self.handler(write=OSError('gone'))), [False])

        def boom(_data):
            raise ValueError('unexpected')
        with self.assertRaises(ValueError):
            got = []
            from web.app import Response
            resp = Response(200, b'{}')
            resp.sent = got.append
            self.handler(write=boom)._send(resp)
        self.assertEqual(got, [False])

    def test_a_raising_hook_is_logged_not_raised(self):
        from web.app import Response
        resp = Response(200, b'{}')
        resp.sent = lambda ok: 1 / 0
        with self.assertLogs('PoPT', 'WARNING'):
            self.handler()._send(resp)


class TestResume(unittest.TestCase):
    """ §5.3 with TB-FG-2 (fern_gui.md §4.2a): the transfers belong to the login (its client id, not its token);
    a resume drops them (the client resyncs and asks again) and shapes the new event stream as the old one """
    def setUp(self):
        from test_gui_net_resume_tbfg2 import ResumeEnv

        class Env(ResumeEnv):
            def runTest(self):
                pass
        self.env = Env()
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.api = self.env.api

    def test_resume_drops_the_transfers_and_keeps_the_shape(self):
        from test_gui_net_api_r66 import C1
        a = self.env.ok_login(caps=['parts'])
        self.assertIn('parts', a['caps'])
        cid = a['client_id']
        self.assertIn(cid, self.api._parts)
        self.api.transfers.offer(cid, 'zz.q', b'x' * (300 * KIB))
        self.api.conn_closed(C1)
        b = self.env.ok_resume(a['resume'])
        self.assertEqual(self.api.transfers.count(cid), 0)          # resync: asked again
        self.assertIn('parts', b['caps'])
        login = self.api.store.logins()[0]
        self.assertIsNotNone(login.stream.shape)                    # a job_done over PART_BYTES still a transfer
        kind, fields = login.stream.shape('job_done', {'name': 'zz.cmd', 'ok': True, 'result': 'r' * (200 * KIB)})
        self.assertIn('transfer', fields)
        self.assertNotIn('result', fields)

    def test_resume_without_parts_offers_none(self):
        from test_gui_net_api_r66 import C1
        a = self.env.ok_login()
        self.api.conn_closed(C1)
        b = self.env.ok_resume(a['resume'])
        self.assertNotIn('caps', b)
        self.assertIsNone(self.api.store.logins()[0].stream.shape)


if __name__ == '__main__':
    unittest.main()
