"""
D13.17 (blackbox B13, user line N172: a remote admin may do it, with a warning and an audit): automation.rules_add
from the net switched a rule on at once without a notice, and the audit said 'GUI' instead of the account. Now a
security notice remote_rule_on (add/update with enabled True, switch_on) and the remote actor in the rule audit; the
local editor stays 'GUI'. Harness of tests/test_automation_rules_ui_port. Inventions only (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace

import automation.automation_ui_port as A
from automation import rule_api
from core.ui_port import COMMANDS, actor, net_admin
from test_automation_rule_api import rule
from test_automation_rules_ui_port import Base

REC = SimpleNamespace(account='MD5ADM', id=7)


class NoticeTest(unittest.TestCase):
    def plan(self, name, **args):
        return net_admin.plan_notice(COMMANDS[name], args, REC)

    def test_rule_on_from_the_net(self):
        for name, args in (('automation.rules_add', {'rule': rule('n1', enabled=True)}),
                           ('automation.rules_update', {'rule_id': 'n1', 'rule': rule('n1', enabled=True),
                                                        'expect': 'f'}),
                           ('automation.rules_switch_on', {'rule_id': 'n1', 'confirmed': False, 'expect': 'f'})):
            with self.subTest(name=name):
                plan = self.plan(name, **args)
                self.assertEqual(plan[0], 'remote_rule_on')
                self.assertIn('n1', plan[1])
                self.assertIn('MD5ADM', plan[1])

    def test_mqtt_release_from_the_net(self):
        """ D13.18: 'MQTT may transmit' ticked from the net - its own notice (before enabled) """
        plan = self.plan('automation.rules_add', rule=rule('m1', enabled=True, mqtt_radio_ok=True))
        self.assertEqual(plan[0], 'remote_mqtt_radio')
        self.assertIn('MD5ADM', plan[1])
        self.assertIsNone(self.plan('automation.rules_add', rule=rule('m2', enabled=False)))

    def test_rule_off_no_notice(self):
        self.assertIsNone(self.plan('automation.rules_add', rule=rule('n2', enabled=False)))
        self.assertIsNone(self.plan('automation.rules_add', rule={k: v for k, v in rule('n3').items()
                                                                  if k != 'enabled'}))
        self.assertIsNone(self.plan('automation.rules_switch_off', rule_id='n1', expect=''))


class AuditNameTest(Base):
    def test_remote_actor_in_the_audit(self):
        with actor.running('MD5ADM (admin)'):
            res = A._rules_add(self.core, rule('n4', enabled=False))
        self.assertTrue(res['ok'], res)
        self.assertIn(('automation', 'rule_set', 'MD5ADM (admin)', 'n4'), self.sec.entries)

    def test_local_editor_stays_gui(self):
        res = A._rules_add(self.core, rule('n5', enabled=False))
        self.assertTrue(res['ok'], res)
        self.assertIn(('automation', 'rule_set', rule_api.WHO_LOCAL, 'n5'), self.sec.entries)
        with actor.running('local'):
            A._rules_add(self.core, rule('n6', enabled=False))
        self.assertIn(('automation', 'rule_set', 'GUI', 'n6'), self.sec.entries)


if __name__ == '__main__':
    unittest.main()
