"""
R43 'MQTT may transmit' (decision Koordination 22.12., with DEV-Scheduler 7b519725): a rule with trigger MQTT
may send on air only with mqtt_radio_ok. Only the rule editor at the PoPT computer (who 'GUI') may switch it on;
any other caller (web, CLI, ...) is refused with 'mqtt_radio_ok local only' and keeps the stored value. Switching
it off is allowed for everyone. The security audit names the change. Fakes only, no PoPT start.
"""
import unittest

from automation.rule_api import RuleApi
from test_automation_rule_api import FakeCfg, FakeManager, rule


class Sec:
    def __init__(self):
        self.entries = []

    def audit(self, service, action, call='', **detail):
        self.entries.append((action, call, detail))


def mqtt_rule(rid='m', ok=False, **kw):
    kw.setdefault('actions', [{'type': 'beacon', 'beacon_id': '0:MD1ABC>BEACON'}])
    r = rule(rid, trigger={'type': 'mqtt', 'topic': 'popt/door'}, **kw)
    if ok:
        r['mqtt_radio_ok'] = True
    return r


class MqttRadioLocalTest(unittest.TestCase):
    def make(self, stored=()):
        self.cfg, self.sec = FakeCfg(stored), Sec()
        return RuleApi(get_manager=lambda: FakeManager(), cfg=self.cfg, security=self.sec)

    def stored(self, rid='m'):
        return next(r for r in self.cfg.raw['rules'] if r['id'] == rid)

    def test_gui_may_add_with_it(self):
        api = self.make()
        self.assertTrue(api.add(mqtt_rule(ok=True), 'GUI')['ok'])
        self.assertTrue(self.stored()['mqtt_radio_ok'])
        self.assertEqual(self.sec.entries[-1][2].get('mqtt_radio_ok'), 'on')

    def test_others_may_not_add_with_it(self):
        api = self.make()
        for who in ('WEB MD1ABC', 'CLI MD1ABC', '', 'gui', 'GUI '):
            res = api.add(mqtt_rule(ok=True), who)
            self.assertEqual((res['ok'], res['reason']), (False, 'mqtt_radio_ok local only'), who)
        self.assertEqual(self.cfg.raw['rules'], [])
        self.assertEqual(self.sec.entries, [])

    def test_others_may_not_switch_it_on(self):
        api = self.make([mqtt_rule(actions=[{'type': 'sysop_msg', 'on': 'x'}])])
        res = api.update('m', mqtt_rule(ok=True), 'WEB MD1ABC')
        self.assertEqual(res['reason'], 'mqtt_radio_ok local only')
        self.assertFalse(self.stored().get('mqtt_radio_ok'))

    def test_others_keep_a_value_that_stays(self):
        api = self.make([mqtt_rule(ok=True)])
        changed = mqtt_rule(ok=True, name='Tür')
        self.assertTrue(api.update('m', changed, 'WEB MD1ABC')['ok'])
        self.assertNotIn('mqtt_radio_ok', self.sec.entries[-1][2])      # no change, nothing extra in the audit

    def test_everyone_may_switch_it_off(self):
        api = self.make([mqtt_rule(ok=True)])
        off = mqtt_rule()
        off['actions'] = [{'type': 'sysop_msg', 'on': 'Tür'}]           # no radio action without the permission
        self.assertTrue(api.update('m', off, 'WEB MD1ABC')['ok'])
        self.assertEqual(self.sec.entries[-1][2].get('mqtt_radio_ok'), 'off')

    def test_counter_check_gui_switches_it_on(self):
        api = self.make([mqtt_rule(actions=[{'type': 'sysop_msg', 'on': 'x'}])])
        self.assertTrue(api.update('m', mqtt_rule(ok=True), 'GUI')['ok'])
        self.assertTrue(self.stored()['mqtt_radio_ok'])


if __name__ == '__main__':
    unittest.main()
