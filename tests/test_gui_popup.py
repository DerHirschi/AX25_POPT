import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""User report 2.127.58 (Linux/Xfce): right-click menus stayed open on a click beside them. All menus open through
gui/gui_classes/guiCL_popup.popup_menu, which keeps Tk's grab on X11 (that grab closes the menu on a click
outside) and releases it afterwards on Windows/macOS as before."""
import os
import re
import tkinter as tk
import unittest
from unittest import mock

from gui.gui_classes.guiCL_popup import popup_menu

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fake_menu(system: str, fail: bool = False):
    menu = mock.MagicMock()
    menu.tk.call.return_value = system
    if fail:
        menu.tk_popup.side_effect = tk.TclError('closing')
    return menu


class TestPopupMenu(unittest.TestCase):
    def test_x11_keeps_the_grab(self):
        menu = _fake_menu('x11')
        self.assertTrue(popup_menu(menu, 10, 20))
        menu.tk_popup.assert_called_once_with(10, 20)
        menu.grab_release.assert_not_called()

    def test_windows_and_macos_release_as_before(self):
        for system in ('win32', 'aqua'):
            with self.subTest(system):
                menu = _fake_menu(system)
                self.assertTrue(popup_menu(menu, 1, 2))
                menu.grab_release.assert_called_once_with()

    def test_failed_post(self):
        for system in ('x11', 'win32'):
            with self.subTest(system):
                menu = _fake_menu(system, fail=True)
                self.assertFalse(popup_menu(menu, 1, 2))
                self.assertEqual(menu.grab_release.called, system != 'x11')

    def test_every_menu_uses_it(self):
        """no tk_popup and no grab_release right after it outside the helper (the old pattern)"""
        found = []
        for base in ('gui',):
            for folder, _dirs, files in os.walk(os.path.join(ROOT, base)):
                for name in files:
                    if not name.endswith('.py') or name == 'guiCL_popup.py':
                        continue
                    path = os.path.join(folder, name)
                    with open(path, encoding='utf-8') as f:
                        text = f.read()
                    code = re.sub(r'(?s)""".*?"""', '', text)
                    if re.search(r'\.tk_popup\(', code):
                        found.append(os.path.relpath(path, ROOT))
        self.assertEqual(found, [])


class TestRealGrab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        if self.root.tk.call('tk', 'windowingsystem') != 'x11':
            self.root.destroy()
            self.skipTest('X11 only')
        self.root.geometry('300x200+20+20')
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label='A')
        self.root.update()

    def tearDown(self):
        try:
            self.root.tk.call('tk::MenuUnpost', '')
        except tk.TclError:
            pass
        self.root.destroy()

    def test_posted_menu_holds_the_grab_until_closed(self):
        self.assertTrue(popup_menu(self.menu, 60, 60))
        self.root.update()
        self.assertTrue(self.menu.winfo_ismapped())
        self.assertEqual(str(self.root.grab_current()), str(self.menu))     # a click outside goes to the menu
        self.root.tk.call('tk::MenuUnpost', str(self.menu))                 # what Tk does on that click / Escape
        self.root.update()
        self.assertFalse(self.menu.winfo_ismapped())
        self.assertIsNone(self.root.grab_current())                         # nothing left blocking the window


if __name__ == '__main__':
    unittest.main()
