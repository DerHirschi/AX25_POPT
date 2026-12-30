import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>CORE-148 (SECURITY>KOORDINATION-527, R71): local-only areas net_admin did not know.

1) cfg.set 'security' from the net: CORE_ONLY (only security.cfg_set, with its step-up and notice).
2) own automation rules with a GPIO or radio action: added, changed or switched on from the net only with
   gui.remote_system (also cfg.set automation_rules_cfg); mqtt_radio_ok too (D13.18, was core only).
3) db_cfg and 4) notify: endpoints (database, alert targets) - step-up and notice as NET_AREAS.
Also: a CORE_ONLY item later in cfg.set_many wins over a REMOTE_SYSTEM one before it, and the channel refusal
has a translatable text. Values invented (RFC 5737); nothing is written to data/.
"""
import copy
import re
import unittest

from core.ui_port import net_admin as N
from core.ui_port.commands import CommandRefused, REFUSAL_KEYS, WRITE_DENIED, refusal_key
from test_ui_port_net_admin_r69 import Base

GPIO_RULE = {'id': 'r1', 'name': 'ptt', 'enabled': False, 'trigger': {'type': 'mqtt'},
             'actions': [{'type': 'gpio_set', 'pin': 17, 'on': True}]}
LOG_RULE = {'id': 'r2', 'name': 'log', 'enabled': False, 'trigger': {'type': 'mqtt'},
            'actions': [{'type': 'sysop_msg', 'text': 'x'}]}
RADIO_RULE = {'id': 'r3', 'name': 'bake', 'enabled': True, 'trigger': {'type': 'time'},
              'actions': [{'type': 'beacon', 'beacon_id': 'b1'}]}
CORE = re.escape(N.CORE_ONLY_TEXT)
REMOTE = 'remote system'


class TestRules(unittest.TestCase):
    def test_rule_hardware(self):
        self.assertTrue(N.rule_hardware(GPIO_RULE))
        self.assertTrue(N.rule_hardware(RADIO_RULE))
        self.assertFalse(N.rule_hardware(LOG_RULE))
        self.assertTrue(N.rule_hardware({'actions': 'gpio_set'}))      # unknown shape: fail closed
        self.assertTrue(N.rule_hardware({'actions': ['x']}))
        self.assertTrue(N.rule_hardware(None))
        self.assertTrue(N.rule_hardware({'actions': [{'type': 'gpio_toggle'}]}))      # a new type (CORE-100)
        self.assertFalse(N.rule_hardware({'actions': [{'type': 'var'}, {'type': 'sysop_msg'}]}))
        for on in (True, False, None, 'yes'):                       # dx_mode either way (CORE-149)
            self.assertTrue(N.rule_hardware({'actions': [{'type': 'dx_mode', 'on': on}]}), on)
        self.assertTrue(N.rule_hardware({'actions': [{'type': 'dx_mode'}, {'type': 'var'}]}))

    def test_every_action_sorted(self):
        """ structure: each action of automation/rules is soft or hardware on purpose - a new soft one must be
        added to AUTOMATION_SOFT_ACTIONS, a GPIO or radio one stays out """
        from automation.rules import ACTIONS, RADIO_ACTIONS
        hard = set(ACTIONS) - N.AUTOMATION_SOFT_ACTIONS
        self.assertEqual(hard, {'gpio_set', 'gpio_follow', 'gpio_pulse', 'dx_mode'} | set(RADIO_ACTIONS))
        self.assertEqual(N.AUTOMATION_SOFT_ACTIONS - set(ACTIONS), set())

    def test_rule_change(self):
        self.assertEqual(N.rule_change(None, GPIO_RULE), (False, True))
        self.assertEqual(N.rule_change(None, LOG_RULE), (False, False))
        self.assertEqual(N.rule_change(GPIO_RULE, GPIO_RULE), (False, False))
        self.assertEqual(N.rule_change(GPIO_RULE, dict(GPIO_RULE, enabled=True)), (False, True))
        self.assertEqual(N.rule_change(RADIO_RULE, dict(RADIO_RULE, enabled=False)), (False, False))   # off
        self.assertEqual(N.rule_change(GPIO_RULE, dict(GPIO_RULE, name='other')), (False, True))
        self.assertEqual(N.rule_change(None, dict(LOG_RULE, mqtt_radio_ok=True)), (False, True))   # D13.18
        radio_ok = dict(RADIO_RULE, mqtt_radio_ok=True)
        self.assertEqual(N.rule_change(radio_ok, radio_ok), (False, False))       # kept as the core set it
        self.assertEqual(N.rule_change(radio_ok, dict(radio_ok, mqtt_radio_ok=False)), (False, True))
        self.assertEqual(N.rule_change(None, 'x'), (True, True))

    def test_cfg_hits(self):
        old = {'version': 1, 'rules': [GPIO_RULE, LOG_RULE, RADIO_RULE]}
        self.assertEqual(N.automation_cfg_hits(old, copy.deepcopy(old)), ([], []))
        self.assertEqual(N.automation_cfg_hits(old, {'version': 1, 'rules': [LOG_RULE]}), ([], []))     # deleted
        on = {'version': 1, 'rules': [dict(GPIO_RULE, enabled=True), LOG_RULE]}
        self.assertEqual(N.automation_cfg_hits(old, on), ([], ['r1']))
        self.assertEqual(N.automation_cfg_hits(old, {'rules': 'x'}), (['automation_rules_cfg'], []))
        self.assertEqual(N.automation_cfg_hits(old, {'rules': [dict(LOG_RULE, mqtt_radio_ok=True)]}), ([], ['r2']))


class TestFromTheNet(Base):
    """ the real way: NetSession -> commands.dispatch -> net_admin """
    def setUp(self):
        super().setUp()
        from unittest import mock
        self.stored = {'security': {'enabled': True, 'protect': []},
                       'automation_rules_cfg': {'version': 1, 'rules': [GPIO_RULE, LOG_RULE, RADIO_RULE]},
                       'db_cfg': {'backend': 'sqlite', 'host': '', 'port': 3306, 'name': '', 'user': '',
                                  'password': ''},
                       'notify': {'enabled': True, 'targets': {'telegram': {'enabled': True, 'token': '',
                                                                            'chat_ids': '1001',
                                                                            'api_url': ''}}},
                       'ext_process': {'dw1': {'exe': '/usr/bin/direwolf', 'name': 'dw1'}},
                       'prp_cfg': {'admin_shell': False}}
        p = mock.patch.object(N, '_stored', lambda area: copy.deepcopy(self.stored.get(area, {})))
        p.start()
        self.addCleanup(p.stop)
        self.set = self.cmd('cfg.set', args={'area': str, 'value': dict})
        self.many = self.cmd('cfg.set_many', args={'items': list})
        self.add = self.cmd('automation.rules_add', args={'rule': dict})
        self.upd = self.cmd('automation.rules_update', args={'rule_id': str, 'rule': dict, 'expect': str})
        self.on = self.cmd('automation.rules_switch_on', args={'rule_id': str, 'confirmed': bool, 'expect': str})
        self.off = self.cmd('automation.rules_switch_off', args={'rule_id': str, 'expect': (str, '')})

    def value(self, area, change):
        new = copy.deepcopy(self.stored[area])
        change(new)
        return new

    def refused(self, pattern, name, **args):
        with self.assertRaisesRegex(CommandRefused, pattern):
            self.adm.call(name, **args)

    def goes(self, name, **args):
        self.adm.call(name, **args)
        self.run_jobs()

    def test_security_area_core_only(self):
        """ 1) also with remote_system; security.cfg_set stays the way (step-up, notice) """
        off = self.value('security', lambda v: v.update(enabled=False))
        self.refused(CORE, self.set, area='security', value=off)
        self.system(True)
        self.refused('security.cfg_set', self.set, area='security', value=off)
        self.refused(CORE, self.many, items=[{'area': 'security', 'value': off}])
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.loc.call(self.set, area='security', value=off)                 # at the core itself
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_automation_commands(self):
        """ 2) a GPIO / radio rule: remote_system; a rule without: free; switch off: free """
        self.refused(REMOTE, self.add, rule=dict(GPIO_RULE, id=''))
        self.refused(REMOTE, self.upd, rule_id='r1', rule=dict(GPIO_RULE, name='x'), expect='f')
        self.refused(REMOTE, self.on, rule_id='r1', confirmed=False, expect='f')
        self.refused(REMOTE, self.on, rule_id='r9', confirmed=False, expect='f')      # unknown rule: closed
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.goes(self.add, rule=dict(LOG_RULE, id=''))
        self.goes(self.on, rule_id='r2', confirmed=False, expect='f')
        self.goes(self.upd, rule_id='r1', rule=dict(GPIO_RULE, actions=[{'type': 'var', 'name': 'v'}]), expect='f')
        self.goes(self.off, rule_id='r3', expect='')
        self.assertEqual(len(self.ran), 4)
        self.system(True)
        self.goes(self.on, rule_id='r1', confirmed=False, expect='f')
        self.assertEqual(len(self.ran), 5)

    def test_dx_mode_needs_the_switch(self):
        """ SECURITY>CORE-101, KOORDINATION>CORE-149: a rule with dx_mode - ending the DX mode lets radio run
        again, so either direction needs the switch 'remote system' """
        for on in (False, True):
            with self.subTest(on=on):
                self.refused(REMOTE, self.add, rule=dict(LOG_RULE, id='', actions=[{'type': 'dx_mode', 'on': on}]))
        self.system(True)
        self.goes(self.add, rule=dict(LOG_RULE, id='', actions=[{'type': 'dx_mode', 'on': False}]))
        self.assertEqual(len(self.ran), 1)

    def test_mqtt_radio_ok_needs_the_switch(self):
        """ D13.18 (user line N172: switch + warning + audit): 'MQTT may transmit' from the net only with the
            switch 'remote system' (before: only at the core's computer) """
        mqtt = dict(RADIO_RULE, id='', trigger={'type': 'mqtt'}, mqtt_radio_ok=True)
        ticked = self.value('automation_rules_cfg', lambda v: v['rules'][2].update(mqtt_radio_ok=True))
        self.refused(REMOTE, self.add, rule=mqtt)
        self.refused(REMOTE, self.set, area='automation_rules_cfg', value=ticked)
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.system(True)
        self.goes(self.add, rule=mqtt)
        self.goes(self.set, area='automation_rules_cfg', value=ticked)

    def test_automation_cfg_set(self):
        on = self.value('automation_rules_cfg', lambda v: v['rules'][0].update(enabled=True))
        self.refused(REMOTE, self.set, area='automation_rules_cfg', value=on)
        self.goes(self.set, area='automation_rules_cfg',
                  value=self.value('automation_rules_cfg', lambda v: v['rules'][2].update(enabled=False)))
        self.goes(self.set, area='automation_rules_cfg',
                  value=self.value('automation_rules_cfg', lambda v: v['rules'].pop(0)))
        self.assertEqual(len(self.ran), 2)

    def test_db_and_notify_endpoints(self):
        """ 3) 4) admin may (N172), with a notice; with gui.step_up a password """
        db = self.value('db_cfg', lambda v: v.update(backend='mysql', host='192.0.2.40'))
        tg = self.value('notify', lambda v: v['targets']['telegram'].update(chat_ids='1001,2002'))
        mail = self.value('notify', lambda v: v['targets'].update(pr_mail={'enabled': True, 'call': 'MD3ABC'}))
        self.goes(self.set, area='db_cfg', value=db)
        self.goes(self.set, area='notify', value=tg)
        self.goes(self.set, area='notify', value=mail)
        texts = [c.kwargs['text'] for c in self.notices('remote_endpoint')]
        self.assertEqual(len(texts), 3, texts)
        self.assertIn('db_cfg.backend', texts[0])
        self.assertIn('notify.chat_ids', texts[1])
        self.assertIn('notify.call', texts[2])
        self.step_up(True)
        from core.ui_port import secret_gate
        self.refused(secret_gate.STEP_UP_REQUIRED, self.set, area='db_cfg', value=db)
        self.goes(self.set, area='notify', value=self.value('notify', lambda v: v.update(window_s=30)))
        self.assertEqual(len(self.ran), 4)                  # no endpoint: no step-up

    def test_core_only_later_in_set_many_wins(self):
        """ a REMOTE_SYSTEM item first must not hide a CORE_ONLY one after it (remote_system on) """
        self.system(True)
        exe = self.value('ext_process', lambda v: v['dw1'].update(exe='/usr/bin/other'))
        shell = {'admin_shell': True}
        self.refused(CORE, self.many, items=[{'area': 'ext_process', 'value': exe},
                                             {'area': 'prp_cfg', 'value': shell}])
        self.refused(CORE, self.many, items=[{'area': 'ext_process', 'value': exe},
                                             {'area': 'security', 'value': {}}])
        self.goes(self.many, items=[{'area': 'ext_process', 'value': exe}])
        self.assertEqual(len(self.ran), 1)


class TestChannelRefusalText(unittest.TestCase):
    def test_key_and_languages(self):
        from cfg.string_tab_remote import STR_TABLE_REMOTE
        self.assertEqual(refusal_key(f'chan.send: {WRITE_DENIED}'), 'rcon_chan_write_denied')
        self.assertEqual(refusal_key('something else'), '')
        self.assertEqual(refusal_key(None), '')
        for key in REFUSAL_KEYS.values():
            texts = STR_TABLE_REMOTE[key]
            self.assertEqual(len(texts), 11)
            self.assertTrue(all(t.strip() for t in texts))
            self.assertGreaterEqual(len(set(texts)), 9)             # translated, not copied


if __name__ == '__main__':
    unittest.main()
