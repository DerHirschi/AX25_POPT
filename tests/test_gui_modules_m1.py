"""
M1 of the GUI modules (N131): the menu bar shows only the entries of the modules shown (a menu without entries
goes away), open_window gives the hint 'Show module' for a window of a hidden module, the GUI follows without a
restart. Condition of the coordination: the factory value 'all' leaves the menu bar exactly as before.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from unittest import mock

import gui.gui_modules as gm
from fnc.str_fnc import get_strTab
from gui.guiMain import menubar_model as mb
from gui.guiMain import module_hint

TERM = {'profile': 'term', 'on': []}
ALL = {'profile': 'all', 'on': []}


def dump(menubar):
    """ the menu tree as text: head, then each entry (type, label, accelerator) """
    out = []
    end = menubar.index('end')
    for i in range(0 if end is None else end + 1):
        out.append(('cascade', menubar.entrycget(i, 'label')))
        sub = menubar.nametowidget(menubar.entrycget(i, 'menu'))
        send = sub.index('end')
        for j in range(0 if send is None else send + 1):
            kind = sub.type(j)
            label = '' if kind == 'separator' else sub.entrycget(j, 'label')
            acc = '' if kind == 'separator' else sub.entrycget(j, 'accelerator')
            out.append((kind, label, acc))
    return out


def gui_only_label(tr, gui_only):
    """ R81 'close GUI only': its text depends on the start (a console or not, PoPT_GUI_Main(gui_only=...)) - greyed
    with the reason in the label; the comparison takes the state the menu was built with """
    from gui.guiMain.guiMain_Utilities import GUI_ONLY_REASONS
    if gui_only == 'ok':
        return tr('gui_only_quit')
    return tr(GUI_ONLY_REASONS.get(gui_only if isinstance(gui_only, str) else '', 'gui_only_off_no_console'))


def expected_all(tr, gui_only='ok'):
    """ the tree built straight from MENUBAR, as before N131 (no view mode: no check entries) """
    out = []
    for head, items in mb.MENUBAR:
        out.append(('cascade', mb.label(head, tr)))
        for it in items:
            if it is mb.SEP:
                out.append(('separator', '', ''))
            elif it == mb.CHECK_VIEW:
                continue
            elif not mb.for_window(it[1], False):
                continue                    # N200: an entry of the remote window only
            elif it[1] == mb.GUI_ONLY:
                out.append(('command', gui_only_label(tr, gui_only), it[2] if len(it) > 2 else ''))
            elif it[1] in mb.CHECK_ACTIONS:
                out.append(('checkbutton', mb.label(it[0], tr), ''))
            elif mb.available(it[1]):
                out.append(('command', mb.label(it[0], tr), it[2] if len(it) > 2 else ''))
    return out


class TestShownMenubarPure(unittest.TestCase):
    def test_all_is_the_menubar_itself(self):
        self.assertIs(mb.shown_menubar(lambda a: gm.is_on('menu', a, ALL)), mb.MENUBAR)
        self.assertIs(mb.shown_menubar(lambda a: gm.is_on('menu', a, None)), mb.MENUBAR)     # key missing

    def test_term(self):
        bar = mb.shown_menubar(lambda a: gm.is_on('menu', a, TERM))
        heads = [h for h, _ in bar]
        self.assertEqual(heads, ['connections', 'edit', 'mb_view', 'mb_stations', 'settings', mb.WIZARDS, 'help'])
        for head, items in bar:
            self.assertIsNot(items[0], mb.SEP, head)
            self.assertIsNot(items[-1], mb.SEP, head)
            self.assertFalse(any(a is mb.SEP and b is mb.SEP for a, b in zip(items, items[1:])), head)
        settings = dict(bar)['settings']
        self.assertEqual([it[1] for it in settings if isinstance(it, tuple)],
                         ['settings', 'modules'])
        self.assertEqual([it[1] for it in dict(bar)[mb.WIZARDS] if isinstance(it, tuple)],
                         ['setup_center', 'wizard_port', 'wizard_beacon'])

    def test_untouched_menus_are_the_same_objects(self):
        bar = dict(mb.shown_menubar(lambda a: gm.is_on('menu', a, TERM)))
        self.assertIs(bar['edit'], dict(mb.MENUBAR)['edit'])


class _TkBase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.cfg = ALL
        p = mock.patch.object(module_hint, 'modules_cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.tr = lambda k: get_strTab(k, 0)


class TestMenubarTk(_TkBase):
    def utils(self, gui_only='ok'):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = self.tr
        u._toplevelMng = mock.MagicMock()
        u._root_cl = mock.MagicMock(view_mode=None, gui_only=gui_only)     # R81: not from the TTY of the host
        u._guiChannels = mock.MagicMock()
        return u

    def test_all_byte_for_byte(self):
        u = self.utils()
        u.init_menubar()
        self.assertEqual(dump(u.menubar), expected_all(self.tr))

    def test_all_byte_for_byte_gui_only_greyed(self):
        """ R81: without a console 'close GUI only' is greyed with its reason - the rest byte for byte """
        for state in ('no_console', 'no_prompt', None):
            with self.subTest(gui_only=state):
                u = self.utils(gui_only=state)
                u.init_menubar()
                self.assertEqual(dump(u.menubar), expected_all(self.tr, state))
                self.assertNotEqual(dump(u.menubar), expected_all(self.tr))             # counter-check

    def test_term_and_rebuild_without_restart(self):
        u = self.utils()
        u.init_menubar()
        before = u.menubar
        self.cfg = TERM
        u.init_menubar()
        self.assertFalse(before.winfo_exists())                    # the old bar is gone
        labels = [e[1] for e in dump(u.menubar)]
        self.assertNotIn('APRS', labels)
        self.assertNotIn('PMS/BBS', labels)
        self.assertIn(self.tr('mb_mh'), labels)
        self.assertNotEqual(dump(u.menubar), expected_all(self.tr))     # counter-check
        self.cfg = ALL
        u.init_menubar()
        self.assertEqual(dump(u.menubar), expected_all(self.tr))


class TestOpenWindow(_TkBase):
    def manager(self):
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager

        class Manager(ToplevelManager):
            def __getattr__(self, name):            # no window open yet
                if name.startswith('__'):
                    raise AttributeError(name)
                return None
        tm = object.__new__(Manager)
        tm._gui_root = mock.MagicMock(main_win=self.root)
        tm.planner_win = None
        return tm

    def test_hidden_module_gives_the_hint(self):
        self.cfg = TERM
        tm = self.manager()
        with mock.patch('gui.guiMain.guiMain_ToplevelManager.PlannerWin') as win, \
                mock.patch.object(module_hint, 'ModuleHint') as hint:
            tm.open_window('planner')
        win.assert_not_called()
        self.assertEqual(hint.call_args[0][1], 'auto')

    def test_one_hint_per_module(self):
        """ GUI-2 NIT 1: asked twice, the open hint comes to the front """
        self.cfg = TERM
        tm = self.manager()
        with mock.patch.object(module_hint, 'ModuleHint') as hint:
            hint.return_value.winfo_exists.return_value = True
            tm.open_window('planner')
            tm.open_window('dx_mode')                       # same module 'auto'
        hint.assert_called_once()
        hint.return_value.lift.assert_called_once()

    def test_counter_check_all_opens(self):
        tm = self.manager()
        with mock.patch('gui.guiMain.guiMain_ToplevelManager.PlannerWin') as win, \
                mock.patch.object(module_hint, 'ModuleHint') as hint:
            tm.open_window('planner')
        win.assert_called_once()
        hint.assert_not_called()


class TestHintWindow(_TkBase):
    def test_show_module_stores_and_rebuilds(self):
        self.cfg = TERM
        store = {'gui_cfg_sound': True}                  # an old config without the key
        shown = []
        with mock.patch.object(module_hint.POPT_CFG, 'load_guiPARM_main', lambda: dict(store)), \
                mock.patch('gui.guiMain.ui_access.gui_cfg_set',
                           lambda owner, area, d: (self.assertEqual(area, 'gui_main_parm'), store.update(d))), \
                mock.patch.object(module_hint.POPT_CFG, 'get_guiCFG_language', lambda: 0):
            hint = module_hint.ModuleHint(self.root, 'auto', on_show=lambda: shown.append(1))
            self.assertIn('Planer', hint.text.cget('text'))
            self.assertEqual(hint.btn_show.cget('text'), 'Modul einblenden')
            hint.btn_show.invoke()
        self.assertEqual(store['gui_cfg_modules'], {'profile': 'custom', 'on': ['term', 'auto']})
        self.assertTrue(store['gui_cfg_sound'])          # other keys kept
        self.assertEqual(shown, [1])

    def test_escape_closes_nothing_stored(self):
        with mock.patch.object(module_hint, 'show_module') as show, \
                mock.patch.object(module_hint.POPT_CFG, 'get_guiCFG_language', lambda: 1):
            hint = module_hint.ModuleHint(self.root, 'bbs')
            self.assertTrue(hint.bind('<Escape>'))
            hint.btn_close.invoke()
        show.assert_not_called()
        self.assertFalse(hint.winfo_exists())


if __name__ == '__main__':
    unittest.main()
