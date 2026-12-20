"""
Security A4: trusted reverse proxies and the client address from X-Forwarded-For (core/security/proxy.py).
Addresses only from RFC 5737 (and loopback for the local proxy).
"""
import shutil
import tempfile
import unittest

from core.security.api import NullSecurity
from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg
from core.security.engine import SecurityEngine
from core.security.proxy import client_ip

PROXY = '127.0.0.1'
PROXY2 = '198.51.100.1'
CLIENT = '203.0.113.7'
FORGED = '192.0.2.99'


class Clock:
    def __init__(self, ts=1_800_000_000.0):
        self.ts = ts

    def __call__(self):
        return self.ts


class ProxyCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_proxy_')
        cfg = getNew_security_cfg()
        cfg['protect_private'] = False                     # so the proxy entry itself is what protects
        cfg['trusted_proxies'] = {'web_bbs': [{'net': PROXY, 'note': 'nginx'}, PROXY2]}
        self.eng = SecurityEngine(cfg, self.dir, call_cfg_get=lambda: {}, call_cfg_set=lambda c: None,
                                  port_ids=lambda: [0], clock=Clock())

    def tearDown(self):
        self.eng.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def ip(self, peer, xff, service='web_bbs'):
        return client_ip(service, peer, xff, sec=self.eng)

    def test_no_trusted_peer_ignores_the_header(self):
        self.assertEqual(self.ip(CLIENT, FORGED), CLIENT)                          # client sets XFF itself
        self.assertEqual(self.ip(PROXY, CLIENT, service='web_sys'), PROXY)        # proxy of another service
        self.assertEqual(self.ip(PROXY, None), PROXY)
        self.assertEqual(client_ip('web_bbs', PROXY, CLIENT, sec=NullSecurity()), PROXY)

    def test_rightmost_entry_not_a_proxy(self):
        self.assertEqual(self.ip(PROXY, CLIENT), CLIENT)
        self.assertEqual(self.ip(PROXY, f'{FORGED}, {CLIENT}'), CLIENT)            # left part is forged
        self.assertEqual(self.ip(PROXY, f'{FORGED}, {CLIENT}, {PROXY2}'), CLIENT)  # chain of own proxies
        self.assertEqual(self.ip(PROXY, [FORGED, CLIENT]), CLIENT)                 # header given twice
        self.assertEqual(self.ip(PROXY, f'{CLIENT}:4711'), CLIENT)
        self.assertEqual(self.ip(PROXY, '[2001:db8::7]:80'), '2001:db8::7')
        self.assertEqual(self.ip(PROXY, '::ffff:203.0.113.7'), CLIENT)             # mapped IPv4 as IPv4

    def test_broken_or_only_proxies(self):
        self.assertEqual(self.ip(PROXY, f'{CLIENT}, unknown'), PROXY)              # broken right end: the peer
        self.assertEqual(self.ip(PROXY, f'{CLIENT}, junk, {PROXY2}'), PROXY2)
        self.assertEqual(self.ip(PROXY, PROXY2), PROXY2)
        self.assertEqual(self.ip(PROXY, ' , '), PROXY)

    def test_proxies_are_protected_and_never_banned(self):
        self.assertTrue(self.eng.is_protected(PROXY))
        self.assertTrue(self.eng.is_protected(PROXY2))
        self.assertFalse(self.eng.is_protected(CLIENT))
        self.assertTrue(self.eng.is_trusted_proxy('web_bbs', PROXY2))
        self.assertFalse(self.eng.is_trusted_proxy('web_bbs', CLIENT))
        self.assertTrue(self.eng.check_data('web_bbs', PROXY, b'SSH-2.0-x\r\n', 'http') is False)
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(PROXY))                           # reported, not banned

    def test_config(self):
        cfg = normalize_security_cfg({'trusted_proxies': {'web_bbs': ['198.51.100.0/24', 'bad', ''],
                                                          'web_sys': []}})
        self.assertEqual(cfg['trusted_proxies'], {'web_bbs': [{'net': '198.51.100.0/24', 'note': ''}]})
        self.assertEqual(getNew_security_cfg()['trusted_proxies'], {})
        errors = validate_security_cfg({'trusted_proxies': {'web_bbs': [{'net': 'bad'}]}})
        self.assertEqual([e[0] for e in errors], ['trusted_proxies.web_bbs[0]'])


    def test_r18_s2_proxy_networks_limited(self):
        cfg = normalize_security_cfg({'trusted_proxies': {'web_bbs': ['0.0.0.0/0', '198.51.0.0/15', '::/0',
                                                                      '2001:db8::/32', '198.51.0.0/16',
                                                                      '2001:db8::/48']}})
        self.assertEqual([e['net'] for e in cfg['trusted_proxies']['web_bbs']], ['198.51.0.0/16', '2001:db8::/48'])
        errors = validate_security_cfg({'trusted_proxies': {'web_bbs': ['0.0.0.0/0', '198.51.100.0/24',
                                                                        '2001:db8::/32']}})
        self.assertEqual([e[0] for e in errors], ['trusted_proxies.web_bbs[0]', 'trusted_proxies.web_bbs[2]'])
        self.assertIn('too wide', errors[0][1])
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.eng.apply_cfg(dict(self.eng.cfg, trusted_proxies={'web_bbs': ['198.51.0.0/16']}))
        self.assertIn('198.51.0.0/16 of web_bbs is wide', '\n'.join(logs.output))

    def test_r18_s3_broken_entry_is_logged_rarely(self):
        from core.security import proxy
        proxy._last_warn.clear()
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.assertEqual(self.ip(PROXY, f'{CLIENT}, unknown'), PROXY)
            self.assertEqual(self.ip(PROXY, 'junk'), PROXY)               # second one within LOG_EVERY: silent
        self.assertEqual(len(logs.output), 1)
        self.assertIn('must append', logs.output[0])


if __name__ == '__main__':
    unittest.main()
