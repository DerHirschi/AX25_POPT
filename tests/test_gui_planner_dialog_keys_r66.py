"""R66 pre-RC sweep (DEV-GUI-2): the planner's 'For how long?' (_SuspendDialog) and options (_OptionsDialog)
dialogs keep the keyboard like the rule dialogs (R65): the first field takes the focus, Enter = OK (on a button:
that button), Esc = cancel. Before, Enter did nothing and the focus stayed in the planner. Needs a display."""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest

from schedule import plan_view as M
from test_gui_planner_window import TestPlannerWindow, w


def _close(dlg):
    try:
        if dlg.winfo_exists():
            dlg.destroy()
    except Exception:
        pass                            # the window's root is gone already


class PlannerDialogKeysTest(unittest.TestCase):
    setUp = TestPlannerWindow.setUp            # the window with a real planner, not its tests
    tearDown = TestPlannerWindow.tearDown

    def spin(self, n=6):
        for _ in range(n):
            self.win.update()

    def key(self, widget, seq):
        widget.focus_force()
        self.spin(2)
        widget.event_generate(seq)
        self.spin()

    def suspend(self):
        dlg = w._SuspendDialog(self.win, self.win.tr, 'MD2XXX beacon')
        self.addCleanup(_close, dlg)
        self.spin()
        return dlg

    def options(self):
        dlg = w._OptionsDialog(self.win, self.win.tr, M.options_from_cfg({}))
        self.addCleanup(_close, dlg)
        self.spin()
        return dlg

    def focus_of(self, dlg):
        """ the widget the dialog gives the focus to (Tk keeps it per toplevel, also while another app has it) """
        return str(dlg.tk.call('focus', '-lastfor', dlg._w))

    def test_suspend_first_field_has_the_focus(self):
        dlg = self.suspend()
        self.assertIsNotNone(dlg.first)
        self.assertEqual(self.focus_of(dlg), str(dlg.first))

    def test_options_first_field_has_the_focus(self):
        dlg = self.options()
        self.assertIsNotNone(dlg.first)
        self.assertEqual(self.focus_of(dlg), str(dlg.first))

    def test_suspend_return_is_ok(self):
        dlg = self.suspend()
        self.key(dlg.first, '<Return>')
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual(dlg.result, M.SUSPEND_CHOICES[0])

    def test_suspend_escape_cancels(self):
        dlg = self.suspend()
        self.key(dlg.first, '<Escape>')
        self.assertFalse(dlg.winfo_exists())
        self.assertIsNone(dlg.result)

    def test_options_return_is_ok_with_the_values(self):
        dlg = self.options()
        dlg._refresh.set('4')
        self.key(dlg.refresh_box, '<KP_Enter>')
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual(dlg.result['gui_refresh_s'], '4')

    def test_options_escape_cancels(self):
        dlg = self.options()
        self.key(dlg.first, '<Escape>')
        self.assertFalse(dlg.winfo_exists())
        self.assertIsNone(getattr(dlg, 'result', None))


if __name__ == '__main__':
    unittest.main()
