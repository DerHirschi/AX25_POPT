"""
R57 (KOORDINATION>SECURITY-131, spec doc/protokolle/bbs_pop3.md 6.13): the mail servers of the BBS in the security
system - pop3 (nntp/smtp prepared keys) in KNOWN_SERVICES, an own line group 'mail', login_fail bans after
3 failures per hour, ONE login brake per call for all mail servers (one mail password), the brake per address
stays per service, the hint texts and the one-click fix mail_key_mode (only the configured key file).
IPs from RFC 5737, calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import shutil
import tempfile
import unittest
from unittest import mock

from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security import lines, setup_check
from core.security.admin import SecurityAdmin
from core.security.config import getNew_security_cfg
from core.security.login_guard import IPLoginGuard, LoginGuard
from core.security.rules import KNOWN_SERVICES, MAIL_GROUP, MAIL_SERVICES, TCP_SERVICES, build_rules
from tests.test_security_core import Clock, make_engine

IP_A = '203.0.113.57'
IP_B = '198.51.100.57'
CALL = 'MD1XYZ'


class TestKeys(unittest.TestCase):
    def test_services_known_and_tcp(self):
        self.assertEqual(MAIL_SERVICES, ('pop3', 'nntp', 'smtp'))
        self.assertEqual(MAIL_GROUP, 'mail')
        for svc in MAIL_SERVICES:
            self.assertIn(svc, KNOWN_SERVICES)
            self.assertIn(svc, TCP_SERVICES)
            self.assertIn(f'sec_svc_{svc}', STR_TABLE_SECURITY)
            self.assertEqual(len(STR_TABLE_SECURITY[f'sec_svc_{svc}']), 11)

    def test_login_fail_bans_after_3_per_hour(self):
        rules = build_rules(getNew_security_cfg()['rules'])
        for svc in MAIL_SERVICES:
            at = rules['login_fail'].at(svc)
            self.assertEqual((at.mode, at.count, at.window), ('ban', 3, 3600.0), svc)

    def test_line_events(self):
        for svc in MAIL_SERVICES:
            self.assertIn('login_fail', lines.SERVICE_EVENTS[svc])
            self.assertIn('decode_error', lines.SERVICE_EVENTS[svc])
            self.assertIn('protocol_probe', lines.SERVICE_EVENTS[svc])


class TestSharedBrake(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def test_one_count_per_call_for_all_mail_servers(self):
        guard = LoginGuard(clock=self.clock)
        for svc in ('pop3', 'nntp', 'smtp', 'pop3', 'nntp'):
            guard.fail(svc, CALL)                              # 5 failures spread over three servers
        self.assertEqual(guard.wait('mail', CALL), 30.0)
        for svc in MAIL_SERVICES:
            self.assertEqual(guard.wait(svc, CALL), 30.0, svc)
        self.assertEqual(guard.wait('telnet', CALL), 0.0)      # other services keep their own count
        self.assertEqual(guard.wait('pop3', 'MD2XYZ'), 0.0)
        self.assertEqual([w['service'] for w in guard.waiting()], ['mail'])

    def test_ssid_and_ok(self):
        guard = LoginGuard(clock=self.clock)
        for _ in range(5):
            guard.fail('pop3', CALL + '-5')
        self.assertGreater(guard.wait('smtp', CALL), 0)
        self.assertTrue(guard.ok('nntp', CALL))                # a valid login at one server frees the call
        self.assertEqual(guard.wait('pop3', CALL), 0.0)

    def test_per_address_stays_per_service(self):
        guard = IPLoginGuard(clock=self.clock)
        for _ in range(10):
            guard.fail('pop3', IP_A)
        self.assertGreater(guard.wait('pop3', IP_A), 0)
        self.assertEqual(guard.wait('nntp', IP_A), 0.0)
        self.assertEqual(guard.wait('mail', IP_A), 0.0)


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        self.admin = SecurityAdmin(self.eng)

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)


class TestEngine(EngineCase):
    def test_reports_feed_the_shared_brake(self):
        for n in range(5):
            self.eng.report('pop3', IP_B if n % 2 else IP_A, 'login_fail', call=CALL, attempt=n + 1,
                            reason='password')
        self.assertEqual(self.eng.login_wait('mail', CALL), 30.0)
        self.assertEqual(self.eng.login_wait('nntp', CALL), 30.0)
        self.assertEqual(self.eng.login_wait_ip('nntp', IP_A), 0.0)
        self.eng.report('pop3', IP_A, 'login_ok', call=CALL)
        self.assertEqual(self.eng.login_wait('mail', CALL), 0.0)

    def test_three_failures_ban_once(self):
        for n in range(3):
            self.eng.report('pop3', IP_A, 'login_fail', call=f'MD{n + 1}XYZ', attempt=1, reason='unknown')
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(IP_A))
        self.assertFalse(self.eng.bans.is_banned(IP_B))

    def test_two_failures_do_not_ban(self):
        for n in range(2):
            self.eng.report('pop3', IP_A, 'login_fail', call=CALL, attempt=n + 1, reason='password')
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_A))

    def test_unlock_by_sysop_frees_all_mail_servers(self):
        for _ in range(6):
            self.eng.report('smtp', '', 'login_fail', call=CALL)
        self.assertGreater(self.eng.login_wait('pop3', CALL), 0)
        self.assertTrue(self.admin.login_unlock('pop3', CALL, source='GUI'))
        self.assertEqual(self.eng.login_wait('mail', CALL), 0.0)


class TestLines(EngineCase):
    def _snap(self):
        self.eng.publish_snapshot()
        return self.eng.snapshot_data
    def test_registered_server_is_a_mail_line(self):
        self.eng.register_service('pop3', proto='tcp', port_id=-1, local=('127.0.0.1', 10094))
        self.eng.register_service('telnet', proto='tcp', port_id=3, local=('0.0.0.0', 10093))
        rows = lines.line_rows(self._snap(), self.eng.cfg)
        by = {(r['service'], r['port_id']): r for r in rows}
        self.assertEqual(by[('pop3', -1)]['group'], 'mail')
        self.assertEqual(by[('telnet', 3)]['group'], 'transport')
        rules = [tuple(r) for r in by[('pop3', -1)]['rules']]
        self.assertIn(('login_fail', 'ban'), rules)
        self.assertEqual(lines.line_level('pop3', rules, self.eng.cfg, 0)[:2], ('full', 'sec_line_bans'))
        self.assertNotIn(('nntp', -1), by)                         # prepared key, no server: no line
        self.assertNotIn(('smtp', -1), by)
        self.assertIn('mail', lines.GROUPS)

    def test_sentence_names_the_server(self):
        from gui.security import model
        self.eng.register_service('pop3', proto='tcp', port_id=-1, local=('127.0.0.1', 10094))
        row = next(r for r in lines.line_rows(self._snap(), self.eng.cfg) if r['service'] == 'pop3')
        text = model.line_sentence(row, s=lambda k: STR_TABLE_SECURITY[k][1])
        self.assertTrue(text.startswith('POP3 server: '), text)


class TestHints(unittest.TestCase):
    ARGS = {'mail_plain': {'service': 'pop3', 'addr': '192.0.2.10'},
            'mail_open': {'service': 'pop3', 'port': 10094},
            'mail_key_mode': {'service': 'pop3', 'path': '/x/key.pem', 'mode': '0o644'},
            'mail_no_rule': {'service': 'pop3'},
            'mail_unlimited': {'service': 'pop3'}}

    def test_texts_in_all_languages_and_format(self):
        from gui.security import model
        self.assertEqual(setup_check.MAIL_HINTS, tuple(self.ARGS))
        for check, args in self.ARGS.items():
            texts = STR_TABLE_SECURITY[f'sec_hint_{check}']
            self.assertEqual(len(texts), 11, check)
            for text in texts:
                text.format(**args)                                # every language takes the same names
            got = model.notice_text(setup_check.hint(check, 'pop3', 'x', **args),
                                    s=lambda k: STR_TABLE_SECURITY[k][1])
            self.assertIn('pop3', got)

    def test_fixable_in_core_and_window(self):
        from gui.security import model
        self.assertIn('mail_key_mode', setup_check.FIXABLE)
        self.assertEqual(set(model.FIXABLE_HINTS), set(setup_check.FIXABLE))
        self.assertEqual(len(STR_TABLE_SECURITY['sec_fix_confirm_mail_key_mode']), 11)


class TestFixKeyMode(EngineCase):
    def setUp(self):
        super().setUp()
        self.key = os.path.join(self.dir, 'pop3_key.pem')
        with open(self.key, 'w') as f:
            f.write('not a real key')
        os.chmod(self.key, 0o644)
        self.audits = []
        self.admin._audit = lambda action, who, **detail: self.audits.append((action, who, detail))

    def _cfg(self, servers):
        cfg = mock.Mock()
        cfg.get_CFG_by_key.side_effect = lambda key: servers if key == setup_check.MAIL_CFG_KEY else None
        return mock.patch('cfg.popt_config.POPT_CFG', cfg)

    def mode(self, path):
        return os.stat(path).st_mode & 0o777

    def test_fixes_the_configured_key(self):
        with self._cfg({'pop3': {'tls_key': self.key}}):
            self.assertTrue(self.admin.fix_hint('mail_key_mode', who='GUI', obj='pop3'))
        self.assertEqual(self.mode(self.key), 0o600)
        self.assertEqual(self.audits[0][0], 'sec_fix_mail_key_mode')
        self.assertEqual(self.audits[0][2]['svc'], 'pop3')

    def test_obj_is_never_a_path(self):
        other = os.path.join(self.dir, 'other')
        with open(other, 'w') as f:
            f.write('x')
        os.chmod(other, 0o644)
        with self._cfg({'pop3': {'tls_key': self.key}}):
            for obj in (other, '', 'telnet', 'mail', '../pop3', 'POP3'):
                self.assertFalse(self.admin.fix_hint('mail_key_mode', who='GUI', obj=obj), obj)
        self.assertEqual(self.mode(other), 0o644)
        self.assertEqual(self.mode(self.key), 0o644)
        self.assertEqual(self.audits, [])

    def test_link_dir_missing_and_bad_config_refused(self):
        link = os.path.join(self.dir, 'link.pem')
        os.symlink(self.key, link)
        for servers in ({'pop3': {'tls_key': link}}, {'pop3': {'tls_key': self.dir}},
                        {'pop3': {'tls_key': self.key + '.missing'}}, {'pop3': {'tls_key': ''}},
                        {'pop3': {'tls_key': 7}}, {'pop3': 'x'}, {}, None, ['pop3']):
            with self.subTest(servers=servers), self._cfg(servers):
                self.assertFalse(setup_check.fix(self.eng, self.admin, 'mail_key_mode', 'GUI', 'pop3'))
        self.assertEqual(self.mode(self.key), 0o644)            # not through the link either
        self.assertEqual(self.audits, [])

    def test_foreign_owner_refused(self):
        with self._cfg({'pop3': {'tls_key': self.key}}), mock.patch('os.getuid', return_value=os.getuid() + 1):
            self.assertFalse(setup_check.fix(self.eng, self.admin, 'mail_key_mode', 'GUI', 'pop3'))
        self.assertEqual(self.mode(self.key), 0o644)

    def test_chmod_error_is_no_fix(self):
        with self._cfg({'pop3': {'tls_key': self.key}}), mock.patch('os.chmod', side_effect=OSError('ro')):
            self.assertFalse(setup_check.fix(self.eng, self.admin, 'mail_key_mode', 'GUI', 'pop3'))
        self.assertEqual(self.audits, [])

    def test_old_kinds_unchanged(self):
        with mock.patch('cfg.log_helpers.HOST_KEY_FILE', self.key):
            self.assertTrue(self.admin.fix_hint('host_key', who='GUI'))
        self.assertEqual(self.mode(self.key), 0o600)
        self.assertFalse(self.admin.fix_hint('nothing', who='GUI', obj='pop3'))


class TestWindowPassesObj(unittest.TestCase):
    def test_fix_notice_sends_the_object_of_the_key(self):
        from gui.security import tab_lists
        win = mock.Mock()
        ntc = {'area': 'setup', 'kind': 'mail_key_mode', 'state': 'open', 'key': 'setup|mail_key_mode|pop3'}
        with mock.patch.object(tab_lists.messagebox, 'askyesno', return_value=True):
            self.assertTrue(tab_lists.fix_notice(win, ntc, None))
        args, kwargs = win.do.call_args             # R63 C: the command security.fix_hint
        self.assertEqual(args[0], 'security.fix_hint')
        self.assertEqual(kwargs['kind'], 'mail_key_mode')
        self.assertEqual(kwargs['obj'], 'pop3')
        ntc = {'area': 'setup', 'kind': 'host_key', 'state': 'open', 'key': 'setup|host_key|'}
        with mock.patch.object(tab_lists.messagebox, 'askyesno', return_value=True):
            tab_lists.fix_notice(win, ntc, None)
        self.assertEqual(win.do.call_args[1]['obj'], '')


if __name__ == '__main__':
    unittest.main()
