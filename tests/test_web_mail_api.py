import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Webmail stages 2/3 (web/api_mail.py) over HTTP: DEV-Security SECURITY>WEB-12 M1-M5, rates, audit; the BBS is a
stub with the contract of BBS>WEB-7/-8 (check_address, submit_user_msg, mark_read, delete_own)."""
import http.client
import json
import unittest

from web import api_mail
from web.api_bbs import install_bbs_api
from web.api_mail import MailApi, new_token
from web.auth import Account, STATE_FULL, STATE_LIMITED, hash_web_password
from web.server import WebListener
from tests.test_web_server import FakeSec, LOCAL, make_hook

PW = 'korrekt-pferd-42'
HASH = hash_web_password(PW)


class Accounts:
    def __init__(self, **accounts):
        self.accounts = accounts
        self.error = None

    def lookup(self, call):
        if self.error:
            raise self.error
        return self.accounts.get(call)


class FakeBbs:
    """ Contract of DEV-BBS: own PN only (mid 7 belongs to MD1ABC), /EX refused, web_bl_dist ['ALLE']. """
    def __init__(self):
        self.sent, self.marked, self.deleted = [], [], []
        self.error = None

    def check_address(self, typ, to, at=''):
        if self.error:
            raise self.error
        if to == 'MD9BAD':
            return dict(ok=False, receiver='', recipient_bbs='', route='', text_key='bbs_err_address', args=('x',))
        return dict(ok=True, receiver=to, recipient_bbs=at or 'MD7NOD.#HES.DEU.EU', route='fwd',
                    text_key='box_cmd_sp_routing_to', args=(at, to))

    def submit_user_msg(self, sender, typ, to, at, subject, body, max_bytes=None, sync=False):
        if self.error:
            raise self.error
        if b'\r/EX' in b'\r' + body.replace(b'\n', b'\r'):
            return dict(ok=False, mid=None, bid='', fwd_bbs=[], queued=False, text_key='bbs_err_text_eom', args=(2,))
        if typ == 'B' and to != 'ALLE':
            return dict(ok=False, mid=None, bid='', fwd_bbs=[], queued=False, text_key='bbs_err_web_bl_dist',
                        args=(to,))
        self.sent.append((sender, typ, to, at, subject, body, max_bytes))
        return dict(ok=True, mid=100 + len(self.sent), bid='', fwd_bbs=[], queued=True, text_key='', args=(),
                    size=len(body))

    def mark_read(self, call, mid):
        self.marked.append((call, mid))
        return call == 'MD1ABC' and mid == 7

    def delete_own(self, call, mid):
        self.deleted.append((call, mid))
        return call == 'MD1ABC' and mid == 7


class Base(unittest.TestCase):
    cfg = {'send': True, 'send_bulletins': True}

    def setUp(self):
        self.sec = FakeSec()
        self.bbs = FakeBbs()
        self.accounts = Accounts(MD1ABC=Account('MD1ABC', HASH, STATE_FULL, encoding='CP437'),
                                 MD2XYZ=Account('MD2XYZ', HASH, STATE_LIMITED),
                                 MD3UTF=Account('MD3UTF', HASH, STATE_FULL, encoding='utf-8'))
        self.listener = WebListener('bbs', dict({'enabled': True, 'host': LOCAL}, **self.cfg),
                                    security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        self.api = install_bbs_api(self.listener, self.accounts)
        self.clock = [1000.0]
        self.mail = MailApi(self.listener, self.accounts, lambda: self.bbs, clock=lambda: self.clock[0])
        self.api.mail_api = self.mail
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
        self.c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
        r = self.c.getresponse()
        raw = r.read()
        return r.status, (json.loads(raw) if raw else None), r.getheader('Set-Cookie')

    def login(self, call='MD1ABC'):
        _, data, set_cookie = self.req('GET', '/api/session')
        anon = set_cookie.split(';')[0]
        status, data, set_cookie = self.req('POST', '/api/login', {'call': call, 'password': PW}, anon, data['csrf'])
        self.assertEqual(status, 200)
        return set_cookie.split(';')[0], data['csrf']

    def post(self, path, body, who=None):
        cookie, csrf = who or self.who
        return self.req('POST', path, body, cookie, csrf)[:2]

    def mail_body(self, **kw):
        body = {'typ': 'P', 'to': 'MD2XYZ', 'at': '', 'subject': 'Treffen', 'text': 'Hallo\nZeile 2',
                'token': new_token()}
        body.update(kw)
        return body

    def audits(self, action):
        return [c for c in self.sec.calls if c[0] == 'audit' and c[1][1] == action]


class TestSend(Base):
    def setUp(self):
        super().setUp()
        self.who = self.login()

    def test_send_pn_sender_from_session(self):
        status, data = self.post('/api/mail/send', self.mail_body(text='Grüße\r\naus JO40'))
        self.assertEqual((status, data['ok'], data['queued']), (200, True, True))
        sender, typ, to, at, subject, body, max_bytes = self.bbs.sent[0]
        self.assertEqual((sender, typ, to, subject, max_bytes), ('MD1ABC', 'P', 'MD2XYZ', 'Treffen', 32768))
        self.assertEqual(body, 'Grüße\naus JO40'.encode('cp437'))           # account charset, LF (BBS -> CR)
        audit = self.audits('web_mail_send')[0]
        self.assertEqual((audit[2]['call'], audit[2]['ip'], audit[2]['to']), ('MD1ABC', LOCAL, 'MD2XYZ'))
        self.assertNotIn('subject', audit[2])
        self.assertNotIn('text', audit[2])

    def test_m1_sender_or_bid_in_request_refused(self):
        for extra in ({'from': 'MD5EVIL'}, {'sender': 'MD5EVIL'}, {'bid': '1_X'}):
            status, data = self.post('/api/mail/send', self.mail_body(**extra))
            self.assertEqual((status, data['key']), (400, 'mail_field'), extra)
        self.assertEqual(self.bbs.sent, [])

    def test_m2_header_fields(self):
        bad = [dict(to='MD2XYZ\r\nX: 1'), dict(to='MD2@XYZ'), dict(to=''), dict(to='A' * 13), dict(to=7),
               dict(at='MD7NOD\n'), dict(at='A@B'), dict(at='Ä'), dict(subject='a\rb'), dict(subject='a\x1bb'),
               dict(subject=''), dict(subject='x' * 80), dict(typ='X'), dict(text=None), dict(text='a\x00b'),
               dict(token='kurz'), dict(token=None)]
        for kw in bad:
            status, data = self.post('/api/mail/send', self.mail_body(**kw))
            self.assertEqual(status, 400, kw)
        self.assertEqual(self.bbs.sent, [])

    def test_text_rules_are_the_bbs(self):
        status, data = self.post('/api/mail/send', self.mail_body(text='a\n/EX\nb'))
        self.assertEqual((status, data['key'], data['args']), (400, 'bbs_err_text_eom', ['2']))
        self.assertEqual(self.audits('web_mail_refused')[-1][2]['why'], 'bbs_err_text_eom')

    def test_text_too_long_and_charset(self):
        status, data = self.post('/api/mail/send', self.mail_body(text='x' * 32769))
        self.assertEqual((status, data['key']), (400, 'bbs_err_text_long'))
        status, data = self.post('/api/mail/send', self.mail_body(text='Hallo 😀'))
        self.assertEqual((status, data['key'], data['args'][0]), (400, 'mail_charset', '😀'))
        self.assertEqual(self.bbs.sent, [])

    def test_same_token_sent_once(self):
        body = self.mail_body()
        first = self.post('/api/mail/send', body)
        second = self.post('/api/mail/send', body)
        self.assertEqual(first, second)
        self.assertEqual(len(self.bbs.sent), 1)

    def test_rates_and_abuse_report(self):
        codes = [self.post('/api/mail/send', self.mail_body())[0] for _ in range(6)]
        self.assertEqual(codes, [200] * 5 + [429])
        for _ in range(9):
            self.post('/api/mail/send', self.mail_body())
        abuse = self.sec.reports('http_abuse')
        self.assertEqual(len(abuse), 1)                                 # ten 429 -> one report
        self.assertEqual(abuse[0][2].get('reason'), 'mail_rate')
        self.clock[0] += 601
        self.assertEqual(self.post('/api/mail/send', self.mail_body())[0], 200)

    def test_bulletins_only_daily_three_and_bbs_list(self):
        self.assertEqual(self.post('/api/mail/send', self.mail_body(typ='B', to='WX'))[1]['key'], 'bbs_err_web_bl_dist')
        codes = []
        for _ in range(4):
            self.clock[0] += 700
            codes.append(self.post('/api/mail/send', self.mail_body(typ='B', to='ALLE'))[0])
        self.assertEqual(codes, [200, 200, 429, 429])       # one of the 3 was used by the refused WX try

    def test_check_says_only_route(self):
        status, data = self.post('/api/mail/check', {'typ': 'P', 'to': 'MD2XYZ', 'at': ''})
        self.assertEqual((status, data), (200, {'ok': True, 'route': 'fwd'}))     # no learned address
        status, data = self.post('/api/mail/check', {'typ': 'P', 'to': 'MD9BAD'})
        self.assertEqual(data, {'ok': False, 'key': 'bbs_err_address'})
        codes = [self.post('/api/mail/check', {'typ': 'P', 'to': 'MD2XYZ'})[0] for _ in range(30)]
        self.assertEqual(codes[-1], 429)

    def test_needs_csrf_and_login(self):
        cookie, _csrf = self.who
        self.assertEqual(self.req('POST', '/api/mail/send', self.mail_body(), cookie)[0], 403)
        # not logged in: 401 before the CSRF check (hunt R42 W-H1) - nothing sent either way
        self.assertEqual(self.req('POST', '/api/mail/send', self.mail_body())[0], 401)
        self.assertEqual(self.bbs.sent, [])


class TestWideControls(Base):
    """ SECURITY>WEB-23 N1: C1 controls and bidi overrides/isolates are control characters as well """
    def setUp(self):
        super().setUp()
        self.who = self.login()

    def test_c1_and_bidi_refused(self):
        for bad in ('\x85', '\x9b', '\u202e', '\u202a', '\u2066', '\u2069', '\u200e', '\u200f', '\u061c'):
            status, data = self.post('/api/mail/send', self.mail_body(subject='Treffen' + bad))[:2]
            self.assertEqual((status, data['key']), (400, 'bbs_err_subject_ctrl'), repr(bad))
            status, data = self.post('/api/mail/send', self.mail_body(text='Hallo' + bad + '\nZeile 2'))[:2]
            self.assertEqual((status, data['key']), (400, 'bbs_err_text_ctrl'), repr(bad))
        self.assertEqual(self.bbs.sent, [])
        self.assertEqual(self.post('/api/mail/send', self.mail_body(subject='Grüße ä', text='a\tb\r\nc'))[0], 200)


class TestSoll(Base):
    """ DEV-Security SECURITY>WEB-13: SOLL-1 audit of refused sends throttled, SOLL-2 one send per token. """
    def setUp(self):
        super().setUp()
        self.who = self.login()

    def test_refused_audit_throttled(self):
        for _ in range(50):
            self.assertEqual(self.post('/api/mail/send', self.mail_body(subject='a\rb'))[0], 400)
        self.assertLessEqual(len(self.audits('web_mail_refused')), 11)
        self.assertEqual(len(self.audits('web_mail_refused')), 10)
        abuse = [r for r in self.sec.reports('http_abuse') if r[2].get('reason') == 'mail_refused']
        self.assertEqual(len(abuse), 1)                                 # once when suppressing starts
        self.clock[0] += 601
        self.post('/api/mail/send', self.mail_body(subject='a\rb'))
        lines = self.audits('web_mail_refused')
        self.assertEqual(lines[-2][2].get('suppressed'), 40)            # the 40 counted, in one line
        self.assertEqual(lines[-1][2]['why'], 'bbs_err_subject_ctrl')
        self.assertEqual(len(lines), 12)

    def test_same_token_at_once_sent_once(self):
        import threading
        gate, entered = threading.Event(), threading.Event()
        submit = self.bbs.submit_user_msg

        def slow(*a, **k):
            entered.set()
            gate.wait(5)
            return submit(*a, **k)
        self.bbs.submit_user_msg = slow
        body = self.mail_body()
        results = []

        def first():
            c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=10)
            cookie, csrf = self.who
            c.request('POST', '/api/mail/send', body=json.dumps(body).encode(),
                      headers={'Host': self.host, 'Cookie': cookie, 'X-CSRF': csrf})
            r = c.getresponse()
            results.append((r.status, json.loads(r.read())))
            c.close()
        t = threading.Thread(target=first)
        t.start()
        self.assertTrue(entered.wait(5))
        status, data = self.post('/api/mail/send', body)                # same token while the first runs
        self.assertEqual((status, data['key']), (409, 'mail_pending'))
        gate.set()
        t.join(10)
        self.assertEqual(results[0][0], 200)
        self.assertEqual(len(self.bbs.sent), 1)
        self.assertEqual(self.post('/api/mail/send', body), (200, results[0][1]))   # then: the same answer
        self.assertEqual(len(self.bbs.sent), 1)

    def test_token_free_again_after_refusal_or_error(self):
        body = self.mail_body(text='a\n/EX\n')
        self.assertEqual(self.post('/api/mail/send', body)[0], 400)            # BBS refused
        self.bbs.error = RuntimeError('bbs')
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.post('/api/mail/send', dict(body, text='ok'))[0], 503)
        self.bbs.error = None
        self.assertEqual(self.post('/api/mail/send', dict(body, text='ok'))[0], 200)   # same token, now sent
        self.assertEqual(self.mail._tokens['MD1ABC'][body['token']]['ok'], True)


class TestState(Base):
    """ M3: read on every write, fail closed (B-0318: one test per path with a throwing stub). """
    def test_limited_never_writes(self):
        who = self.login('MD2XYZ')
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 403)
        self.assertEqual(self.post('/api/mail/mark', {'mid': 7}, who)[0], 403)
        self.assertEqual(self.post('/api/mail/delete', {'mid': 7}, who)[0], 403)
        self.assertEqual(self.post('/api/mail/check', {'typ': 'P', 'to': 'MD1ABC'}, who)[0], 403)
        self.assertEqual(self.req('GET', '/api/me', None, who[0])[1]['mail'],
                         {'manage': False, 'send': False, 'send_bulletins': False})

    def test_blocked_after_login_refused_at_once(self):
        who = self.login()
        self.accounts.accounts['MD1ABC'].blocked = True               # sysop blocks the call now
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 401)    # session ended (W-N5)
        self.assertEqual(self.bbs.sent, [])

    def test_blocked_refused_by_the_mail_check_itself(self):
        """ Without the session check of the server (W-N5) the mail API refuses on its own (M3). """
        who = self.login()
        self.listener.account_check = lambda *a, **k: True
        self.accounts.accounts['MD1ABC'].blocked = True
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 403)
        self.assertEqual(self.post('/api/mail/mark', {'mid': 7}, who)[0], 403)
        self.accounts.accounts['MD1ABC'].blocked = False
        self.accounts.accounts['MD1ABC'].state = STATE_LIMITED                     # sysop takes the approval back
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 403)
        self.assertEqual(self.bbs.sent, [])

    def test_switch_off_now(self):
        who = self.login()
        self.listener.cfg['send'] = False
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 404)
        self.assertEqual(self.post('/api/mail/check', {'typ': 'P', 'to': 'MD2XYZ'}, who)[0], 404)
        self.assertEqual(self.post('/api/mail/mark', {'mid': 7}, who)[0], 200)   # own mailbox: no switch

    def test_ip_denied_now(self):
        who = self.login()
        self.sec.deny_allow.add(LOCAL)
        try:
            status = self.req('POST', '/api/mail/send', self.mail_body(), who[0], who[1])[0]
        except (http.client.HTTPException, OSError):
            status = 0                                  # the server closes the connection (ban): refused too
        self.assertIn(status, (0, 403))
        self.assertEqual(self.bbs.sent, [])

    def test_ip_denied_checked_by_the_mail_api(self):
        """ The API's own check (M3), whatever the connection check of the server does. """
        from types import SimpleNamespace
        req = SimpleNamespace(session=SimpleNamespace(user='MD1ABC'), ip='192.0.2.7')
        self.sec.deny_allow.add('192.0.2.7')
        with self.assertRaises(api_mail._Refused) as ctx:
            self.mail._fresh(req, 'send')
        self.assertEqual(ctx.exception.status, 403)

    def test_account_lookup_throws(self):
        who = self.login()
        self.listener.account_check = lambda *a, **k: True                 # reach the mail API's own check
        self.accounts.error = RuntimeError('db')
        with self.assertLogs('PoPT', level='ERROR') as logs:
            for path, body in (('/api/mail/send', self.mail_body()), ('/api/mail/mark', {'mid': 7}),
                               ('/api/mail/delete', {'mid': 7}), ('/api/mail/check', {'typ': 'P', 'to': 'MD2XYZ'})):
                self.assertEqual(self.post(path, body, who)[0], 503, path)
        self.assertIn('state check failed', '\n'.join(logs.output))
        self.assertEqual((self.bbs.sent, self.bbs.marked, self.bbs.deleted), ([], [], []))

    def test_rate_store_throws(self):
        who = self.login()
        self.mail._hits = None                                          # broken store
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 503)
            self.assertEqual(self.post('/api/mail/check', {'typ': 'P', 'to': 'MD2XYZ'}, who)[0], 503)
        self.assertEqual(self.bbs.sent, [])

    def test_bbs_throws(self):
        who = self.login()
        self.bbs.error = RuntimeError('bbs')
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 503)
            self.assertEqual(self.post('/api/mail/check', {'typ': 'P', 'to': 'MD2XYZ'}, who)[0], 503)
        self.assertEqual(self.audits('web_mail_send'), [])

    def test_no_bbs(self):
        who = self.login()
        self.mail._get_bbs = lambda: None
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 503)


class TestOwn(Base):
    """ M4: ownership in the BBS; foreign or unknown -> 404 (not 403). """
    def setUp(self):
        super().setUp()
        self.who = self.login()

    def test_mark_and_delete_own_only(self):
        self.assertEqual(self.post('/api/mail/mark', {'mid': 7}), (200, {'ok': True}))
        self.assertEqual(self.post('/api/mail/mark', {'mid': 8})[0], 404)
        self.assertEqual(self.post('/api/mail/delete', {'mid': 8})[0], 404)
        self.assertEqual(self.post('/api/mail/delete', {'mid': 7}), (200, {'ok': True}))
        self.assertEqual(self.bbs.marked[0], ('MD1ABC', 7))                     # call from the session
        self.assertEqual(self.audits('web_mail_delete')[0][2]['mid'], 7)
        for bad in ({'mid': '7'}, {'mid': True}, {'mid': 0}, {'mid': -1}, {}, {'mid': 7.0}):
            self.assertEqual(self.post('/api/mail/mark', bad)[0], 400, bad)

    def test_me_flags(self):
        self.assertEqual(self.req('GET', '/api/me', None, self.who[0])[1]['mail'],
                         {'manage': True, 'send': True, 'send_bulletins': True})


class TestDefaultsOff(Base):
    cfg = {}

    def test_default_off(self):
        from cfg.web_cfg import getNew_web_cfg
        bbs = getNew_web_cfg()['bbs']
        self.assertEqual((bbs['send'], bbs['send_bulletins']), (False, False))
        who = self.login()
        self.assertEqual(self.post('/api/mail/send', self.mail_body(), who)[0], 404)
        self.assertEqual(self.post('/api/mail/send', self.mail_body(typ='B', to='ALLE'), who)[0], 404)
        self.assertEqual(self.req('GET', '/api/me', None, who[0])[1]['mail'],
                         {'manage': True, 'send': False, 'send_bulletins': False})

    def test_bulletins_only_on_top_of_pn(self):
        self.listener.cfg.update(send=False, send_bulletins=True)
        who = self.login()
        self.assertEqual(self.req('GET', '/api/me', None, who[0])[1]['mail'],
                         {'manage': True, 'send': False, 'send_bulletins': False})
        self.assertEqual(self.post('/api/mail/send', self.mail_body(typ='B', to='ALLE'), who)[0], 404)
        self.assertEqual(self.post('/api/mail/check', {'typ': 'B', 'to': 'ALLE'}, who)[0], 404)
        self.assertEqual(self.bbs.sent, [])

    def test_m5_import_never_switches_on(self):
        from cfg.cfg_transfer import IMPORT_NEVER_SWITCHED_ON, _never_switched_on
        self.assertIn(('bbs', 'send'), IMPORT_NEVER_SWITCHED_ON['web'])
        self.assertIn(('bbs', 'send_bulletins'), IMPORT_NEVER_SWITCHED_ON['web'])
        for path in IMPORT_NEVER_SWITCHED_ON['web']:       # also enabled of every area (SECURITY>CONFIG-19 W6, gui R66)
            new = {'bbs': {'send': True, 'send_bulletins': True, 'enabled': True},
                   'sys': {'enabled': True, 'sys_actions': True}, 'gui': {'enabled': True}}
            _never_switched_on({'bbs': {'send': False}}, new, path)
            self.assertIs(new[path[0]][path[1]], False, path)

    def test_m5_remote_set_refused(self):
        from cfg.schema import LOCAL_ONLY_SECTIONS
        from cfg.schema.web import ENTRIES
        self.assertIn('web', LOCAL_ONLY_SECTIONS)
        for key in ('send', 'send_bulletins'):
            entry = [e for e in ENTRIES if e['path'] == f'web.bbs.{key}'][0]
            self.assertFalse(entry['remote'])
            self.assertEqual(entry['type'], 'bool')


class TestUnits(unittest.TestCase):
    def test_tokens_random(self):
        tokens = {new_token() for _ in range(50)}
        self.assertEqual(len(tokens), 50)
        self.assertTrue(all(api_mail.TOKEN_RE.match(t) for t in tokens))


if __name__ == '__main__':
    unittest.main()
