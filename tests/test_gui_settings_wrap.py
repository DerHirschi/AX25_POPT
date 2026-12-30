"""User report (KOORDINATION): Settings > Port with "Show expert values" - lower fields out of reach even at
1536x810, DAMA master cut off on the right, no scroll bar.

* guiCL_flow.arrange: groups in as many columns as fit, each in the shortest column (pure rule);
* FlowColumns / ScrollFrame.on_width (Tk): groups wrap, the scroll frame reports its width and measures again;
* port tab (Tk): expert groups and the stations/colours column wrap, nothing wider than the visible width at
  1280 px and 1536 px, the last field reachable by scrolling;
* settings window notebook: pages in ScrollFrame hosts, select()/index() with the page itself still work.
Counter-checks: the old uniform columns and a fixed three-column expert block are wider than 1320 px.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import unittest

from gui.gui_classes.guiCL_flow import arrange
from tests.display_ok import display_ok

# EAX, DAMA slave, DAMA master, Acknowledge, UI gateway as measured at 1536x810 (width, height)
SIZES = [(270, 174), (278, 148), (302, 266), (360, 84), (198, 56)]
W = [s[0] for s in SIZES]
H = [s[1] for s in SIZES]


class TestArrange(unittest.TestCase):
    def test_three_columns_keep_the_approved_layout(self):
        # GUI>AX25-12: master alone in its column, acknowledge under the slave, gateway under EAX
        self.assertEqual(arrange(W, H, 2000, max_cols=3), [0, 1, 2, 1, 0])

    def test_narrower_two_then_one_column(self):
        two = arrange(W, H, 700, max_cols=3)
        self.assertEqual(max(two) + 1, 2)
        self.assertEqual(arrange(W, H, 300, max_cols=3), [0] * 5)

    def test_width_of_result_fits(self):
        for avail in (400, 600, 700, 900, 1000, 1500):
            place = arrange(W, H, avail, gap=6, max_cols=3)
            cols = max(place) + 1
            width = sum(max(w for w, c in zip(W, place) if c == col) for col in range(cols)) + 6 * (cols - 1)
            self.assertTrue(width <= avail or cols == 1, (avail, place, width))

    def test_without_cap_all_in_a_row(self):
        self.assertEqual(arrange(W, H, 5000), [0, 1, 2, 3, 4])

    def test_empty(self):
        self.assertEqual(arrange([], [], 100), [])


class _Tk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.geometry('1600x900+0+0')

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestFlowAndScroll(_Tk):
    def test_flow_columns_wrap_and_stay_visible(self):
        from tkinter import ttk
        from gui.gui_classes.guiCL_flow import FlowColumns
        flow = FlowColumns(self.root, max_cols=3)
        flow.frame.pack()
        self.addCleanup(flow.frame.destroy)
        groups = [flow.add(ttk.LabelFrame(flow.frame, text=str(i), width=w, height=h)) for i, (w, h) in
                  enumerate(SIZES)]
        for g in groups:
            g.grid_propagate(False)
        self.assertTrue(flow.reflow(2000))
        self.assertEqual(flow.columns(), 3)
        self.assertFalse(flow.reflow(2000))             # same layout: nothing done
        flow.reflow(300)
        self.assertEqual(flow.columns(), 1)
        self.root.update()
        self.assertTrue(all(g.winfo_ismapped() for g in groups))    # not hidden behind a column frame

    def test_scroll_frame_reports_width_and_refits(self):
        import tkinter as tk
        from tkinter import ttk
        from gui.gui_classes.guiCL_scrollframe import ScrollFrame
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        top.geometry('600x300')
        sf = ScrollFrame(top)
        sf.pack(fill='both', expand=True)
        wide = ttk.Frame(sf.inner, width=1200, height=100)
        wide.grid()
        seen = []

        def shrink(width):
            seen.append(width)
            wide.configure(width=width - 10)            # content that wraps to the width
        sf.on_width(shrink)
        top.update()
        self.assertTrue(seen)
        self.assertLess(seen[-1], 600)
        top.update()
        self.assertFalse(sf._xsb.winfo_ismapped(), 'horizontal bar left after the content got narrower')


class TestPortTab(_Tk):
    def make_tab(self, width, height=600):
        import tkinter as tk
        from tkinter import ttk
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from cfg.default_config import getNew_port_cfg
        from cfg.popt_config import POPT_CFG
        from gui.settings.port_settings import model
        cfg = getNew_port_cfg()
        cfg.update(parm_PortNr=1, parm_PortName='VHF', parm_PortTyp='KISSTCP', parm_PortParm=('192.0.2.1', 10093))
        cfg.update(model.collect(cfg, model.form_from_cfg(cfg))[0])
        cfg_patch = patch.dict(POPT_CFG._config, {'stat_cfgs': {}, 'port_cfgs': {1: cfg}})
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        mgr = MagicMock()
        mgr.get_all_ports_f_cfg.return_value = {}
        mgr.get_multi_ch_master_ports.return_value = {}
        mgr.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = mgr
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default', switch_mcast_chb=lambda *a: None)
        from gui.settings.guiPortSettings import PortSetTab
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        top.geometry(f'{width}x{height}+0+0')
        self.top = top
        nb = ttk.Notebook(top)
        nb.pack(fill='both', expand=True)
        tab = PortSetTab(main, POPT_CFG._config['port_cfgs'][1], nb, 1)
        nb.add(tab.tab, text='Port 1')
        tab._vars['p_expert'].set(True)
        tab._show_proto_expert()
        tab._inner_nb.select(tab._proto_page)   # EAX.25 / DAMA: the expert groups are on their own tab
        for _ in range(3):
            top.update()
        return tab

    def test_main_frame_does_not_scroll(self):
        """ user rule 21.12.: port tab with the expert groups open, every inner tab, at the room the settings
        window leaves at 1280x720 and 1536x810 (minus side tabs and buttons) - nothing to scroll, nothing cut """
        from gui.gui_classes import guiCL_fit
        for width, height in ((1280 - 216, 720 - 150), (1536 - 216, 810 - 150)):
            tab = self.make_tab(width, height)
            rows = []
            for path in guiCL_fit.each_tab(self.top):
                rows += [(width, path, row) for row in guiCL_fit.overflow(self.top)]
            self.assertEqual(rows, [])
            self.assertEqual(tab._proto_flow.columns() >= 2, True, width)

    def check_fits(self, width, height=600, strict=True):
        """ user 22.12.: no scroll frame - the EAX.25 / DAMA tab with the expert groups open fits as it is """
        from gui.gui_classes import guiCL_fit
        tab = self.make_tab(width, height)
        self.assertFalse(hasattr(tab, '_scroll'))
        self.assertEqual(guiCL_fit.form_scrolls(self.top), [])
        if strict:                          # the two sizes of the rule; narrower only the expert groups count
            self.assertEqual(guiCL_fit.overflow(self.top), [], width)
        fields = [w for w in tab._proto_widgets.values() if w.winfo_ismapped()]
        right = self.top.winfo_rootx() + self.top.winfo_width()
        self.assertLessEqual(max(w.winfo_rootx() + w.winfo_width() for w in fields), right + 1)
        return tab

    def test_1536_and_1280(self):
        for width in (1536 - 216, 1280 - 216):             # window minus the settings window's side tabs
            tab = self.check_fits(width)
            self.assertGreaterEqual(tab._proto_flow.columns(), 2, width)

    def test_narrow_fewer_columns(self):
        # Windows fit (KOORDINATION>GUI-2-156): with a narrower font (Selawik / Segoe UI) 760 px still holds three
        # columns - narrower in steps until the columns drop, never below the widest single group
        tab = self.check_fits(1536 - 216)
        wide = tab._proto_flow.columns()
        floor = max(item.winfo_reqwidth() for item in tab._proto_flow._items)
        self.assertGreater(wide, 1)
        width, narrow = 760, wide
        while narrow >= wide and width > floor:
            narrow = self.check_fits(width, 720, strict=False)._proto_flow.columns()
            width -= 40
        self.assertLess(narrow, wide, width)


class TestPageStackHosts(_Tk):
    """ R41: the side tabs are gone (gui/settings/settings_nav.PageStack); pages still sit in their host """
    def test_page_select_index_forget(self):
        from tkinter import ttk
        from gui.settings.settings_nav import PageStack

        class Page(ttk.Frame):
            def __init__(self, master, _owner):
                super().__init__(master)
                ttk.Label(self, text='x').pack()
        nb = PageStack(self.root, 1)
        nb.pack()
        self.addCleanup(nb.destroy)
        nb.add_page('port', Page, None, 'Port')
        nb.add_page('beacon_settings', Page, None, 'Beacon')
        nb.fill()
        own, hosted = nb.page('port'), nb.page('beacon_settings')
        self.assertIs(nb.host_of(own), own)
        self.assertIs(nb.host_of(hosted), hosted)          # KOORDINATION 22.12.: no scroll frame hosts any more
        nb.select(hosted)
        self.assertEqual(nb.index(nb.select()), 1)
        self.assertEqual(nb.index(hosted), 1)
        self.assertEqual(nb.tab(hosted, 'text'), 'Beacon')
        nb.forget(hosted)
        self.assertEqual(nb.index('end'), 2)            # registered still, built again on the next show


if __name__ == '__main__':
    unittest.main()
