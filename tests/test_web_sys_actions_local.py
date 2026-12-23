""" System-Web stage C: actions that act only on this station (web/sys_actions_local.py; KOORDINATION R47, nothing
on air, audit, off by default). Through the real ActionGate, the real SysApi, the real SysFacade and the real
RuleApi over the fakes of tests/test_automation_rule_api. Calls MD<n>xxx, ports 0 (the OS picks one). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import os
import unittest

from automation.rule_api import RuleApi
from web.api_sys import SysApi
from web.auth import hash_web_password
from web.sys_actions import ACT_WINDOW
from web.sys_actions_local import NAME_RULE_OFF
from web.sys_auth import SysAccounts
from web.sys_facade import SysFacade
from tests.test_automation_rule_api import FakeCfg, FakeManager, FakeSecurity, rule
from tests.test_web_sys import PW, Entry, StubFacade, user_db
from tests.test_web_server import WebEnv
from tests.test_web_sys_actions import ActHelpers, Clock

PATH = '/api/act/' + NAME_RULE_OFF


class LocalFacade(StubFacade):
    """ the stub for the other sections, rules through the real SysFacade over the real RuleApi """
    def __init__(self, api):
        super().__init__()
        self.real = SysFacade(rule_api=api)

    def rule_fps(self):
        return self.real.rule_fps()

    def rule_off(self, rule_id, fp, by_call):
        return self.real.rule_off(rule_id, fp, by_call)


class TestRuleOff(ActHelpers, WebEnv):
    area = 'sys'

    def setUp(self):
        super().setUp()
        self.db = user_db()
        self.db.db['MD6OPR'] = Entry(gui_role='operator', gui_pw_hash=hash_web_password(PW), blocked=False)
        builtin = rule('gpio_alarm_sysop_alarm_17', builtin=True, actions=[{'type': 'gpio_follow', 'pin': 17}],
                       trigger={'type': 'alarm', 'alarm': 'sysop'})
        self.cfg = FakeCfg([rule('a'), rule('b', name='Zweite'), rule('c', enabled=False)])
        self.rsec = FakeSecurity()
        self.man = FakeManager([builtin])
        self.rapi = RuleApi(get_manager=lambda: self.man, cfg=self.cfg, security=self.rsec)
        self.facade = LocalFacade(self.rapi)
        self.api = SysApi(self.listener, SysAccounts(self.db, {'block_list': []}), self.facade)
        self.gate = self.api.actions
        self.clock = Clock()
        self.gate._clock = self.clock
        self.listener.cfg['sys_actions'] = True

    def rows(self):
        return {r['id']: r for r in self.facade.real.section('rules', role='admin')['items']}

    def off(self, rid, fp=None, who=None):
        cookie, csrf = who or self.login()
        return self.post(PATH, {'target': rid, 'fp': self.rows()[rid]['fp'] if fp is None else fp}, cookie, csrf)

    def enabled(self, rid):
        return next(r['enabled'] for r in self.cfg.raw['rules'] if r['id'] == rid)

    def test_operator_switches_an_own_rule_off_through_rule_api(self):
        status, data = self.off('b', who=self.login('MD6OPR'))
        self.assertEqual((status, data), (200, {'off': True, 'why': '', 'ok': True}))
        self.assertFalse(self.enabled('b'))
        self.assertTrue(self.enabled('a'))
        self.assertEqual((self.cfg.saves, self.man.reloads), (1, 1))
        self.assertEqual(self.rsec.entries[-1][1:3], ('rule_set', 'WEB MD6OPR'))     # rule_api audits who
        line = self.audits()[-1][2]
        self.assertEqual((line['act'], line['result'], line['target'], line['role']),
                         (NAME_RULE_OFF, 'ok', 'rule b', 'operator'))

    def test_viewer_not_and_switch(self):
        self.assertEqual(self.off('a', who=self.login('MD2VWR')), (403, {'error': 403, 'key': 'role'}))
        self.listener.cfg['sys_actions'] = False
        self.assertEqual(self.off('a')[0], 404)
        self.assertTrue(self.enabled('a'))

    def test_only_own_rules_that_are_on_have_an_fp(self):
        rows = self.rows()
        self.assertEqual({rid for rid, r in rows.items() if r['fp']}, {'a', 'b'})
        self.assertIsNone(rows['c']['fp'])                                     # already off
        self.assertIsNone(rows['gpio_alarm_sysop_alarm_17']['fp'])             # builtin: never
        from automation.rule_api import fingerprint
        who = self.login()
        for rid in ('c', 'gpio_alarm_sysop_alarm_17'):                         # an fp computed anyway: 409
            self.assertEqual(self.off(rid, fp=fingerprint(self.rapi.get_rule(rid)), who=who)[0], 409, rid)
        self.assertEqual(self.cfg.saves, 0)

    def test_changed_meanwhile_is_409(self):
        who = self.login()
        fp = self.rows()['a']['fp']
        self.cfg.raw['rules'][0]['name'] = 'Umbenannt'                         # editor changed it
        self.assertEqual(self.off('a', fp=fp, who=who), (409, {'error': 409, 'key': 'changed'}))
        self.assertTrue(self.enabled('a'))

    def test_changed_between_gate_and_lock_is_off_false(self):
        """ rule_api checks the fp once more under its lock: the gate's fp goes to switch_off (ctx['fp']) """
        orig = self.rapi.switch_off

        def edit_first(rule_id, who='', expect=None):
            self.cfg.raw['rules'][0]['name'] = 'Umbenannt'                     # between the gate and the lock
            return orig(rule_id, who=who, expect=expect)
        self.rapi.switch_off = edit_first
        self.assertEqual(self.off('a'), (200, {'off': False, 'why': 'changed', 'ok': True}))
        self.assertTrue(self.enabled('a'))

    def test_targets_checked(self):
        who = self.login()
        for bad in (None, '', 'x' * 41, 'a\x00', 'a\n', 5, ['a'], {'id': 'a'}):
            self.assertEqual(self.post(PATH, {'target': bad, 'fp': 'x'}, *who), (400, {'error': 400, 'key': 'target'}),
                             repr(bad)[:20])
        self.clock.now += ACT_WINDOW
        self.assertEqual(self.off('a', fp='0' * 16, who=who)[0], 409)
        self.assertEqual(self.post(PATH, {'target': 'zz', 'fp': '0' * 16}, *who)[0], 409)
        self.assertEqual(self.cfg.saves, 0)

    def test_not_stored_is_500(self):
        def broken():
            raise OSError('disk')
        self.cfg.save_MAIN_CFG_to_file = broken
        self.assertEqual(self.off('a'), (500, {'error': 500, 'key': 'action_failed'}))
        self.assertTrue(self.enabled('a'))                                     # rule_api put the old rules back
        self.assertEqual(self.audits()[-1][2]['result'], 'failed')

    def test_no_automation_is_409(self):
        self.assertIsNone(SysFacade().rule_fps())
        self.facade.real = SysFacade()
        self.assertEqual(self.act(NAME_RULE_OFF, 'a', '0' * 16)[0], 409)


class TestLocalPage(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'static', 'sys')

    def read(self, name):
        with open(os.path.join(self.ROOT, name), encoding='utf-8') as f:
            return f.read()

    def test_rule_off_asks_and_never_switches_on(self):
        js, html = self.read('sys.js'), self.read('index.html')
        self.assertIn("act('rule_off', r.id, r.fp,", js)
        self.assertIn("actions.indexOf('rule_off') >= 0", js)
        self.assertIn("if (off) { cells.push([r.fp ? ruleOffButton(r) : '', 'act']); }", js)
        self.assertIn("window.confirm('Regel „' + name", js)
        self.assertIn('id="th-rule-off" hidden', html)
        self.assertNotIn('rule_on', js)
        self.assertNotRegex(js, r'innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(')


if __name__ == '__main__':
    unittest.main()
