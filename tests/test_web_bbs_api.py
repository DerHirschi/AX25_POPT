""" DEV-Web W1b: mailbox API of BBS-Web over HTTP (facade on the SQLite reference DB), text decoding. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import json
import unittest
from unittest import mock

from bbs.bbs_web_facade import BbsWebFacade
from web.api_bbs import install_bbs_api
from web.auth import Account, STATE_FULL, STATE_LIMITED, hash_web_password
from web.server import WebListener
from web.mail_body import display_body
from web.text import addr_text, decode_addr, decode_line, decode_radio
from tests.test_web_bbs_facade import RefDB
from tests.test_web_server import FakeSec, LOCAL, make_hook

PW = 'korrekt-pferd-42'
HASH = hash_web_password(PW)


class Accounts:
    def __init__(self, **accounts):
        self.accounts = accounts

    def lookup(self, call):
        return self.accounts.get(call)


class TestText(unittest.TestCase):
    def test_order_utf8_user_cp437(self):
        self.assertEqual(decode_radio('Grüße'.encode('utf-8'), 'cp437'), 'Grüße')
        self.assertEqual(decode_radio('Grüße'.encode('cp437')), 'Grüße')
        self.assertEqual(decode_radio('Grüße'.encode('latin-1'), 'latin-1'), 'Grüße')
        self.assertEqual(decode_radio(b'\xff\xfe', 'no-such-codec'), b'\xff\xfe'.decode('cp437'))
        self.assertEqual(decode_radio(None), '')

    def test_lines_and_controls(self):
        self.assertEqual(decode_radio(b'a\r\nb\rc\nd'), 'a\nb\nc\nd')
        self.assertEqual(decode_radio(b'x\x1b[31my\x07\x00\x7f'), 'x␛[31my␇␀␡')
        self.assertEqual(decode_line(b'Betreff\r\nX-Inject: 1', limit=12), 'Betreff X-In')

    def test_address_fields_printable_ascii_only(self):
        """ BBS>WEB-10 (TESTWACHE>BBS-3): old DB rows with ESC, C1 or bidi characters in address fields """
        self.assertEqual(addr_text('MD2\x1b[2JXYZ'), 'MD2?[2JXYZ')
        self.assertEqual(addr_text('MD2\u202eZYX'), 'MD2?ZYX')                   # bidi override
        self.assertEqual(addr_text('MD2\x9bXYZ'), 'MD2?XYZ')                     # C1 CSI
        self.assertEqual(addr_text(None), '')
        self.assertEqual(decode_addr(b'MD1BBS.#BAY.DEU.EU'), 'MD1BBS.#BAY.DEU.EU')   # clean stays clean
        self.assertEqual(decode_addr('MD2XYZ\u00e4'.encode('utf-8'), limit=6), 'MD2XYZ')
        self.assertEqual(decode_addr(b'MD2\xc2\x9bX'), 'MD2?X')


R1 = b'R:261201/1000Z @:MD2BBS.#AB.DEU.EU #:1234 [PoPTBOX]'
R2 = b'R:261201/0959Z @:MD3BBS.#CD.DEU.EU #:99 [FBB]'


class TestDisplayBody(unittest.TestCase):
    """ Same cases as DEV-BBS tests/test_bbs_display_body.py (d4fdf0cd) """
    def test_is_the_bbs_function(self):
        """ no copy any more: the web uses the function of the BBS itself """
        from bbs import bbs_fnc
        self.assertIs(display_body, bbs_fnc.display_body)

    def test_cases(self):
        self.assertEqual(display_body(b'Title\r\n' + R1, b'Hello\r\n'), b'Hello\r\n')
        self.assertEqual(display_body(b'whatever', 'Hi'), b'Hi')
        header = b'Port 1 down\r\n' + R1 + b'\r\n' + R2 + b'\r\nPort 1 is down since 10:00.\r\nSecond line'
        self.assertEqual(display_body(header, b'', 'Port 1 down'), b'Port 1 is down since 10:00.\rSecond line')
        self.assertEqual(display_body(header, None), b'Port 1 is down since 10:00.\rSecond line')
        header = b'Hi\r' + R1 + b'\rFrom: MD5USR\rTo  : MD6USR\rText line 1\r\rText line 2\r'
        self.assertEqual(display_body(header, b'  \r\n', 'Hi'), b'Text line 1\r\rText line 2')
        self.assertEqual(display_body(R1 + b'\nFirst\nSecond', b''), b'First\rSecond')
        self.assertEqual(display_body(b'First\nSecond', b'', subject='Other'), b'First\rSecond')
        self.assertEqual(display_body(b'', b''), b'')
        self.assertEqual(display_body(b'Title\r' + R1, b''), b'')


class TestMailboxApi(unittest.TestCase):
    def setUp(self):
        self.db = RefDB()
        self.pn_a = self.db.add_in('P', 'MD1ABC', from_call='MD2XYZ', subject='Grüße'.encode('cp437'),
                                   msg=b'<script>alert(1)</script>\r\nZeile 2')
        self.pn_b = self.db.add_in('P', 'MD2XYZ', subject=b'nur fuer B')
        self.bl = self.db.add_in('B', 'ALLE', subject=b'Rundspruch')
        self.sec = FakeSec()
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', self.sec))
        self.listener.cfg['port'] = 0
        self.api = install_bbs_api(self.listener,
                                   Accounts(MD1ABC=Account('MD1ABC', HASH, STATE_LIMITED, encoding='CP437'),
                                            MD2XYZ=Account('MD2XYZ', HASH, STATE_FULL)),
                                   BbsWebFacade(self.db))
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

    def login(self, call):
        _, data, set_cookie = self.req('GET', '/api/session')
        anon = set_cookie.split(';')[0]
        status, data, set_cookie = self.req('POST', '/api/login', {'call': call, 'password': PW}, anon, data['csrf'])
        self.assertEqual(status, 200)
        return set_cookie.split(';')[0]

    def test_needs_login(self):
        for path in ('/api/mail', '/api/read?box=P&mid=1', '/api/outbox', '/api/rubrics', '/api/newcount'):
            self.assertEqual(self.req('GET', path)[0], 401, path)

    def test_own_mailbox_only(self):
        cookie = self.login('MD1ABC')
        status, data, _ = self.req('GET', '/api/mail?box=P', cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual([i['mid'] for i in data['items']], [self.pn_a])
        self.assertEqual(data['items'][0]['subject'], 'Grüße')         # CP437 bytes, user encoding
        self.assertEqual(self.req('GET', f'/api/read?box=P&mid={self.pn_b}', cookie=cookie)[0], 404)
        self.assertEqual(self.req('GET', f'/api/read?box=B&mid={self.pn_b}', cookie=cookie)[0], 404)
        self.assertEqual(self.req('GET', '/api/newcount', cookie=cookie)[1], {'new': 1})

    def test_read_text_stays_text(self):
        cookie = self.login('MD1ABC')
        status, data, _ = self.req('GET', f'/api/read?box=P&mid={self.pn_a}', cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(data['text'], '<script>alert(1)</script>\nZeile 2')     # JSON string, page uses textContent
        self.assertEqual(data['from'], 'MD2XYZ')
        self.assertIsInstance(data['bid'], str)                                   # webmail: shown in the reading pane
        self.assertLessEqual(len(data['bid']), 12)

    def test_old_rows_with_control_characters_in_address_fields(self):
        """ BBS>WEB-10: a stored row from before 794f717c with ESC in from_call/to_bbs reaches the page as '?' """
        mid = self.db.add_in('P', 'MD1ABC', from_call='MD2\x1b[2J', to_bbs='MD1BBS\x07.DEU')
        cookie = self.login('MD1ABC')
        items = {i['mid']: i for i in self.req('GET', '/api/mail?box=P', cookie=cookie)[1]['items']}
        self.assertEqual((items[mid]['from'], items[mid]['to_bbs']), ('MD2?[2J', 'MD1BBS?.DEU'))
        data = self.req('GET', f'/api/read?box=P&mid={mid}', cookie=cookie)[1]
        self.assertEqual(data['from'], 'MD2?[2J')

    def test_old_mail_text_in_the_header_column(self):
        """ U5 (a), BBS>WEB-11: stored before F1, msg empty - the reading pane shows the text from the header """
        header = b'Port 1 down\r\n' + R1 + b'\r\nPort 1 is down since 10:00.\r\nSecond line'
        mid = self.db.add_in('P', 'MD1ABC', subject=b'Port 1 down', msg=b'', header=header)
        cookie = self.login('MD1ABC')
        data = self.req('GET', f'/api/read?box=P&mid={mid}', cookie=cookie)[1]
        self.assertEqual(data['text'], 'Port 1 is down since 10:00.\nSecond line')
        self.assertEqual(self.req('GET', f'/api/read?box=P&mid={self.pn_a}', cookie=cookie)[1]['text'],
                         '<script>alert(1)</script>\nZeile 2')                  # mail with text unchanged

    def test_bulletins_and_rubrics(self):
        cookie = self.login('MD2XYZ')
        _, data, _ = self.req('GET', '/api/mail?box=B&rubric=alle', cookie=cookie)
        self.assertEqual([i['mid'] for i in data['items']], [self.bl])
        self.assertNotIn('new', data['items'][0])           # BL read state is not per user (B1)
        self.assertEqual(self.req('GET', '/api/rubrics', cookie=cookie)[1], {'rubrics': [{'rubric': 'ALLE', 'count': 1}]})

    def test_db_reads_rate_limited_per_session(self):
        """ SECURITY>WEB-23 W5: searches (LIKE scan under the DB lock the forward shares) and reading have a token
        bucket per web session; a full bucket answers 429 before the DB; another session is not affected """
        from web.api_bbs import DB_READ, DB_SCAN
        now = [1000.0]
        self.api._clock = lambda: now[0]
        cookie = self.login('MD2XYZ')
        for _ in range(DB_SCAN[2]):
            self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=cookie)[0], 200)
        with mock.patch.object(BbsWebFacade, 'list', side_effect=AssertionError('no DB')):
            self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=cookie)[0], 429)
            self.assertEqual(self.req('GET', '/api/rubrics', cookie=cookie)[0], 429)
        self.assertEqual(self.req('GET', '/api/mail?box=B', cookie=cookie)[0], 200)      # plain pages: own bucket
        other = self.login('MD1ABC')
        self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=other)[0], 200)
        now[0] += 1 / DB_SCAN[1]
        self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=cookie)[0], 200)
        for _ in range(DB_READ[2]):                                    # full again after the wait
            self.assertEqual(self.req('GET', f'/api/read?box=B&mid={self.bl}', cookie=cookie)[0], 200)
        self.assertEqual(self.req('GET', f'/api/read?box=B&mid={self.bl}', cookie=cookie)[0], 429)
        self.assertEqual(self.req('GET', '/api/outbox', cookie=cookie)[0], 429)
        reports = [c[1][2] for c in self.sec.calls if c[0] == 'report']
        self.assertNotIn('http_bad', reports)                                          # 429 is no attack report

    def test_db_bucket_per_user_not_per_session(self):
        """ SECURITY>WEB-24 S3: a further session or a new login of the same user brings no fresh bucket; another
        user keeps his own (counter-check). The new-mail counter has a loose one. """
        from web.api_bbs import DB_COUNT, DB_SCAN
        now = [1000.0]
        self.api._clock = lambda: now[0]
        first = self.login('MD2XYZ')
        for _ in range(DB_SCAN[2]):
            self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=first)[0], 200)
        second = self.login('MD2XYZ')
        self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=second)[0], 429)
        self.assertEqual(self.req('GET', '/api/mail?box=B&q=Rund', cookie=self.login('MD1ABC'))[0], 200)
        for _ in range(DB_COUNT[2]):
            self.assertEqual(self.req('GET', '/api/newcount', cookie=first)[0], 200)
        self.assertEqual(self.req('GET', '/api/newcount', cookie=second)[0], 429)

    def test_buckets_bounded(self):
        from web import api_bbs
        from types import SimpleNamespace as NS
        now = [0.0]
        self.api._clock = lambda: now[0]
        with mock.patch.object(api_bbs, 'BUCKETS_MAX', 5):
            for n in range(12):
                now[0] += 0.1
                self.assertTrue(self.api._bucket(NS(user='MD%dAB' % n), *api_bbs.DB_READ))
            self.assertLessEqual(len(self.api._buckets), 5)
            self.assertIn(('MD11AB', 'bbs_read'), self.api._buckets)          # the newest stays

    def test_bad_parameters(self):
        cookie = self.login('MD1ABC')
        for path in ('/api/mail?box=X', '/api/read?box=P', '/api/read?box=P&mid=abc', '/api/read?box=P&mid=%C2%B2'):
            self.assertEqual(self.req('GET', path, cookie=cookie)[0], 400, path)
        self.assertEqual(self.req('GET', '/api/mail?box=P&before=xyz', cookie=cookie)[0], 200)

    def test_without_facade_503(self):
        listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', FakeSec()))
        api = install_bbs_api(listener, Accounts())
        self.assertIsNone(api.facade)


if __name__ == '__main__':
    unittest.main()
