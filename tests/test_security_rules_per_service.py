"""
A3: rule values per service (cfg['rules'][rule_id]['per_service']). Defaults of user N47: login_fail on
web_sys bans after 3 fails per hour, web_bbs warns after 10 in 15 min; http_abuse on web_sys 10 / 60 s;
flood counts web requests against a lower rate. IPs from RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import shutil
import tempfile
import unittest

from core.security import cli_view
from core.security.admin import SecurityAdmin
from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg
from core.security.rules import RULE_DEFS, build_rules
from gui.security import model
from tests.test_security_core import Clock, make_engine

IP_A = '203.0.113.21'
IP_B = '198.51.100.22'


def s(key):
    return key


class TestDefaults(unittest.TestCase):
    def test_user_n47_defaults(self):
        rules = build_rules(getNew_security_cfg()['rules'])
        web_sys = rules['login_fail'].at('web_sys')
        self.assertEqual((web_sys.mode, web_sys.count, web_sys.window), ('ban', 3, 3600.0))
        web_bbs = rules['login_fail'].at('web_bbs')
        self.assertEqual((web_bbs.mode, web_bbs.count, web_bbs.window), ('warn', 10, 900.0))
        self.assertIs(rules['login_fail'].at('telnet'), rules['login_fail'])     # no own values
        prp = rules['login_fail'].at('prp')
        self.assertEqual((prp.mode, prp.count, prp.window), ('ban', 3, 3600.0))
        abuse = rules['http_abuse'].at('web_sys')
        self.assertEqual((abuse.mode, abuse.count, abuse.window), ('warn', 10, 60.0))   # F1: warn only
        self.assertEqual(rules['http_abuse'].at('web_bbs').count, 30)
        self.assertEqual((rules['flood'].at('web_bbs').pps, rules['flood'].at('web_bbs').pps_window), (2, 60))
        self.assertEqual(rules['flood'].at('web_bbs').mode, 'warn')               # from the rule

    def test_old_config_gets_the_defaults(self):
        old = getNew_security_cfg()
        for ent in old['rules'].values():
            ent.pop('per_service')
        new = normalize_security_cfg(old)
        self.assertEqual(new['rules']['login_fail']['per_service']['web_sys']['mode'], 'ban')

    def test_stored_values_replace_the_defaults(self):
        cfg = getNew_security_cfg()
        cfg['rules']['login_fail']['per_service'] = {'web_bbs': {'count': 12}}      # web_sys deleted
        new = normalize_security_cfg(cfg)
        self.assertEqual(new['rules']['login_fail']['per_service'], {'web_bbs': {'count': 12}})
        rules = build_rules(new['rules'])
        self.assertIs(rules['login_fail'].at('web_sys'), rules['login_fail'])

    def test_normalize_clamps_and_drops(self):
        cfg = getNew_security_cfg()
        cfg['rules']['login_fail']['per_service'] = {
            'telnet': {'count': 0, 'window': 'x', 'pps': 3, 'mode': 'kill', 'junk': 1},
            'x' * 40: {'count': 4}, '': {'count': 4}, 'prp': 'no dict'}
        per = normalize_security_cfg(cfg)['rules']['login_fail']['per_service']
        self.assertEqual(per['telnet'], {'count': 1})            # clamped; pps is no parameter of login_fail
        self.assertEqual(per['x' * 32], {'count': 4})            # name cut
        self.assertEqual(sorted(per), ['telnet', 'x' * 32])

    def test_validate(self):
        cfg = getNew_security_cfg()
        self.assertEqual(validate_security_cfg(cfg), [])
        cfg['rules']['login_fail']['per_service'] = {'telnet': {'count': 0, 'pps': 3, 'mode': 'kill'}}
        paths = sorted(path for path, _msg in validate_security_cfg(cfg))
        self.assertEqual(paths, ['rules.login_fail.per_service.telnet.count',
                                 'rules.login_fail.per_service.telnet.mode',
                                 'rules.login_fail.per_service.telnet.pps'])
        cfg['rules']['flood']['per_service'] = 'x'
        self.assertIn(('rules.flood.per_service', 'no dict'), validate_security_cfg(cfg))


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)

    def tearDown(self):
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def fails(self, service, ip, num):
        for _ in range(num):
            self.eng.report(service, ip, 'login_fail', call='MD1ABC')
            self.clock.add(1)
        self.eng.pump()

    def test_web_sys_bans_after_three(self):
        self.fails('web_sys', IP_A, 2)
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.fails('web_sys', IP_A, 1)
        ban = self.eng.bans.get(IP_A)
        self.assertEqual((ban['rule'], ban['service']), ('login_fail', 'web_sys'))
        self.assertIn('3x login_fail in 3600 s (web_sys)', ban['reason'])

    def test_other_services_keep_the_rule(self):
        self.fails('telnet', IP_B, 3)
        self.fails('web_bbs', IP_B, 9)
        self.assertFalse(self.eng.bans.is_banned(IP_B))
        self.assertEqual(list(self.eng._alerts), [])
        self.fails('web_bbs', IP_B, 1)                                     # 10 on web_bbs: warn
        self.assertEqual([(a['rule'], a['service'], a['mode']) for a in self.eng._alerts],
                         [('login_fail', 'web_bbs', 'warn')])
        self.assertFalse(self.eng.bans.is_banned(IP_B))

    def test_service_window_is_its_own(self):
        cfg = self.eng.cfg
        cfg['rules']['axip_garbage']['per_service'] = {'axip': {'count': 3, 'mode': 'ban'}}
        self.eng.apply_cfg(cfg)
        for _ in range(3):
            self.eng.report('axip', IP_A, 'crc_error', port_id=3)
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(IP_A))

    def test_protocol_probe_mode_per_service(self):
        cfg = self.eng.cfg
        cfg['rules']['protocol_probe']['per_service'] = {'tnc_emu': {'mode': 'warn'}}
        self.eng.apply_cfg(cfg)
        self.assertTrue(self.eng.check_data('tnc_emu', IP_A, b'SSH-2.0-x\r\n'))     # warn: session goes on
        self.assertFalse(self.eng.check_data('telnet', IP_B, b'SSH-2.0-x\r\n'))     # rule: ban
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_A))

    def test_flood_limit_per_service(self):
        for _ in range(62):                         # 3 requests a second: above web_bbs (2/s over 60 s)
            for _ in range(3):
                self.eng.count('web_bbs', IP_A, rx=300, packets=1)
                self.eng.count('axip', IP_B, rx=300, packets=1)      # far below axip (50/s)
            self.clock.add(1)
            self.eng.tick()
        self.eng.pump()
        self.assertEqual([(a['rule'], a['ip'], a['service']) for a in self.eng._alerts],
                         [('flood', IP_A, 'web_bbs')])
        self.assertIn('2/s over 60 s', self.eng._alerts[0]['reason'])

    def test_r18_s1_axip_partner_opening_the_bbs_page(self):
        # review R18 S1: 3 AXIP frames a second plus one web request - the web limit (2/s) must only see
        # the web requests, the AXIP frames are judged against the rule (50/s)
        cfg = self.eng.cfg
        cfg['rules']['flood']['mode'] = 'ban'
        self.eng.apply_cfg(cfg)
        self.eng.count('web_bbs', IP_A, rx=400, packets=1)
        for _ in range(62):
            for _ in range(3):
                self.eng.count('axip', IP_A, rx=60, port_id=3)
            self.clock.add(1)
            self.eng.tick()
        self.eng.pump()
        self.assertFalse(self.eng.bans.is_banned(IP_A))
        self.assertEqual(list(self.eng._alerts), [])

    def test_flood_sum_of_services_without_own_limit(self):
        cfg = self.eng.cfg
        cfg['rules']['flood']['pps'] = 5
        self.eng.apply_cfg(cfg)
        for _ in range(12):                         # 3/s axip + 3/s telnet = 6/s over the rule (5/s over 10 s)
            for _ in range(3):
                self.eng.count('axip', IP_B, rx=60, port_id=3)
                self.eng.count('telnet', IP_B, rx=60)
            self.clock.add(1)
            self.eng.tick()
        self.eng.pump()
        self.assertEqual([(a['rule'], a['ip']) for a in self.eng._alerts], [('flood', IP_B)])
        self.assertIn(self.eng._alerts[0]['service'], ('axip', 'telnet'))
        self.assertEqual(self.eng.traffic.rate(IP_B, 1), 6.0)

    def test_admin_set_and_drop(self):
        admin = SecurityAdmin(self.eng)
        self.assertEqual(admin.set_rule('login_fail', count=4, service='telnet', save=False), [])
        self.assertEqual(self.eng.cfg['rules']['login_fail']['per_service']['telnet'], {'count': 4})
        self.assertEqual(self.eng.rules['login_fail'].at('telnet').count, 4)
        self.assertEqual(admin.set_rule('login_fail', pps=3, service='telnet', save=False)[0][1],
                         'not a parameter of this rule')
        self.assertTrue(admin.drop_rule_service('login_fail', 'telnet', save=False))
        self.assertFalse(admin.drop_rule_service('login_fail', 'telnet', save=False))
        self.assertIs(self.eng.rules['login_fail'].at('telnet'), self.eng.rules['login_fail'])


class TestViews(unittest.TestCase):
    def test_cli_rules(self):
        text = cli_view.show_rules(getNew_security_cfg())
        self.assertIn('login_fail', text)
        self.assertRegex(text, r'web_sys\s+ban\s+3 in 3600 s')
        self.assertRegex(text, r'web_bbs\s+warn\s+2/s over 60 s')

    def test_gui_rows(self):
        cfg = getNew_security_cfg()
        rows = model.rule_rows(cfg, s)
        iids = [iid for iid, _v, _t in rows]
        idx = iids.index('login_fail')
        self.assertEqual(iids[idx + 1:idx + 8], ['login_fail@gui', 'login_fail@nntp', 'login_fail@pop3',
                                                 'login_fail@prp', 'login_fail@smtp', 'login_fail@web_bbs',
                                                 'login_fail@web_sys'])
        # R57: + pop3, nntp, smtp (spec bbs_pop3 6.3); R66 S3.1: + gui in login_fail and http_abuse
        self.assertEqual(len(iids), len(RULE_DEFS) + 11)
        values = dict((iid, v) for iid, v, _t in rows)
        self.assertTrue(values['login_fail@web_sys'][1].endswith('sec_mode_ban'))
        self.assertEqual(dict(model.rules_of_service('web_sys', cfg))['login_fail'], 'ban')
        self.assertEqual(dict(model.rules_of_service('telnet', cfg))['login_fail'], 'warn')

    def test_gui_stores_only_differences(self):
        ent = {'mode': 'warn', 'count': 5, 'window': 600}
        model.set_rule_service_values(ent, 'telnet', {'mode': 'warn', 'count': 3, 'window': 600})
        self.assertEqual(ent['per_service'], {'telnet': {'count': 3}})


if __name__ == '__main__':
    unittest.main()
