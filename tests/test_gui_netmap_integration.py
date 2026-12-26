import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 N177.4: where the network frames of gui/netmap sit -
  * the route audit has three more navigation entries (Netz-Lagebild, NET/ROM-Netz, FWD-Routen); choosing one shows
    its frame instead of the audit body (built once, asked only then), another entry brings the audit body back;
    show_area() opens them too (BBS > FWD-Routen);
  * BBS > FWD-Routen opens the route audit on FWD-Routen once the core has bbs.fwd_net, before that the old
    FwdGraph window;
  (the MH tab Netplan follows once DEV-GUI has handed gui/guiMH/guiMH.py over, KOORDINATION>GUI-2-77).
The route audit stand-ins of test_route_audit_take_r7 (hub over the facade). Invented calls only."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.netmap import open as nm_open
from gui.netmap.frames import FwdFrame, LagebildFrame, NetromFrame
import tests.test_route_audit_take_r7 as _take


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

    def test_counter_check_audit_areas_unchanged(self):
        self.assertTrue(self.win.show_area('overview'))
        self.assertEqual(self.win._net_frames, {})                              # no frame built for nothing
        self.assertFalse(self.win.show_area('no_such_area'))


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
        win = SimpleNamespace(show_area=shown.append)
        manager = SimpleNamespace(route_audit_win=None)
        manager.open_window = lambda key: setattr(manager, 'route_audit_win', win) if key == 'route_audit' else None
        self.assertIs(nm_open.open_in_route_audit(SimpleNamespace(toplevel_manager=manager), 'net_fwd'), win)
        self.assertEqual(shown, ['net_fwd'])
        self.assertIsNone(nm_open.open_in_route_audit(SimpleNamespace(), 'net_fwd'))

    def fwd_menu(self, has):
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
        self.assertEqual(self.fwd_menu(False), ['fwdPath'])                    # until the core has bbs.fwd_net


if __name__ == '__main__':
    unittest.main()
