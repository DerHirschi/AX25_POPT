""" DEV-Web W1b: mailbox API of BBS-Web over HTTP (facade on the SQLite reference DB), text decoding. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import json
import unittest

from bbs.bbs_web_facade import BbsWebFacade
from web.api_bbs import install_bbs_api
from web.auth import Account, STATE_FULL, STATE_LIMITED, hash_web_password
from web.server import WebListener
from web.text import decode_line, decode_radio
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
        install_bbs_api(self.listener,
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

    def test_bulletins_and_rubrics(self):
        cookie = self.login('MD2XYZ')
        _, data, _ = self.req('GET', '/api/mail?box=B&rubric=alle', cookie=cookie)
        self.assertEqual([i['mid'] for i in data['items']], [self.bl])
        self.assertNotIn('new', data['items'][0])           # BL read state is not per user (B1)
        self.assertEqual(self.req('GET', '/api/rubrics', cookie=cookie)[1], {'rubrics': [{'rubric': 'ALLE', 'count': 1}]})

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
