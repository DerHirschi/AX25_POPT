"""
PRIO 100 W3-3 (berichte/PLAN_P100_W2W3_R83.md W3-3): System-Web behind a reverse proxy.

- with web.sys.net on (home or public) behind_proxy and allowed_hosts are free (service, settings page); with the
  net off the listener takes neither, both stay in the config (no clearing any more);
- only with TLS at the proxy: every request must say https (X-Forwarded-Proto / Forwarded proto=), else 403
  'proxy_plain' - fail closed on nothing, 'http', mixed or broken values; then it is no clear text (sys_plain False,
  no red warning, start hint TLS);
- the check of the proxy headers stays (SECURITY>WEB-15, R18 S6): headers from a partner that is not the trusted
  proxy are refused (accept: not_proxy; net off: proxy headers 400 as before);
- allowed_hosts holds behind the proxy; 'home' checks the client behind the proxy, not the proxy.
Calls MD<n>xxx, addresses loopback, RFC 1918 / RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import http.client
import unittest
from email.message import Message

from test_web_server import LOCAL, FakeSec, WebEnv, make_hook
from test_web_sys import StubFacade, SysAccounts, user_db
from web import register
from web.api_sys import SysApi
from web.server import WebListener, proxy_said_https
from web.service import WebService
from web.web_cfg import sys_plain

PUBLIC = '203.0.113.9'
HOME = '10.0.0.5'
NAME = 'popt.example'


def headers(*pairs):
    msg = Message()
    for name, value in pairs:
        msg[name] = value
    return msg


class TestProxySaidHttps(unittest.TestCase):
    def test_https_said(self):
        for pairs in ((('X-Forwarded-Proto', 'https'),), (('X-Forwarded-Proto', 'HTTPS'),),
                      (('Forwarded', 'for=203.0.113.9;proto=https'),),
                      (('Forwarded', 'for=203.0.113.9;proto="https", for=10.0.0.1;proto=https'),),
                      (('X-Forwarded-Proto', 'https'), ('Forwarded', 'proto=https'))):
            self.assertTrue(proxy_said_https(headers(*pairs)), pairs)

    def test_counter_nothing_http_mixed_or_broken_is_no(self):
        for pairs in ((), (('X-Forwarded-Proto', 'http'),), (('X-Forwarded-Proto', ''),),
                      (('X-Forwarded-Proto', 'https, http'),), (('X-Forwarded-Proto', 'https'), ('X-Forwarded-Proto', 'http')),
                      (('Forwarded', 'for=203.0.113.9'),), (('Forwarded', 'proto=http'),),
                      (('X-Forwarded-Proto', 'https'), ('Forwarded', 'proto=http')),
                      (('X-Forwarded-For', PUBLIC),)):
            self.assertFalse(proxy_said_https(headers(*pairs)), pairs)
        self.assertFalse(proxy_said_https(None))

    def test_no_clear_text_behind_the_proxy(self):
        cfg = {'host': '192.0.2.10', 'net': 'public'}
        self.assertTrue(sys_plain(cfg))
        self.assertFalse(sys_plain(dict(cfg, behind_proxy=True)))


class TestService(unittest.TestCase):
    def setUp(self):
        self.addCleanup(register.set_active, None)
        self.cleared = []

    def start(self, proxy=True, **sys_cfg):
        cfg = dict(enabled=True, host='0.0.0.0')
        cfg.update(sys_cfg)

        def with_proxy(area, area_cfg):           # the security system knows the proxy (trusted_proxies)
            sec = FakeSec()
            if proxy:
                sec.trusted_proxies = {'web_sys': [{'net': '10.0.0.1', 'note': ''}]}
            listener = WebListener(area, dict(area_cfg), security=make_hook(area, sec))
            listener.cfg['port'] = 0
            return listener
        svc = WebService(get_cfg=lambda: {'sys': cfg}, listener_factory=with_proxy,
                         sys_accounts=SysAccounts(user_db(), {'block_list': []}),
                         clear_cfg=lambda area, values: self.cleared.append((area, values)))
        self.addCleanup(svc.stop)
        return svc, svc.start()['sys']

    def test_proxy_and_hosts_free_with_the_net(self):
        svc, problem = self.start(net='home', allowed_hosts=[NAME], behind_proxy=True)
        self.assertEqual(problem, '')
        listener = svc.listeners['sys']
        self.assertEqual(listener.cfg['allowed_hosts'], [NAME])
        self.assertTrue(listener.cfg['behind_proxy'])
        self.assertTrue(listener.proxy_https)
        self.assertFalse(listener.plain_public)
        self.assertEqual(self.cleared, [])

    def test_counter_proxy_unknown_to_the_security_system_not_started(self):
        svc, problem = self.start(proxy=False, net='home', behind_proxy=True)
        self.assertIn('trusted_proxies', problem)
        self.assertNotIn('sys', svc.listeners)

    def test_counter_net_off_ignores_both_and_keeps_them(self):
        svc, problem = self.start(host='127.0.0.1', allowed_hosts=[NAME], behind_proxy=True)
        self.assertEqual(problem, '')
        listener = svc.listeners['sys']
        self.assertFalse(listener.cfg['behind_proxy'])
        self.assertEqual(listener.cfg['allowed_hosts'], [])
        self.assertFalse(listener.proxy_https)
        self.assertEqual(self.cleared, [])                  # switching the net on again finds them


def _last_xff(_svc, peer, xff):
    return ','.join(xff).split(',')[-1].strip() if xff else peer


class _ProxyEnv(WebEnv):
    """ System-Web, net home, behind the trusted proxy 127.0.0.1 (the test client), the System-Web API attached """
    area = 'sys'
    proxy = LOCAL

    def setUp(self):
        self.sec = FakeSec()
        self.sec.trusted_proxies = {'web_sys': [{'net': self.proxy, 'note': ''}]}
        self.listener = self.make_listener({'net': 'home', 'behind_proxy': True, 'allowed_hosts': [NAME]},
                                           hook=make_hook('sys', self.sec, client_ip=_last_xff))
        SysApi(self.listener, SysAccounts(user_db(), {'block_list': []}), StubFacade())
        self.socks = []

    def get(self, host=None, xff=HOME, proto='https'):
        hdr = {'Host': host or self.host()}
        if xff:
            hdr['X-Forwarded-For'] = xff
        if proto:
            hdr['X-Forwarded-Proto'] = proto
        c = self.conn()
        c.request('GET', '/api/session', headers=hdr)
        r = c.getresponse()
        r.read()
        return r.status

    def reasons(self):
        return [r[2].get('reason') for r in self.sec.reports('http_bad')]


class TestBehindTheProxy(_ProxyEnv):
    def test_https_at_the_proxy_gets_the_page(self):
        self.assertFalse(self.listener.refuse_proxy_headers)
        self.assertTrue(self.listener.proxy_https)
        self.assertEqual(self.get(), 200)

    def test_counter_without_https_403(self):
        for proto in (None, 'http', 'https, http'):
            self.assertEqual(self.get(proto=proto), 403, proto)
        self.assertEqual(self.reasons().count('proxy_plain'), 3)

    def test_allowed_hosts_holds(self):
        self.assertEqual(self.get(host=NAME), 200)
        self.assertEqual(self.get(host='other.example'), 400)
        self.assertIn('host', self.reasons())

    def test_home_checks_the_client_behind_the_proxy(self):
        self.assertEqual(self.get(xff=PUBLIC), 403)
        self.assertIn('source', self.reasons())
        self.assertEqual(self.get(xff=HOME), 200)


class TestForeignPartner(_ProxyEnv):
    """ proxy headers from a partner that is not the trusted proxy: no answer (R18 S6, the W-15 check stays) """
    proxy = '192.0.2.1'

    def test_headers_of_a_foreign_partner_refused(self):
        with self.assertRaises((http.client.HTTPException, OSError)):
            self.get()
        self.assertEqual(self.reasons()[-1], 'not_proxy')


class TestNetOffRefusesProxyHeaders(WebEnv):
    """ counter-check: without behind_proxy (net off: the service drops it) proxy headers stay 400 (SECURITY>WEB-15) """
    area = 'sys'

    def setUp(self):
        super().setUp()
        SysApi(self.listener, SysAccounts(user_db(), {'block_list': []}), StubFacade())

    def test_proxy_header_400(self):
        self.assertTrue(self.listener.refuse_proxy_headers)
        self.assertFalse(self.listener.proxy_https)
        c = self.conn()
        c.request('GET', '/api/session', headers={'Host': self.host(), 'X-Forwarded-Proto': 'https'})
        self.assertEqual(c.getresponse().status, 400)


class TestSettingsModel(unittest.TestCase):
    def setUp(self):
        from gui.settings import web_model
        self.wm = web_model

    def test_proxy_free_with_the_net(self):
        self.assertIn('behind_proxy', self.wm.sys_fixed({'net': 'off'}))
        for net in ('home', 'public'):
            self.assertNotIn('behind_proxy', self.wm.sys_fixed({'net': net}))

    def test_proxy_is_tls_on_the_page(self):
        form = {'enabled': True, 'host': '0.0.0.0', 'net': 'public', 'behind_proxy': True}
        self.assertEqual(self.wm.start_hint(form), ('up', 'web_hint_tls'))
        self.assertIsNone(self.wm.sys_net_warning(form, 0))
        form['behind_proxy'] = False
        self.assertEqual(self.wm.start_hint(form), ('down', 'web_sys_net_public'))
        self.assertIsNotNone(self.wm.sys_net_warning(form, 0))


if __name__ == '__main__':
    unittest.main()
