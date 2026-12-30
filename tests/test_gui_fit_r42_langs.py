import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R42 fit check (DEV-Koordination, DEV-GUI-2): windows new or changed in R41/R42 whose fit tests checked only
one or two languages, now in all eleven GUI languages, normal and 10 % wider fonts, 1280x720 and 1536x810:
* port settings, the types with TX fields (KISSTCP, KISSSER, DIREWOLF: TX confirmation, T1 min/max/jitter),
  expert groups open (the room of a port tab as in test_gui_port_settings_scroll);
* planner window (PRIO 69 S4, gui/planner/window.py) with full tables and a long history reason;
* Security Center, tab own calls (O2) with full lists.
The fixtures come from the tests of the owners; only the language and font loops are new here."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from fit_themes import each_theme
from tests.display_ok import display_ok

FACTORS = (1.0, 1.1)
LANGS = range(len(LANG_IND))


class _Fonts:
    """ named font sizes back after each scaled run """

    @staticmethod
    def sizes(root):
        from gui.gui_classes import guiCL_fit
        out = {}
        for name in guiCL_fit.NAMED_FONTS:
            try:
                out[name] = tkfont.Font(root=root, name=name, exists=True).cget('size')
            except tk.TclError:
                continue
        return out

    @staticmethod
    def scale(root, sizes, factor):
        from gui.gui_classes import guiCL_fit
        for name, size in sizes.items():
            tkfont.Font(root=root, name=name, exists=True).configure(size=size)
        guiCL_fit.scale_fonts(root, factor)


# ---------------------------------------------------------------------- port settings (TX fields)
from tests.test_gui_port_settings_scroll import ROOMS, _Tk  # noqa: E402


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestPortSettingsAllLanguages(_Tk):

    def test_tx_types_fit_in_every_language(self):
        from gui.gui_classes import guiCL_fit
        sizes = _Fonts.sizes(self.root)
        rows = []
        try:
            for factor in FACTORS:
                _Fonts.scale(self.root, sizes, factor)
                for lang in LANGS:
                    with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                        for typ in ('KISSTCP', 'KISSSER', 'DIREWOLF'):
                            for width, height in ROOMS:
                                top = self.window(width, height)
                                tab = self.tab_in(top, typ)
                                if 'p_expert' in tab._vars:
                                    tab._vars['p_expert'].set(True)
                                    tab._show_proto_expert()
                                if typ == 'DIREWOLF':
                                    tab._dw_view._vars['conf_mode'].set('popt')
                                    tab._dw_view._update_mode()
                                self.settle(top)
                                for path in guiCL_fit.each_tab(top):
                                    rows += [(factor, lang, typ, width, path, r) for r in guiCL_fit.overflow(top)]
                                top.destroy()
        finally:
            _Fonts.scale(self.root, sizes, 1.0)
        self.assertEqual(rows, [])


# ---------------------------------------------------------------------- planner window
@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class TestPlannerAllLanguages(unittest.TestCase):

    def test_planner_fits_in_every_language(self):
        from gui.gui_classes import guiCL_fit
        from gui.planner import window as w
        from schedule import planner as P
        from tests.test_gui_planner_window import T0, Provider, _tk_root
        root = _tk_root()
        self.addCleanup(root.destroy)
        t = [T0]
        clock = lambda: t[0]
        planner = P.Planner(clock=clock)
        planner.register(Provider(clock))
        planner.tick(T0)
        for i in range(30):
            planner.report('job:db_nightjob', P.ERROR, 'backup: ' + 'x' * 120, ts=T0 - i)
        tasker = SimpleNamespace(get_planner=lambda: planner)
        ph = SimpleNamespace(get_scheduled_tasker=lambda: tasker)
        manager = SimpleNamespace(planner_win=None)
        root_win = SimpleNamespace(main_win=root, toplevel_manager=manager, get_PH_mainGUI=lambda: ph)
        sizes = _Fonts.sizes(root)
        bad = []
        try:
            with mock.patch.object(w.time, 'time', lambda: t[0]):
                for factor in FACTORS:
                    _Fonts.scale(root, sizes, factor)
                    for lang in LANGS:
                        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                            win = w.PlannerWin(root_win)
                            win._show_system.set(True)
                            win.refresh()
                            win.deiconify()
                            bad += [(factor, lang, guiCL_fit.fit_line('planner', r))
                                    for r in guiCL_fit.fit_report(win)]
                            win.destroy_win()
        finally:
            _Fonts.scale(root, sizes, 1.0)
        self.assertEqual(bad, [])


# ---------------------------------------------------------------------- Security Center, own calls
from tests import test_security_owncalls_tab as _oc  # noqa: E402  (module: its TestCase is not collected twice)


class TestOwnCallsAllLanguages(_oc.TestOwnCallsWindow):
    """ the fixture and the measurement of TestOwnCallsWindow.test_tab_does_not_scroll, all eleven languages """

    def _fit_all(self, fit, tkfont, sizes, SecurityWindow):
        bad = []
        for lang in LANGS:
            for factor in FACTORS:
                for name, size in sizes.items():
                    tkfont.Font(root=self.root, name=name, exists=True).configure(size=size)
                fit.scale_fonts(self.root, factor)
                with mock.patch('gui.security.model.POPT_CFG.get_guiCFG_language', return_value=lang):
                    win = self.win = SecurityWindow(self.groot)
                    try:
                        win.show('owncalls')
                        tab = win.tabs['owncalls']
                        self.assertTrue(self.wait(lambda: len(tab._tree.tree.get_children('')) > 5))
                        top = win._window
                        for size in ('1280x720', '1536x810'):
                            top.geometry(size)
                            top.update()
                            bad += [(lang, factor, size, r) for r in fit.overflow(top)]
                    finally:
                        win.close()
                        self.wait(lambda: win.is_destroyed)
        self.assertEqual(bad, [])


for _name in [n for n in dir(_oc.TestOwnCallsWindow) if n.startswith('test_') and n != 'test_tab_does_not_scroll']:
    setattr(TestOwnCallsAllLanguages, _name, None)


if __name__ == '__main__':
    unittest.main()
