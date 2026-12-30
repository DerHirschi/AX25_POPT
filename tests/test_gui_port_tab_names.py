""" KOORDINATION>GUI-121 A2 (user 22.12.): the port tabs say 'number · name' (name at most 8 characters) instead of
'Port n'; the tooltip and the port choice 'number · name · type'. A new port shows at once, a deleted one goes, a
changed name is on the tab after saving. No tab is ever cut off: when the tabs do not fit the row (a node with 20
ports) arrows page through it (GUI-2-151, user 29.12.: ScrollNotebook, the active port always shown; before: a port
choice instead of the row). Fit with 2, 8, 12 (long names) and 20 ports, every theme (awthemes on the test hosts),
1.0 and +10 %, 1280x720 and 1536x810 rooms. Calls/IPs invented, ports 10093+n. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.settings import guiPortSettings as gps
from gui.settings.guiPortSettings import port_full_text, port_tab_text
from tests.display_ok import display_ok

CFG = {'parm_PortName': 'Relais Nordost 2m', 'parm_PortTyp': 'KISSTCP'}


class TestTabText(unittest.TestCase):
    def test_number_and_short_name(self):
        self.assertEqual(port_tab_text(3, {'parm_PortName': ' Ost ', 'parm_PortTyp': 'AXIP'}), '3 · Ost')
        self.assertEqual(port_tab_text(3, CFG), '3 · Relais …')
        self.assertEqual(len(port_tab_text(3, CFG).split(' · ')[1]), gps.TAB_NAME_MAX)
        self.assertEqual(port_tab_text(3, CFG, down=True), '3 · Relais … (!)')
        self.assertEqual(port_tab_text(7, {}), '7')
        self.assertEqual(port_tab_text(7, None), '7')

    def test_full_text(self):
        self.assertEqual(port_full_text(3, CFG), '3 · Relais Nordost 2m · KISSTCP')
        self.assertEqual(port_full_text(0, {'parm_PortTyp': 'AXIP'}, down=True), '0 · AXIP (!)')


class TestRetitle(unittest.TestCase):
    def test_tabs_follow_the_saved_config(self):
        tabs = {0: SimpleNamespace(tab='t0', port_setting={'parm_PortName': 'Neu', 'parm_PortTyp': 'AXIP'}),
                1: SimpleNamespace(tab='t1', port_setting={'parm_PortName': 'West', 'parm_PortTyp': 'KISSSER'})}
        running = {0: SimpleNamespace(device_is_running=True)}          # port 1 is not running
        nb = mock.Mock()
        # R56: the marks come from the core's 'ports' snapshot (tests/settings_fake.py: a stub core)
        from settings_fake import settings_owner
        owner = settings_owner(port_manager=SimpleNamespace(ax25_ports=running))
        win = SimpleNamespace(_tab_list=tabs, _tabControl=nb, ui_client=owner.ui_client,
                              _full_text={}, _update_port_row=mock.Mock())
        win._port_down = lambda pid: gps.PortSettingsWin._port_down(win, pid)
        gps.PortSettingsWin._retitle_tabs(win)
        self.assertEqual(nb.tab.call_args_list, [mock.call('t0', text='0 · Neu'),
                                                 mock.call('t1', text='1 · West (!)')])
        self.assertEqual(win._full_text, {'t0': '0 · Neu · AXIP', 't1': '1 · West · KISSSER (!)'})
        win._update_port_row.assert_called_once_with()

    def test_no_core_no_marks(self):
        """ counter-check: without a core no tab is marked down """
        tabs = {1: SimpleNamespace(tab='t1', port_setting={'parm_PortName': 'West', 'parm_PortTyp': 'KISSSER'})}
        win = SimpleNamespace(_tab_list=tabs, _tabControl=mock.Mock(), _full_text={}, _update_port_row=mock.Mock())
        win._port_down = lambda pid: gps.PortSettingsWin._port_down(win, pid)
        gps.PortSettingsWin._retitle_tabs(win)
        self.assertEqual(win._full_text, {'t1': '1 · West · KISSSER'})


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestRowOrChoice(unittest.TestCase):
    """ the real window with n ports (KISSTCP, invented names), each theme, 1.0 / +10 % """
    NAME = 'Relais Nord %d'
    ROOMS = ((1280 - 216, 720 - 110), (1536 - 216, 810 - 110))       # settings window minus its column

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        from tkinter import ttk
        import fit_themes
        cls.THEMES = fit_themes.ready(ttk.Style(cls.root))

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def window(self, n, width, height):
        import tkinter as tk
        from cfg.popt_config import POPT_CFG
        from test_direwolf_port_settings import port_cfg, FakePort
        cfgs = {}
        for i in range(n):
            cfg = port_cfg(i, 'KISSTCP', ('192.0.2.%d' % (i + 1), 10093 + i))
            cfg['parm_PortName'] = self.NAME % i
            cfgs[i] = cfg
        patcher = mock.patch.dict(POPT_CFG._config, {'stat_cfgs': {}, 'port_cfgs': cfgs})
        patcher.start()
        self.addCleanup(patcher.stop)
        import cfg.settings_ui_port  # noqa: F401
        from settings_fake import settings_owner
        root_win = settings_owner(port_manager=SimpleNamespace(
            ax25_ports={i: FakePort(i) for i in range(n)}, get_multi_ch_master_ports=lambda: {},
            get_dualPort_primary_PH=lambda port_id: None), get_mcast_server=lambda: None)
        root_win.style, root_win.style_name = None, 'default'
        top = tk.Toplevel(self.root)
        top.geometry(f'{width}x{height}+0+0')
        win = gps.PortSettingsWin(top, root_win)
        win.pack(fill='both', expand=True)
        for _ in range(3):
            top.update_idletasks()
            top.update()
        return top, win

    def check(self, n):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        sizes = {f: tkfont.nametofont(f).cget('size') for f in guiCL_fit.NAMED_FONTS}
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        shown, bad = set(), []
        try:
            for factor in (1.0, 1.1):
                for f, size in sizes.items():
                    tkfont.nametofont(f).configure(size=size)
                guiCL_fit.scale_fonts(self.root, factor)
                for theme in __import__('fit_themes').ready(style):      # TESTWACHE-174: all 6
                    style.theme_use(theme)
                    for width, height in self.ROOMS:
                        top, win = self.window(n, width, height)
                        mode = win.ports_shown_as()
                        shown.add(mode)
                        nb = win._tabControl
                        # nothing cut: the row as shown fits (guiCL_fit.tab_cuts, also in overflow below); with
                        # arrows the selected port is in the row and every port is reachable
                        bad += [(factor, theme, width, 'tabs cut', c) for c in guiCL_fit.tab_cuts(top)]
                        if mode == 'arrows':
                            if str(nb.select()) not in nb.shown_tabs():
                                bad.append((factor, theme, width, 'selected not shown'))
                            if len(nb.tabs()) != n:
                                bad.append((factor, theme, width, 'tabs', len(nb.tabs())))
                        bad += [(factor, theme, width, r) for r in guiCL_fit.overflow(top)
                                if '.!portsettab' not in str(r[0]) and 'notebook.!frame' not in str(r[0])]
                        top.destroy()
        finally:
            style.theme_use(theme0)
            for f, size in sizes.items():
                tkfont.nametofont(f).configure(size=size)
        return shown, bad

    def test_two_ports_tabs(self):
        shown, bad = self.check(2)
        self.assertEqual(bad, [])
        self.assertEqual(shown, {'tabs'})

    def test_eight_ports_never_cut(self):
        shown, bad = self.check(8)
        self.assertEqual(bad, [])

    def test_twenty_ports_arrows(self):
        shown, bad = self.check(20)
        self.assertEqual(bad, [])
        self.assertEqual(shown, {'arrows'})

    def test_twelve_long_names_ru_fr(self):
        """ GUI-2-151: 12 ports with long names (cut to TAB_NAME_MAX on the tab), RU and FR texts """
        from cfg.popt_config import POPT_CFG
        for lang, name in ((8, 'Ретранслятор север %d'), (3, 'Relais très long nord %d')):
            with self.subTest(lang=lang), mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang), \
                    mock.patch.object(self, 'NAME', name):
                shown, bad = self.check(12)
                self.assertEqual(bad, [])

    def test_arrows_select_the_port_new_and_delete_show_at_once(self):
        top, win = self.window(20, *self.ROOMS[0])
        self.addCleanup(top.destroy)
        nb = win._tabControl
        self.assertEqual(win.ports_shown_as(), 'arrows')
        for _ in range(7):
            nb._next.invoke()
        top.update()
        self.assertEqual(nb.index('current'), 7)
        self.assertIn(str(nb.select()), nb.shown_tabs())
        nb.select(nb.tabs()[19])
        top.update()
        self.assertIn(str(nb.tabs()[19]), nb.shown_tabs())
        win._new_port_btn_cmd()
        for _ in range(3):
            top.update()
        self.assertEqual(len(nb.tabs()), 21)
        self.assertEqual(nb.index('current'), 20)
        self.assertIn(str(nb.select()), nb.shown_tabs())        # the new port is shown at once
        with mock.patch.object(gps, 'AskMsg', return_value=True):
            win._del_port_btn_cmd()                    # the new one: never saved, only its tab goes
        top.update()
        self.assertEqual(len(nb.tabs()), 20)
        self.assertIn(str(nb.select()), nb.shown_tabs())

    def test_tooltip_text_of_a_tab(self):
        top, win = self.window(2, *self.ROOMS[0])
        self.addCleanup(top.destroy)
        first = win._tabControl.tabs()[0]
        self.assertEqual(win._full_text[str(first)], '0 · Relais Nord 0 · KISSTCP')


if __name__ == '__main__':
    unittest.main()
