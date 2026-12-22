"""B2 / A19: Tk-free view model of the rule editor (schedule/rule_view.py)."""
import subprocess
import sys
import unittest

from schedule import rule_view as rv
from tests.fake_rule_api import FakeRuleApi


class RuleViewTest(unittest.TestCase):
    def test_rv01_rows_and_states(self):
        api = FakeRuleApi()
        rows = rv.rule_rows(api.list(), api.rejected(), api.describe)
        self.assertEqual([(r['iid'], r['tags'][0]) for r in rows],
                         [('morning', 'on'), ('imp1', 'imported'), ('rejected:bad1', 'rejected')])
        self.assertEqual(rows[0]['values'], ('Morgenbake', 'rl_state_on', 'time → beacon'))
        self.assertTrue(rv.needs_confirm('imported') and rv.can_switch_on('off'))
        self.assertFalse(rv.can_switch_on('on') or rv.needs_confirm('off'))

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
        fields = FakeRuleApi().fields('time')
        part = {'type': 'time', 'at': '07:00', 'days': [0, 4]}
        texts = rv.form_from_part(fields, part)
        self.assertEqual(texts, {'at': '07:00', 'days': '0 4'})
        self.assertEqual(rv.part_from_form('time', fields, texts), (part, []))
        self.assertEqual(rv.part_from_form('time', fields, {'at': ''})[1], [('at', 'required')])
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
