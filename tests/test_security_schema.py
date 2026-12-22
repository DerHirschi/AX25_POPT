import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import shutil
import tempfile
import unittest

from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine, MAX_SVC_KEYS
from gui.security import model

# documentation networks only (RFC 5737)
IP_A = '203.0.113.7'
IP_B = '198.51.100.9'
NOW = 1_800_000_000.0


class Clock:
    def __init__(self, ts):
        self.ts = ts

    def __call__(self):
        return self.ts


def make_engine(path, clock):
    calls = {}
    eng = SecurityEngine(getNew_security_cfg(), path, call_cfg_get=lambda: calls,
                         call_cfg_set=lambda c: (calls.clear(), calls.update(c)), port_ids=lambda: [0, 1],
                         clock=clock)
    eng.protect.replace([])
    eng._running = True
    return eng


def by_key(lines):
    return {(ln['service'], ln['port_id']): ln for ln in lines}


class SchemaCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_schema_')
        self.clock = Clock(NOW)
        self.eng = make_engine(self.dir, self.clock)
        self.eng.register_service('axip', proto='udp', port_id=3, local=('0.0.0.0', 10093))
        self.eng.register_service('telnet', proto='tcp', port_id=-1, local=('0.0.0.0', 10094))
        self.cfg = getNew_security_cfg()

    def tearDown(self):
        self.eng.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def snap(self):
        self.eng.pump()
        self.eng.tick()
        return self.eng.publish_snapshot()

    def lines(self, snap=None, cfg=None):
        return by_key(model.line_states(snap if snap is not None else self.snap(), cfg or self.cfg,
                                        now=self.clock.ts, s=lambda k: k))


class TestPerService(SchemaCase):
    def test_counts_alerts_bans_and_hour_window(self):
        for _ in range(20):                         # axip_garbage: 20 in 60 s -> alert (warn by default)
            self.eng.report('axip', IP_A, 'crc_error', 3)
        self.eng.report('telnet', IP_B, 'tcp_connect')
        self.eng.ban(IP_B, service='telnet')
        per = self.snap()['status']['per_service']
        self.assertEqual(per['lines'][('axip', 3)]['events_1h'], 20)
        self.assertEqual(per['lines'][('axip', 3)]['alerts_1h'], 1)
        self.assertEqual(per['lines'][('axip', 3)]['last'], NOW)
        self.assertEqual(per['lines'][('telnet', -1)]['events_1h'], 1)
        self.assertEqual(per['bans'], {'telnet': 1})
        self.clock.ts += 3700                       # older than one hour: counts drop out, 'last' stays
        per = self.snap()['status']['per_service']
        self.assertEqual(per['lines'][('axip', 3)]['events_1h'], 0)
        self.assertEqual(per['lines'][('axip', 3)]['alerts_1h'], 0)
        self.assertEqual(per['lines'][('axip', 3)]['last'], NOW)

    def test_number_of_keys_is_limited(self):
        for i in range(MAX_SVC_KEYS + 50):
            self.eng.report(f'svc{i}', IP_A, 'tcp_connect')
        self.assertEqual(len(self.snap()['status']['per_service']['lines']), MAX_SVC_KEYS)


class TestLineStates(SchemaCase):
    def test_default_config_warns_only(self):
        lines = self.lines()
        # protocol_probe bans on every service by default, but does not make a line full
        self.assertEqual(lines[('axip', 3)]['level'], 'half')
        self.assertEqual(lines[('telnet', -1)]['level'], 'half')
        self.assertEqual(lines[('axip', 3)]['group'], 'transport')
        self.assertEqual(lines[('axip', 3)]['proto'], 'udp')
        self.assertEqual(lines[('axip', 3)]['local'], '0.0.0.0:10093')
        self.assertIn(('axip_garbage', 'warn'), lines[('axip', 3)]['rules'])
        self.assertNotIn('login_fail', [r for r, _m in lines[('axip', 3)]['rules']])
        self.assertEqual(lines[('ax25', -1)]['level'], 'half')
        self.assertEqual({lines[(s, -1)]['group'] for s in model.LOGIN_SERVICES}, {'login'})
        for svc in model.UNWATCHED_CLIENTS:
            self.assertEqual((lines[(svc, -1)]['level'], lines[(svc, -1)]['group']), ('empty', 'unwatched'))
            self.assertEqual(lines[(svc, -1)]['sentence'], f'sec_svc_{svc}: sec_line_unwatched.')
        for line in lines.values():
            self.assertEqual(line['alarm'], 'calm')
            self.assertTrue(line['sentence'].endswith('.'))

    def test_ban_rule_whitelist_calls_make_full(self):
        self.cfg['rules']['axip_garbage']['mode'] = 'ban'
        self.cfg['whitelist']['telnet'] = {'enabled': True, 'nets': []}
        self.eng.block_call('MD1ABC')
        lines = self.lines()
        self.assertEqual(lines[('axip', 3)]['level'], 'full')
        self.assertTrue(lines[('axip', 3)]['sentence'].startswith('AXIP sec_port_n: sec_line_bans'))
        self.assertEqual((lines[('telnet', -1)]['level'], lines[('telnet', -1)]['whitelist']), ('full', True))
        self.assertEqual(lines[('ax25', -1)]['level'], 'full')

    def test_rules_off_and_system_off_or_down(self):
        for rule in self.cfg['rules'].values():
            rule['mode'] = 'off'
        self.assertEqual(self.lines()[('axip', 3)]['level'], 'empty')
        snap = self.snap()
        snap['status']['enabled'] = False
        self.assertEqual({ln['level'] for ln in self.lines(snap).values()}, {'empty'})
        snap['status']['running'] = False
        self.assertIn('sec_line_down', self.lines(snap)[('axip', 3)]['sentence'])
        self.assertEqual({ln['level'] for ln in self.lines({}).values()}, {'empty'})

    def test_alarm_alert_and_busy(self):
        for _ in range(20):
            self.eng.report('axip', IP_A, 'crc_error', 3)
        for _ in range(model.BUSY_EVENTS_HOUR + 1):          # many events, but no rule hit (login_ok)
            self.eng.report('telnet', IP_B, 'login_ok')
        for _ in range(3):
            self.eng.report('sys_login', IP_B, 'login_fail', 1)
            self.eng.report('sys_login', IP_B, 'login_fail', 2)
        lines = self.lines()
        self.assertEqual((lines[('axip', 3)]['alarm'], lines[('axip', 3)]['alerts_1h']), ('alert', 1))
        self.assertEqual(lines[('telnet', -1)]['alarm'], 'busy')
        # login lines sum all ports of the service
        self.assertEqual(lines[('sys_login', -1)]['events_1h'], 6)
        self.assertNotIn(('sys_login', 1), lines)

    def test_unregistered_reporter_gets_a_line(self):
        self.eng.report('tnc_emu', IP_A, 'tcp_connect', 2)
        self.assertEqual(self.lines()[('tnc_emu', 2)]['events_1h'], 1)

    def test_registered_mcast_line_without_events(self):
        # AXIP port with multicast registers ('mcast', -1); its reports (port -1) land on the same line
        self.eng.register_service('mcast', proto='udp', port_id=-1, local=('0.0.0.0', 10093))
        line = self.lines()[('mcast', -1)]
        self.assertEqual((line['group'], line['events_1h']), ('transport', 0))
        self.assertNotEqual(line['level'], 'empty')
        self.eng.report('mcast', IP_A, 'mcast_new_member', call='MD2XYZ')
        lines = self.lines()
        self.assertEqual([k for k in lines if k[0] == 'mcast'], [('mcast', -1)])
        self.assertEqual(lines[('mcast', -1)]['events_1h'], 1)

    def test_a1_web_and_bbs_services(self):
        # A1 (KOORDINATION>SECURITY-33): web listeners are transport lines with a name, bbs_login a login line
        from core.security.rules import KNOWN_SERVICES, TCP_SERVICES
        from cfg.string_tab_security import STR_TABLE_SECURITY
        for svc in ('web_bbs', 'web_sys', 'bbs_login', 'meshtastic'):
            self.assertIn(svc, KNOWN_SERVICES)
            self.assertEqual(len(STR_TABLE_SECURITY[f'sec_svc_{svc}']), 11)
        self.assertIn('web_bbs', TCP_SERVICES)
        self.assertIn('web_sys', model.WHITELIST_SERVICES)
        self.eng.register_service('web_bbs', proto='tcp', port_id=-1, local=('127.0.0.1', 10095))
        self.eng.report('bbs_login', '', 'login_fail', 0, call='MD3ABC')
        lines = self.lines()
        web = lines[('web_bbs', -1)]
        self.assertEqual((web['group'], web['events_1h']), ('transport', 0))
        self.assertTrue(web['sentence'].startswith('sec_svc_web_bbs:'))        # named, not 'WEB_BBS'
        self.assertNotEqual(web['level'], 'empty')
        self.assertEqual((lines[('bbs_login', -1)]['group'], lines[('bbs_login', -1)]['events_1h']), ('login', 1))
        self.assertTrue(lines[('axip', 3)]['sentence'].startswith('AXIP'))      # services without text unchanged

    def test_fallback_without_per_service(self):
        for _ in range(20):
            self.eng.report('axip', IP_A, 'crc_error', 3)
        snap = self.snap()
        del snap['status']['per_service']
        line = self.lines(snap)[('axip', 3)]
        self.assertEqual((line['events_1h'], line['alerts_1h'], line['alarm']), (20, 1, 'alert'))

    def test_system_state_is_overview_sentence(self):
        snap = self.snap()
        self.assertEqual(model.system_state(snap, NOW, s=lambda k: k), model.state_sentence(snap, NOW, s=lambda k: k))

    def test_tnc_emu_client_is_unwatched(self):
        line = self.lines()[('tnc_emu_cl', -1)]
        self.assertEqual((line['group'], line['level'], line['rules']), ('unwatched', 'empty', []))
        self.assertTrue(line['sentence'].startswith('sec_svc_tnc_emu_cl: sec_line_unwatched'))

    def test_strings_exist_in_all_languages(self):
        from cfg.string_tab_security import STR_TABLE_SECURITY
        keys = [k for k in STR_TABLE_SECURITY if k.startswith(('sec_line_', 'sec_svc_'))]
        for svc in model.LOGIN_SERVICES + model.UNWATCHED_CLIENTS + (model.RADIO_SERVICE,):
            self.assertIn(f'sec_svc_{svc}', keys)
        for key in keys:
            self.assertEqual(len(STR_TABLE_SECURITY[key]), 11, key)
            n = STR_TABLE_SECURITY[key][0].count('{}')
            for text in STR_TABLE_SECURITY[key]:
                self.assertEqual(text.count('{}'), n, (key, text))



class TestPrpUiBadTag(SchemaCase):
    """ DEV-PRP PRIO 76: report('axip', ip, 'prp_ui_bad_tag') - recorded in group 'login', no rule, no ban """
    def test_recorded_without_rule(self):
        from core.security.rules import EVENT_KINDS
        from core.security.stats import group_of
        self.assertIn('prp_ui_bad_tag', EVENT_KINDS)
        self.assertEqual(group_of('prp_ui_bad_tag'), 'login')
        for _ in range(50):
            self.eng.report('axip', IP_A, 'prp_ui_bad_tag', 0)
        snap = self.snap()
        self.assertEqual(snap['status']['per_service']['lines'][('axip', 0)]['events_1h'], 50)
        self.assertEqual(snap['alerts'], [])
        self.assertEqual(snap['bans'], [])


class TestMcastNoticeLimit(SchemaCase):
    def test_recorded_without_rule(self):
        from core.security.rules import EVENT_KINDS
        self.assertIn('mcast_notice_limit', EVENT_KINDS)
        for _ in range(50):
            self.eng.report('mcast', IP_A, 'mcast_notice_limit', 0, suppressed=7)
        snap = self.snap()
        self.assertEqual(snap['status']['per_service']['lines'][('mcast', 0)]['events_1h'], 50)
        self.assertEqual(snap['alerts'], [])
        self.assertEqual(snap['bans'], [])
        self.assertEqual(model.detail_text(snap['events'][-1]['detail']), '7')


class TestMcastMemberRate(SchemaCase):
    def test_recorded_without_rule(self):
        from core.security.rules import EVENT_KINDS
        self.assertIn('mcast_member_rate', EVENT_KINDS)
        for _ in range(50):
            self.eng.report('mcast', IP_A, 'mcast_member_rate', 0, call='MD1ABC', dropped=37, limit=20)
        snap = self.snap()
        self.assertEqual(snap['status']['per_service']['lines'][('mcast', 0)]['events_1h'], 50)
        self.assertEqual(snap['alerts'], [])
        self.assertEqual(snap['bans'], [])
        self.assertEqual(model.detail_text(snap['events'][-1]['detail']), 'MD1ABC 37')
        self.assertNotIn('sec_kind_mcast_member_rate', model.kind_label('mcast_member_rate'))


if __name__ == '__main__':
    unittest.main()
