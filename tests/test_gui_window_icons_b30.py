import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""B30 (gap audit group B, PRIO 136 c, user 29.12. before release): the PoPT logo in the title bar of EVERY window.
Before, the main window set iconphoto(False, ...) - not handed down - and ~38 of 81 files with a Toplevel showed no
icon. Now every Tk root sets it as the DEFAULT icon (popt_logo.set_window_icon(root, default=True)): every later
Toplevel, dialog and message box of that root has it, without a call of its own.
Guard: every tk.Tk() under gui/ sits in a file that sets the default icon (a demo under __main__ excepted); the
main window does not set a window-only icon any more; at run time a new Toplevel of such a root has the logo."""
import ast
import inspect
import os
import tkinter as tk
import unittest
from unittest import mock

from gui import popt_logo

GUI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'gui')
# a tk.Tk() that is no PoPT window: the demo app of a module (run only by hand)
DEMO_ROOTS = {'gui/gui_classes/guiCL_status_icons.py': 'TestApp, a demo run by hand'}
DEFAULT_ICON_CALLS = ('set_window_icon', 'set_popt_icon')


def _roots_and_defaults(path):
    with open(path, encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    roots, defaults = [], False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fnc = node.func
        name = fnc.attr if isinstance(fnc, ast.Attribute) else getattr(fnc, 'id', '')
        if name == 'Tk' and isinstance(fnc, ast.Attribute) and getattr(fnc.value, 'id', '') in ('tk', 'tkinter'):
            roots.append(node.lineno)
        if name in DEFAULT_ICON_CALLS and any(k.arg == 'default' for k in node.keywords):
            defaults = True
    return roots, defaults


class TestGuard(unittest.TestCase):
    def test_every_root_sets_the_default_icon(self):
        missing = []
        for folder, _dirs, files in os.walk(GUI_DIR):
            for name in files:
                if not name.endswith('.py'):
                    continue
                path = os.path.join(folder, name)
                rel = os.path.relpath(path, os.path.dirname(GUI_DIR)).replace(os.sep, '/')
                roots, defaults = _roots_and_defaults(path)
                if roots and not defaults and rel not in DEMO_ROOTS:
                    missing.append(f'{rel}:{roots[0]}')
        self.assertEqual(missing, [], 'a tk.Tk() without set_window_icon(root, default=True)')

    def test_main_window_hands_it_down(self):
        try:
            from gui.guiMain.guiMain import PoPT_GUI_Main
        except ImportError as ex:           # aprslib and friends: the test hosts have them
            self.skipTest(f'main window not importable here: {ex}')
        src = inspect.getsource(PoPT_GUI_Main)      # the icon is set in _init_and_run
        self.assertIn('set_window_icon(self.main_win, default=True)', src)
        self.assertNotIn('iconphoto(False', src)


class TestRunTime(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_default_reaches_a_later_toplevel(self):
        """ Linux: favicon.ico is refused, the logo goes as iconphoto -default """
        calls = []
        real = tk.Wm.wm_iconphoto
        with mock.patch.object(tk.Wm, 'iconphoto', lambda win, default, *img: calls.append(default)
                               or real(win, default, *img)), \
                mock.patch.object(tk.Wm, 'iconbitmap', side_effect=tk.TclError('no ico here')):
            self.assertTrue(popt_logo.set_window_icon(self.root, default=True))
        self.assertEqual(calls, [True])
        top = tk.Toplevel(self.root)
        self.root.update_idletasks()
        try:
            images = self.root.tk.call('wm', 'iconphoto', str(top))
        except tk.TclError:
            self.skipTest('this Tk cannot tell the icon of a window')
        self.assertTrue(images, 'a new Toplevel has no icon')

    def test_wizard_root_hands_it_down(self):
        from gui.wizard import tk_wizard
        src = inspect.getsource(tk_wizard)
        self.assertIn('set_popt_icon(self.win, default=self._own_root)', src)


if __name__ == '__main__':
    unittest.main()
