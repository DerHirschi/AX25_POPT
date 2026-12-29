import cli  # noqa: F401  (import order: avoids circular imports)
"""PRIO 67 stage 2 (DEV-GUI/berichte/PRIO67_STUFE2_LISTEN.md, line DEV-Config): station and beacon settings drop the
old ContextMenu. Their text fields use the class menu (guiCL_text_menu: Cut / Copy / Paste / Select all), the byte
counters follow a paste or cut from the menu or the keys, and the C text field adds 'default text' to the class
menu. Nothing in these menus sends, disconnects or deletes."""
import os
import tkinter as tk
import unittest
from tkinter import scrolledtext  # noqa: F401  (loads tk.scrolledtext)
from unittest import mock
from tests.display_ok import display_ok

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ('gui/settings/guiStationSettings.py', 'gui/settings/guiBeaconSettings.py')


class TestSource(unittest.TestCase):

    def test_no_old_context_menu(self):
        for name in FILES:
            with open(os.path.join(REPO, name), encoding='utf-8') as file:
                text = file.read()
            self.assertNotIn('ContextMenu', text, name)
            self.assertNotIn('guiRightClick_Menu', text, name)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestTk(unittest.TestCase):

    def setUp(self):
        from gui.gui_classes import guiCL_text_menu
        self.text_menu = guiCL_text_menu
        self.root = tk.Tk()
        guiCL_text_menu.install(self.root)

    def tearDown(self):
        self.root.destroy()

    def _station(self):
        from gui.settings.guiStationSettings import StatSetTab
        tab = StatSetTab.__new__(StatSetTab)
        tab._getTabStr = lambda key: key
        for name in ('_c_text', '_bye_text', '_info_text', '_long_info_text', '_akt_info_text'):
            widget = tk.scrolledtext.ScrolledText(self.root, height=2)
            widget.pack()
            setattr(tab, name + '_ent', widget)
        for name in ('_c', '_b', '_i', '_li', '_a'):
            setattr(tab, name + '_text_count_var', tk.StringVar(self.root, value='--- Bytes'))
        tab._init_r_click_menu()
        return tab

    def _paste(self, widget, text):
        self.root.update()                  # widgets mapped: Tk's own <<Paste>> needs it
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        widget.focus_set()
        widget.event_generate('<<Paste>>')
        self.root.update()

    def test_station_fields_use_class_menu(self):
        tab = self._station()
        for widget in (tab._bye_text_ent, tab._info_text_ent, tab._long_info_text_ent, tab._akt_info_text_ent):
            self.assertFalse(self.text_menu.own_menu(widget))       # the class menu opens
        self.assertTrue(self.text_menu.own_menu(tab._c_text_ent))   # class menu + 'default text'

    def test_station_counter_follows_paste_and_cut(self):
        tab = self._station()
        self._paste(tab._info_text_ent, 'MD1ABC')
        self.assertEqual(tab._info_text_ent.get('1.0', 'end-1c'), 'MD1ABC')
        self.assertEqual(tab._i_text_count_var.get(), '6 Bytes')
        tab._info_text_ent.tag_add(tk.SEL, '1.0', '1.3')
        tab._info_text_ent.event_generate('<<Cut>>')
        self.root.update()
        self.assertEqual(tab._i_text_count_var.get(), '3 Bytes')

    def test_c_text_menu(self):
        tab = self._station()
        menus = []
        real_build = self.text_menu.build

        def build(widget):
            menu = real_build(widget)
            menu.tk_popup = lambda *a: None
            menus.append(menu)
            return menu

        event = mock.Mock(x_root=0, y_root=0)
        with mock.patch.object(self.text_menu, 'build', build):
            self.assertEqual(tab._c_text_menu(event), 'break')
        menu = menus[0]
        labels = [menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)
                  if menu.type(i) == 'command']
        self.assertEqual(labels[-1], 'default_text')
        self.assertEqual(len(labels), 5)            # cut, copy, paste, select all + default text
        with mock.patch.object(tab, '_chk_umbruch'):
            tab._c_text_ent.insert('1.0', 'x')
            tab._getTabStr = lambda key: 'MD1ABC C-Text' if key == 'default_ctext' else key
            menu.invoke(menu.index('end'))
        self.assertEqual(tab._c_text_ent.get('1.0', 'end-1c'), 'MD1ABC C-Text')

    def test_beacon_counter_follows_paste(self):
        from gui.settings.guiBeaconSettings import BeaconTab
        tab = BeaconTab.__new__(BeaconTab)
        tab.b_text_ent = tk.scrolledtext.ScrolledText(self.root, height=2)
        tab.b_text_ent.pack()
        tab._byte_count_var = tk.StringVar(self.root)
        tab._init_r_click_menu()
        self.assertFalse(self.text_menu.own_menu(tab.b_text_ent))
        self._paste(tab.b_text_ent, 'MD1ABC beacon')
        self.assertEqual(tab._byte_count_var.get(), '13/256 Bytes')


if __name__ == '__main__':
    unittest.main()
