"""B2: the rule editor against the real automation/rule_api.py (DEV-Plan-Automation, fd066152): a rule made in
the dialog is stored, switched on and off, deleted; an imported rule needs the confirmation. Skipped while
rule_api is not in the build. Config and security are stand-ins (nothing is written to disk)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import tkinter as tk
import unittest
from unittest import mock

try:
    from automation import rule_api
except ImportError:                     # older build
    rule_api = None
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.planner import rules_tab as rt
from schedule import rule_view as rv


class _Cfg:
    def __init__(self):
        self.rules = {'version': 1, 'rules': []}
        self.saves = 0

    def get_automation_rules_cfg(self):
        return copy.deepcopy(self.rules)

    def set_automation_rules_cfg(self, value):
        self.rules = copy.deepcopy(value)

    def save_MAIN_CFG_to_file(self):
        self.saves += 1

    def get_port_CFGs(self):
        return {1: {}}


class _Sec:
    def __init__(self):
        self.audits = []

    def audit(self, *a, **kw):
        self.audits.append((a, kw))
        return True


@unittest.skipIf(rule_api is None, 'automation/rule_api.py not in this build')
class RealApiTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0)
        p.start()
        self.addCleanup(p.stop)
        self.cfg, self.sec = _Cfg(), _Sec()
        self.api = rv.Api(rule_api, rule_api.RuleApi(cfg=self.cfg, security=self.sec))
        self.tr = lambda k: get_strTab(k, 0)
        self.tab = rt.RulesTab(self.root, self.tr, api_getter=lambda: self.api)

    def test_ra01_fields_known_to_the_form(self):
        for part, kinds in self.api.kinds().items():
            for kind in kinds:
                for field in self.api.fields(kind, part):
                    self.assertIn(field['typ'], rv.FIELD_TYPES, (part, kind, field))

    def test_ra02_new_on_off_delete(self):
        def fake_ask(dlg):
            dlg._id_var.set('md1xxx_morning')
            dlg.trigger._vars['at'].set('07:30')
            dlg._actions = [{'type': 'sysop_msg', 'on': 'MD1XXX QRV'}]
            dlg._ok()
            return dlg.result
        with mock.patch.object(rt.RuleDialog, 'ask', fake_ask):
            self.tab.on_new()
        self.assertEqual([r['id'] for r in self.cfg.rules['rules']], ['md1xxx_morning'], self.tab.note.get())
        self.assertIn('md1xxx_morning', self.tab.tree.get_children())
        self.tab.tree.selection_set('md1xxx_morning')
        self.tab.on_switch_on()
        self.assertTrue(self.cfg.rules['rules'][0]['enabled'], self.tab.note.get())
        self.tab.tree.selection_set('md1xxx_morning')
        self.tab.on_switch_off()
        self.assertFalse(self.cfg.rules['rules'][0]['enabled'])
        self.tab.tree.selection_set('md1xxx_morning')
        with mock.patch.object(rt.messagebox, 'askyesno', return_value=True):
            self.tab.on_delete()
        self.assertEqual(self.cfg.rules['rules'], [])
        self.assertTrue(self.sec.audits)                     # every write audited with who='GUI'

    def test_ra03_imported_rule_asks(self):
        rule = self.api.new_template('time')
        rule.update(id='imp1', imported=True)
        self.cfg.rules['rules'] = [rule]
        self.tab.refresh()
        self.tab.tree.selection_set('imp1')
        with mock.patch.object(rt.messagebox, 'askyesno', return_value=False) as ask:
            self.tab.on_switch_on()
        self.assertTrue(ask.called)
        self.assertFalse(self.cfg.rules['rules'][0].get('enabled'))
        self.tab.tree.selection_set('imp1')
        with mock.patch.object(rt.messagebox, 'askyesno', return_value=True):
            self.tab.on_switch_on()
        self.assertTrue(self.cfg.rules['rules'][0].get('enabled'), self.tab.note.get())

    def test_ra04_dialogs_fit_with_every_kind(self):
        """ GUI rule: no scrolling; the rule and action dialogs fit at 1280x720 for every kind and language """
        from gui.gui_classes import guiCL_fit
        self.root.deiconify()
        kinds = self.api.kinds()
        for lang in range(11):
            self.tr = lambda k, lang=lang: get_strTab(k, lang)
            dlg = rt.RuleDialog(self.tab, self.tr, self.api, rv.template(self.api))
            act = rt._PartDialog(self.tab, self.tr, self.api)
            for box, part in ((dlg.trigger, 'trigger'), (act.box, 'action')):
                for kind in kinds[part]:
                    box._type.set(kind)
                    box._build(None)
                    self.root.update()
                    for win in (dlg, act):
                        rows = guiCL_fit.fit_report(win)
                        self.assertEqual(rows, [], [guiCL_fit.fit_line(f'{part} {kind} {lang}', r) for r in rows])
            act.destroy()
            dlg.destroy()


if __name__ == '__main__':
    unittest.main()
