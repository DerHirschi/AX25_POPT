import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Settings > Port without scroll bars (user 22.12., approved sketch 'Einstellungen ohne Scrollbalken'): one inner
tab per group (connection, AX.25, EAX.25 / DAMA, stations, monitor, Dire Wolf); no scroll frame around the form.
History: R33 (user) the DIREWOLF tab was cut at ~430 px - it got a ScrollFrame; now the content is spread over
inner tabs instead. For every port type and every inner tab, at the room the settings window leaves at 1280x720
and 1536x810: nothing cut, no form scroll bar; a big window: the body fills it. Geometry under xvfb."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test_direwolf_port_settings import _Files, port_cfg, FakePort
from core.ext_process.manager import ExtProcessManager
from core.ext_process import direwolf
from gui.settings.port_settings import direwolf_model as dm
from tests.display_ok import display_ok

TYPES = ('KISSTCP', 'DIREWOLF', 'KISSSER', '6PACK', 'AXIP', 'AX25KERNEL', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL',
         'AGWPE-TCP', 'TELNET', 'MESHTASTIC', 'MESHCORE', 'TNC2-EMU', 'INTERN')
PARM = {'KISSSER': ('/dev/ttyUSB0', 9600), '6PACK': ('/dev/ttyUSB0', 9600), 'AXIP': ('', 10093),
        'AX25KERNEL': ('ax0', 0), 'INTERN': ('', 0)}
# room of a port tab in the settings window: window minus side navigation, buttons, port tabs and header
ROOMS = ((1280 - 216, 720 - 150), (1536 - 216, 810 - 150))


class _Tk(_Files):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()
        from gui.gui_classes import guiCL_fit
        guiCL_fit.scale_fonts(cls.root)        # POPT_FIT_FONT_SCALE=1.1: check with wider fonts (KOORDINATION)

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def cfg(self, typ):
        if typ == 'DIREWOLF':
            return port_cfg(1, 'KISSTCP', ('127.0.0.1', 10093), parm_ext_instance='dw-port1')
        return port_cfg(1, typ, PARM.get(typ, ('127.0.0.1', 10093)))

    def popt(self, typ):
        from cfg.popt_config import POPT_CFG
        patcher = patch.dict(POPT_CFG._config, {'stat_cfgs': {}, 'port_cfgs': {1: self.cfg(typ)},
                                                'ext_process': [self.inst()]})
        patcher.start()
        self.addCleanup(patcher.stop)
        mgr = ExtProcessManager(probe=lambda h, p: False, popen=MagicMock())
        mgr.add_instance(direwolf.build_spec(self.inst()))
        self.addCleanup(mgr.shutdown, 1)
        pm = MagicMock()
        pm.get_all_ports_f_cfg.return_value = {1: FakePort(1)}
        pm.get_multi_ch_master_ports.return_value = {}
        pm.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = pm
        popt.get_ext_process.return_value = mgr
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        return popt, POPT_CFG._config['port_cfgs'][1]

    def window(self, width, height):
        import tkinter as tk
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        top.geometry(f'{width}x{height}+0+0')
        return top

    def tab_in(self, top, typ):
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSetTab
        popt, setting = self.popt(typ)
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default', switch_mcast_chb=lambda *a: None)
        nb = ttk.Notebook(top)
        nb.pack(fill='both', expand=True)
        tab = PortSetTab(main, setting, nb, 1)
        nb.add(tab.tab, text='Port 1')
        self.settle(top)
        return tab

    @staticmethod
    def settle(top):
        for _ in range(4):
            top.update_idletasks()
            top.update()


class TestTabFitsWithoutScrolling(_Tk):

    def test_fits_with_ten_percent_wider_fonts(self):
        """ reserve for hosts with other fonts (KOORDINATION 22.12., 'vps'): TkDefaultFont & co. +10 % """
        import tkinter.font as tkfont
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for typ in ('KISSTCP', 'KISSSER', 'DIREWOLF', 'AGWPE-TCP', 'TNC2-EMU', 'MESHTASTIC', 'TELNET'):
                with self.subTest(typ=typ):
                    top = self.window(*ROOMS[0])
                    tab = self.tab_in(top, typ)
                    if 'p_expert' in tab._vars:
                        tab._vars['p_expert'].set(True)
                        tab._show_proto_expert()
                    if typ == 'DIREWOLF':                       # the tallest: PoPT writes the conf
                        tab._dw_view._vars['conf_mode'].set('popt')
                        tab._dw_view._update_mode()
                    self.settle(top)
                    rows = []
                    for path in guiCL_fit.each_tab(top):
                        rows += [(path, row) for row in guiCL_fit.overflow(top)]
                    self.assertEqual(rows, [], typ)
                    top.destroy()
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_every_type_every_inner_tab_fits(self):
        from gui.gui_classes import guiCL_fit
        for width, height in ROOMS:
            for typ in TYPES:
                with self.subTest(typ=typ, room=(width, height)):
                    top = self.window(width, height)
                    tab = self.tab_in(top, typ)
                    self.assertFalse(hasattr(tab, '_scroll'))
                    if 'p_expert' in tab._vars:             # the expert groups open: the tallest case
                        tab._vars['p_expert'].set(True)
                        tab._show_proto_expert()
                        self.settle(top)
                    rows = []
                    for path in guiCL_fit.each_tab(top):
                        rows += [(path, row) for row in guiCL_fit.overflow(top)]
                        rows += [(path, r) for r in guiCL_fit.form_scrolls(top)
                                 if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                    self.assertEqual(rows, [], typ)
                    top.destroy()

    def test_large_window_body_fills(self):
        for typ in ('KISSTCP', 'DIREWOLF', 'TELNET'):
            with self.subTest(typ=typ):
                top = self.window(1300, 1300)
                # R83 (Mac, Win VM 1536x864): the window manager keeps a window on a lower screen (634 px body);
                # only a window that got its 1300 px tells (xvfb has no window manager: there it always does)
                top.update()
                if top.winfo_height() < 1300:
                    self.skipTest(f'the window got {top.winfo_height()} px of 1300 (screen '
                                  f'{self.root.winfo_screenheight()} px)')
                tab = self.tab_in(top, typ)
                self.assertGreater(tab._body.winfo_height(), 1000)
                top.destroy()

    def test_direwolf_lower_part_visible(self):
        """ the R33 case: program, state and log of Dire Wolf on their own inner tab, inside the window """
        top = self.window(*ROOMS[0])
        tab = self.tab_in(top, 'DIREWOLF')
        tab._dw_view._vars['conf_mode'].set('popt')      # the tallest case: the generated conf shown
        tab._dw_view._update_mode()
        bottom = top.winfo_rooty() + top.winfo_height()
        for key, frame in (('ptab_direwolf', tab._dw_view.prog_frame), ('dw_grp_gen', tab._dw_view.gen_frame),
                           ('dw_grp_status', tab._dw_view.status_frame)):
            tab._inner_nb.select(tab._inner_pages[key])
            self.settle(top)
            self.assertTrue(frame.winfo_ismapped(), key)
            self.assertLessEqual(frame.winfo_rooty() + frame.winfo_height(), bottom + 1, key)

    def test_inner_tabs_by_type(self):
        expect = {'KISSTCP': ['pset_grp_conn', 'pset_grp_ax25', 't2e_grp_protocol', 'ptab_expert',
                              'pset_grp_stations', 'mon_color'],
                  'DIREWOLF': ['pset_grp_conn', 'pset_grp_ax25', 't2e_grp_protocol', 'ptab_expert',
                               'pset_grp_stations',
                               'mon_color', 'ptab_direwolf', 'dw_grp_gen', 'dw_grp_status']}
        for typ, keys in expect.items():
            with self.subTest(typ=typ):
                top = self.window(*ROOMS[0])
                tab = self.tab_in(top, typ)
                self.assertEqual(list(tab._inner_pages), keys)
                top.destroy()


if __name__ == '__main__':
    unittest.main()
