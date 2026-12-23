""" CLEANUP>SECURITY-5: automatic bans reach the notification center (real engine, not a spec mock), and a DNS
outage keeps a DynDNS partner on the protection list. Addresses RFC 5737, host names invented (.invalid). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest
from unittest.mock import patch

from core.notify.hub import NotifyHub
from core.security.admin import SecurityAdmin
from tests.test_security_core import Clock, make_engine

IP_A = '203.0.113.7'
IP_B = '198.51.100.9'


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_act_')
        self.eng = make_engine(Clock(), self.dir)

    def tearDown(self):
        self.eng.store.close() if hasattr(self.eng.store, 'close') else None
        shutil.rmtree(self.dir, ignore_errors=True)


class TestActionCallback(EngineCase):
    def test_real_engine_offers_the_hook(self):
        self.assertTrue(callable(getattr(self.eng, 'add_action_callback', None)))

    def test_auto_ban_reaches_the_callback(self):
        got = []
        self.eng.add_action_callback(got.append)
        self.eng.report('tnc_emu', IP_B, 'protocol_probe', port_id=1, proto='http')
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(IP_B))
        bans = [r for r in got if r['action'] == 'ban']
        self.assertEqual(len(bans), 1)
        self.assertEqual(bans[0]['source'], 'auto')
        self.assertEqual(bans[0]['key'], IP_B)

    def test_manual_ban_is_reported_as_manual(self):
        got = []
        self.eng.add_action_callback(got.append)
        self.eng.ban(IP_A, 100)
        self.assertTrue(got)
        self.assertNotEqual(got[-1].get('source'), 'auto')

    def test_failing_callback_never_stops_the_ban(self):
        def boom(rec):
            raise RuntimeError('notify down')
        got = []
        self.eng.add_action_callback(boom)
        self.eng.add_action_callback(got.append)
        with patch('core.security.engine.log_throttled') as log:
            self.eng.report('tnc_emu', IP_B, 'protocol_probe', port_id=1, proto='http')
            self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(IP_B))
        self.assertEqual([r['action'] for r in got if r['action'] == 'ban'], ['ban'])
        self.assertTrue(log.called)

    def test_hub_gets_the_auto_ban(self):
        hub = NotifyHub.__new__(NotifyHub)
        published = []
        hub.publish = lambda *a, **k: published.append((a, k))
        hub._lang = lambda: 'en'
        self.eng.add_action_callback(hub.on_security_action)
        self.eng.report('tnc_emu', IP_B, 'protocol_probe', port_id=1, proto='http')
        self.eng.pump()
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0][0][0], 'security')
        self.assertNotIn(IP_B, published[0][1]['detail_ext'])      # external detail: masked host


class TestPartnerDnsOutage(EngineCase):
    HOST = 'md1abc.example.invalid'

    def admin(self, answers):
        answers = list(answers)
        return SecurityAdmin(self.eng, partner_sources=lambda: [(self.HOST, 'link MD1ABC')],
                             resolver=lambda host: answers.pop(0))

    def test_outage_keeps_last_address(self):
        admin = self.admin([IP_A, '', ''])
        admin._refresh()
        self.assertEqual([e['net'] for e in admin.partners], [IP_A])
        with patch('core.security.admin.log_throttled') as log:
            admin._refresh()
            admin._refresh()
        self.assertEqual([e['net'] for e in admin.partners], [IP_A])
        self.assertTrue(self.eng.is_protected(IP_A))
        text = log.call_args[0][3]
        self.assertNotIn(self.HOST, text)                       # host only masked in the log

    def test_resolver_error_keeps_last_address(self):
        answers = [IP_A]
        admin = SecurityAdmin(self.eng, partner_sources=lambda: [(self.HOST, 'link MD1ABC')],
                              resolver=lambda host: answers.pop(0))     # 2nd call: IndexError
        admin._refresh()
        with patch('core.security.admin.log_throttled'):
            admin._refresh()
        self.assertTrue(self.eng.is_protected(IP_A))

    def test_new_address_replaces_old(self):
        admin = self.admin([IP_A, IP_B])
        admin._refresh()
        admin._refresh()
        self.assertEqual([e['net'] for e in admin.partners], [IP_B])

    def test_removed_partner_is_forgotten(self):
        admin = self.admin([IP_A])
        admin._refresh()
        admin._partner_sources = lambda: []
        admin._refresh()
        self.assertEqual(admin.partners, [])
        self.assertEqual(admin._last_ip, {})

    def test_never_resolved_stays_out(self):
        admin = self.admin([''])
        with patch('core.security.admin.log_throttled') as log:
            admin._refresh()
        self.assertEqual(admin.partners, [])
        log.assert_not_called()


if __name__ == '__main__':
    unittest.main()
