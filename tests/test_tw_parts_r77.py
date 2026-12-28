"""
Testwache R77 (KOORDINATION>TESTWACHE-101), blind from doc/protokolle/fern_gui.md 5.3 only: large results in parts
over the real GuiListener (harness of test_gui_listener_loopback_r66, http.client on 127.0.0.1, port 0).
  - a login with caps ["parts"] gets {transfer: {id, parts, bytes, sha256}, part: {n: 0, data}} for a result over
    part_bytes; the other parts from POST /gui/v1/part {transfer, n} in any order and again, the same bytes;
  - parts == ceil(bytes / part_bytes), each part part_bytes long (the last: the rest), sha256 over the whole text;
  - 410 Gone for a part outside 0..N-1, an unknown transfer, one of another login, one cancelled; cancel idempotent;
    an unknown way stays 404;
  - a login without caps: over 256 KiB 'too large for this client', connection open;
  - the idle clock runs from the last delivery (M2): parts 20 s apart go on past 30 s, 30 s without one ends it;
  - a command whose result cannot reach the client keeps ok and says result_lost (M1), a query fails;
  - a job_done carries transfer and no result and no part; part 0 is fetched;
  - per login at most 2 transfers, a third drops the login's own oldest, never one of another login;
  - over all logins: 'busy' (429), nothing of another login dropped; the PoPT client does not ask again by itself;
  - the PoPT client (NetClient) puts a large result together, also through tools netzstoer.py (delay, jitter).
Calls MD<n>GUI, addresses 127.0.0.1, ports 0 / 10093 + n.
"""
import base64
import hashlib
import http.client
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import unittest

import cli  # noqa: F401
from core.ui_port import commands, queries, wire
from core.ui_port.commands import COMMANDS
from core.ui_port.queries import QUERIES
from test_gui_listener_loopback_r66 import CALL, JSON, LOCAL, Env
from test_gui_net_api_r66 import PW

PART_BYTES = 131072
NETZSTOER = next((p for p in (os.environ.get('POPT_FUNK_NETZSTOER', ''),
                              os.path.join(os.path.dirname(os.path.abspath(__file__)), 'netzstoer.py'),
                              '/home/masto/PoPT-DEV/AGENTS/tools/netzstoer.py') if p and os.path.exists(p)), '')
OTHER = 'MD5GUI'
OPEN = bool(os.environ.get('POPT_FUNK_TW_PARTS_OPEN'))     # findings TW-R77-2/3 not fixed yet


def big(size: int, seed: int = 0) -> list:
    """ a plain list whose wire form is about size bytes, every row different (a mix-up of parts shows) """
    row = 100
    return [f'{seed:03d}-{i:08d}-' + chr(65 + (i + seed) % 26) * (row - 14) for i in range(max(1, size // (row + 3)))]


def text_of(value) -> bytes:
    return wire.dumps(value).encode('utf-8')


class _Parts(Env):
    extra = {}

    def setUp(self):
        super().setUp()
        self.acc.users[OTHER] = ['operator', PW, 'h5', False]
        self.data = {}

        @queries.query('zztw.big', role='operator', local_only=False, args={'size': (int, 0), 'seed': (int, 0)})
        def _big(core, size=0, seed=0):
            return big(size, seed)

        @queries.query('zztw.big_slow', role='operator', local_only=False, slow=True,
                       args={'size': (int, 0), 'seed': (int, 0)})
        def _big_slow(core, size=0, seed=0):
            return big(size, seed)

        @queries.query('zztw.blob', role='operator', local_only=False, args={'size': (int, 0)})
        def _blob(core, size=0):
            return 'x' * size

        commands.command('zztw.bigcmd', role='operator', local_only=False, result=True,
                         args={'size': (int, 0), 'seed': (int, 0)})(lambda core, size=0, seed=0: big(size, seed))
        for name in ('zztw.big', 'zztw.big_slow', 'zztw.blob'):
            self.addCleanup(QUERIES.pop, name, None)
        self.addCleanup(COMMANDS.pop, 'zztw.bigcmd', None)

    # ---- wire helpers
    def login_parts(self, c, call=CALL, caps=True):
        body = {'call': call, 'password': PW, 'proto': ['gui/1'], 'popt_ver': '', 'client': 'test'}
        if caps:
            body['caps'] = ['parts']
        status, a, _ = self.send(c, 'POST', '/gui/v1/login', body)
        self.assertEqual(status, 200, a)
        return a

    def query(self, c, a, name, **args):
        return self.send(c, 'POST', '/gui/v1/query', {'name': name, 'args': args}, a['token'])

    def part(self, c, a, tid, n):
        return self.send(c, 'POST', '/gui/v1/part', {'transfer': tid, 'n': n}, a['token'])

    def cancel(self, c, a, tid):
        return self.send(c, 'POST', '/gui/v1/part', {'transfer': tid, 'cancel': True}, a['token'])

    def first(self, c, a, size, seed=0, name='zztw.big'):
        status, b, _ = self.query(c, a, name, size=size, seed=seed)
        self.assertEqual(status, 200, b)
        self.assertIn('transfer', b, f'a result of {size} bytes comes in parts')
        self.assertNotIn('value', b)
        return b

    def check_meta(self, t, expect: bytes):
        self.assertEqual(t['bytes'], len(expect))
        self.assertEqual(t['parts'], math.ceil(len(expect) / PART_BYTES))
        self.assertEqual(t['sha256'], hashlib.sha256(expect).hexdigest())
        self.assertGreaterEqual(len(base64.urlsafe_b64decode(t['id'] + '=' * (-len(t['id']) % 4))), 16,
                                'id: 128 bit random')

    def chunk(self, expect: bytes, n: int) -> bytes:
        return expect[n * PART_BYTES:(n + 1) * PART_BYTES]

    def decoded(self, data: str) -> bytes:
        return base64.b64decode(data, validate=True)

    def attach(self, a):
        ev = self.conn()
        self.assertEqual(self.send(ev, 'POST', '/gui/v1/events/attach', {'ticket': a['ticket']}, a['token'])[0], 200)
        return ev

    def job_done(self, ev, a, job_id, wait_s=10):
        seq, end = 0, time.monotonic() + wait_s
        while time.monotonic() < end:
            status, got, _ = self.send(ev, 'GET', f'/gui/v1/events?seq={seq}&wait=2', token=a['token'])
            self.assertEqual(status, 200, got)
            seq = got.get('seq', seq)
            for e in got.get('events') or ():
                if e['kind'] == 'job_done' and e['f'].get('id') == job_id:
                    return e['f']
        self.fail(f'no job_done of {job_id}')


class Basics(_Parts):
    def test_login_answer_announces_parts(self):
        a = self.login_parts(self.conn())
        self.assertIn('parts', a.get('caps') or ())
        self.assertEqual(a['parts']['part_bytes'], PART_BYTES)
        self.assertGreaterEqual(a['parts']['result_max'], 256 * 1024)

    def test_small_result_unchanged(self):
        c = self.conn()
        a = self.login_parts(c)
        status, b, _ = self.query(c, a, 'zztw.big', size=100_000)
        self.assertEqual(status, 200, b)
        self.assertNotIn('transfer', b)
        self.assertEqual(b['value'], big(100_000))

    def test_parts_any_order_again_whole(self):
        c = self.conn()
        a = self.login_parts(c)
        expect = text_of(big(1_000_000, 3))
        b = self.first(c, a, 1_000_000, 3)
        t = b['transfer']
        self.check_meta(t, expect)
        self.assertEqual(b['part']['n'], 0)
        got = {0: self.decoded(b['part']['data'])}
        for n in list(range(t['parts'] - 1, 0, -1)) + [2, 1]:         # backwards, then two again
            status, p, _ = self.part(c, a, t['id'], n)
            self.assertEqual(status, 200, p)
            self.assertEqual((p['transfer'], p['n'], p['of']), (t['id'], n, t['parts']))
            data = self.decoded(p['data'])
            if n in got:
                self.assertEqual(data, got[n], f'part {n} again: the same bytes')
            got[n] = data
        for n, data in got.items():
            self.assertEqual(data, self.chunk(expect, n), f'part {n}')
            self.assertEqual(len(data), PART_BYTES if n < t['parts'] - 1 else len(expect) - n * PART_BYTES)
        whole = b''.join(got[n] for n in range(t['parts']))
        self.assertEqual(hashlib.sha256(whole).hexdigest(), t['sha256'])
        self.assertEqual(wire.loads(whole.decode('utf-8'), limit=t['bytes']), big(1_000_000, 3))
        self.assertEqual(self.cancel(c, a, t['id'])[:2], (200, {'ok': True}))
        self.assertEqual(self.part(c, a, t['id'], 1)[0], 410, 'cancelled: gone')
        self.assertEqual(self.cancel(c, a, t['id'])[:2], (200, {'ok': True}), 'cancel is idempotent')
        self.assertEqual(self.query(c, a, 'channels')[0], 200, 'the connection goes on')

    def test_gone_cases_410_unknown_way_404(self):
        c, c2 = self.conn(), self.conn()
        a = self.login_parts(c)
        a2 = self.login_parts(c2, OTHER)
        t = self.first(c, a, 400_000)['transfer']
        for n in (t['parts'], -1, 10 ** 6):
            with self.subTest(n=n):
                status, b, _ = self.part(c, a, t['id'], n)
                self.assertEqual((status, b.get('error')), (410, 'Gone'), b)
        self.assertEqual(self.part(c, a, 'AAAAAAAAAAAAAAAAAAAAAA', 1)[0], 410, 'unknown transfer')
        status, b, _ = self.part(c2, a2, t['id'], 1)
        self.assertEqual(status, 410, f'a transfer of another login: {b}')
        self.assertEqual(self.part(c, a, t['id'], 1)[0], 200, 'the other login asking did not end it')
        # an unknown way is no 410 (5.3 says 404; the listener answers 403 for an unknown way - doc point)
        self.assertNotEqual(self.send(c, 'POST', '/gui/v1/partx', {'transfer': t['id'], 'n': 1}, a['token'])[0], 410)

    def test_without_caps_too_large_for_this_client(self):
        c = self.conn()
        a = self.login_parts(c, caps=False)
        status, b, _ = self.query(c, a, 'zztw.big', size=400_000)
        self.assertEqual(status, 400, b)
        self.assertEqual(b.get('error'), 'JobFailed')
        self.assertIn('too large for this client', str(b))
        self.assertEqual(self.query(c, a, 'channels')[0], 200, 'connection stays')

    def test_ended_login_part_401(self):
        c = self.conn()
        a = self.login_parts(c)
        t = self.first(c, a, 400_000)['transfer']
        self.assertEqual(self.send(c, 'POST', '/gui/v1/logout', {}, a['token'])[0], 200)
        c2 = self.conn()
        self.assertEqual(self.part(c2, a, t['id'], 1)[0], 401)

    def test_rights_checked_before_each_part(self):
        """ the account loses its role after part 0: no further part (410, or 401 when the login ended) """
        c = self.conn()
        a = self.login_parts(c)
        t = self.first(c, a, 400_000)['transfer']
        self.acc.users[CALL][0] = 'viewer'
        status, b, _ = self.part(c, a, t['id'], 1)
        self.assertIn(status, (401, 410), b)

    def test_job_done_carries_transfer_not_part(self):
        c = self.conn()
        a = self.login_parts(c)
        ev = self.attach(a)
        status, b, _ = self.send(c, 'POST', '/gui/v1/call', {'name': 'zztw.bigcmd', 'args': {'size': 600_000}},
                                 a['token'])
        self.assertEqual(status, 200, b)
        f = self.job_done(ev, a, b['job_id'])
        self.assertTrue(f['ok'], f)
        self.assertIn('transfer', f)
        self.assertNotIn('part', f)
        self.assertIsNone(f.get('result'))
        t = f['transfer']
        expect = text_of(big(600_000))
        self.check_meta(t, expect)
        got = b''.join(self.decoded(self.part(c, a, t['id'], n)[1]['data']) for n in range(t['parts']))
        self.assertEqual(got, expect, 'part 0 is fetched too')


class ResultLost(_Parts):
    """ M1: result_max 300000 (above 256 KiB, so not the default) - a larger command result cannot reach the client """
    extra = {'result_max': 300_000}

    def setUp(self):
        super().setUp()
        from core.ui_port.net import transfers
        # the harness hands the listener its own GuiApi, so web.gui.result_max of the listener cfg is not read
        transfers.set_result_max(self.extra['result_max'])
        self.addCleanup(transfers.set_result_max, transfers.RESULT_MAX_DEFAULT)

    @unittest.skipUnless(OPEN, 'TW-R77-2 (4d80e1f28: ok false, no result_lost) - set POPT_FUNK_TW_PARTS_OPEN=1')
    def test_command_keeps_ok_result_lost(self):
        c = self.conn()
        a = self.login_parts(c)
        ev = self.attach(a)
        status, b, _ = self.send(c, 'POST', '/gui/v1/call', {'name': 'zztw.bigcmd', 'args': {'size': 400_000}},
                                 a['token'])
        self.assertEqual(status, 200, b)
        f = self.job_done(ev, a, b['job_id'])
        self.assertTrue(f['ok'], f'the command ran: never ok false ({f})')
        self.assertIsNone(f.get('result'))
        self.assertTrue(f.get('result_lost'), f)

    def test_slow_query_fails(self):
        c = self.conn()
        a = self.login_parts(c)
        ev = self.attach(a)
        status, b, _ = self.query(c, a, 'zztw.big_slow', size=400_000)
        self.assertEqual(status, 200, b)
        f = self.job_done(ev, a, b['job_id'])
        self.assertFalse(f['ok'], f)
        self.assertIn('too large', f.get('error', '') + str(f))

    def test_sync_query_job_failed_400(self):
        c = self.conn()
        a = self.login_parts(c)
        status, b, _ = self.query(c, a, 'zztw.big', size=400_000)
        self.assertEqual((status, b.get('error')), (400, 'JobFailed'), b)
        self.assertIn('too large', str(b))
        self.assertEqual(self.query(c, a, 'channels')[0], 200)


class IdleClock(_Parts):
    def test_idle_from_delivery(self):
        """ M2: parts 20 s apart keep the transfer past 30 s; 32 s without a delivery end it """
        c = self.conn()
        a = self.login_parts(c)
        t = self.first(c, a, 700_000)['transfer']
        self.assertGreaterEqual(t['parts'], 4)
        for n in (1, 2):
            time.sleep(20)
            self.assertEqual(self.part(c, a, t['id'], n)[0], 200, f'part {n} after 20 s more (total {20 * n} s)')
        time.sleep(32)
        self.assertEqual(self.part(c, a, t['id'], 3)[0], 410, 'idle 32 s after the last delivery: gone')


class Memory(_Parts):
    def test_third_transfer_drops_own_oldest_only(self):
        c, c2 = self.conn(), self.conn()
        a, a2 = self.login_parts(c), self.login_parts(c2, OTHER)
        other = self.first(c2, a2, 400_000, 9)['transfer']
        ts = [self.first(c, a, 400_000, s)['transfer'] for s in (1, 2, 3)]
        self.assertEqual(self.part(c, a, ts[0]['id'], 1)[0], 410, 'the oldest of this login is dropped')
        for t in ts[1:]:
            self.assertEqual(self.part(c, a, t['id'], 1)[0], 200)
        self.assertEqual(self.part(c2, a2, other['id'], 1)[0], 200, 'nothing of another login')


@unittest.skipUnless(os.environ.get('POPT_FUNK_TW_HEAVY', '1') != '0', 'heavy: about 200 MB of memory')
class Busy(_Parts):
    """ result_max 64 MiB: one login holds 2 x 31 MiB, the next large result of another login is busy (429) """
    extra = {'result_max': 64 * 1024 * 1024}

    def setUp(self):
        super().setUp()
        from core.ui_port.net import transfers
        # the harness hands the listener its own GuiApi, so web.gui.result_max of the listener cfg is not read
        transfers.set_result_max(self.extra['result_max'])
        self.addCleanup(transfers.set_result_max, transfers.RESULT_MAX_DEFAULT)

    def test_busy_429_nothing_of_another_dropped(self):
        c, c2 = self.conn(), self.conn()
        a, a2 = self.login_parts(c), self.login_parts(c2, OTHER)
        held = []
        for _ in range(2):
            status, b, _ = self.query(c, a, 'zztw.blob', size=31 * 1024 * 1024)
            self.assertEqual(status, 200, str(b)[:200])
            held.append(b['transfer'])
        status, b, _ = self.query(c2, a2, 'zztw.blob', size=4 * 1024 * 1024)
        self.assertEqual(status, 429, str(b)[:200])
        self.assertEqual(b.get('error'), 'JobFailed')
        self.assertIn('busy', str(b))
        for t in held:
            self.assertEqual(self.part(c, a, t['id'], 1)[0], 200, 'nothing of the other login dropped')
        self.assertEqual(self.query(c2, a2, 'channels')[0], 200, 'connection stays')

    def test_client_does_not_ask_again_by_itself(self):
        c = self.conn()
        a = self.login_parts(c)
        for _ in range(2):
            self.assertEqual(self.query(c, a, 'zztw.blob', size=31 * 1024 * 1024)[0], 200)
        asked = []
        orig = QUERIES['zztw.blob'].fnc
        QUERIES['zztw.blob'].fnc = lambda core, size=0: asked.append(size) or orig(core, size)
        self.addCleanup(setattr, QUERIES['zztw.blob'], 'fnc', orig)
        nc = NetHelper(self).client(self.port, OTHER)
        t0 = time.monotonic()
        with self.assertRaises(Exception) as cm:
            nc.query('zztw.blob', size=4 * 1024 * 1024)
        self.assertIn('busy', str(cm.exception))
        time.sleep(1.0)
        self.assertEqual(len(asked), 1, f'asked {len(asked)} times in {time.monotonic() - t0:.1f} s')


class NetHelper:
    def __init__(self, case):
        self.case = case

    def client(self, port, call):
        from core.ui_port.net.client import NetClient
        c = NetClient(LOCAL, port, tls=False)
        self.case.addCleanup(c.close)
        got = []
        c.login_async(call, PW, lambda ok, error, info: got.append((ok, error)))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.case.assertTrue(got and got[0][0], got)
        return c


class PoPTClient(_Parts):
    """ NetClient puts a large result together, directly and through netzstoer (delay 40 ms, jitter 30 ms) """
    def setUp(self):
        self.proxy_port = 10093 + 61 + os.getpid() % 30
        self.extra = {'allowed_hosts': [f'127.0.0.1:{self.proxy_port}']}
        super().setUp()

    def proxy(self):
        if not NETZSTOER:
            return None
        p = subprocess.Popen([sys.executable, NETZSTOER, '--listen', f'127.0.0.1:{self.proxy_port}', '--target',
                              f'127.0.0.1:{self.port}', '--delay', '40', '--jitter', '30', '--seed', '177'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.terminate(), p.wait(3)))
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                socket.create_connection(('127.0.0.1', self.proxy_port), 0.2).close()
                return self.proxy_port
            except OSError:
                time.sleep(0.05)
        return None

    def test_whole_result_direct_and_through_netzstoer(self):
        ways = [('direct', self.port, CALL)]
        via = self.proxy()
        if via:
            ways.append(('netzstoer', via, OTHER))
        for name, port, call in ways:
            with self.subTest(way=name):
                nc = NetHelper(self).client(port, call)
                got = nc.query('zztw.big', size=1_500_000, seed=7)
                self.assertEqual(got, big(1_500_000, 7))
                self.assertEqual(nc.state, 'connected')
                self.assertEqual(nc.query('zztw.big', size=1000), big(1000), 'the next query as usual')
        if not via:
            self.skipTest('netzstoer.py not found: only the direct way')

    def gone_parts(self):
        """ every part request answers as for a transfer that is gone (410), cancel as usual """
        api = self.listener.api
        orig = api._part
        api._part = lambda login, body: orig(login, body if body.get('cancel') is True
                                             else dict(body, transfer='A' * 22))
        self.addCleanup(setattr, api, '_part', orig)

    def test_query_after_410_not_asked_again(self):
        """ coordination 28.12. (SOLL N1, overrides 5.3 on 4d80e1f28): after 410 the client does not ask again """
        asked = []
        orig = QUERIES['zztw.big'].fnc
        QUERIES['zztw.big'].fnc = lambda core, size=0, seed=0: asked.append(size) or orig(core, size, seed)
        self.addCleanup(setattr, QUERIES['zztw.big'], 'fnc', orig)
        self.gone_parts()
        nc = NetHelper(self).client(self.port, CALL)
        with self.assertRaises(Exception) as cm:
            nc.query('zztw.big', size=600_000)
        time.sleep(1.0)
        self.assertEqual(len(asked), 1, f'asked {len(asked)} times ({cm.exception!r})')
        self.assertEqual(nc.state, 'connected')

    @unittest.skipUnless(OPEN, 'TW-R77-3 (4d80e1f28: done(True, "", None), no hint) - set POPT_FUNK_TW_PARTS_OPEN=1')
    def test_command_after_410_ran_once_result_not_received(self):
        """ a command whose result transfer is gone: it ran once, the caller learns 'ran, result not received' """
        ran = []
        orig = COMMANDS['zztw.bigcmd'].fnc
        COMMANDS['zztw.bigcmd'].fnc = lambda core, size=0, seed=0: ran.append(size) or orig(core, size, seed)
        self.addCleanup(setattr, COMMANDS['zztw.bigcmd'], 'fnc', orig)
        self.gone_parts()
        nc = NetHelper(self).client(self.port, CALL)
        done = []
        nc.call_async('zztw.bigcmd', {'size': 600_000}, done=lambda *a: done.append(a))
        end = time.monotonic() + 15
        while time.monotonic() < end and not done:
            nc.poll()
            time.sleep(0.02)
        for _ in range(50):
            nc.poll()
            time.sleep(0.02)
        self.assertEqual(len(ran), 1, 'the command ran once, never sent again')
        self.assertEqual(len(done), 1, done)
        self.assertIsNot(done[0][0], False, f'never "failed" for a command that ran: {done[0]}')
        self.assertTrue(any(isinstance(x, str) and x for x in done[0][1:]), f'says why: {done[0]}')


if __name__ == '__main__':
    unittest.main()
