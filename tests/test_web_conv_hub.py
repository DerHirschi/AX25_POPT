""" PRIO 42 scaffold: web users in the converse (web/conv_hub.py) with the real LocalConverse, no network. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import logging
import threading
import time
import unittest
from unittest import mock

from cfg import log_helpers
from web.auth import Account, STATE_FULL, STATE_LIMITED, hash_web_password
from web.conv_hub import (GONE_IDLE, GONE_QUEUE, JOIN_DENIED, JOIN_FULL, JOIN_OFF, JOIN_OK, JOIN_REFUSED, JOIN_TWICE,
                          ConvHub, ConvQueue)

PW_HASH = hash_web_password('ein-test-passwort-1')


class Accounts:
    def __init__(self, blocked=(), **states):
        self.states = states
        self.blocked = set(blocked)

    def lookup(self, call):
        state = self.states.get(call)
        return None if state is None else Account(call, PW_HASH, state)

    def is_blocked(self, call):
        return call in self.blocked


class Sec:
    def __init__(self, allow=True):
        self.allowed = allow
        self.audits = []

    def allow(self, ip):
        return self.allowed

    def audit(self, action, call='', ip='', **detail):
        self.audits.append((action, call, ip, detail))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def conv():
    from cli.LocalConverse import LocalConverse
    return LocalConverse(None, hostname='md1nod')


class TestQueue(unittest.TestCase):
    def test_lines_numbered_and_cleaned(self):
        q = ConvQueue()
        q.sink(b'hallo\r\nzwei\x07\rhal')
        q.sink(b'b\r')
        self.assertEqual(q.since(0), [(1, 'hallo'), (2, 'zwei🔔'), (3, 'halb')])
        q.ack(2)
        self.assertEqual(q.since(0), [(3, 'halb')])

    def test_overflow_flag_not_silent(self):
        q = ConvQueue(max_lines=2)
        q.sink(b'a\rb\rc\r')
        self.assertTrue(q.overflow)
        self.assertEqual(len(q.since(0)), 2)

    def test_wait_wakes_on_line(self):
        q = ConvQueue()
        threading.Timer(0.1, q.sink, (b'x\r',)).start()
        start = time.monotonic()
        self.assertEqual(q.wait(0, 3.0), [(1, 'x')])
        self.assertLess(time.monotonic() - start, 2.0)


class TestQueuePartial(unittest.TestCase):
    def test_endless_text_without_line_end_overflows(self):
        """ SECURITY>WEB-9 NIT-1: the unfinished line is bounded like the queue. """
        q = ConvQueue(max_bytes=1024)
        for _ in range(3):
            q.sink(b'x' * 500)
        self.assertTrue(q.overflow)
        self.assertEqual(q._partial, '')
        q2 = ConvQueue(max_bytes=1024)
        q2.sink(b'x' * 500)
        q2.sink(b'y\r')
        self.assertFalse(q2.overflow)
        self.assertEqual(q2.since(0), [(1, 'x' * 500 + 'y')])


class TestInputClean(unittest.TestCase):
    def test_controls_and_escapes_removed(self):
        from web.conv_hub import LINE_MAX, clean_input
        self.assertEqual(clean_input('a\x1b[2Jb\x07c\x00d\x7fe\x1b]0;titel\x07f'), 'abcdef')
        self.assertEqual(len(clean_input('x' * 1000)), LINE_MAX)
        self.assertEqual(clean_input('Grüße 73'), 'Grüße 73')


class TestHub(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.conv = conv()
        self.sec = Sec()
        self.clock = Clock()
        self.accounts = Accounts(MD1ABC=STATE_FULL, MD2XYZ=STATE_FULL, MD3LIM=STATE_LIMITED, MD4BLK=STATE_FULL,
                                 blocked={'MD4BLK'})
        self.hub = ConvHub(lambda: self.conv, self.accounts, self.sec, poll_wait=0.2, clock=self.clock)
        self.addCleanup(self.hub.close_all)

    def test_join_say_poll_leave(self):
        self.assertEqual(self.hub.join('s1', 'MD1ABC', '192.0.2.1'), JOIN_OK)
        self.assertEqual(self.hub.join('s2', 'MD2XYZ', '192.0.2.2'), JOIN_OK)
        lines, gone = self.hub.poll('s2', 0)
        self.assertEqual(gone, '')
        self.assertTrue(self.hub.say('s1', 'Hallo zusammen'))
        lines, gone = self.hub.poll('s2', lines[-1][0] if lines else 0)
        self.assertIn('Hallo zusammen', '\n'.join(t for _, t in lines))
        self.assertEqual([r['via'] for r in self.conv.user_rows()], ['web', 'web'])
        self.hub.leave('s1')
        self.assertEqual(self.hub.count(), 1)
        self.assertFalse(self.hub.say('s1', 'weg'))
        self.assertEqual([a[0] for a in self.sec.audits], ['web_conv_join', 'web_conv_join', 'web_conv_leave'])

    def test_refusals(self):
        self.assertEqual(self.hub.join('s1', 'MD3LIM', '192.0.2.1'), JOIN_DENIED)       # limited
        self.assertEqual(self.hub.join('s1', 'MD9UNK', '192.0.2.1'), JOIN_DENIED)       # no account
        self.assertEqual(self.hub.join('s1', 'MD4BLK', '192.0.2.1'), JOIN_DENIED)       # block list
        self.assertEqual(self.hub.join('s1', 'MD1ABC', '192.0.2.1'), JOIN_OK)
        self.assertEqual(self.hub.join('s1', 'MD1ABC', '192.0.2.1'), JOIN_TWICE)        # same session
        self.assertEqual(self.hub.join('s9', 'MD1ABC', '192.0.2.1'), JOIN_REFUSED)      # name already in
        self.sec.allowed = False
        self.assertEqual(self.hub.join('s2', 'MD2XYZ', '192.0.2.2'), JOIN_DENIED)       # security says no
        off = ConvHub(lambda: None, self.accounts, self.sec)
        self.assertEqual(off.join('s3', 'MD2XYZ', '192.0.2.2'), JOIN_OFF)

    def test_waiting_polls_leave_connections_free(self):
        """ Hunt R42 W-H11: a waiting poll holds a connection - at most half of max_conn wait, and per IP two
        less than max_conn_ip; the others answer at once (the page asks again after 2 s). """
        hub = ConvHub(lambda: self.conv, self.accounts, self.sec, poll_wait=1.5)
        self.addCleanup(hub.close_all)
        hub.set_wait_limits(max_conn=4, max_conn_ip=3)
        self.assertEqual((hub.max_wait, hub.max_wait_ip), (2, 1))
        self.assertEqual(hub.join('s1', 'MD1ABC', '192.0.2.1'), JOIN_OK)
        self.assertEqual(hub.join('s2', 'MD2XYZ', '192.0.2.2'), JOIN_OK)

        def seen(handle):                               # the welcome lines: nothing new after them
            lines, _ = hub.poll(handle, 0, '192.0.2.9')
            return lines[-1][0] if lines else 0
        a1, a2 = seen('s1'), seen('s2')
        started = threading.Event()

        def long_poll():
            started.set()
            hub.poll('s1', a1, '192.0.2.1')
        t = threading.Thread(target=long_poll, daemon=True)
        t.start()
        started.wait(1)
        time.sleep(0.2)
        t0 = time.monotonic()
        hub.poll('s1', a1, '192.0.2.1')                 # same IP: its one waiting slot is taken -> at once
        self.assertLess(time.monotonic() - t0, 0.5)
        t1 = time.monotonic()
        hub.poll('s2', a2, '192.0.2.2')                 # other IP, second of 2 slots: waits
        self.assertGreater(time.monotonic() - t1, 1.0)
        t.join(3)
        hub.set_wait_limits(max_conn=16, max_conn_ip=1)
        self.assertEqual((hub.max_wait, hub.max_wait_ip), (8, 0))
        t2 = time.monotonic()
        hub.poll('s2', a2, '192.0.2.2')                 # one connection per IP: polls never wait
        self.assertLess(time.monotonic() - t2, 0.5)
        self.assertEqual(hub._waiting, 0)
        self.assertEqual(hub._waiting_ip, {})

    def test_full(self):
        hub = ConvHub(lambda: self.conv, self.accounts, self.sec, max_users=1)
        self.addCleanup(hub.close_all)
        self.assertEqual(hub.join('s1', 'MD1ABC', '192.0.2.1'), JOIN_OK)
        self.assertEqual(hub.join('s2', 'MD2XYZ', '192.0.2.2'), JOIN_FULL)

    def test_fail_closed_b0318(self):
        class Broken(Accounts):
            def is_blocked(self, call):
                raise OSError('db gone')
        hub = ConvHub(lambda: self.conv, Broken(MD1ABC=STATE_FULL), self.sec)
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.assertEqual(hub.join('s1', 'MD1ABC', '192.0.2.1'), JOIN_DENIED)
        self.assertIn('join check failed (OSError)', logs.output[0])
        self.assertEqual(self.conv.user_rows(), [])

    def test_ended_session_leaves_fail_closed(self):
        alive = [True]
        self.hub.join('s1', 'MD1ABC', '192.0.2.1', alive=lambda: alive[0])
        self.hub.reap()
        self.assertEqual(self.hub.count(), 1)
        alive[0] = False
        self.hub.reap()
        self.assertEqual(self.hub.count(), 0)

        def broken():
            raise RuntimeError('x')
        self.hub.join('s2', 'MD2XYZ', '192.0.2.2', alive=broken)
        with self.assertLogs('PoPT', level='ERROR'):
            self.hub.reap()
        self.assertEqual(self.conv.user_rows(), [])

    def test_idle_timeout_leaves(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        self.clock.now += 601
        self.hub.reap()
        self.assertEqual(self.hub.count(), 0)
        self.assertEqual(self.conv.user_rows(), [])
        self.assertEqual(self.sec.audits[-1][3], {'reason': GONE_IDLE})

    def test_full_queue_leaves_not_silent(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        self.hub.member('s1').queue._max_lines = 1
        self.hub.join('s2', 'MD2XYZ', '192.0.2.2')                   # join notice + more for s1
        self.hub.say('s2', 'eins')
        lines, gone = self.hub.poll('s1', 0)
        self.assertEqual(gone, GONE_QUEUE)
        self.assertNotIn('md1abc', [r['call'].lower() for r in self.conv.user_rows()])

    def test_say_cleaned_before_converse(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        self.hub.join('s2', 'MD2XYZ', '192.0.2.2')
        self.hub.say('s1', 'vorher\x1b[2J\x07nachher')
        text = '\n'.join(t for _, t in self.hub.poll('s2', 0)[0])
        self.assertIn('vorhernachher', text)
        self.assertNotIn('\x1b', text)

    def test_recheck_blocked_ip_leaves(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        self.assertTrue(self.hub.recheck('s1'))                     # checked just now: no new check
        self.sec.allowed = False
        self.assertTrue(self.hub.recheck('s1'))
        self.clock.now += 61
        self.assertFalse(self.hub.recheck('s1'))
        self.assertEqual(self.conv.user_rows(), [])
        self.assertEqual(self.sec.audits[-1][3], {'reason': 'web blocked'})

    def test_blocked_ip_leaves_on_tick_without_request(self):
        """ SECURITY>WEB-9 SOLL-1: no request comes through any more - the tick alone takes the member out. """
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        self.hub.reap()
        self.assertEqual(self.hub.count(), 1)
        self.sec.allowed = False
        self.hub.reap()
        self.assertEqual(self.hub.count(), 0)
        self.assertEqual(self.conv.user_rows(), [])
        self.assertEqual(self.sec.audits[-1][3], {'reason': 'web blocked'})

    def test_ip_check_error_leaves_with_log(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')

        def broken(ip):
            raise RuntimeError('x')
        self.sec.allow = broken
        with self.assertLogs('PoPT', level='ERROR') as logs:
            self.hub.reap()
        self.assertEqual(self.hub.count(), 0)
        self.assertIn('IP check failed (RuntimeError)', '\n'.join(logs.output))

    def test_empty_line_never_reaches_converse(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        sent = []
        self.conv.bridge_input = lambda h, d: sent.append(d) or True
        self.assertTrue(self.hub.say('s1', ''))
        self.assertTrue(self.hub.say('s1', ' \x1b[2J\x07 '))
        self.assertEqual(sent, [])

    def test_user_text_never_logged(self):
        self.hub.join('s1', 'MD1ABC', '192.0.2.1')
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            self.hub.say('s1', 'GEHEIMER-TEXT-42')
            logging.getLogger('PoPT').debug('marker')                  # assertLogs needs one line
        self.assertNotIn('GEHEIMER-TEXT-42', '\n'.join(logs.output))



class TestConvHttp(unittest.TestCase):
    """ /api/conv/* over a real BBS listener with the real converse (scaffold step 2). """
    def setUp(self):
        import http.client
        from tests import test_web_register as tr
        from tests.test_web_server import FakeSec, LOCAL, make_hook
        from web import register
        from web.api_bbs import install_bbs_api
        from web.api_conv import install_conv_api
        from web.server import WebListener
        p = tr.fast_hash()
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(register.set_active, None)
        log_helpers._THROTTLE.reset()
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', FakeSec()))
        self.listener.cfg['port'] = 0
        self.acc = tr.MemAccounts(MD1ABC={'web_state': ''})
        self.api = install_bbs_api(self.listener, self.acc)
        self.conv = conv()
        self.hub = ConvHub(lambda: self.conv, self.api.accounts, self.listener.security, poll_wait=0.2)
        self.addCleanup(self.hub.close_all)
        self.conv_api = install_conv_api(self.listener, self.hub)
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.host = f'127.0.0.1:{self.listener.address[1]}'
        self.c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=5)
        self.addCleanup(self.c.close)
        reg = self.api.registrations
        tr.box_web('MD1ABC', reg.start('MD1ABC', tr.PW, True, '192.0.2.1')[2])
        reg.sysop_set_state('MD1ABC', STATE_FULL)

    def req(self, method, path, body=None, cookie='', csrf=''):
        import json
        headers = {'Host': self.host}
        if cookie:
            headers['Cookie'] = cookie
        if csrf:
            headers['X-CSRF'] = csrf
        self.c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        r = self.c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None), r.getheader('Set-Cookie')

    def login(self):
        _, data, set_cookie = self.req('GET', '/api/session')
        cookie, csrf = set_cookie.split(';')[0], data['csrf']
        from tests import test_web_register as tr
        _, data, set_cookie = self.req('POST', '/api/login', {'call': 'MD1ABC', 'password': tr.PW}, cookie, csrf)
        return set_cookie.split(';')[0], data['csrf']

    def test_join_say_poll_leave(self):
        cookie, csrf = self.login()
        self.assertEqual(self.req('POST', '/api/conv/join', {'channel': 0}, cookie, csrf)[0], 200)
        # hunt R42 W-H3: the same session again (page reloaded, second tab): resumed, still one member
        self.assertEqual(self.req('POST', '/api/conv/join', {}, cookie, csrf)[1], {'ok': True, 'resumed': True})
        self.assertEqual(len(self.conv.user_rows()), 1)
        status, data, _ = self.req('POST', '/api/conv/say', {'line': '/who'}, cookie, csrf)
        self.assertEqual(status, 200)
        status, data, _ = self.req('GET', '/api/conv/poll?after=0', cookie=cookie)
        self.assertEqual((status, data['gone']), (200, ''))
        self.assertIn('md1abc', '\n'.join(t for _, t in data['lines']).lower())
        self.assertEqual(self.conv.user_rows()[0]['via'], 'web')
        self.assertEqual(self.req('POST', '/api/conv/leave', {}, cookie, csrf)[0], 200)
        self.assertEqual(self.conv.user_rows(), [])
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': 'x'}, cookie, csrf)[0], 409)

    def test_odd_channel_values_no_500(self):
        """ Hunt R42 W-H6: 1e400 is valid JSON and int() of it raises OverflowError - channel 0, never a 500. """
        cookie, csrf = self.login()
        for raw in (b'{"channel": 1e400}', b'{"channel": -1e400}', b'{"channel": "x"}', b'[1, 2]', b'{"channel": null}'):
            headers = {'Host': self.host, 'Content-Type': 'application/json', 'Cookie': cookie, 'X-CSRF': csrf}
            self.c.request('POST', '/api/conv/join', body=raw, headers=headers)
            r = self.c.getresponse()
            body = json.loads(r.read())
            self.assertEqual(r.status, 200, raw)
            self.assertTrue(body['ok'], raw)
            self.req('POST', '/api/conv/leave', {}, cookie, csrf)
        self.assertEqual(self.conv.user_rows(), [])

    def test_web_session_end_leaves_converse(self):
        """ Logout, expiry, password change, drop_user: out of the converse within a tick, not after 10 min. """
        cookie, csrf = self.login()
        self.assertEqual(self.req('POST', '/api/conv/join', {}, cookie, csrf)[0], 200)
        self.assertEqual(len(self.conv.user_rows()), 1)
        self.req('POST', '/api/logout', {}, cookie, csrf)
        deadline = time.monotonic() + 3.0
        while self.conv.user_rows() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.conv.user_rows(), [])
        self.assertEqual(self.hub.count(), 0)

    def test_me_flag_only_with_switch_and_full(self):
        cookie, _ = self.login()
        self.assertIs(self.req('GET', '/api/me', cookie=cookie)[1]['converse'], False)   # api.converse not set
        self.api.converse = True
        self.assertIs(self.req('GET', '/api/me', cookie=cookie)[1]['converse'], True)

    def test_stop_lets_everybody_leave(self):
        cookie, csrf = self.login()
        self.req('POST', '/api/conv/join', {}, cookie, csrf)
        self.listener.stop()
        self.assertEqual(self.conv.user_rows(), [])

    def test_not_joined_409(self):
        cookie, csrf = self.login()
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': 'x'}, cookie, csrf)[0], 409)
        self.assertEqual(self.req('GET', '/api/conv/poll?after=0', cookie=cookie)[0], 409)
        self.assertEqual(self.req('POST', '/api/conv/leave', {}, cookie, csrf)[0], 409)

    def test_handle_is_random_not_cookie(self):
        cookie, csrf = self.login()
        self.req('POST', '/api/conv/join', {}, cookie, csrf)
        handle = next(iter(self.hub._members))
        token = cookie.split('=', 1)[1]
        self.assertTrue(handle.startswith('web-'))
        self.assertNotIn(token, handle)
        self.assertNotIn(handle, {s.sid_hash for s in self.listener.sessions._sessions.values()})

    def test_ip_blocked_during_session_leaves(self):
        cookie, csrf = self.login()
        self.req('POST', '/api/conv/join', {}, cookie, csrf)
        handle = next(iter(self.hub._members))
        self.hub.member(handle).checked -= 61                       # next request rechecks
        with mock.patch.object(self.listener.security, 'allow', return_value=False):
            self.assertEqual(self.hub.recheck(handle), False)
        self.assertEqual(self.conv.user_rows(), [])

    def test_needs_login_and_csrf(self):
        _, data, set_cookie = self.req('GET', '/api/session')
        anon = set_cookie.split(';')[0]
        self.assertEqual(self.req('POST', '/api/conv/join', {}, anon, data['csrf'])[0], 401)
        cookie, _ = self.login()
        self.assertEqual(self.req('POST', '/api/conv/join', {}, cookie, 'falsch')[0], 403)
        self.assertEqual(self.conv.user_rows(), [])

    def test_say_rate(self):
        cookie, csrf = self.login()
        self.req('POST', '/api/conv/join', {}, cookie, csrf)
        codes = [self.req('POST', '/api/conv/say', {'line': 'x'}, cookie, csrf)[0] for _ in range(12)]
        self.assertIn(429, codes)

    def joined_counting(self):
        """ -> (cookie, csrf, sent texts): logged in, joined, every bridge_input recorded; the API clock stands. """
        self.conv_api._clock = lambda: 1000.0
        sent = []
        real = self.conv.bridge_input

        def counting(handle, data):
            sent.append(data)
            return real(handle, data)
        self.conv.bridge_input = counting
        cookie, csrf = self.login()
        self.assertEqual(self.req('POST', '/api/conv/join', {}, cookie, csrf)[0], 200)
        return cookie, csrf, sent

    def test_say_800_newlines_send_nothing(self):
        """ Review R28 (MUSS): one POST of 800 newlines must not become 800 converse lines. """
        cookie, csrf, sent = self.joined_counting()
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': '\n' * 800}, cookie, csrf)[0], 400)
        status, data = self.req('POST', '/api/conv/say', {'line': '\n' * 5}, cookie, csrf)[:2]
        self.assertEqual((status, data['sent']), (200, 0))
        self.assertEqual(sent, [])

    def test_say_10_lines_refused_whole(self):
        cookie, csrf, sent = self.joined_counting()
        lines = '\n'.join(f'zeile {i}' for i in range(10))
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': lines}, cookie, csrf)[0], 400)
        self.assertEqual(sent, [])
        status, data = self.req('POST', '/api/conv/say', {'line': 'a\n\nb\nc'}, cookie, csrf)[:2]
        self.assertEqual((status, data['sent']), (200, 3))
        self.assertEqual(sent, [b'a', b'b', b'c'])

    def test_say_long_line_refused_not_cut(self):
        """ KOORDINATION>WEB-10 S14 (spec web_json_api 2.5): a line over LINE_MAX characters -> 400 conv_lines,
        nothing is sent (was: cut to 250 and sent with 200). Exactly LINE_MAX is fine. """
        from web.conv_hub import LINE_MAX
        cookie, csrf, sent = self.joined_counting()
        for line in ('x' * (LINE_MAX + 1), 'x' * 600, 'kurz\n' + 'y' * (LINE_MAX + 1), 'z' * 756):
            status, data = self.req('POST', '/api/conv/say', {'line': line}, cookie, csrf)[:2]
            self.assertEqual(status, 400, len(line))
            self.assertEqual(sent, [], len(line))
        status, data = self.req('POST', '/api/conv/say', {'line': 'w' * LINE_MAX}, cookie, csrf)[:2]
        self.assertEqual((status, data['sent']), (200, 1))
        self.assertEqual(sent, [b'w' * LINE_MAX])

    def test_say_rate_counts_lines(self):
        cookie, csrf, sent = self.joined_counting()
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': 'a\nb\nc'}, cookie, csrf)[0], 200)
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': 'd\ne\nf'}, cookie, csrf)[0], 429)   # 6 > 5/s
        self.assertEqual(len(sent), 3)
        self.conv_api._clock = lambda: 1001.0
        self.assertEqual(self.req('POST', '/api/conv/say', {'line': 'g\nh'}, cookie, csrf)[0], 200)
        self.assertEqual(len(sent), 5)


if __name__ == '__main__':
    unittest.main()
