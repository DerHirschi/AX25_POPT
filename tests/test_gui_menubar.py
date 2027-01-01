import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 11: menu bar of the main window (gui/guiMain/menubar_model.py, GuiUtilities.init_menubar).
No menu entry of the old menu bar is lost: each one is in the new bar or merged into one that is."""
import inspect
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain import menubar_model as mb

NEW_ACTIONS = {'show_monitor', 'font_bigger', 'font_smaller',    # new in menu 'View' (were keys only)
               'bbs_window',                                       # menu 'PMS/BBS': BBS window (PRIO 120)
               'converse_win',                                     # menu 'Network': converse window
               'dama_diag',                                        # menu 'Network': DAMA diagnosis (PRIO 46)
               'dx_mode',                                          # menu 'Network': DX mode (PRIO 53, optional)
               'modules',                                          # menu 'Settings': Modules … (N131 M3)
               'route_audit',                                      # menu 'Network': route audit (PRIO 73)
               'planner',                                          # menu 'Network': planner (PRIO 69 S4)
               'restart',                                          # menu 'Connections': restart PoPT (R43)
               'gui_only_close',                                   # menu 'Connections': close GUI only (R81)
               'remote_port_release',                              # 'Connections': release ports, remote (R83)
               'remote_reconnect',                                 # 'Connections': reconnect, remote (GUI-2-176)
               'qso_wrap', 'mon_wrap',                             # menu 'View': line wrap (PRIO 184 rest a)
               'cmd_log',                                          # menu 'Settings': command log (P184 rest c)
               'plot_export',                                      # menu 'Network': plot export (P184 rest e)
               'sysop_msg_all',                                    # menu 'Connections': message to all (P184 a)
               'remote_connect',                                   # menu 'Connections': remote GUI process (R71)
               'remote_switch', 'remote_back_local',               # menu 'Connections': N200 local <-> remote
               'remote_start_show',                                # menu 'Connections': N200 start choice switch
               'bbs_signatures',                                   # menu 'PMS/BBS': signatures (PRIO 86 M5)
               'bbs_files',                                        # menu 'PMS/BBS': received files (GUI-201)
               'uds_partners',                                     # menu 'Tools': UserDB sync partners (R65, admin)
               'net_lagebild',                                     # menu 'Network': audit on the Lagebild (R71 B2)
               'remote_gpio'}                                      # menu 'Network': remote GPIO (R72 PRIO 106)
LANGS = range(11)


class TestModel(unittest.TestCase):

    def test_nothing_lost(self):
        now = set(mb.actions())
        for old in mb.OLD_ACTIONS:
            with self.subTest(action=old):
                self.assertIn(mb.MERGED.get(old, old), now)

    def test_no_double_entry(self):
        acts = mb.actions()
        self.assertEqual(len(acts), len(set(acts)), [a for a in acts if acts.count(a) > 1])

    def test_only_known_actions(self):
        self.assertEqual(set(mb.actions()) - set(mb.OLD_ACTIONS), NEW_ACTIONS)

    def test_heads_in_order(self):
        heads = [mb.label(h, lambda k: get_strTab(k, 0)) for h, _items in mb.MENUBAR]
        self.assertEqual(heads, ['Verbindungen', 'Bearbeiten', 'Ansicht', 'Stationen', 'Netz', 'Dateien & Werkzeuge',
                                 'APRS', 'PMS/BBS', 'Einstellungen', 'Assistenten', 'Hilfe'])

    def test_texts_in_every_language(self):
        # an optional entry brings its text with its module (mb.OPTIONAL): checked only when it is there
        keys = {h for h, _i in mb.MENUBAR} | {lab for _h, lab, a, _k in mb.entries() if mb.available(a)}
        for key in keys:
            for lang in LANGS:
                with self.subTest(key=key, lang=lang):
                    text = mb.label(key, lambda k: get_strTab(k, lang))
                    self.assertTrue(text.strip())
                    self.assertNotEqual(text, key)

    def test_german_texts_of_sketch(self):
        de = {a: mb.label(lab, lambda k: get_strTab(k, 0)) for _h, lab, a, _k in mb.entries()}
        self.assertEqual(de['disconnect'], 'Trennen')
        self.assertEqual(de['quit'], 'Beenden')
        self.assertEqual(de['new_conn'], 'Neue Verbindung …')
        self.assertEqual(de['security'], 'Sicherheit …')
        self.assertEqual(de['coffee'], 'Kaffeemaschine ☕')
        en = {a: mb.label(lab, lambda k: get_strTab(k, 1)) for _h, lab, a, _k in mb.entries()}
        self.assertEqual(en['paste'], 'Paste')
        self.assertNotIn('Prescription', en['clear_qso'] + en['clear_all_qso'])

    def test_placement(self):
        where = {a: h for h, _l, a, _k in mb.entries()}
        self.assertEqual(where['security'], 'settings')
        self.assertEqual(where['right_level_editor'], 'settings')
        self.assertEqual(where['monitor_filter'], 'mb_view')
        self.assertEqual(where['coffee'], 'help')
        self.assertEqual(where['port_group'], 'settings')
        self.assertEqual(where['modules'], 'settings')
        for wizard in ('setup_center', 'wizard_port', 'wizard_beacon', 'wizard_aprs', 'wizard_node', 'wizard_netrom',
                       'wizard_converse', 'wizard_bbs', 'wizard_fwd', 'wizard_access', 'wizard_tnn'):
            self.assertEqual(where[wizard], mb.WIZARDS, wizard)     # PLAN-WIZARD-48: a menu of their own
        self.assertEqual(where['port_group_monitor'], 'mb_network')
        self.assertEqual(where['routing'], 'mb_network')
        self.assertEqual(where['converse_win'], 'mb_network')
        self.assertEqual(where['route_audit'], 'mb_network')

    def test_accelerators_are_bound(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        src = inspect.getsource(GuiUtilities.set_keybinds)
        for accel, seq in ((mb.ACCEL_NEW_CONN, '<Escape>'), (mb.ACCEL_NEW_CONN, '<Alt-c>'),
                           (mb.ACCEL_DISCONNECT, '<Alt-d>'), (mb.ACCEL_COPY, '<Control-c>'),
                           (mb.ACCEL_MONITOR, '<F12>'), (mb.ACCEL_FONT_UP, '<Control-plus>'),
                           (mb.ACCEL_FONT_DOWN, '<Control-minus>')):
            with self.subTest(accel=accel):
                self.assertIn(f"bind('{seq}'", src)


class TestBuild(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def _utils(self, view_mode=None):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = lambda k: get_strTab(k, 0)
        u._toplevelMng = mock.MagicMock()
        u._root_cl = mock.MagicMock(view_mode=view_mode)
        u._guiChannels = mock.MagicMock()
        return u

    def _menus(self, u):
        bar = u.menubar
        out = {}
        for i in range(bar.index('end') + 1):
            sub = self.root.nametowidget(bar.entrycget(i, 'menu'))
            items = []
            for j in range(sub.index('end') + 1):
                kind = sub.type(j)
                items.append((kind, '' if kind == 'separator' else sub.entrycget(j, 'label'),
                              '' if kind == 'separator' else sub.entrycget(j, 'accelerator')))
            out[bar.entrycget(i, 'label')] = items
        return out

    def test_every_action_has_a_callable(self):
        u = self._utils()
        acts = u._menu_actions()
        self.assertEqual(set(acts), set(mb.actions()))
        self.assertTrue(all(callable(f) for f in acts.values()))

    def test_bar_with_view_mode(self):
        vm = SimpleNamespace(fullscreen_var=tk.BooleanVar(self.root), menubar_var=tk.BooleanVar(self.root),
                             apply_menu_vars=lambda: None)
        u = self._utils(vm)
        u.init_menubar()
        menus = self._menus(u)
        self.assertEqual(len(menus), len(mb.MENUBAR))
        view = menus['Ansicht']
        # PRIO 184 (rest a): the two line wrap switches below full screen and menu bar
        self.assertEqual([lab for kind, lab, _a in view if kind == 'checkbutton'],
                         ['Vollbild', 'Menüleiste', 'QSO-Umbruch bei 100 Zeichen', 'Monitor-Zeilenumbruch'])
        self.assertEqual(view[0][1:], ('Monitor', 'F12'))
        self.assertIn(('command', 'Trennen', 'Alt+D'), menus['Verbindungen'])
        self.assertNotIn('Block List', [lab for items in menus.values() for _k, lab, _a in items])
        self.assertNotIn('Dual-Port', [lab for items in menus.values() for _k, lab, _a in items])
        commands = sum(1 for items in menus.values() for kind, _l, _a in items if kind == 'command')
        # N200: the start choice switch is a checkbutton; the way back to local only in a remote window
        self.assertEqual(commands, len([a for a in mb.actions() if mb.available(a) and a not in mb.CHECK_ACTIONS
                                        and mb.for_window(a, False)]))

    def test_bar_without_view_mode(self):
        u = self._utils()
        u.init_menubar()
        self.assertFalse([1 for _k, lab, _a in self._menus(u)['Ansicht'] if lab == 'Vollbild'])

    def test_commands_call_the_old_targets(self):
        u = self._utils()
        acts = u._menu_actions()
        acts['security']()
        u._toplevelMng.open_security_win.assert_called_once_with()
        acts['port_group']()
        u._toplevelMng.open_window.assert_called_with('port_group')
        acts['port_group_monitor']()
        u._toplevelMng.open_window.assert_called_with('dualPort_monitor')
        acts['show_monitor']()
        u._root_cl.switch_channel.assert_called_once_with(0)


if __name__ == '__main__':
    unittest.main()
