"""
Testwache R71 PRIO 105 (KOORDINATION): blind tests of web.bbs /lite over the NET/ROM IP against
doc/protokolle/SERVER_NETROM_IP.md (section 5a, 6.5, 6.6, 6.8) and N186 - login with the warning, never an admin
or sysop login over radio (same answer as a wrong password), no system web / remote GUI over radio, only with the
switch web.bbs on. Harness of DEV-Web's tests (RadioListener on loopback with peer_allowed patched). Calls MD<n>xxx.
"""
import cli  # noqa: F401
import json
import unittest
from unittest import mock

from core.routing.ip import ip_servers
from web.auth import Account, STATE_FULL
from tests import test_web_bbs_radio_r71 as base
from tests.test_web_bbs_radio_r71 import HASH, PW, Accounts, Env, Kernel, TestService, free_port


class Radio(Env):
    def setUp(self):
        super().setUp()
        self.accounts.accounts.update(
            MD4SYS=Account('MD4SYS', HASH, STATE_FULL, role='sysop'),
            MD4AD2=Account('MD4AD2', HASH, STATE_FULL, role=' Admin '),
            MD4SY2=Account('MD4SY2', HASH, STATE_FULL, role='SYSOP'),
            MD4OPR=Account('MD4OPR', HASH, STATE_FULL, role='operator'))
        patcher = mock.patch.object(ip_servers, 'peer_allowed', lambda ip: True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.listener.gate = ip_servers.ConnGate(max_conn=50, max_per_ip=50, per_min=1000)    # gate not under test
        self.api._cli_sysop = lambda call: False    # as service.sysop_checks_for_radio gives it; None refuses all (65f8e5ee2)

    def try_login(self, call, password=PW):
        self.cookies.clear()
        c = self.conn()
        _s, raw, _ = self.req(c, 'GET', '/api/session')
        csrf = json.loads(raw)['csrf']
        status, raw, _ = self.req(c, 'POST', '/api/login', {'call': call, 'password': password}, csrf)
        c.close()                       # the listener takes 2 connections at once (RADIO_CFG max_conn)
        return status, raw

    def test_warning_on_the_login_page(self):
        c = self.conn()
        status, raw, _ = self.req(c, 'GET', '/')
        c.close()
        self.assertEqual(status, 200)
        self.assertIn('Klartext'.encode(), raw)
        self.assertIn(b'plain text', raw)

    def test_no_admin_or_sysop_login_same_as_wrong_password(self):
        wrong = self.try_login('MD1ABC', 'falsch-falsch-1')
        self.assertEqual(wrong[0], 401)
        for call in ('MD4ADM', 'MD4SYS', 'MD4AD2', 'MD4SY2'):
            with self.subTest(call=call):
                got = self.try_login(call)
                self.assertEqual(got, wrong, 'the same answer as a wrong password')
                self.assertNotIn('popt_bbs_nr', self.cookies)
        self.assertEqual(self.try_login('MD1ABC')[0], 200, 'a user logs in')

    def test_admin_refused_also_after_a_user_session(self):
        self.assertEqual(self.try_login('MD1ABC')[0], 200)
        c = self.conn()
        _s, raw, _ = self.req(c, 'GET', '/api/session')
        csrf = json.loads(raw).get('csrf', '')
        status, _raw, _ = self.req(c, 'POST', '/api/login', {'call': 'MD4ADM', 'password': PW}, csrf)
        self.assertEqual(status, 401)
        c.close()

    def test_login_needs_csrf(self):
        status, _raw, _ = self.req(self.conn(), 'POST', '/api/login', {'call': 'MD1ABC', 'password': PW})
        self.assertNotEqual(status, 200)
        self.assertNotIn('popt_bbs_nr', self.cookies)

    def test_no_system_web_no_remote_gui(self):
        self.try_login('MD1ABC')
        c = self.conn()
        for path in ('/sys', '/sys/', '/gui', '/api/sys', '/api/sys/state', '/api/admin', '/api/cfg', '/api/ui',
                     '/ws', '/api/converse', '/api/aprs', '/aprs', '/bbs.html', '/lite/../bbs.js',
                     '/%2e%2e/bbs.js', '/lite/%2e%2e/bbs.js', '//bbs.js', '/static/bbs.js', '/api/users',
                     '/api/register', '/api/password'):
            with self.subTest(path=path):
                status, raw, _ = self.req(c, 'GET', path)
                self.assertIn(status, (400, 403, 404, 405), raw[:80])
        status, raw, _ = self.req(c, 'GET', '/index.html')
        if status == 200:
            self.assertIn('Klartext'.encode(), raw, '/index.html over radio is the slim page only')

    def test_post_admin_paths_refused(self):
        self.try_login('MD1ABC')
        c = self.conn()
        for path in ('/api/password', '/api/register', '/api/admin', '/api/sys', '/api/cfg'):
            with self.subTest(path=path):
                self.assertIn(self.req(c, 'POST', path, {}, 'x')[0], (400, 403, 404, 405))

    def test_foreign_cookie_no_session(self):
        """ a session cookie of the LAN listener (another name) or a made-up one gives no session over radio """
        self.cookies = {'popt_bbs': 'a' * 43, 'popt_bbs_nr': 'b' * 43}
        status, _raw, _ = self.req(self.conn(), 'GET', '/api/mail?box=P')
        self.assertIn(status, (401, 403))


class OnlyWithTheSwitch(TestService):
    def test_other_server_on_web_bbs_off(self):
        self.kernel.cfg['servers'] = {'pop3': {'on': True, 'port': free_port()},
                                      'web.bbs': {'on': False, 'port': self.radio_port}}
        svc = self.service()
        svc.start()
        self.assertNotIn(self.radio_port, ip_servers.listening_ports())
        self.assertIsNone(svc.radio.listener)

    def test_web_gui_or_sys_switch_opens_nothing(self):
        for name in ('web.gui', 'web.sys'):
            with self.subTest(name=name):
                self.kernel.cfg['servers'] = {name: {'on': True, 'port': self.radio_port}}
                svc = self.service()
                svc.start()
                self.assertNotIn(self.radio_port, ip_servers.listening_ports())
                self.assertFalse(svc.radio is not None and svc.radio.listener is not None)
                svc.stop()

    def test_switch_off_closes(self):
        with mock.patch.object(base.radio_bbs, 'RadioWebSecurity', lambda: base.radio_security(self.sec, [])):
            svc = self.service()
            svc.start()
            self.assertIn(self.radio_port, ip_servers.listening_ports())
            self.kernel.cfg['servers']['web.bbs']['on'] = False
            ip_servers.tick_all()
            self.assertNotIn(self.radio_port, ip_servers.listening_ports())


del Env, TestService

if __name__ == '__main__':
    unittest.main()
