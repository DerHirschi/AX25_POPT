"""B2 / A19: Tk-free view model of the rule editor (schedule/rule_view.py)."""
import subprocess
import sys
import unittest

from schedule import rule_view as rv
from tests.fake_rule_api import FakeRuleApi


class RuleViewTest(unittest.TestCase):
    def test_rv01_rows_and_states(self):
        api = FakeRuleApi()
        rows = rv.rule_rows(api.list_rules(), api.rejected(), lambda r: api.describe(api.get_rule(r['id'])))
        self.assertEqual([(r['iid'], r['tags'][0]) for r in rows],
                         [('morning', 'on'), ('imp1', 'imported'), ('gpio_alarm', 'builtin'),
                          ('rejected:bad1', 'rejected')])
        self.assertEqual(rows[0]['values'], ('Morgenbake', 'rl_state_on', 'time -> beacon'))
        self.assertEqual(rows[3]['values'][2], 'unknown trigger type')
        self.assertTrue(rv.can_switch_on('imported') and rv.can_switch_on('off') and rv.can_edit('on'))
        self.assertFalse(rv.can_switch_on('on') or rv.can_edit('builtin') or rv.can_edit('rejected'))
        self.assertEqual(rv.result(dict(ok=False, reason='confirm needed')), (False, 'confirm needed'))

    def test_rv05_confirm_lines(self):
        lines = rv.confirm_lines(FakeRuleApi().confirm_info('imp1'))
        self.assertIn('rl_ci_trigger: cli GO', lines)
        self.assertIn('rl_ci_targets: MD1XXX', lines)
        self.assertIn('rl_ci_brake: 60 s, 10/h', lines)
        self.assertIn('rl_ci_mqtt_radio_ok: rl_no', lines)
        self.assertEqual(rv.confirm_lines({}), [])

    def test_rv07_stored_rejected_rule(self):
        """ PLAN-AUTOMATION>SCHEDULER-19 (1): a stored rule the core refuses shows once, with its reason, and can be
        fixed or deleted; a rejected-only row (nothing stored) cannot """
        rules = [dict(id='gone', name='Port weg', enabled=True, rejected='port 9 unknown'), dict(id='ok', enabled=True)]
        rows = rv.rule_rows(rules, [dict(id='gone', reason='port 9 unknown'), dict(id='bad1', reason='x')])
        self.assertEqual([(r['iid'], r['tags'][0], r['values'][2]) for r in rows],
                         [('gone', 'rejected', 'port 9 unknown'), ('ok', 'on', ''), ('rejected:bad1', 'rejected', 'x')])
        self.assertTrue(rv.can_edit('rejected', 'gone'))
        self.assertFalse(rv.can_edit('rejected', 'rejected:bad1') or rv.can_edit('rejected'))
        self.assertFalse(rv.can_switch_on('rejected'))

    def test_rv08_confirm_text_readable(self):
        """ SCHEDULER-19 (3): trigger as text, yes/no, whole numbers """
        info = dict(needed=True, trigger={'type': 'cli', 'command': 'GO'}, source='import', mqtt_radio_ok=False,
                    ports=[], brake=dict(min_interval_s=600.0, max_per_hour=6))
        lines = rv.confirm_lines(info)
        self.assertIn('rl_ci_trigger: cli: command=GO', lines)
        self.assertIn('rl_ci_mqtt_radio_ok: rl_no', lines)
        self.assertIn('rl_ci_ports: –', lines)
        self.assertIn('rl_ci_brake: 600 s, 6/h', lines)
        self.assertIn('rl_ci_trigger: CLI GO', rv.confirm_lines(info, describe_trigger=lambda t: 'CLI GO'))

    def test_rv09_brake_form(self):
        """ SCHEDULER-19 (2): limits 10 s and 1..60 per hour; counter-checks just outside """
        self.assertEqual(rv.brake_from_form('60', '6'), (dict(min_interval_s=60, max_per_hour=6), []))
        self.assertEqual(rv.brake_from_form('10', '60')[1], [])
        self.assertEqual(rv.brake_from_form('9', '61'), (None, ['brake_min', 'brake_hour']))
        self.assertEqual(rv.brake_from_form('x', '0')[1], ['brake_min', 'brake_hour'])
        self.assertEqual(rv.brake_texts(dict(brake=dict(min_interval_s=600.0, max_per_hour=6))), ('600', '6'))
        self.assertEqual(rv.brake_texts({}), ('', ''))

    def test_rv06_api_none_without_module(self):
        import builtins
        real = builtins.__import__

        def no_rule_api(name, *a, **kw):
            if name == 'automation' and a and a[2] and 'rule_api' in a[2]:
                raise ImportError('not built')
            return real(name, *a, **kw)
        from unittest import mock
        with mock.patch.object(builtins, '__import__', no_rule_api):
            self.assertIsNone(rv.api())

    def test_rv02_values(self):
        f = lambda typ, req=False, **kw: dict(key='k', typ=typ, required=req, **kw)      # noqa: E731
        cases = [(f('int'), '5', (5, None)), (f('int'), 'x', (None, 'int')), (f('pin'), '-1', (None, 'pin')),
                 (f('float'), '1,5', (1.5, None)), (f('hhmm'), '7:5', ('07:05', None)),
                 (f('hhmm'), '25:00', (None, 'hhmm')), (f('days'), '0, 6', ([0, 6], None)),
                 (f('days'), '7', (None, 'days')), (f('ports'), '1 2', ([1, 2], None)),
                 (f('choice', choices=('a', 'b')), 'c', (None, 'choice')), (f('call'), 'md1xxx', ('MD1XXX', None)),
                 (f('bool'), '1', (True, None)), (f('bool'), '', (False, None)),
                 (f('str', True), ' ', (None, 'required')), (f('str'), '', (None, None))]
        for field, text, want in cases:
            self.assertEqual(rv.value_of(field, text), want, (field, text))

    def test_rv03_form_round_trip(self):
        fields = FakeRuleApi().fields('time', 'trigger')
        part = {'type': 'time', 'at': '07:00', 'days': [0, 4]}
        texts = rv.form_from_part(fields, part)
        self.assertEqual(texts, {'at': '07:00', 'days': '0 4'})
        self.assertEqual(rv.part_from_form('time', fields, texts), (part, []))
        self.assertEqual(rv.part_from_form('time', fields, {'at': ''})[1], [('at', 'required')])
        self.assertEqual(rv.form_from_part([dict(key='n', typ='int', default=3)], None), {'n': '3'})
        self.assertEqual(rv.template(object()), {})
        self.assertEqual(rv.part_text({'type': 'beacon', 'beacon_id': '1'}), 'beacon: beacon_id=1')
        self.assertEqual(rv.part_text({'type': 'x'}, lambda p: 1 / 0), 'x')

    def test_rv04_no_gui_import(self):
        code = ("import sys, schedule.rule_view; "
                "bad = [m for m in sys.modules if m == 'gui' or m.startswith(('gui.', 'tkinter', 'matplotlib'))]; "
                "print(bad); sys.exit(1 if bad else 0)")
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == '__main__':
    unittest.main()
