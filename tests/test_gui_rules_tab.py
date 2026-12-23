"""B2 / A19: the rule editor tab of the planner window (gui/planner/rules_tab.py) with Tk and a stand-in of
rule_api (tests/fake_rule_api.py). Calls are free inventions (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.planner import rules_tab as rt
from tests.fake_rule_api import FakeRuleApi


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class RulesTabTest(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.lang = 1
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang)
        p.start()
        self.addCleanup(p.stop)
        self.api = FakeRuleApi()
        self.tr = lambda k: get_strTab(k, self.lang)
        self.tab = rt.RulesTab(self.root, self.tr, api_getter=lambda: self.api)
        self.tab.pack(fill=tk.BOTH, expand=True)
        self.root.update_idletasks()

    def state(self, btn):
        return str(btn.cget('state'))

    def test_rt01_list_and_buttons(self):
        self.assertEqual(self.tab.tree.get_children(), ('morning', 'imp1', 'gpio_alarm', 'rejected:bad1'))
        self.tab.tree.selection_set('morning')
        self.root.update()
        self.assertEqual([self.state(b) for b in (self.tab.btn_on, self.tab.btn_off, self.tab.btn_delete)],
                         ['disabled', 'normal', 'normal'])
        for iid in ('rejected:bad1', 'gpio_alarm'):                    # rejected; built in: view only
            self.tab.tree.selection_set(iid)
            self.root.update()
            self.assertEqual([self.state(b) for b in (self.tab.btn_edit, self.tab.btn_on, self.tab.btn_delete)],
                             ['disabled'] * 3, iid)

    def test_rt02_imported_needs_confirm(self):
        """ Security SOLL-1: confirm_text before an imported rule is switched on; No switches nothing """
        self.tab.tree.selection_set('imp1')
        self.root.update()
        with mock.patch.object(rt.messagebox, 'askyesno', return_value=False) as ask:
            self.tab.on_switch_on()
        self.assertIn('cli GO', ask.call_args[0][1])
        self.assertIn('MD1XXX', ask.call_args[0][1])
        self.assertEqual(self.api.calls, [])
        with mock.patch.object(rt.messagebox, 'askyesno', return_value=True):
            self.tab.on_switch_on()
        self.assertEqual(self.api.calls, [('on', 'imp1', 'GUI', True)])
        self.assertTrue(self.api.rules['imp1']['enabled'])

    def test_rt03_off_and_delete(self):
        self.tab.tree.selection_set('morning')
        self.tab.on_switch_off()
        with mock.patch.object(rt.messagebox, 'askyesno', return_value=True):
            self.tab.tree.selection_set('morning')
            self.tab.on_delete()
        self.assertEqual(self.api.calls, [('off', 'morning', 'GUI'), ('delete', 'morning', 'GUI')])
        self.assertNotIn('morning', self.tab.tree.get_children())

    def test_rt04_dialog_collect_and_check(self):
        dlg = rt.RuleDialog(self.tab, self.tr, self.api, self.api.get_rule('morning'))
        rule, problems = dlg.collect()
        self.assertEqual(problems, [])
        self.assertEqual((rule['trigger'], rule['actions']), ({'type': 'time', 'at': '07:00'},
                                                               [{'type': 'beacon', 'beacon_id': '1:MD1XXX>BEACON'}]))
        self.assertTrue(dlg.check())
        self.assertIn('send brake', dlg._note.get())
        dlg.trigger._vars['at'].set('7')
        self.assertFalse(dlg.check())
        dlg._actions = []
        self.assertIn(self.tr('rl_need_action'), dlg.collect()[1])
        dlg.destroy()

    def test_rt05_new_rule_through_dialog(self):
        def fake_ask(dlg):
            dlg._id_var.set('evening')
            dlg.trigger._vars['at'].set('19:30')
            dlg._actions = [{'type': 'sysop_msg', 'text': 'MD1XXX QRV'}]
            dlg._ok()
            return dlg.result
        with mock.patch.object(rt.RuleDialog, 'ask', fake_ask):
            self.tab.on_new()
        self.assertEqual(self.api.calls, [('add', 'evening', 'GUI')])
        self.assertEqual(self.api.rules['evening']['trigger'], {'type': 'time', 'at': '19:30'})
        self.assertIn('evening', self.tab.tree.get_children())

    def test_rt08_brake_fields(self):
        """ SCHEDULER-19 (2): the brake is set in the dialog; out of bounds stops OK (counter-check) """
        dlg = rt.RuleDialog(self.tab, self.tr, self.api, self.api.get_rule('morning'))
        self.assertEqual((dlg._brake_min.get(), dlg._brake_hour.get()), ('600', '6'))       # defaults
        dlg._brake_min.set('120')
        dlg._brake_hour.set('4')
        rule, problems = dlg.collect()
        self.assertEqual((problems, rule['brake']), ([], dict(min_interval_s=120, max_per_hour=4)))
        dlg._brake_min.set('5')
        self.assertIn(self.tr('rl_bad_brake_min'), dlg.collect()[1])
        self.assertFalse(dlg.check())
        dlg.destroy()

    def test_rt09_stored_rejected_rule_editable(self):
        """ SCHEDULER-19 (1): a stored rule the core rejects can be edited and deleted, not switched on """
        self.api.rules['morning']['rejected'] = 'port 9 unknown'
        self.tab.refresh()
        self.tab.tree.selection_set('morning')
        self.root.update()
        self.assertEqual([self.state(b) for b in (self.tab.btn_edit, self.tab.btn_on, self.tab.btn_delete)],
                         ['normal', 'disabled', 'normal'])
        self.assertEqual(self.tab.tree.item('morning', 'values')[2], 'port 9 unknown')

    def test_rt10_mqtt_may_transmit(self):
        """ R43: 'MQTT may transmit' only for an MQTT trigger, warns when ticked (shows only), stored only there """
        dlg = rt.RuleDialog(self.tab, self.tr, self.api, self.api.get_rule('morning'))
        self.assertEqual(str(dlg.mqtt_box.cget('state')), 'disabled')                  # time trigger
        dlg._mqtt_radio.set(True)
        self.assertFalse(dlg.collect()[0]['mqtt_radio_ok'])                              # counter-check
        dlg.trigger._type.set('mqtt')
        dlg.trigger._build(None)
        dlg.trigger._vars['topic'].set('popt/md1xxx/go')
        self.assertEqual(str(dlg.mqtt_box.cget('state')), 'normal')
        dlg._mqtt_radio.set(False)
        with mock.patch.object(rt.messagebox, 'showwarning') as warn:
            dlg.mqtt_box.invoke()
        self.assertTrue(dlg._mqtt_radio.get())
        self.assertIn('MQTT', warn.call_args[0][1])
        rule, problems = dlg.collect()
        self.assertEqual((problems, rule['mqtt_radio_ok']), ([], True))
        with mock.patch.object(rt.messagebox, 'showwarning') as warn:
            dlg.mqtt_box.invoke()                                                        # off: no warning
        self.assertFalse(warn.called or dlg.collect()[0]['mqtt_radio_ok'])
        dlg.destroy()

    def test_rt06_without_api(self):
        tab = rt.RulesTab(self.root, self.tr, api_getter=lambda: None)
        self.assertIn('⚠', tab.note.get())
        self.assertEqual(self.state(tab.btn_new), 'disabled')
        tab.on_new()                                                 # nothing happens

    def test_rt07_fits_in_every_language(self):
        """ GUI rule: no scrolling frame; dialog and tab fit at 1280x720 in all 11 languages """
        from gui.gui_classes import guiCL_fit
        for lang in range(11):
            self.lang = lang
            dlg = rt.RuleDialog(self.tab, self.tr, self.api, self.api.get_rule('imp1'))
            self.root.deiconify()                                    # a transient of a withdrawn master stays unmapped
            self.root.update()
            rows = guiCL_fit.fit_report(dlg)
            self.assertEqual(rows, [], [guiCL_fit.fit_line(f'rule dialog {lang}', r) for r in rows])
            dlg.destroy()


if __name__ == '__main__':
    unittest.main()
