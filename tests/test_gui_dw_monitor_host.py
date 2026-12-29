"""Direwolf monitor in the main window (gui/guiMain/frames/guiMain_DwMonitor.py, R40 variant B): the FoldPane of
DEV-GUI with the view of DEV-Direwolf between text and table monitor. Presence only with a managed program, saved
keys, stop, and the fit in the monitor column of 1280x720 and 1536x810 (normal and 10 % wider fonts), folded and
open. Skipped without a display or without the view (feature/direwolf not merged)."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from unittest import mock

from gui.guiMain.frames import guiMain_DwMonitor as host_mod
from gui.guiMain.frames.guiMain_DwMonitor import uses_managed_program
from tests.display_ok import display_ok

MONITOR_ROOMS = ((780, 330), (1000, 380), (600, 330))
PORTS_DW = {3: dict(parm_PortName='DW-2m', parm_ext_instance='dw1')}
PORTS_NONE = {1: dict(parm_PortName='AXIP', parm_ext_instance='')}


class TestPresenceRule(unittest.TestCase):
    def test_only_ports_with_a_managed_program(self):
        self.assertTrue(uses_managed_program(PORTS_DW))
        self.assertFalse(uses_managed_program(PORTS_NONE))
        self.assertFalse(uses_managed_program({}))
        self.assertFalse(uses_managed_program(None))
        self.assertFalse(uses_managed_program({1: 'broken'}))

    def test_no_view_no_host(self):
        with mock.patch.object(host_mod, 'has_view', return_value=False):
            self.assertIsNone(host_mod.build(object(), None, None, {}, str))


class FakeMgr:
    """ one running Direwolf instance 'dw1' without output """

    def snapshot(self):
        return [dict(name='dw1', profile='direwolf', state='running', pid=4711, uptime=60.0, next_restart_in=None)]

    def get_log_since(self, name, seq=0, limit=None):
        return None


def tr(key):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, 0)


@unittest.skipUnless(host_mod.has_view(), 'view of DEV-Direwolf not merged')
class TestHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, size=(780, 330), ports=None, gui_cfg=None):
        ports = dict(PORTS_DW if ports is None else ports)
        top = tk.Toplevel(self.root)
        top.geometry(f'{size[0]}x{size[1]}+0+0')
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        pw = ttk.PanedWindow(top, orient='vertical')
        pw.pack(fill='both', expand=True)
        text = tk.Text(pw, height=4)
        tree = ttk.Frame(pw, height=70)
        pw.add(text, weight=1)
        pw.add(tree, weight=0)
        gui = mock.MagicMock(channel_index=0)
        gui.get_conn.return_value = None
        host = host_mod.DwMonitorHost(gui, pw, text, lambda: ports, FakeMgr, tr, dict(gui_cfg or {}))
        self.addCleanup(host.stop)
        for _ in range(4):
            top.update()
        return top, pw, host, ports

    def test_folded_pane_between_text_and_table(self):
        _top, pw, host, _ports = self.build()
        self.assertTrue(host.shown)
        self.assertEqual([str(p) for p in pw.panes()].index(str(host.pane)), 1)
        self.assertFalse(host.pane.is_open)

    def test_no_managed_program_no_pane(self):
        _top, pw, host, ports = self.build(ports=PORTS_NONE)
        self.assertFalse(host.shown)
        self.assertEqual(len(pw.panes()), 2)
        ports.update(PORTS_DW)                  # a Direwolf port is added in the settings
        host.update_presence()
        self.assertTrue(host.shown)
        self.assertEqual(len(pw.panes()), 3)
        ports.clear()
        host.update_presence()
        self.assertFalse(host.shown)

    def test_saved_state_and_keys(self):
        top, _pw, host, _ports = self.build((780, 400), gui_cfg={host_mod.CFG_OPEN: True, host_mod.CFG_HEIGHT: 130})
        for _ in range(4):
            top.update()
        self.assertTrue(host.pane.is_open)
        cfg = {}
        host.save(cfg)
        self.assertEqual(cfg[host_mod.CFG_OPEN], True)
        self.assertEqual(cfg[host_mod.CFG_HEIGHT], 130)
        self.assertIn('gui_parm_dwmon_instance', cfg)

    def test_grip_shows_the_state(self):
        top, _pw, host, _ports = self.build()
        host.view.poll()
        for _ in range(3):
            top.update()
        self.assertTrue(host.pane._info_full, 'grip without state')

    def test_stop_ends_the_polls(self):
        _top, _pw, host, _ports = self.build()
        host.stop()
        self.assertIsNone(host._job)

    # ---------------------------------------------------------------- fit
    def misfits(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        for size in MONITOR_ROOMS:
            for opened in (False, True):
                top, _pw, host, _ports = self.build(size, gui_cfg={host_mod.CFG_OPEN: opened})
                host.view.poll()
                for _ in range(3):
                    top.update()
                rows += [(size, opened, row) for row in guiCL_fit.overflow(top)]
                host.stop()
                top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
