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
        self.st = transfers.TransferStore(clock=self.clock, part_bytes=4 * KIB, bytes_max=64 * KIB)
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
        served, _ = self.st.offer('A', 'zz.q', b'x' * 9000)
        waiting, _ = self.st.offer('A', 'zz.q', b'x' * 9000, served=False)      # a job_done in the queue (M2)
        self.clock.t += transfers.PART_IDLE_S + 1
        with self.assertRaises(Gone):
            self.st.part('A', served['id'], 1)
        self.st.part('A', waiting['id'], 0)
        self.clock.t += transfers.PART_IDLE_S - 1
        self.st.part('A', waiting['id'], 1)                         # each answer starts the idle time again
        self.clock.t = 1000.0 + transfers.PART_MAX_S + 1
        with self.assertRaises(Gone):
            self.st.part('A', waiting['id'], 2)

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

    def test_parts_of_an_ended_login_are_gone(self):
        c = self.client()
        meta, _ = self.api.transfers.offer('nobody', 'zzgui.big', b'x' * (300 * KIB))
        status, answer = c._ctl_request(c._gen, 'part', {'transfer': meta['id'], 'n': 1})
        self.assertEqual((status, answer.get('error')), (410, 'Gone'))
        login = self.api.store.logins()[0]
        self.api.transfers.offer(login.token_hash, 'zzgui.big', b'x' * (300 * KIB))
        self.api.store.end(login, 'logout')
        self.assertEqual(self.api.transfers.count(login.token_hash), 0)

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


if __name__ == '__main__':
    unittest.main()
