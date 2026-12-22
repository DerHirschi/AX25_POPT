""" DEV-Web W2 end to end (B-0230): browser registration over HTTP, the real BOX command WEBCODE of
DEV-BBS (cliBOX), the real owner PN queue of the BBS (web_notify), then the web login.
Only the user DB (MemAccounts) and the BBS mail store are stand-ins. Ports: 0; invented calls; RFC 5737. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_user_login as ul
from bbs.bbs_main import BBS
from cli_fake import make_cli
from web import register
from web.api_bbs import install_bbs_api
from web.auth import STATE_LIMITED
from web.server import WebListener
from tests.test_web_register import PW, MemAccounts, fast_hash
from tests.test_web_server import FakeSec, LOCAL, make_hook


class FakeUserDB:
    def __init__(self, entries=None):
        self.entries = entries or {}

    def get_entry(self, call, add_new=True):
        return self.entries.get(call)


def bbs_stub():
    """ BBS with the real web_notify queue and PN builder; the mail store is a mock. """
    bbs = BBS.__new__(BBS)
    bbs._logTag = 'BBS-Test: '
    bbs._web_pn_q = []
    bbs._web_pn_lock = threading.Lock()
    bbs._pms_cfg = {'user': 'MD1BBS'}
    bbs._own_bbs_address = 'MD1BBS.TEST'
    bbs._port_handler = mock.MagicMock()
    bbs._port_handler.get_userDB.return_value.get_entry.return_value = SimpleNamespace(Language=1)
    bbs.new_msg = mock.MagicMock(return_value=7)
    bbs.add_local_msg_to_fwd_by_id = mock.MagicMock()
    return bbs


class TestW2EndToEnd(unittest.TestCase):
    def setUp(self):
        p = fast_hash()
        p.start()
        self.addCleanup(p.stop)
        ul.reset()
        self.addCleanup(register.set_active, None)
        self.acc = MemAccounts(MD3USR={'web_state': ''}, MD4OTH={'web_state': ''})
        self.bbs = bbs_stub()
        self.listener = WebListener('bbs', {'enabled': True, 'host': LOCAL}, security=make_hook('bbs', FakeSec()))
        self.listener.cfg['port'] = 0
        self.api = install_bbs_api(self.listener, self.acc, notify=self.bbs.web_notify)
        self.assertEqual(self.listener.start(), '')
        self.addCleanup(self.listener.stop)
        self.host = f'127.0.0.1:{self.listener.address[1]}'
        self.c = http.client.HTTPConnection(LOCAL, self.listener.address[1], timeout=5)
        self.addCleanup(self.c.close)

    # ------------------------------------------------------------------ helpers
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

    def anon(self):
        _, data, set_cookie = self.req('GET', '/api/session')
        return set_cookie.split(';')[0], data['csrf']

    def register(self, call='MD3USR'):
        cookie, csrf = self.anon()
        status, data, _ = self.req('POST', '/api/register', {'call': call, 'password': PW, 'owner': True},
                                   cookie, csrf)
        self.assertEqual(status, 200)
        return data['code']

    def login(self, call='MD3USR'):
        cookie, csrf = self.anon()
        status, data, set_cookie = self.req('POST', '/api/login', {'call': call, 'password': PW}, cookie, csrf)
        return status, (set_cookie.split(';')[0] if set_cookie else '')

    @staticmethod
    def box(call='MD3USR-2', kind='KISS', entries=None):
        c, _sent = make_cli('BOX', call=call)
        c._user_db = FakeUserDB(entries)
        c._connection.own_port.port_kind = kind
        c._connection.is_local_link = lambda: False
        c._connection.circuit = None
        return c

    def webcode(self, c, code):
        c._parameter = [code.encode()]
        with self.assertLogs('PoPT', level='INFO') as logs:
            out = c._cmd_box_webcode()
        self.assertFalse(any(code in line for line in logs.output))     # the code never in the log
        return out

    # ------------------------------------------------------------------ tests
    def test_register_radio_pn_login(self):
        code = self.register()
        self.assertEqual(self.login()[0], 401)                          # not confirmed yet
        out = self.webcode(self.box('MD3USR-2'), code)                  # SSID of the radio call ignored
        self.assertTrue(out.strip())
        self.assertEqual(self.acc.entries['MD3USR']['web_state'], STATE_LIMITED)
        self.bbs.new_msg.assert_not_called()                            # PN only queued (web thread)
        self.bbs._web_pn_task()
        msg = self.bbs.new_msg.call_args[0][0]
        self.assertEqual((msg['message_type'], msg['receiver']), ('P', 'MD3USR'))
        self.assertNotIn(code.encode(), msg['msg'])
        status, user_cookie = self.login()
        self.assertEqual(status, 200)
        self.assertEqual(self.req('GET', '/api/me', cookie=user_cookie)[1], {'user': 'MD3USR', 'state': STATE_LIMITED,
                                                                                   'converse': False, 'aprs_map': False,
                                                                   'mail': {'manage': False, 'send': False, 'send_bulletins': False}})

    def test_code_from_other_call_drops_it(self):
        code = self.register()
        self.webcode(self.box('MD4OTH'), code)
        self.assertEqual(self.acc.entries['MD4OTH']['web_state'], '')
        self.webcode(self.box('MD3USR'), code)                          # dropped: the owner needs a new one
        self.assertEqual(self.acc.entries['MD3USR']['web_state'], '')
        self.bbs._web_pn_task()
        self.bbs.new_msg.assert_not_called()

    def test_telnet_guest_cannot_confirm(self):
        code = self.register()
        self.webcode(self.box('MD3USR', kind='TELNET'), code)
        self.assertEqual(self.acc.entries['MD3USR']['web_state'], '')
        self.assertTrue(self.api.registrations.is_open('MD3USR'))       # still open for the radio way
        self.webcode(self.box('MD3USR'), code)
        self.assertEqual(self.acc.entries['MD3USR']['web_state'], STATE_LIMITED)


if __name__ == '__main__':
    unittest.main()
