import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G6: full screen (F11) and menu bar on/off (Ctrl+F11), stored in gui_main_parm."""
import tkinter as tk
import unittest
from unittest import mock

from cfg.string_tab import STR_TABLE
from gui.guiMain.guiMain_ViewMode import ViewMode, KEY_FULLSCREEN, KEY_MENUBAR


class TestViewMode(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.menubar = tk.Menu(self.root, tearoff=False)
        self.menubar.add_command(label='x')
        self.root.config(menu=self.menubar)
        self.vm = ViewMode(self.root, lambda: self.menubar)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_menubar_toggle(self):
        self.assertTrue(self.vm.menubar_var.get())
        self.vm.toggle_menubar()
        self.assertFalse(self.vm.menubar_var.get())
        self.assertEqual(str(self.root.cget('menu')), '')
        self.vm.toggle_menubar()
        self.assertTrue(self.vm.menubar_var.get())
        self.assertEqual(str(self.root.cget('menu')), str(self.menubar))

    def test_fullscreen_toggle(self):
        # xvfb has no window manager, so X11 never grants full screen: check the request sent to Tk
        with mock.patch.object(self.root, 'attributes') as attrs:
            self.vm.toggle_fullscreen()
            self.assertTrue(self.vm.fullscreen_var.get())
            attrs.assert_called_with('-fullscreen', True)
            self.vm.toggle_fullscreen()
            self.assertFalse(self.vm.fullscreen_var.get())
            attrs.assert_called_with('-fullscreen', False)

    def test_menu_checkbuttons_apply(self):
        self.vm.menubar_var.set(False)          # what a menu checkbutton does before its command
        self.vm.apply_menu_vars()
        self.assertEqual(str(self.root.cget('menu')), '')

    def test_save_load_roundtrip(self):
        self.vm.set_fullscreen(True)
        self.vm.set_menubar(False)
        cfg = {}
        self.vm.save(cfg)
        self.assertEqual(cfg, {'gui_cfg_fullscreen': True, 'gui_cfg_menubar': False})
        vm2 = ViewMode(self.root, lambda: self.menubar)
        vm2.load(cfg)
        self.assertTrue(vm2.fullscreen_var.get())
        self.assertFalse(vm2.menubar_var.get())

    def test_old_config_defaults(self):
        self.vm.load({})                        # config from before G6
        self.assertFalse(self.vm.fullscreen_var.get())
        self.assertTrue(self.vm.menubar_var.get())

    def test_no_menubar_yet_stays_on(self):
        vm = ViewMode(self.root, lambda: None)
        vm.set_menubar(False)
        self.assertTrue(vm.menubar_var.get())

    def test_keys_bound(self):
        self.vm.bind_keys()
        self.assertTrue(self.root.bind(KEY_FULLSCREEN))
        self.assertTrue(self.root.bind(KEY_MENUBAR))


class TestTexts(unittest.TestCase):
    def test_eleven_languages(self):
        for key in ('view_fullscreen', 'view_menubar'):
            self.assertEqual(len(STR_TABLE[key]), 11)
            self.assertTrue(all(STR_TABLE[key]))


class TestMenubarWayBack(unittest.TestCase):
    """GUI-31: hiding the menu bar shows a hint once; a right-click menu brings it back with the mouse."""
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.menubar = tk.Menu(self.root, tearoff=False)
        self.menubar.add_command(label='x')
        self.root.config(menu=self.menubar)
        self.hints = []
        self.vm = ViewMode(self.root, lambda: self.menubar, notify=lambda: self.hints.append(1))

    def tearDown(self):
        self.root.destroy()

    def test_hint_once_per_hide(self):
        self.vm.toggle_menubar()                       # Ctrl+F11
        self.assertEqual(len(self.hints), 1)
        self.vm.set_menubar(False)                     # already hidden: no second hint
        self.assertEqual(len(self.hints), 1)
        self.vm.set_menubar(True)
        self.assertEqual(len(self.hints), 1)
        self.vm.menubar_var.set(False)                 # menu checkbutton path: var first, then apply
        self.vm.apply_menu_vars()
        self.assertEqual(len(self.hints), 2)

    def test_hint_when_loaded_hidden(self):
        self.vm.load({'gui_cfg_menubar': False})
        self.assertEqual(len(self.hints), 1)

    def test_right_click_entry_shows_menubar(self):
        from gui.gui_classes.guiRightClick_Menu import ContextMenu
        txt = tk.Text(self.root)
        men = ContextMenu(txt)
        men.add_check('Menu bar', self.vm.menubar_var, self.vm.apply_menu_vars, accelerator='Ctrl+F11')
        self.vm.set_menubar(False)
        men._menu.invoke(0)                            # the mouse click on the entry
        self.assertTrue(self.vm.menubar_var.get())
        self.assertEqual(str(self.root.cget('menu')), str(self.menubar))
        men._menu.invoke(0)
        self.assertEqual(str(self.root.cget('menu')), '')

    def test_hint_text(self):
        de, en = STR_TABLE['menubar_hidden_hint'][:2]
        self.assertIn('Ctrl+Shift+M', de)
        self.assertIn('Ctrl+Shift+M', en)

    def test_second_key(self):
        """GUI-32: Xfce takes Ctrl+F11 (workspace 11); Ctrl+Shift+M toggles the menu bar as well."""
        from gui.guiMain.guiMain_ViewMode import KEY_MENUBAR_2
        self.vm.bind_keys()
        bound = self.root.bind()
        for key in KEY_MENUBAR_2 + (KEY_MENUBAR,):
            self.assertIn(key.replace('Key-', ''), [b.replace('Key-', '') for b in bound], key)
        self.root.update()
        self.root.focus_force()
        self.root.event_generate('<Control-Key-M>', when='now')
        self.assertFalse(self.vm.menubar_var.get())
        self.root.event_generate('<Control-Key-M>', when='now')
        self.assertTrue(self.vm.menubar_var.get())


if __name__ == '__main__':
    unittest.main()
