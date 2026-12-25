"""R65 GUI-2 (bug hunt 155): keyboard of the rule dialogs (gui/planner/rules_tab.py): the first field has the
focus when the dialog opens, Enter is OK, Esc is Cancel, Enter on a button presses that button, Enter in a
multi-line field stays a new line. Stand-in of rule_api: tests/fake_rule_api.py; calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.planner import rules_tab as rt
from tests.fake_rule_api import FakeRuleApi


class RuleDialogKeysTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1)
        p.start()
        self.addCleanup(p.stop)
        self.api = FakeRuleApi()
        self.tr = lambda k: get_strTab(k, 1)

    def pump(self):
        for _ in range(5):
            self.root.update()

    def alive(self, w):
        try:
            return bool(w.winfo_exists())
        except tk.TclError:
            return False

    def key(self, widget, seq):
        widget.focus_force()
        self.pump()
        widget.event_generate(seq)
        self.pump()

    def test_new_rule_focus_on_id(self):
        dlg = rt.RuleDialog(self.root, self.tr, self.api)
        self.pump()
        f = dlg.focus_lastfor()
        self.assertIsInstance(f, ttk.Entry)
        self.assertEqual(str(f.cget('textvariable')), str(dlg._id_var))

    def test_edit_rule_focus_on_name(self):
        dlg = rt.RuleDialog(self.root, self.tr, self.api, self.api.get_rule('morning'))
        self.pump()
        self.assertEqual(str(dlg.focus_lastfor().cget('textvariable')), str(dlg._name_var))

    def test_enter_is_ok(self):
        dlg = rt.RuleDialog(self.root, self.tr, self.api, self.api.get_rule('morning'))
        self.pump()
        with mock.patch.object(dlg, '_ok') as ok:
            self.key(dlg.focus_lastfor(), '<Return>')
        ok.assert_called_once_with()
        self.key(dlg.focus_lastfor(), '<Return>')       # the real OK: a valid rule closes with a result
        self.assertFalse(self.alive(dlg))
        self.assertEqual(dlg.result['id'], 'morning')

    def test_esc_is_cancel(self):
        dlg = rt.RuleDialog(self.root, self.tr, self.api, self.api.get_rule('morning'))
        self.pump()
        self.key(dlg.focus_lastfor(), '<Escape>')
        self.assertFalse(self.alive(dlg))
        self.assertIsNone(dlg.result)

    def test_enter_on_button_presses_it(self):
        dlg = rt.RuleDialog(self.root, self.tr, self.api, self.api.get_rule('morning'))
        self.pump()
        pressed = []
        btn = ttk.Button(dlg, text='x', command=lambda: pressed.append(1))
        btn.pack()
        with mock.patch.object(dlg, '_ok') as ok:
            self.key(btn, '<Return>')
        self.assertEqual(pressed, [1])
        ok.assert_not_called()

    def test_enter_in_text_stays_newline(self):
        dlg = rt.RuleDialog(self.root, self.tr, self.api, self.api.get_rule('morning'))
        self.pump()
        text = tk.Text(dlg, height=2)
        text.pack()
        with mock.patch.object(dlg, '_ok') as ok:
            self.key(text, '<Return>')
        ok.assert_not_called()
        self.assertEqual(text.get('1.0', 'end-1c'), '\n')

    def test_part_dialog_keys(self):
        dlg = rt._PartDialog(self.root, self.tr, self.api, {'type': 'sysop_msg', 'text': 'MD1XXX QRV'})
        self.pump()
        first = dlg.focus_lastfor()
        self.assertIsInstance(first, (ttk.Entry, ttk.Combobox, ttk.Checkbutton))
        self.assertIsNot(first, dlg)
        self.key(first, '<Return>')
        self.assertFalse(self.alive(dlg))
        self.assertEqual((dlg.result['type'], dlg.result['text']), ('sysop_msg', 'MD1XXX QRV'))
        dlg = rt._PartDialog(self.root, self.tr, self.api)
        self.pump()
        self.key(dlg.focus_lastfor(), '<Escape>')
        self.assertFalse(self.alive(dlg))
        self.assertIsNone(dlg.result)


if __name__ == '__main__':
    unittest.main()
