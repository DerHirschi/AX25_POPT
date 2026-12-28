import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>USERDB-47 (R43): the user DB overview (UserDBtreeview) keeps its behaviour while its code moves into
gui/UserDB/overview_model.py - rows and their text, sorting and the toggle of a header click, row icons, marker
icons, the connection line with its map frame, the selection. Pinned against the code before the rework. Calls
and values invented (MD<n>xxx); the map is real, no tiles are loaded."""
import tkinter as tk
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from tests.test_gui_userdb_mh_fit import _NoTiles, fill_userdb, make_mh, root_win

OWN = (50.0, 8.0)



class PinnedTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        p = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        p.start()
        self.addCleanup(p.stop)
        from UserDB.UserDBmain import UserDB
        self.udb = UserDB()
        fill_userdb(self.udb, 12)
        for i, ent in enumerate(sorted(self.udb.db.values(), key=lambda e: e.call_str)):
            if ent.call_str == 'ALL':
                continue
            ent.last_conn = '%02d.12.26 10:00:00' % (i + 1)
            ent.Distance = (-1, 0.4, 12.6, 300.0)[i % 4]
            ent.Sysop_Call = 'MD%dSYS' % (i % 3)
            ent.Land = ('DL', 'OE', 'HB')[i % 3]
            ent.LOC = 'JO%02dAB' % (40 + i)
        self.rw = root_win(self.root, self.udb, make_mh(2))
        self.img16 = tk.PhotoImage(master=self.root, width=2, height=2)
        self.img24 = {k: tk.PhotoImage(master=self.root, width=3, height=3) for k in ('X', 'B', 'r', 'y', 'S')}
        self.symbols = {}                                          # call -> APRS symbol of the node table
        ais = self.rw.get_AIS_mainGUI()
        ais.get_symbol_fm_node_tab = lambda c: self.symbols.get(c, '')
        aprs = self.rw.get_PH_mainGUI().get_aprs_ais()
        aprs.get_symbol_fm_node_tab = lambda c: self.symbols.get(c, '')
        self.rw.guiIcon.get_aprs_icon_tab_16 = lambda: {'/S': self.img16}
        self.rw.guiIcon.get_aprs_icon_tab_24 = lambda: {('\\', 'X'): self.img24['X'], '/B': self.img24['B'],
                                                        '/r': self.img24['r'], '/y': self.img24['y'],
                                                        '/S': self.img24['S']}
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1),
                      mock.patch.object(POPT_CFG, 'get_CFG_aprs_ais',
                                        return_value={'ais_lat': OWN[0], 'ais_lon': OWN[1]})):
            patch.start()
            self.addCleanup(patch.stop)

    def _win(self):
        from gui.UserDB.guiUserDBoverview import UserDBtreeview
        win = UserDBtreeview(self.rw)
        self.addCleanup(lambda: (win._map_widget.destroy(), tk.Toplevel.destroy(win)))
        from userdb_facade_bench import map_now
        return map_now(win)         # R75 TW-P147-7: the markers come after the first picture

    def _rows(self, win):
        return [tuple(str(v) for v in win._tree.item(i)['values']) for i in win._tree.get_children()]

    def _expected_rows(self, keys):
        rows = []
        for key in keys:
            ent = self.udb.db[key]
            dist = round(ent.Distance)
            rows.append((ent.call_str, str(ent.Sysop_Call), str(ent.TYP), str(ent.LOC),
                         'n/a' if dist < 0 else str(dist), str(ent.QTH), str(ent.Land),
                         '' if ent.last_conn is None else str(ent.last_conn)))
        return rows

    # ------------------------------------------------------------------ rows and sorting
    def test_rows_text_and_first_sort(self):
        win = self._win()
        # opened sorted by call (get_sort_entr('call', False)); the next click on a header sorts reversed
        self.assertEqual(self._expected_rows(self.udb.get_sort_entr('call', False)), self._rows(win))
        self.assertTrue(win._rev_ent)
        self.assertEqual('call', win._sort_flag)

    def test_header_click_toggles(self):
        win = self._win()
        for flag in ('call', 'sysop', 'typ', 'loc', 'dist', 'qth', 'land', 'last_conn'):
            rev = win._rev_ent
            win._sort_entry(flag)
            self.assertEqual(self._expected_rows(self.udb.get_sort_entr(flag, rev)), self._rows(win), flag)
            self.assertEqual(not rev, win._rev_ent, flag)
        rev = win._rev_ent
        win._update_entry()                                     # data again with the next direction, no toggle
        self.assertEqual(self._expected_rows(self.udb.get_sort_entr('last_conn', rev)), self._rows(win))
        self.assertEqual(rev, win._rev_ent)

    def test_last_conn_none_and_datetime(self):
        from datetime import datetime
        from fnc.str_fnc import conv_time_DE_str
        ents = sorted((e for e in self.udb.db.values() if e.call_str != 'ALL'), key=lambda e: e.call_str)
        ents[0].last_conn = None
        when = datetime(2026, 12, 1, 9, 8, 7)
        ents[1].last_conn = when
        win = self._win()
        rows = {r[0]: r for r in self._rows(win)}
        self.assertEqual('', rows[ents[0].call_str][7])
        self.assertEqual(conv_time_DE_str(when), rows[ents[1].call_str][7])

    def test_row_icon_from_the_node_table(self):
        ents = sorted((e for e in self.udb.db.values() if e.call_str != 'ALL'), key=lambda e: e.call_str)
        self.symbols[ents[2].call_str] = '/S'
        win = self._win()
        images = {str(win._tree.item(i)['values'][0]): win._tree.item(i)['image'] for i in win._tree.get_children()}
        self.assertEqual(str(self.img16), str(images[ents[2].call_str][0]))
        self.assertFalse(images[ents[3].call_str])

    def test_filter_keeps_sort(self):
        win = self._win()
        win._sort_entry('dist')
        win._filter_var.set('md3')
        win._update_tree()
        keys = [k for k in self.udb.get_sort_entr('dist', True) if self.udb.db[k].call_str.startswith('MD3')]
        self.assertEqual(self._expected_rows(keys), self._rows(win))

    # ------------------------------------------------------------------ map
    def _located(self):
        for i, ent in enumerate(sorted((e for e in self.udb.db.values() if e.call_str != 'ALL'),
                                       key=lambda e: e.call_str)):
            ent.LOC = ('JO40AB', 'JN58TD', 'JO62QM', 'IO91WM')[i % 4]
            ent.Lat, ent.Lon = 0, 0

    def test_marker_icons(self):
        ents = sorted((e for e in self.udb.db.values() if e.call_str != 'ALL'), key=lambda e: e.call_str)
        self._located()
        self.symbols[ents[0].call_str] = '/S'                    # APRS symbol first
        win = self._win()
        icons = {call: data['marker'].icon for call, data in win._markers.items()}
        self.assertIs(self.img24['S'], icons[ents[0].call_str])
        # USERDB-49: without an APRS symbol the type icon (BBS/NODE/SYSOP), other types the default
        by_typ = {'BBS': 'B', 'NODE': 'r', 'SYSOP': 'y', 'DIGI': 'X'}
        for ent in ents[1:]:
            self.assertIs(self.img24[by_typ[ent.TYP]], icons[ent.call_str], ent.call_str)

    def test_connection_line_frame_and_reset(self):
        self._located()
        win = self._win()
        calls = [win._tree.item(i)['values'][0] for i in win._tree.get_children()]
        with mock.patch.object(win._map_widget, 'fit_bounding_box') as fit, \
                mock.patch.object(win._map_widget, 'set_position') as set_pos, \
                mock.patch.object(win._map_widget, 'set_zoom') as set_zoom:
            first = win._tree.get_children()[0]
            win._tree.selection_set(first)
            win._draw_connection(None, win._tree)
            self.assertEqual([str(calls[0])], [str(c) for c in win._selected])
            lat, lon, _loc = self.udb.get_location(str(calls[0]))
            self.assertEqual([(OWN[0], OWN[1]), (lat, lon)], [tuple(p) for p in win._current_path.position_list])
            self.assertIn('Own', win._markers)
            pad = 0.1 * max(abs(lat - OWN[0]), abs(lon - OWN[1]), 0.01)
            fit.assert_called_once()
            (north, west), (south, east) = fit.call_args[0]
            self.assertAlmostEqual(max(lat, OWN[0]) + pad, north)
            self.assertAlmostEqual(min(lon, OWN[1]) - pad, west)
            self.assertAlmostEqual(min(lat, OWN[0]) - pad, south)
            self.assertAlmostEqual(max(lon, OWN[1]) + pad, east)
            set_pos.assert_not_called()
            win._tree.selection_set(win._tree.get_children()[1])     # next selection: old line goes, view reset
            win._draw_connection(None, win._tree)
            set_pos.assert_called_once_with(OWN[0], OWN[1])
            set_zoom.assert_called_once_with(6)
            self.assertEqual(2, fit.call_count)

    def test_no_line_without_place(self):
        for ent in self.udb.db.values():
            ent.LOC, ent.Lat, ent.Lon = '', 0, 0
        win = self._win()                                         # no entry has a place
        win._tree.selection_set(win._tree.get_children()[0])
        win._draw_connection(None, win._tree)
        self.assertIsNone(win._current_path)
        self.assertEqual({}, win._markers)

    def test_open_main_userdb(self):
        win = self._win()
        opened = []
        win._root_win.toplevel_manager.open_user_db_win = lambda ent_key: opened.append(ent_key)
        win._open_main_UserDB()
        self.assertEqual([], opened)
        win._tree.selection_set(win._tree.get_children()[:2])
        win._entry_selected(None)
        win._key_is_pressed = True
        win._open_main_UserDB()
        self.assertEqual([], opened)
        win._key_is_pressed = False
        win._open_main_UserDB()
        self.assertEqual([win._selected[-1]], opened)
        self.assertEqual(2, len(win._selected))


if __name__ == '__main__':
    unittest.main()
