"""
PRIO 107 step 2 (SECURITY>WEB-53 MUSS 1, KOORDINATION R72): the MQTT client in the security system.
- own kinds mqtt_auth_fail, mqtt_tls_fail, mqtt_flood, mqtt_cmd_denied; rules mqtt_auth / mqtt_cmds warn only;
- the broker is never banned: not by the own rules, not by a rule for all services, not by an edited config;
- one notice per trouble until acknowledged (counted, not repeated), also with the system off and without an IP;
- register_service('mqtt', proto='tcp_client', port_id=-1, local=()) gives a 'client' line with the client's state.
Addresses: RFC 5737 only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import tempfile
import unittest

from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security import lines
from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity
from core.security.config import getNew_security_cfg, normalize_security_cfg, validate_security_cfg
from core.security.rules import EVENT_KINDS, KNOWN_SERVICES, MQTT_EVENTS, RULE_DEFS, rules_for, build_rules
from core.security.stats import group_of
from tests.test_security_core import Clock, make_engine

BROKER = '198.51.100.20'


class MqttBase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.clock = Clock()
        self.eng = make_engine(self.clock, self._dir.name)
        self.addCleanup(self.eng.store.stop)

    def fire(self, kind, n=1, ip=BROKER, **detail):
        for _ in range(n):
            self.eng.report('mqtt', ip, kind, **detail)
            self.clock.add(1)
        self.eng.pump()

    def notices(self, kind=None):
        return [n for n in self.eng.notices.list() if kind is None or n['kind'] == kind]


class TestKindsAndRules(unittest.TestCase):
    def test_kinds_and_service_known(self):
        for kind in MQTT_EVENTS:
            self.assertIn(kind, EVENT_KINDS)
            self.assertNotEqual(group_of(kind), 'other', kind)
        self.assertIn('mqtt', KNOWN_SERVICES)
        self.assertEqual(tuple(lines.SERVICE_EVENTS['mqtt']), MQTT_EVENTS)

    def test_own_rules_warn_and_only_mqtt(self):
        for rule_id in ('mqtt_auth', 'mqtt_cmds'):
            self.assertEqual(RULE_DEFS[rule_id]['mode'], 'warn')
            self.assertEqual(RULE_DEFS[rule_id]['services'], ('mqtt',))

    def test_no_rule_for_all_services_takes_mqtt_kinds(self):
        """ the kinds are new: login_fail, flood, protocol_probe ... ('*') never count an MQTT event """
        rules = build_rules(getNew_security_cfg()['rules'])
        for kind in MQTT_EVENTS:
            ids = {r.rule_id for r in rules_for(rules, 'mqtt', kind)}
            self.assertTrue(ids <= {'mqtt_auth', 'mqtt_cmds'}, (kind, ids))
            self.assertTrue(ids, kind)

    def test_texts_in_all_languages(self):
        keys = ['sec_svc_mqtt', 'sec_rule_mqtt_auth', 'sec_rule_mqtt_cmds', 'sec_rule_help_mqtt_auth',
                'sec_rule_help_mqtt_cmds', 'sec_ntc_mqtt_auth', 'sec_ntc_mqtt_tls', 'sec_ntc_mqtt_cmds']
        keys += [f'sec_kind_{k}' for k in MQTT_EVENTS]
        keys += [r for r in lines.REASONS if r.startswith('sec_line_client_')]
        for key in keys:
            self.assertIn(key, STR_TABLE_SECURITY)
            self.assertEqual(len(STR_TABLE_SECURITY[key]), 11, key)
            self.assertTrue(all(STR_TABLE_SECURITY[key]), key)


class TestConfigNeverBans(unittest.TestCase):
    def test_normalize_clamps_ban_to_warn(self):
        cfg = getNew_security_cfg()
        cfg['rules']['mqtt_auth']['mode'] = 'ban'
        cfg['rules']['login_fail']['per_service']['mqtt'] = {'mode': 'ban', 'count': 1, 'window': 60}
        new = normalize_security_cfg(cfg)
        self.assertEqual(new['rules']['mqtt_auth']['mode'], 'warn')
        self.assertEqual(new['rules']['login_fail']['per_service']['mqtt']['mode'], 'warn')
        # the counter-check: other services keep their ban
        self.assertEqual(new['rules']['login_fail']['per_service']['gui']['mode'], 'ban')
        self.assertEqual(new['rules']['protocol_probe']['mode'], 'ban')

    def test_validate_names_the_error(self):
        cfg = getNew_security_cfg()
        cfg['rules']['mqtt_cmds']['mode'] = 'ban'
        cfg['rules']['flood']['per_service']['mqtt'] = {'mode': 'ban'}
        paths = [p for p, _m in validate_security_cfg(cfg)]
        self.assertIn('rules.mqtt_cmds.mode', paths)
        self.assertIn('rules.flood.per_service.mqtt.mode', paths)
        self.assertEqual(validate_security_cfg(getNew_security_cfg()), [])

    def test_admin_refuses_ban(self):
        with tempfile.TemporaryDirectory() as path:
            eng = make_engine(Clock(), path)
            self.addCleanup(eng.store.stop)
            admin = SecurityAdmin(eng)
            self.assertTrue(admin.set_rule('mqtt_auth', mode='ban', save=False))
            self.assertTrue(admin.set_rule('login_fail', mode='ban', service='mqtt', save=False))
            self.assertEqual(admin.set_rule('mqtt_auth', mode='off', save=False), [])
            self.assertEqual(eng.cfg['rules']['mqtt_auth']['mode'], 'off')


class TestEngineNeverBansBroker(MqttBase):
    def test_auth_fail_alerts_never_bans(self):
        self.fire('mqtt_auth_fail', 20, rc=5)
        self.assertFalse(self.eng.bans.is_banned(BROKER))
        self.assertTrue(any(a['rule'] == 'mqtt_auth' for a in self.eng._alerts))

    def test_ban_rule_from_a_stale_config_does_not_ban(self):
        """ the engine holds the line also when a rule object says 'ban' (the config was clamped elsewhere) """
        self.eng.rules['mqtt_cmds'].mode = 'ban'
        self.fire('mqtt_flood', 5, dropped=40)
        self.assertFalse(self.eng.bans.is_banned(BROKER))
        # counter-check: the same engine still bans a probe on another service
        self.eng.report('telnet', BROKER, 'protocol_probe', probe='http')
        self.eng.pump()
        self.assertTrue(self.eng.bans.is_banned(BROKER))

    def test_mqtt_kinds_not_in_fail2ban_log(self):
        """ fail2ban must never learn the broker as a failing host """
        seen = []
        self.eng.f2b.fail = lambda *a, **k: seen.append(a)
        for kind in MQTT_EVENTS:
            self.fire(kind, 5)
        self.assertEqual(seen, [])
        self.eng.report('telnet', BROKER, 'login_fail')     # counter-check: a real failure is logged
        self.eng.pump()
        self.assertTrue(seen)


class TestNotices(MqttBase):
    def test_one_notice_until_acknowledged(self):
        self.fire('mqtt_auth_fail', 7, rc=5)
        found = self.notices('mqtt_auth')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['count'], 7)
        self.assertEqual(found[0]['state'], 'open')
        self.assertEqual(found[0]['text_key'], 'sec_ntc_mqtt_auth')
        # no second notice from the alert of the rule (one per broker IP)
        self.assertEqual(self.notices('alert'), [])

    def test_kinds_grouped(self):
        self.fire('mqtt_tls_fail')
        self.fire('mqtt_flood', dropped=30, limit=10)
        self.fire('mqtt_cmd_denied', pin=17)
        self.assertEqual(len(self.notices('mqtt_tls')), 1)
        self.assertEqual(len(self.notices('mqtt_cmds')), 1)
        self.assertEqual(self.notices('mqtt_cmds')[0]['count'], 2)

    def test_notice_without_ip_and_with_system_off(self):
        """ a broker given by name may come without an IP; notices stay while the system is off """
        self.eng._cfg['enabled'] = False
        self.eng.report('mqtt', '', 'mqtt_auth_fail', rc=4)
        self.assertEqual(len(self.notices('mqtt_auth')), 1)

    def test_notice_args_only_whitelisted(self):
        self.fire('mqtt_cmd_denied', topic='popt/x/cmd/\x1b[31m', user='md1xxx', host='broker.example', pin=4,
                  rc=True, limit='a b\x1b')
        args = self.notices('mqtt_cmds')[0]['args']
        self.assertEqual(args.get('pin'), 4)
        for key in ('topic', 'user', 'host', 'rc', 'limit'):
            self.assertNotIn(key, args)
        self.fire('mqtt_auth_fail', rc=5, series=2, host='203.0.113.9')
        args = self.notices('mqtt_auth')[0]['args']
        self.assertEqual((args.get('rc'), args.get('series')), (5, 2))
        self.assertNotIn('host', args)
        self.fire('mqtt_tls_fail', err='SSLCertVerificationError')
        self.assertEqual(self.notices('mqtt_tls')[0]['args'].get('err'), 'SSLCertVerificationError')

    def test_notice_error_counted_never_raised(self):
        def boom(*_a, **_k):
            raise RuntimeError('disk')
        self.eng.notices.add = boom
        before = self.eng.errors
        with self.assertLogs('PoPT', 'ERROR'):
            self.eng.report('mqtt', BROKER, 'mqtt_auth_fail')
        self.assertEqual(self.eng.errors, before + 1)


class TestClientLine(MqttBase):
    def rows(self):
        self.eng._running = True        # as after start(), without the worker thread
        self.eng.publish_snapshot()
        return [r for r in lines.line_rows(self.eng.snapshot_data, self.eng.cfg) if r['service'] == 'mqtt']

    def test_unregistered_is_unwatched(self):
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['group'], 'unwatched')

    def test_registered_client_line(self):
        self.eng.register_service('mqtt', proto='tcp_client', port_id=-1, local=())
        row, = self.rows()
        self.assertEqual(row['group'], 'client')
        self.assertEqual(row['level'], 'half')          # rules only warn, never 'full'
        self.assertEqual(row['client_state'], '')
        self.assertNotEqual(row['reason'], 'sec_line_down')

    def test_states(self):
        self.eng.register_service('mqtt', proto='tcp_client', port_id=-1, local=())
        for state, alarm in (('connected', 'calm'), ('waiting', 'calm'), ('auth_failed', 'alert'),
                             ('tls_failed', 'alert')):
            self.assertTrue(self.eng.set_service_state('mqtt', state))
            row, = self.rows()
            self.assertEqual(row['client_state'], state)
            self.assertEqual(row['reason'], f'sec_line_client_{state}')
            self.assertEqual(row['alarm'], alarm)
            self.assertIn(row['reason'], lines.REASONS)

    def test_unknown_state_is_empty_never_stale(self):
        self.eng.register_service('mqtt', proto='tcp_client', port_id=-1, local=(), state='connected')
        self.assertFalse(self.eng.set_service_state('mqtt', 'online'))
        row, = self.rows()
        self.assertEqual(row['client_state'], '')
        self.assertFalse(self.eng.set_service_state('nothing', 'connected'))

    def test_unregister_back_to_unwatched(self):
        self.eng.register_service('mqtt', proto='tcp_client', port_id=-1, local=())
        self.eng.unregister_service('mqtt', -1)
        row, = self.rows()
        self.assertEqual(row['group'], 'unwatched')

    def test_no_address_on_the_line(self):
        self.eng.register_service('mqtt', proto='tcp_client', port_id=-1, local=())
        self.eng._running = True
        self.eng.publish_snapshot()
        row = next(r for r in lines.line_rows(self.eng.snapshot_data, self.eng.cfg, with_local=True)
                   if r['service'] == 'mqtt')
        self.assertEqual(row['local'], '')

    def test_null_security(self):
        self.assertFalse(NullSecurity().set_service_state('mqtt', 'connected'))


if __name__ == '__main__':
    unittest.main()
