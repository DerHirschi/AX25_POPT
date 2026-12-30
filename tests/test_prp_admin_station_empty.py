"""
PRP-Admin, Stationsliste (R41 Nutzerwunsch): leere Liste zeigt einen kurzen Text statt einer leeren Fläche,
und die Stationsspalte passt bei 1280x720 und 1536x810 (normale und +10 % Schrift, alle Sprachen).
Braucht ein Display (xvfb-run), sonst übersprungen.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401,E402  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cliStationIdent import get_station_id_obj
from prp.prp_const import PRP_VER_ADM_SIG
from tests.test_prp_netrom_l4 import _pair
from tests.display_ok import display_ok

try:
    import tkinter as tk
except ImportError:  # pragma: no cover
    raise unittest.SkipTest('tkinter fehlt')

SYSOP = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'
NODE = '{PoPTNode-' + PRP_VER_ADM_SIG + '-4}'


@unittest.skipUnless(display_ok(), 'kein Display (xvfb-run benutzen)')
class StationListEmpty(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'Tk nicht verfügbar: {ex}')
        self.root.withdraw()
        self.conns = {}
        # R56: the window reads the snapshot prp.station_states through its UiClient (no core handler)
        import prp.prp_ui_port  # noqa: F401  (registers the prp.* names)
        from core.ui_port import LocalClient
        from test_ui_port_s2_facade import fake_core
        self.core = fake_core()
        # the snapshot is built every 0.2 s of wall time; the test runs core rounds faster: build it in each
        from core.ui_port.queries import SNAPSHOTS
        _snap = SNAPSHOTS['prp.station_states']
        _refresh, _snap.refresh_s = _snap.refresh_s, 0.0
        self.addCleanup(setattr, _snap, 'refresh_s', _refresh)
        self.core.get_all_connections = lambda: dict(self.conns)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.gui_root = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(prp_admin_win=None),
                                        ui_client=LocalClient(self.core, role='admin'), channel_index=0,
                                        get_remote_monitor_pack_buffer=lambda: {})

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass        # already gone

    def _core_round(self):
        """ one core round that builds every due snapshot: PRP-137 (Windows fit run, "1 is not false" once) - the
        round's REFRESH_BUDGET_S (0.1 s) ran out on a slow host before prp.station_states (built last time, so
        last in the order) and the window still read the empty list; the live GUI reads it a round later """
        from test_ui_port_s2_facade import tasker_round
        with mock.patch('core.ui_port.queries.REFRESH_BUDGET_S', 60.0):
            tasker_round(self.core)

    def _win(self):
        from gui.prp.admin.admin_window import PRPAdminWindow
        self._core_round()
        win = PRPAdminWindow(self.gui_root)
        self.root.update()
        return win

    def _node_conn(self, ch):
        _eng, a, b = _pair()
        a.cli.get_own_stat_identy = lambda: get_station_id_obj(SYSOP)
        a.cli.stat_identifier = get_station_id_obj(NODE)
        a.ch_index = ch
        return a

    def test_empty_text_shown_and_hidden(self):
        from cfg.constant import SERVICE_CH_START
        win = self._win()
        self.assertTrue(win._st_empty.winfo_ismapped())
        self.assertIn(str(SERVICE_CH_START - 1), win._st_empty.cget('text'))
        a = self._node_conn(1)
        self.conns[1] = a
        self._core_round()
        win._scan_stations()
        self.root.update()
        self.assertFalse(win._st_empty.winfo_ismapped())
        self.assertEqual(win._st_tree.get_children(''), (str(a.prp.uid),))
        del self.conns[1]                                   # getrennt
        self._core_round()
        win._scan_stations()
        self.root.update()
        self.assertTrue(win._st_empty.winfo_ismapped())
        self.assertEqual(win._st_tree.get_children(''), ())
        win.destroy_win()

    def test_service_channel_station_not_listed(self):
        from cfg.constant import SERVICE_CH_START
        self.conns[SERVICE_CH_START] = self._node_conn(SERVICE_CH_START)
        win = self._win()
        self.assertEqual(win._st_tree.get_children(''), ())
        self.assertTrue(win._st_empty.winfo_ismapped())
        win.destroy_win()

    def test_station_column_fits(self):
        """ 1280x720 and 1536x810, normal and +10 % fonts, every language: the station column is not cut """
        from cfg.constant import LANG_IND
        from gui.gui_classes.guiCL_fit import scale_fonts
        bad = []
        for factor in (1.0, 1.1):
            if factor != 1.0:
                scale_fonts(self.root, factor)
            for lang in sorted(LANG_IND.values()):
                with mock.patch('gui.prp.admin.theme.POPT_CFG.get_guiCFG_language', return_value=lang):
                    for with_station in (False, True):
                        self.conns.clear()
                        if with_station:
                            self.conns[1] = self._node_conn(1)
                        win = self._win()
                        for width, height in ((1280, 720), (1536, 810)):
                            win.geometry(f'{width - 40}x{height - 80}+0+0')
                            self.root.update()
                            side = win._st_tree.master
                            # the column gets what it asks for, and the empty text stays inside it
                            if side.winfo_width() + 2 < side.winfo_reqwidth():
                                bad.append((factor, lang, width, with_station, 'width'))
                            if side.winfo_height() + 2 < side.winfo_reqheight():
                                bad.append((factor, lang, width, with_station, 'height'))
                            lbl = win._st_empty
                            if lbl.winfo_ismapped() and lbl.winfo_x() + lbl.winfo_width() > side.winfo_width() + 2:
                                bad.append((factor, lang, width, with_station, 'empty text'))
                        win.destroy_win()
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
