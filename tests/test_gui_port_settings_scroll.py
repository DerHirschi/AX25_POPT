import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R33 (user): Settings > Port, tab of a port (shown with DIREWOLF): the inner frame did not grow with the window,
the content was cut at ~430 px ('Programm (Dire Wolf)', 'Zustand und Log' not visible) and there was no scroll bar.
Now the tab body fills the window and scrolls vertically (bar + mouse wheel) when it is higher. Geometry under xvfb,
for every port type."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from test_direwolf_port_settings import _Files, port_cfg, FakePort
from core.ext_process.manager import ExtProcessManager
from gui.settings.port_settings import direwolf_model as dm

TYPES = ('KISSTCP', 'DIREWOLF', 'KISSSER', '6PACK', 'AXIP', 'AX25KERNEL', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL',
         'AGWPE-TCP', 'TELNET', 'MESHTASTIC', 'MESHCORE', 'TNC2-EMU', 'INTERN')
PARM = {'KISSSER': ('/dev/ttyUSB0', 9600), '6PACK': ('/dev/ttyUSB0', 9600), 'AXIP': ('', 10093),
        'AX25KERNEL': ('ax0', 0), 'INTERN': ('', 0)}


class _Tk(_Files):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get('DISPLAY'):
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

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
        mgr.add_instance(dm.dw.build_spec(self.inst()))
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


class TestTabFillsAndScrolls(_Tk):

    def test_every_type_large_window_fills_no_bar(self):
        for typ in TYPES:
            with self.subTest(typ=typ):
                top = self.window(1300, 1300)
                tab = self.tab_in(top, typ)
                scroll = tab._scroll
                self.assertFalse(scroll.needs_scroll(), typ)
                # the body is as high as the visible area (it grows with the window)
                self.assertGreaterEqual(tab._body.winfo_height() + 2, scroll.winfo_height() - 2)
                self.assertGreater(scroll.winfo_height(), 1000)
                top.destroy()

    def test_every_type_small_window_scrolls(self):
        for typ in TYPES:
            with self.subTest(typ=typ):
                top = self.window(1000, 300)
                tab = self.tab_in(top, typ)
                scroll = tab._scroll
                need = scroll.inner.winfo_reqheight() > scroll.winfo_height()
                self.assertEqual(scroll.needs_scroll(), need, typ)
                if need:
                    before = scroll.view()
                    scroll.on_wheel(SimpleNamespace(widget=scroll, num=5, delta=0))
                    self.assertGreater(scroll.view()[0], before[0])
                    scroll.on_wheel(SimpleNamespace(widget=scroll, num=4, delta=0))
                    self.assertEqual(scroll.view()[0], before[0])
                top.destroy()

    def test_direwolf_lower_part_reachable(self):
        """ the reported case: the lower groups (program, state and log) are inside the scrolled area """
        top = self.window(1059, 600)
        tab = self.tab_in(top, 'DIREWOLF')
        scroll = tab._scroll
        body_h = tab._body.winfo_height()
        lowest = max(w.winfo_y() + w.winfo_height() for col in tab._body.winfo_children()
                     for w in col.winfo_children())
        self.assertLessEqual(lowest, body_h)
        if scroll.needs_scroll():
            scroll._canvas.yview_moveto(1.0)
            self.settle(top)
            self.assertAlmostEqual(scroll.view()[1], 1.0, places=3)

    def test_growing_window_grows_the_body(self):
        top = self.window(1000, 500)
        tab = self.tab_in(top, 'KISSTCP')
        small = tab._scroll.winfo_height()
        top.geometry('1000x900')
        self.settle(top)
        self.assertGreater(tab._scroll.winfo_height(), small + 300)

    def test_wheel_over_own_scrolling_widgets_ignored(self):
        import tkinter as tk
        top = self.window(1000, 250)
        tab = self.tab_in(top, 'DIREWOLF')
        scroll = tab._scroll
        self.assertTrue(scroll.needs_scroll())
        text = tk.Text(scroll.inner)
        before = scroll.view()
        self.assertIsNone(scroll.on_wheel(SimpleNamespace(widget=text, num=5, delta=0)))
        self.assertEqual(scroll.view(), before)
        self.assertEqual(scroll.on_wheel(SimpleNamespace(widget=scroll._canvas, num=0, delta=-120)), 'break')


class TestSettingsWindowGrows(_Tk):

    def test_port_notebook_follows_the_frame(self):
        """ PortSettingsWin: grid instead of place, the notebook gets the whole height """
        from tkinter import ttk
        from gui.settings.guiPortSettings import PortSettingsWin
        top = self.window(1100, 900)
        popt, _setting = self.popt('DIREWOLF')
        root_win = SimpleNamespace(get_popt_handler=lambda: popt, style=ttk.Style(top), style_name='default')
        win = PortSettingsWin(top, root_win)
        win.pack(fill='both', expand=True)
        self.settle(top)
        self.assertGreater(win._tabControl.winfo_height(), 750)
        top.geometry('1100x1200')
        self.settle(top)
        self.assertGreater(win._tabControl.winfo_height(), 1050)


if __name__ == '__main__':
    unittest.main()
