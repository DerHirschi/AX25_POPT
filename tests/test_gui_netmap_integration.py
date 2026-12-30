import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 N177.4: where the network frames of gui/netmap sit -
  * the route audit has three more navigation entries (Netz-Lagebild, NET/ROM-Netz, FWD-Routen); choosing one shows
    its frame instead of the audit body (built once, asked only then), another entry brings the audit body back;
    show_area() opens them too (BBS > FWD-Routen);
  * BBS > FWD-Routen opens the route audit on FWD-Routen, the window FwdGraph is gone (no fallback);
  * the MH tab Netplan is the Lagebild frame now (compact): it asks net.graph only once its tab is shown, the
    hidden tabs ask nothing; the window built and torn down as before (KOORDINATION>GUI-2-80, on 255f72c8c).
The route audit stand-ins of test_route_audit_take_r7 (hub over the facade); the real MH window of
test_gui_mh_leak_r69. Invented calls only."""
import os
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.netmap import open as nm_open
from gui.netmap.frames import FwdFrame, LagebildFrame, NetromFrame
import tests.test_route_audit_take_r7 as _take
import test_gui_mh_leak_r69 as _mhw
from tests.display_ok import display_ok


class RouteAuditNetTest(_take.TakeTest):
    for _n in [n for n in dir(_take.TakeTest) if n.startswith('test_')]:
        locals()[_n] = None                     # the parent's tests run in their own module
    del _n

    def choose(self, area):
        self.win._nav.selection_set(area)
        self.root.update()

    def test_three_entries_after_the_audit(self):
        entries = self.win._nav.get_children('')
        self.assertEqual(entries[-3:], ('net_lagebild', 'net_netrom', 'net_fwd'))
        self.assertEqual(self.win._nav.item('net_netrom', 'text'), self.win._getTabStr('nm_nav_netrom'))

    def test_frame_instead_of_the_body_and_back(self):
        self.choose('net_lagebild')
        frame = self.win._net_frames['net_lagebild']
        self.assertIsInstance(frame, LagebildFrame)
        self.assertEqual(self.win._audit_box.winfo_manager(), '')
        self.assertEqual(frame.winfo_manager(), 'pack')
        self.choose('net_netrom')
        self.assertIsInstance(self.win._net_frames['net_netrom'], NetromFrame)
        self.assertEqual(frame.winfo_manager(), '')
        self.choose('net_lagebild')
        self.assertIs(self.win._net_frames['net_lagebild'], frame)             # built once
        self.choose('overview')
        self.assertEqual(self.win._net_box.winfo_manager(), '')
        self.assertEqual(self.win._audit_box.winfo_manager(), 'pack')
        self.assertEqual(self.win.model.area, 'overview')

    def test_show_area_opens_a_frame(self):
        self.assertTrue(self.win.show_area('net_fwd'))
        self.root.update()
        self.assertIsInstance(self.win._net_frames['net_fwd'], FwdFrame)
        self.assertEqual(self.win._nav.selection(), ('net_fwd',))

    def test_show_area_marks_the_partner_in_the_fwd_frame(self):
        self.assertTrue(self.win.show_area('net_fwd', search='md3bbs'))
        self.assertEqual(self.win._net_frames['net_fwd'].marked, 'MD3BBS')
        self.assertTrue(self.win.show_area('net_fwd'))                         # again without: no mark
        self.assertEqual(self.win._net_frames['net_fwd'].marked, '')

    def test_counter_check_audit_areas_unchanged(self):
        self.assertTrue(self.win.show_area('overview'))
        self.assertEqual(self.win._net_frames, {})                              # no frame built for nothing
        self.assertFalse(self.win.show_area('no_such_area'))



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class MhTabTest(_mhw.MhWindowWorld, unittest.TestCase):
    STATIONS = 5
    HISTORY = 3

    def setUp(self):
        super().setUp()
        self.asked = []
        from gui.guiMain import ui_access
        real = ui_access.core_query_async

        def ask(owner, name, done, **args):
            if name.startswith('net.'):
                self.asked.append((name, args))
                return 0                          # the core of this world has no net.* (refused: nm_no_core)
            return real(owner, name, done, **args)
        patcher = mock.patch('gui.netmap.frames.ui_access.core_query_async', ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tick(self, win):
        win._tab_task_timer = 0
        return win._tab_tasker()

    def test_lagebild_instead_of_netplan(self):
        win = self.window()
        self.root.update()
        tabs = [win._tabclt.tab(t, 'text') for t in win._tabclt.tabs()]
        self.assertEqual(len(tabs), 5)
        self.assertEqual(tabs[4], win._np_frame.s('nm_nav_lagebild'))
        self.assertNotIn('Netplan', tabs)
        self.assertIsInstance(win._np_frame, LagebildFrame)
        self.assertTrue(win._np_frame._compact)
        self.assertIs(win._np_frame._root_win, self.rw)        # ui_access reaches the client over the main window

    def test_asks_only_when_its_tab_is_shown(self):
        win = self.window()
        self.root.update()
        for _ in range(3):
            self.tick(win)                                      # MH tab: the Lagebild asks nothing
        self.assertEqual(self.asked, [])
        win._tabclt.select(4)
        self.root.update()
        self.assertTrue(self.tick(win))
        self.assertEqual([n for n, _a in self.asked], ['net.graph'])
        self.assertEqual(self.asked[0][1]['layers'], ['ax25', 'onward', 'live', 'netrom'])
        self.assertEqual(win._np_frame.status.cget('text'), win._np_frame.s('nm_no_core'))
        self.tick(win)                                          # started once: no second ask per tick
        self.assertEqual(len(self.asked), 1)

    def test_answer_drawn_in_the_tab(self):
        from netmap_examples import GRAPH, frozen
        win = self.window()
        win._tabclt.select(4)
        self.root.update()
        win._np_frame._done(True, '', frozen(GRAPH))
        self.root.update()
        self.assertTrue(win._np_frame.view.stations)
        self.assertTrue(win._np_frame.schema.canvas.find_withtag('station'))

    def test_window_closes_and_goes(self):
        win = self.window()
        win._tabclt.select(4)
        self.root.update()
        self.tick(win)
        win.destroy_win()                                       # hidden: the frame stays, asks nothing more
        self.root.update()
        self.assertTrue(win._withdrawn)
        self.assertFalse(win.tasker())
        frame = win._np_frame
        _mhw.fit_close(win)
        self.root.update()
        self.assertFalse(frame._alive)                          # destroyed with the window: no after left
        self.assertIsNone(frame._after)


class OpenTest(unittest.TestCase):
    def test_available_follows_the_core_queries(self):
        with mock.patch('core.ui_port.queries.QUERIES', {'net.graph': None}):
            self.assertTrue(nm_open.available(nm_open.NET_LAGEBILD))
            self.assertTrue(nm_open.available(nm_open.NET_NETROM))
            self.assertFalse(nm_open.available(nm_open.NET_FWD))
        self.assertFalse(nm_open.available('no_such_area'))
        self.assertIs(nm_open.frame_class(nm_open.NET_FWD), FwdFrame)
        self.assertIsNone(nm_open.frame_class('x'))

    def test_open_in_route_audit(self):
        shown = []
        win = SimpleNamespace(show_area=lambda area, search='': shown.append((area, search)))
        manager = SimpleNamespace(route_audit_win=None)
        manager.open_window = lambda key: setattr(manager, 'route_audit_win', win) if key == 'route_audit' else None
        root = SimpleNamespace(toplevel_manager=manager)
        self.assertIs(nm_open.open_in_route_audit(root, 'net_fwd'), win)
        self.assertIs(nm_open.open_in_route_audit(root, 'net_fwd', call='MD3BBS'), win)   # DEV-BBS: the partner
        self.assertEqual(shown, [('net_fwd', ''), ('net_fwd', 'MD3BBS')])
        self.assertIsNone(nm_open.open_in_route_audit(SimpleNamespace(), 'net_fwd'))

    def fwd_menu(self, has=True):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        opened = []
        util = GuiUtilities.__new__(GuiUtilities)
        util._toplevelMng = SimpleNamespace(open_window=opened.append)
        util._root_cl = SimpleNamespace(toplevel_manager=util._toplevelMng)
        with mock.patch('gui.netmap.open.available', return_value=has), \
                mock.patch('gui.netmap.open.open_in_route_audit', side_effect=lambda r, a: opened.append(a)):
            util._open_fwd_routes()
        return opened

    def test_bbs_fwd_routes_menu(self):
        self.assertEqual(self.fwd_menu(True), ['net_fwd'])
        self.assertEqual(self.fwd_menu(False), ['net_fwd'])     # N177.4: FwdGraph is gone, no fallback window

    def test_fwdgraph_gone(self):
        import importlib.util
        from gui import gui_modules
        from gui.guiMain import guiMain_ToplevelManager as tm
        self.assertIsNone(importlib.util.find_spec('gui.plots.guiBBS_fwdPath_Plot'))
        self.assertFalse(hasattr(tm, 'FwdGraph'))
        self.assertNotIn('fwdPath', gui_modules.OWNER['window'])
        self.assertIn('bbs_fwd_routes', gui_modules.OWNER['menu'])              # counter-check: the menu entry stays


if __name__ == '__main__':
    unittest.main()
