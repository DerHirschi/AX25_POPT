"""
R64 (Fern-GUI S2): automation.rules_* in automation/automation_ui_port.py - the rules tab of the planner window
over the facade. A real RuleApi on a fake config and security (tests/test_automation_rule_api.py). Inventions only
(MD<n>xxx).
"""
import unittest
from unittest import mock

import automation.automation_ui_port as A
from automation import rule_api
from core.ui_port import COMMANDS, QUERIES
from test_automation_rule_api import FakeCfg, FakeSecurity, rule
from test_ui_port_s2_facade import cid, fake_core

READS = ('automation.rules_schema', 'automation.rules_list', 'automation.rules_describe')
ADMIN_READS = ('automation.rules_get', 'automation.rules_check', 'automation.rules_confirm_info')
WRITES = ('automation.rules_add', 'automation.rules_update', 'automation.rules_delete', 'automation.rules_switch_on',
          'automation.rules_switch_off')


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg([rule('r1', enabled=False),
                            rule('mail', actions=[{'type': 'automail', 'subject': 'MD3SEC geheim'}]),
                            rule('imp', enabled=False, imported=True)])
        self.sec = FakeSecurity()
        for target, value in (('_popt_cfg', lambda: self.cfg), ('_security', lambda: self.sec)):
            p = mock.patch.object(rule_api, target, value)
            p.start()
            self.addCleanup(p.stop)
        self.core = fake_core()
        self.core.get_automation = lambda: None

    def fp(self, rid):
        return rule_api.fingerprint(next(r for r in self.cfg.raw['rules'] if r['id'] == rid))

    def stored(self, rid):
        return next((r for r in self.cfg.raw['rules'] if r['id'] == rid), None)


class TestRolesAndLimits(Base):
    def test_roles_local_only(self):
        for name in READS:
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('operator', True), name)
        for name in ADMIN_READS:
            self.assertEqual((QUERIES[name].role, QUERIES[name].local_only), ('admin', True), name)
        for name in WRITES:
            self.assertEqual((COMMANDS[name].role, COMMANDS[name].local_only), ('admin', True), name)
        self.assertNotIn('automation.rules_fire_cli', COMMANDS)

    def test_limits(self):
        with self.assertRaises(ValueError):
            A._rules_get(self.core, 'x' * 65)
        with self.assertRaises(ValueError):
            A._rules_check(self.core, {'id': 'r', 'blob': 'x' * (A.RULE_MAX_BYTES + 1)})
        deep = {}
        cur = deep
        for _ in range(A.RULE_MAX_DEPTH + 1):
            cur['a'] = {}
            cur = cur['a']
        with self.assertRaises(ValueError):
            A._rules_add(self.core, deep)
        with self.assertRaises(ValueError):
            A._rules_list(self.core, 'fr')

    def test_empty_without_core_parts(self):
        core = fake_core()                                  # no get_automation at all
        with mock.patch.object(rule_api, '_popt_cfg', side_effect=RuntimeError('no config')):
            self.assertEqual(A._rules_list(core, 'de'), {'rules': [], 'rejected': []})
        self.assertIn('trigger', A._rules_schema(core)['kinds'])


class TestListLeak(Base):
    """ SECURITY R64 3: an operator gets no action parameters, an admin the full text """

    def test_operator_and_admin(self):
        op = A._rules_list(self.core, 'de', client=cid(self.core, role='operator'))
        admin = A._rules_list(self.core, 'de', client=cid(self.core, role='admin'))
        op_text = repr(op)
        self.assertNotIn('MD3SEC', op_text)
        self.assertNotIn('GO', [r['describe'].split(' ')[1] if ' ' in r['describe'] else '' for r in op['rules']])
        self.assertEqual(set(op['rules'][0]), set(A.OPERATOR_ROW) | {'describe'})
        self.assertIn('name', admin['rules'][0])
        self.assertTrue(any('GO' in r['describe'] for r in admin['rules']))
        self.assertEqual(QUERIES['automation.rules_get'].role, 'admin')


class TestRejectedBounded(Base):
    def test_rejected_at_most_list_max(self):
        """ R64 SOLL 1: the rejected rules are bounded like the rules """
        many = [{'id': f'x{i}', 'reason': 'r'} for i in range(A.LIST_MAX + 50)]
        with mock.patch.object(rule_api.RuleApi, 'rejected', lambda self: list(many)):
            got = A._rules_list(self.core, 'de')
        self.assertEqual(len(got['rejected']), A.LIST_MAX)


class TestSwitches(Base):
    def test_switch_on_needs_the_shown_version(self):
        res = A._rules_switch_on(self.core, 'r1', False, 'ffffffffffffffff')
        self.assertEqual((res['ok'], res['reason']), (False, 'changed meanwhile'))
        self.assertFalse(self.stored('r1')['enabled'])
        with self.assertRaises(ValueError):
            A._rules_switch_on(self.core, 'r1', False, '')
        res = A._rules_switch_on(self.core, 'r1', False, self.fp('r1'))
        self.assertTrue(res['ok'], res)
        self.assertTrue(self.stored('r1')['enabled'])

    def test_imported_needs_confirmed(self):
        res = A._rules_switch_on(self.core, 'imp', False, self.fp('imp'))
        self.assertEqual(res['reason'], 'confirm needed')
        self.assertTrue(A._rules_switch_on(self.core, 'imp', True, self.fp('imp'))['ok'])

    def test_switch_off_always(self):
        """ SECURITY R64 2: a wrong fingerprint still switches off, with a hint; audited rule_off """
        res = A._rules_switch_off(self.core, 'mail', 'ffffffffffffffff')
        self.assertTrue(res['ok'])
        self.assertEqual(res['reason'], 'changed meanwhile, switched off anyway')
        self.assertFalse(self.stored('mail')['enabled'])
        self.assertTrue(A._rules_switch_off(self.core, 'r1', '')['ok'])

    def test_builtin_read_only_and_add(self):
        self.assertFalse(A._rules_switch_off(self.core, 'gpio_alarm_x', '')['ok'])
        res = A._rules_add(self.core, rule('new1', enabled=False))
        self.assertTrue(res['ok'], res)
        self.assertIsNotNone(self.stored('new1'))


if __name__ == '__main__':
    unittest.main()


class TestUpdateDeleteExpect(Base):
    """ SECURITY R64 1: expect for update and delete, checked by rule_api under its lock """

    def test_update(self):
        new = dict(self.stored('r1'), name='Neu')
        stale = self.fp('r1')
        self.cfg.raw['rules'][0]['name'] = 'Anders'             # a second writer (CLI) changed it meanwhile
        res = A._rules_update(self.core, 'r1', new, stale)
        self.assertEqual((res['ok'], res['reason']), (False, 'changed meanwhile'))
        self.assertEqual(self.stored('r1')['name'], 'Anders')   # nothing written
        res = A._rules_update(self.core, 'r1', new, self.fp('r1'))
        self.assertTrue(res['ok'], res)
        self.assertEqual(self.stored('r1')['name'], 'Neu')
        with self.assertRaises(ValueError):
            A._rules_update(self.core, 'r1', new, '')

    def test_update_keeps_the_switch(self):
        """ R64 SOLL 2: update never switches a rule on (or off) - only switch_on / switch_off do """
        draft = dict(self.stored('r1'), enabled=True, name='Neu')          # r1 is off
        self.assertTrue(A._rules_update(self.core, 'r1', draft, self.fp('r1'))['ok'])
        self.assertEqual((self.stored('r1')['name'], self.stored('r1')['enabled']), ('Neu', False))
        draft = dict(self.stored('mail'), enabled=False)                   # mail is on
        self.assertTrue(A._rules_update(self.core, 'mail', draft, self.fp('mail'))['ok'])
        self.assertTrue(self.stored('mail')['enabled'])

    def test_delete(self):
        stale = self.fp('mail')
        self.cfg.raw['rules'][1]['name'] = 'Anders'
        res = A._rules_delete(self.core, 'mail', stale)
        self.assertEqual((res['ok'], res['reason']), (False, 'changed meanwhile'))
        self.assertIsNotNone(self.stored('mail'))
        self.assertTrue(A._rules_delete(self.core, 'mail', self.fp('mail'))['ok'])
        self.assertIsNone(self.stored('mail'))
        with self.assertRaises(ValueError):
            A._rules_delete(self.core, 'r1', '')

    def test_rule_api_default_unchanged(self):
        api = rule_api.RuleApi(get_manager=lambda: None)
        self.assertTrue(api.update('r1', dict(self.stored('r1'), name='X'), 'CLI')['ok'])     # expect None
        self.assertTrue(api.delete('r1', 'CLI')['ok'])


class TestRemoteRules(unittest.TestCase):
    """ gui/planner/rules_remote.RemoteRules: the tab's reads and writes over the facade, expect from the list """

    def test_reads_and_writes(self):
        from gui.planner import rules_remote as R
        sent, answers = [], {'automation.rules_list': {'rules': [{'id': 'r1', 'fp': 'abc', 'describe': 'x'}],
                                                       'rejected': [{'id': 'bad', 'reason': 'r'}]},
                             'automation.rules_schema': {'kinds': {'trigger': ['time']}, 'fields': {},
                                                         'templates': {'time': {'id': ''}}}}

        def call(owner, name, done, **args):
            sent.append((name, args))
            done(True, '', {'ok': True, 'reason': '', 'rule_id': args.get('rule_id', '')})
            return 1
        with mock.patch.object(R, 'core_query', lambda owner, name, **args: answers.get(name)), \
                mock.patch.object(R, 'core_call_result_try', lambda *a, **k: (call(*a, **k), '')):   # R71
            api = R.RemoteRules(object(), lambda: 'en')
            self.assertEqual([r['id'] for r in api.list_rules()], ['r1'])
            self.assertEqual(api.rejected(), [{'id': 'bad', 'reason': 'r'}])
            self.assertEqual(api.kinds(), {'trigger': ['time']})
            self.assertEqual(api.new_template('time'), {'id': ''})
            got = []
            api.switch_on('r1', 'GUI', confirmed=True, done=got.append)
            api.switch_off('r1', 'GUI', done=got.append)
            api.add({'id': 'n'}, 'GUI', done=got.append)
        self.assertEqual(sent, [('automation.rules_switch_on', {'rule_id': 'r1', 'confirmed': True, 'expect': 'abc'}),
                                ('automation.rules_switch_off', {'rule_id': 'r1', 'expect': 'abc'}),
                                ('automation.rules_add', {'rule': {'id': 'n'}})])
        self.assertTrue(all(r['ok'] for r in got))

    def test_no_core(self):
        from gui.planner import rules_remote as R
        with mock.patch.object(R, 'core_query', lambda *a, **k: None), \
                mock.patch.object(R, 'core_call_result_try', lambda *a, **k: (0, 'no connection to the core')):
            api = R.RemoteRules(object())
            self.assertEqual((api.list_rules(), api.kinds(), api.check({})['ok']), ([], {}, False))
            got = []
            api.switch_off('r1', done=got.append)
        self.assertEqual(got, [R.NO_ANSWER])
