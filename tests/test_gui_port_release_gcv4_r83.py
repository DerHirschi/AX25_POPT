"""
R83 GCV-4 (KOORDINATION): the remote GUI's entry Connections > 'Release ports (start block) ...' - only in a remote
window (the local one unchanged), greyed with the reason for operator / viewer and without gui.remote_system; a
warning dialog, 'Release' sends port.unblock_all(confirm=True) (the core refuses it without confirm while
--start-blocked holds), the answer goes to the monitor. The dialog fits in every language (11) x theme (fit_themes)
x +10 % x 1280x720 / 1536x810, the smallest rest is printed. Counter-check: on the head there is no entry and no
dialog (red). Needs a display (xvfb) for the dialog and the fit.
"""
import cli  # noqa: F401  (import order)
import inspect
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import menubar_model as mb
from gui.remote_connect import port_release as pr

SIZES = ((1280, 720), (1536, 810))
REST = {}


def _tr(key):
    from cfg.string_tab import STR_TABLE
    return STR_TABLE[key][0] if key in STR_TABLE else key


class Model(unittest.TestCase):
    def test_entry_key(self):
        self.assertEqual(pr.entry_key(True, True), 'port_release_menu')
        self.assertEqual(pr.entry_key(True, False), 'port_release_off_system')
        self.assertEqual(pr.entry_key(False, True), 'port_release_off_role')
        self.assertEqual(pr.entry_key(False, False), 'port_release_off_role')

    def test_menu_entry_remote_only(self):
        items = dict(mb.MENUBAR)['connections']
        ids = [it[1] for it in items if isinstance(it, tuple)]
        self.assertEqual(ids[ids.index('port_block_reject_all') + 1], mb.REMOTE_RELEASE)
        self.assertTrue(mb.for_window(mb.REMOTE_RELEASE, remote=True))
        self.assertFalse(mb.for_window(mb.REMOTE_RELEASE, remote=False))   # the local window: unchanged
        from gui import gui_modules
        self.assertEqual(gui_modules.OWNER['menu'][mb.REMOTE_RELEASE], 'term')
        from gui.guiMain import guiMain_Utilities
        src = inspect.getsource(guiMain_Utilities)
        self.assertIn('mb.REMOTE_RELEASE:       self._root_cl.open_port_release', src)
        self.assertIn('self._release_entry_state(m, i)', src)

    def test_registered_for_p176(self):
        from gui_compare import windows as gw
        self.assertEqual(gw.MENU_KEY[mb.REMOTE_RELEASE], 'menu:port_release')
        self.assertIn('menu:port_release', gw.WINDOWS)

    def test_entry_state(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        util = SimpleNamespace(_root_cl=object(), _getTabStr=_tr)
        for allow, label, state in (((True, True), 'port_release_menu', 'normal'),
                                    ((True, False), 'port_release_off_system', 'disabled'),
                                    ((False, True), 'port_release_off_role', 'disabled')):
            menu = mock.Mock()
            with mock.patch.object(pr, 'allowed', return_value=allow):
                GuiUtilities._release_entry_state(util, menu, 4)
            menu.entryconfigure.assert_called_once_with(4, label=_tr(label), state=state)

    def test_allowed(self):
        owner = SimpleNamespace()
        for role, system, want in (('admin', True, (True, True)), ('admin', False, (True, False)),
                                   ('operator', True, (False, True)), ('viewer', True, (False, True))):
            with mock.patch.object(pr.ui_access, 'client_of', return_value=SimpleNamespace(role=role)), \
                    mock.patch('gui.guiMain.chan_mine.remote_system_on', return_value=system):
                self.assertEqual(pr.allowed(owner), want, role)

    def test_release_sends_confirm_and_reports(self):
        owner = SimpleNamespace(_getTabStr=_tr)
        lines, sent = [], []

        def call(_o, name, done, **args):
            sent.append((name, args, done))
            return 7, ''
        with mock.patch.object(pr.ui_access, 'core_call_then_try', side_effect=call):
            self.assertEqual(pr.release(owner, lines.append), 7)
        self.assertEqual([(n, a) for n, a, _d in sent], [('port.unblock_all', {'confirm': True})])
        self.assertEqual(lines, [_tr('port_release_sent')])
        sent[0][2](True, '')
        self.assertEqual(lines[-1], _tr('port_release_done'))
        sent[0][2](False, 'no right')
        self.assertEqual(lines[-1], _tr('port_release_failed').format('no right'))

    def test_release_refused_at_once(self):
        lines = []
        with mock.patch.object(pr.ui_access, 'core_call_then_try', return_value=(0, 'no connection')):
            self.assertEqual(pr.release(SimpleNamespace(_getTabStr=_tr), lines.append), 0)
        self.assertEqual(lines, [_tr('port_release_failed').format('no connection')])

    def test_open_refused_without_the_right(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        gui = SimpleNamespace(_getTabStr=_tr)
        with mock.patch.object(pr, 'allowed', return_value=(False, True)), \
                mock.patch.object(pr, 'PortReleaseDialog') as dlg:
            self.assertIsNone(PoPT_GUI_Main.open_port_release(gui))
        dlg.assert_not_called()

    def test_texts(self):
        from cfg.string_tab_port_release import _FULL_PORT_RELEASE
        for key, rows in _FULL_PORT_RELEASE.items():
            self.assertEqual(len(rows), 11, key)
            self.assertEqual({r.count('{}') for r in rows}, {rows[1].count('{}')}, key)
            self.assertTrue(all(r.strip() for r in rows), key)


class _Gui:
    def __init__(self, root):
        self.main_win = root
        self.lines = []
        self.closed = 0
        self._getTabStr = _tr

    def sysMsg_to_monitor(self, line):
        self.lines.append(line)

    def port_release_closed(self):
        self.closed += 1


class Dialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.gui = _Gui(self.root)

    def test_confirm_sends_once(self):
        dlg = pr.PortReleaseDialog(self.gui, _tr)
        self.assertEqual(dlg.warn.cget('text').count(_tr('port_release_warn')), 1)
        with mock.patch.object(pr, 'release', return_value=3) as rel:
            self.assertEqual(dlg.confirm(), 3)
        rel.assert_called_once()
        self.assertIs(rel.call_args[0][0], self.gui)
        self.assertEqual(self.gui.closed, 1)

    def test_cancel_and_escape_send_nothing(self):
        with mock.patch.object(pr, 'release') as rel:
            dlg = pr.PortReleaseDialog(self.gui, _tr)
            dlg.btn_cancel.invoke()
            dlg2 = pr.PortReleaseDialog(self.gui, _tr)
            self.assertTrue(dlg2.bind('<Escape>'))          # Escape closes (the event needs the focus: called)
            dlg2.close()
        rel.assert_not_called()
        self.assertEqual(self.gui.closed, 2)
        self.assertFalse(dlg.winfo_exists())

    def test_safe_button_has_focus(self):
        dlg = pr.PortReleaseDialog(self.gui, _tr)
        dlg.deiconify()
        dlg.update()
        self.assertIn(dlg.focus_get(), (dlg.btn_cancel, None))       # never 'Release' (Return would release)


def _shown(win, wait_s=2.0) -> bool:
    import time
    end = time.monotonic() + wait_s
    while not win.winfo_viewable() and time.monotonic() < end:
        win.update()
        time.sleep(0.02)
    return bool(win.winfo_viewable())


class Fit(unittest.TestCase):
    """ 11 languages x every theme x +10 % x two sizes, nothing cut """
    def test_fit_all_langs_themes(self):
        import fit_themes
        from cfg.string_tab import STR_TABLE
        from gui.gui_classes.guiCL_fit import fit_report
        from settings_fit_base import all_langs
        from test_bbs_settings_bs3 import wider_fonts
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        main = tk.Toplevel(root)
        main.geometry('200x100+0+0')
        main.update()
        style = ttk.Style(root)
        themes = fit_themes.ready(style)
        rows = []
        with wider_fonts(root):
            for theme in themes:
                style.theme_use(theme)
                for lang in all_langs():
                    def tr(key, _l=lang):
                        row = STR_TABLE.get(key)
                        return row[_l] if row and len(row) > _l else (row[1] if row else key)
                    dlg = pr.PortReleaseDialog(SimpleNamespace(main_win=main), tr)
                    dlg.deiconify()
                    if not _shown(dlg):
                        dlg.destroy()
                        self.skipTest('this host shows no new window (Win test VM): nothing to measure')
                    dlg.update()
                    rows += [(theme, lang, r) for r in fit_report(dlg, SIZES)]
                    for size in SIZES:
                        key = (f'{size[0]}x{size[1]}', theme)
                        rest = (size[0] - dlg.winfo_reqwidth(), size[1] - dlg.winfo_reqheight())
                        old = REST.get(key, rest)
                        REST[key] = (min(old[0], rest[0]), min(old[1], rest[1]))
                    dlg.destroy()
        tight = min(REST.items(), key=lambda kv: min(kv[1]))
        print(f'\nFIT GCV-4 port release: {len(REST)} size x theme, tightest rest {tight[1]} px at {tight[0]}')
        self.assertEqual(rows, [])
        self.assertEqual(len(REST), len(themes) * len(SIZES))


if __name__ == '__main__':
    unittest.main()
