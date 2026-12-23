""" DEV-Web W1a: login (PBKDF2 200 k, same work for unknown calls, call lock, security reports). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import hashlib
import http.client
import json
import threading
import time
import unittest
from unittest import mock
from types import SimpleNamespace

from web.api_bbs import install_bbs_api
from web.auth import (Account, LoginBackoff, RESULT_BUSY, RESULT_FAIL, RESULT_OK, STATE_FULL, STATE_LIMITED,
                      STATE_OFF, STATE_PENDING, UserDBAccounts, WEB_ITERATIONS, WebAuth, base_call, check_web_password,
                      hash_web_password, verify_web_password)
from web.server import WebListener
from tests.test_web_server import FakeSec, LOCAL, make_hook

PW = 'korrekt-pferd-42'
HASH = hash_web_password(PW)


class Clock:
    def __init__(self):
        self.now = 5000.0

    def __call__(self):
        return self.now


class Accounts:
    def __init__(self, **accounts):
        self.accounts = accounts

    def lookup(self, call):
        return self.accounts.get(call)


class SecRecorder:
    def __init__(self):
        self.events = []

    def login_fail(self, ip, call, reason='', attempt=0):
        self.events.append(('fail', ip, call, reason, attempt))

    def login_ok(self, ip, call):
        self.events.append(('ok', ip, call))


class TestHelpers(unittest.TestCase):
    def test_base_call(self):
        self.assertEqual(base_call(' md1abc-7 '), 'MD1ABC')
        for bad in ('', 'ABC', '123', 'MD1ABCDE', 'MD1 AB', None, 5, 'MD1ÄB'):
            self.assertEqual(base_call(bad), '', bad)

    def test_password_rules(self):
        self.assertEqual(check_web_password('MD1ABC', PW), '')
        self.assertEqual(check_web_password('MD1ABC', 'short1'), 'web_pw_short')
        self.assertEqual(check_web_password('MD1ABC', 'kurz'), 'web_pw_short')
        self.assertEqual(check_web_password('MD1ABC', 'md1abc-geheim'), 'web_pw_call')
        self.assertEqual(check_web_password('MD1ABC', ' leerzeichen-vorn'), 'web_pw_space')
        self.assertEqual(check_web_password('MD1ABC', 'steuer\x01zeichen-x'), 'web_pw_ctrl')

    def test_hash_format(self):
        self.assertTrue(HASH.startswith(f'pbkdf2_sha256${WEB_ITERATIONS}$'))
        self.assertTrue(verify_web_password(PW, HASH))
        self.assertFalse(verify_web_password(PW + 'x', HASH))
        self.assertFalse(verify_web_password(PW, ''))
        self.assertFalse(verify_web_password(None, HASH))


class TestWebAuth(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.sec = SecRecorder()
        self.accounts = Accounts(
            MD1ABC=Account('MD1ABC', HASH, STATE_FULL),
            MD2XYZ=Account('MD2XYZ', HASH, STATE_LIMITED),
            MD3PEN=Account('MD3PEN', HASH, STATE_PENDING),
            MD4OFF=Account('MD4OFF', HASH, STATE_OFF),
            MD5BLK=Account('MD5BLK', HASH, STATE_FULL, blocked=True),
            MD6NOP=Account('MD6NOP', '', STATE_FULL),
        )
        self.auth = WebAuth(self.accounts, self.sec, clock=self.clock)

    def test_ok_with_ssid_and_lowercase(self):
        result, account = self.auth.login('md1abc-3', PW, '192.0.2.1')
        self.assertEqual(result, RESULT_OK)
        self.assertEqual(account.call, 'MD1ABC')
        self.assertEqual(self.sec.events, [('ok', '192.0.2.1', 'MD1ABC')])
        self.assertEqual(self.auth.login('MD2XYZ', PW, '192.0.2.1')[0], RESULT_OK)

    def test_every_failure_reported(self):
        cases = (('MD1ABC', 'falsch-falsch', 'password'), ('MD9UNK', PW, 'unknown'), ('MD3PEN', PW, 'no_access'),
                 ('MD4OFF', PW, 'no_access'), ('MD5BLK', PW, 'no_access'), ('MD6NOP', PW, 'no_access'),
                 ('not a call', PW, 'bad_call'))
        for call, pw, reason in cases:
            self.assertEqual(self.auth.login(call, pw, '192.0.2.1'), (RESULT_FAIL, None), call)
            self.assertEqual(self.sec.events[-1][0], 'fail')
            self.assertEqual(self.sec.events[-1][3], reason, call)
        self.assertEqual(len(self.sec.events), len(cases))

    def test_call_backoff(self):
        for n in range(5):
            self.assertEqual(self.auth.login('MD1ABC', 'falsch-falsch', '192.0.2.1')[0], RESULT_FAIL)
        self.assertEqual(self.sec.events[-1][4], 5)
        # waiting: even the right password fails, from any IP - but only for 30 s, not 15 min
        self.assertEqual(self.auth.login('MD1ABC', PW, '198.51.100.7')[0], RESULT_FAIL)
        self.assertEqual(self.sec.events[-1][3], 'call_wait')
        self.clock.now += 31
        self.assertEqual(self.auth.login('MD1ABC', PW, '198.51.100.7')[0], RESULT_OK)

    def test_sysop_unlock(self):
        for n in range(6):
            self.auth.login('MD1ABC', 'falsch-falsch', '192.0.2.1')
        self.assertIn('MD1ABC', self.auth.backoff.waiting())
        self.auth.backoff.unlock('MD1ABC')
        self.assertEqual(self.auth.login('MD1ABC', PW, '192.0.2.1')[0], RESULT_OK)


    def test_same_work_for_unknown_call(self):
        # Count PBKDF2 iterations instead of measuring wall time (stable under load):
        # a known call, an unknown call and a call without hash must cost exactly the same work.
        real = hashlib.pbkdf2_hmac

        def work(call):
            rounds = []

            def counting(name, pw, salt, iterations, *args):
                rounds.append(int(iterations))
                return real(name, pw, salt, iterations, *args)
            with mock.patch('hashlib.pbkdf2_hmac', counting):
                self.auth.login(call, 'falsch-falsch', '192.0.2.1')
            return rounds
        known = work('MD1ABC')
        self.assertEqual(known, [WEB_ITERATIONS])
        self.assertEqual(work('MD9UNK'), known)
        self.assertEqual(work('MD6NOP'), known)

    def test_surrogate_password_same_as_wrong(self):
        # R20b W-S1: a lone surrogate (from JSON) must not raise: 401 path, same work, reported, backoff
        real = hashlib.pbkdf2_hmac
        rounds = []

        def counting(name, pw, salt, iterations, *args):
            rounds.append(int(iterations))
            return real(name, pw, salt, iterations, *args)
        for call in ('MD1ABC', 'MD9UNK'):
            rounds.clear()
            with mock.patch('hashlib.pbkdf2_hmac', counting):
                self.assertEqual(self.auth.login(call, 'abc\ud800def-xyz', '192.0.2.1'), (RESULT_FAIL, None))
            self.assertEqual(rounds, [WEB_ITERATIONS], call)
            self.assertEqual(self.sec.events[-1][0], 'fail')
        self.assertFalse(verify_web_password('\udfff', HASH))
        self.assertEqual(check_web_password('MD1ABC', 'gut-genug\ud800x'), 'web_pw_chars')

    def test_bad_call_without_hash(self):
        # R20b W-N4: a string that is no call costs no PBKDF2 (it says nothing about accounts)
        with mock.patch('hashlib.pbkdf2_hmac', side_effect=AssertionError('no hash')):
            self.assertEqual(self.auth.login('not a call', PW, '192.0.2.1'), (RESULT_FAIL, None))
        self.assertEqual(self.sec.events[-1][3], 'bad_call')

    def test_ip_backoff(self):
        ip = '192.0.2.44'
        for n in range(20):
            self.auth.login('MD9U%02d' % n if n < 10 else 'not a call', 'falsch-falsch', ip)
        self.assertEqual(self.auth.login('MD1ABC', PW, ip)[0], RESULT_FAIL)       # this IP waits
        self.assertEqual(self.sec.events[-1][3], 'ip_wait')
        self.assertEqual(self.auth.login('MD1ABC', PW, '192.0.2.45')[0], RESULT_OK)   # others not
        self.clock.now += 11
        self.assertEqual(self.auth.login('MD1ABC', PW, ip)[0], RESULT_OK)

    def test_ip_backoff_counts_per_ipv6_64(self):
        """ SECURITY>WEB-23 W2: every address of one /64 counts for the same client (like the sessions) """
        for n in range(20):
            self.auth.login('MD9U%02d' % n, 'falsch-falsch', '2001:db8:1:2::%x' % (n + 1))
        self.assertEqual(self.auth.login('MD1ABC', PW, '2001:db8:1:2::ffff')[0], RESULT_FAIL)
        self.assertEqual(self.sec.events[-1][3], 'ip_wait')
        self.assertEqual(self.auth.login('MD1ABC', PW, '2001:db8:1:3::1')[0], RESULT_OK)   # next /64 not

    def test_parallel_limit(self):
        gate = threading.Event()
        inside = []

        class SlowAccounts(Accounts):
            def lookup(self, call):
                inside.append(call)
                gate.wait(3)
                return None
        auth = WebAuth(SlowAccounts(), self.sec, max_parallel=2, wait_slot=0.2)
        threads = [threading.Thread(target=auth.login, args=('MD1ABC', PW, '192.0.2.1')) for _ in range(2)]
        for th in threads:
            th.start()
        time.sleep(0.1)
        self.assertEqual(auth.login('MD2XYZ', PW, '192.0.2.1'), (RESULT_BUSY, None))
        gate.set()
        for th in threads:
            th.join()
        self.assertEqual(len(inside), 2)


class TestUserDBAccounts(unittest.TestCase):
    def test_reads_entry_without_creating(self):
        calls = []

        class DB:
            def get_entry(self, call, add_new=True):
                calls.append((call, add_new))
                if call == 'MD1ABC':
                    return SimpleNamespace(web_pw_hash=HASH, web_state='full', access_role='', blocked=False)
                return False
        accounts = UserDBAccounts(DB(), global_rights={'block_list': ['MD7XYZ-2']})
        acc = accounts.lookup('md1abc-9')
        self.assertTrue(acc.can_login)
        self.assertIsNone(accounts.lookup('MD2XYZ'))
        self.assertEqual(calls, [('MD1ABC', False), ('MD2XYZ', False)])
        self.assertTrue(accounts.is_blocked('MD7XYZ'))
        self.assertTrue(accounts.is_blocked('MD1ABC', SimpleNamespace(blocked=True)))

    def test_entry_without_web_fields_cannot_login(self):
        class DB:
            def get_entry(self, call, add_new=True):
                return SimpleNamespace(blocked=False)
        acc = UserDBAccounts(DB(), global_rights={}).lookup('MD1ABC')
        self.assertFalse(acc.can_login)
        self.assertEqual(acc.state, STATE_OFF)


class TestFailClosedB0318(unittest.TestCase):
    """ B-0318: every error in the login/lock path ends in 'no access' / 'blocked' with a log line. """
    def setUp(self):
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()

    def login(self, accounts):
        sec = SecRecorder()
        result = WebAuth(accounts, sec, clock=Clock()).login('MD1ABC', PW, '192.0.2.1')
        return result, sec.events

    def test_db_read_raises(self):
        class DB:
            def get_entry(self, call, add_new=True):
                raise OSError('disk gone')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            (result, account), events = self.login(UserDBAccounts(DB(), global_rights={}))
        self.assertEqual((result, account), (RESULT_FAIL, None))
        self.assertEqual(events[0][3], 'unknown')
        self.assertIn('user DB read failed (OSError)', logs.output[0])
        self.assertNotIn(PW, '\n'.join(logs.output))
        from cfg import log_helpers
        log_helpers._THROTTLE.reset()                               # same key: next line would be throttled
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIsNone(UserDBAccounts(DB(), global_rights={}).state('MD1ABC'))

    def test_block_check_raises(self):
        class DB:
            def get_entry(self, call, add_new=True):
                return SimpleNamespace(web_pw_hash=HASH, web_state='full', blocked=False)

        def rights():
            raise RuntimeError('config broken')
        accounts = UserDBAccounts(DB(), global_rights=rights)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertTrue(accounts.is_blocked('MD1ABC'))
            (result, _), events = self.login(accounts)
        self.assertEqual(result, RESULT_FAIL)
        self.assertEqual(events[0][3], 'no_access')
        self.assertIn('block check failed (RuntimeError)', logs.output[0])

    def test_rights_manager_raises(self):
        accounts = UserDBAccounts()
        with mock.patch('UserDB.rights_manager.is_blocked', side_effect=RuntimeError('db')), \
                self.assertLogs('PoPT', level='ERROR'):
            self.assertTrue(accounts.is_blocked('MD1ABC'))

    def test_hash_check_raises(self):
        with mock.patch('web.auth.verify_password', side_effect=ValueError('bad')), \
                self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertFalse(verify_web_password(PW, HASH))
            (result, _), events = self.login(Accounts(MD1ABC=Account('MD1ABC', HASH, STATE_FULL)))
        self.assertEqual(result, RESULT_FAIL)
        self.assertEqual(events[0][3], 'password')
        self.assertIn('password check failed (ValueError)', logs.output[0])

    def test_db_write_raises(self):
        class DB:
            def get_entry(self, call, add_new=True):
                return SimpleNamespace(web_pw_hash=HASH, web_state='full', blocked=False)

            def save_data(self):
                raise OSError('read only')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertFalse(UserDBAccounts(DB(), global_rights={}).write('MD1ABC', web_state='full'))
        self.assertIn('user DB write failed (OSError)', logs.output[0])


class TestLoginOverHttp(unittest.TestCase):
    def setUp(self):
        self.sec = FakeSec()
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        install_bbs_api(self.listener, Accounts(MD1ABC=Account('MD1ABC', HASH, STATE_FULL)))
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.host = f'127.0.0.1:{self.listener.address[1]}'
        self.c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=5)
        self.addCleanup(self.c.close)

    def req(self, method, path, body=None, cookie='', csrf=''):
        headers = {'Host': self.host}
        if cookie:
            headers['Cookie'] = cookie
        if csrf:
            headers['X-CSRF'] = csrf
        data = json.dumps(body).encode() if body is not None else None
        self.c.request(method, path, body=data, headers=headers)
        r = self.c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None), r.getheader('Set-Cookie')

    def test_login_rotates_session_and_logout(self):
        status, data, set_cookie = self.req('GET', '/api/session')
        anon = set_cookie.split(';')[0]
        status, data, _ = self.req('POST', '/api/login', {'call': 'MD1ABC', 'password': 'falsch-falsch'},
                                   anon, data['csrf'])
        self.assertEqual((status, data), (401, {'error': 401}))
        fails = self.sec.reports('login_fail')
        self.assertEqual(fails[-1][1][:2], ('web_bbs', LOCAL))
        self.assertEqual(fails[-1][2]['call'], 'MD1ABC')
        _, data, _ = self.req('GET', '/api/session', cookie=anon)
        status, data, set_cookie = self.req('POST', '/api/login', {'call': 'md1abc', 'password': PW},
                                            anon, data['csrf'])
        self.assertEqual(status, 200)
        self.assertEqual((data['user'], data['state']), ('MD1ABC', 'full'))
        logged = set_cookie.split(';')[0]
        self.assertNotEqual(logged, anon)                       # session fixation
        self.assertEqual(self.req('GET', '/api/me', cookie=anon)[0], 401)
        self.assertEqual(self.req('GET', '/api/me', cookie=logged)[1], {'user': 'MD1ABC', 'state': 'full', 'converse': False, 'aprs_map': False,
                                                                   'mail': {'manage': False, 'send': False, 'send_bulletins': False}})
        self.assertTrue(self.sec.reports('login_ok'))
        status, _, set_cookie = self.req('POST', '/api/logout', {}, logged, data['csrf'])
        self.assertEqual(status, 200)
        audits = [(c[1][1], c[2]['call']) for c in self.sec.names('audit')]
        self.assertEqual(audits, [('login', 'MD1ABC'), ('logout', 'MD1ABC')])
        self.assertIn('Max-Age=0', set_cookie)
        self.assertEqual(self.req('GET', '/api/me', cookie=logged)[0], 401)

    def test_expired_cookie_is_no_failed_login(self):
        self.assertEqual(self.req('GET', '/api/me', cookie='popt_bbs=' + 'x' * 43)[0], 401)
        self.assertEqual(self.sec.reports('login_fail'), [])

    def test_bbs_api_only_on_bbs_listener(self):
        sys_listener = WebListener('sys', {'enabled': True, 'host': LOCAL}, security=make_hook('sys', FakeSec()))
        with self.assertRaises(ValueError):
            install_bbs_api(sys_listener, Accounts())


class TestLoginBackoff(unittest.TestCase):
    def test_rising_wait_capped_and_forgotten(self):
        clock = Clock()
        b = LoginBackoff(clock=clock)
        for n in range(4):
            b.fail('MD1ABC')
            self.assertEqual(b.wait('MD1ABC'), 0.0)
        waits = []
        for n in range(12):
            b.fail('MD1ABC')
            waits.append(b.wait('MD1ABC'))
        self.assertEqual(waits[:3], [30.0, 60.0, 120.0])
        self.assertEqual(max(waits), 15 * 60.0)
        self.assertEqual(b.wait('MD2ABC'), 0.0)        # other calls untouched
        clock.now += 15 * 60 + 1
        self.assertEqual(b.wait('MD1ABC'), 0.0)
        clock.now += 60 * 60
        b.fail('MD1ABC')                                # forgotten: counts from 1 again
        self.assertEqual(b.wait('MD1ABC'), 0.0)

    def test_bounded(self):
        b = LoginBackoff(max_entries=10, clock=Clock())
        for n in range(50):
            b.fail(f'MD{n}AB')
        self.assertLessEqual(len(b._fails), 10)

    def test_flood_of_calls_keeps_waiting_victim(self):
        b = LoginBackoff(max_entries=10, clock=Clock())
        for _ in range(6):
            b.fail('MD1VIC')
        self.assertGreater(b.wait('MD1VIC'), 0)
        for n in range(100):                            # one failure each: no running wait
            b.fail(f'MD{n}XY')
        self.assertGreater(b.wait('MD1VIC'), 0)


if __name__ == '__main__':
    unittest.main()
