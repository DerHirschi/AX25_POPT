import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>USERDB-34 b, c: user DB overview - live filter on call, name, QTH, locator; the map shows at most
gui_parm_userdb_map_max markers (factory 1000, the stations connected last first) and says 'n of m shown' when
it cuts. Calls and values invented (MD<n>xxx); the map is real, no tiles are loaded."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from cfg.string_tab_userdb import STR_TABLE_USERDB
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from gui.UserDB import overview_model as ovm
from tests.test_gui_userdb_mh_fit import _NoTiles, fill_userdb, make_mh, root_win


class ModelTest(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(1000, ovm.MAP_MAX_DEFAULT)
        for raw, want in ((None, 1000), ('x', 1000), ('', 1000), ('5', 10), (' 250 ', 250), (10 ** 9, 20000)):
            self.assertEqual(want, ovm.norm_map_max(raw), raw)

    def test_row_matches(self):
        ent = SimpleNamespace(call_str='MD1ABC-2', Name='Erika', QTH='Musterstadt', LOC='JO40AB')
        for text in ('', ' ', 'md1abc', 'abc-2', 'erik', 'MUSTER', 'jo40'):
            self.assertTrue(ovm.row_matches(ent, text), text)
        self.assertFalse(ovm.row_matches(ent, 'xyz'))
        self.assertFalse(ovm.row_matches(SimpleNamespace(call_str='MD2X', Name=None), 'none'))

    def test_pick_newest_first_counts_all(self):
        places = {'A': (1, 1), 'B': None, 'C': (2, 2), 'D': (3, 3)}
        chosen, total = ovm.pick_markers(['A', 'B', 'C', 'D'], places.get, 2)
        self.assertEqual(([('A', 1, 1), ('C', 2, 2)], 3), (chosen, total))

    def test_factory_config_and_strings(self):
        from cfg.default_config import getNew_maniGUI_parm
        self.assertEqual(1000, getNew_maniGUI_parm()[ovm.MAP_MAX_KEY])
        for key in ('userdb_ov_filter', 'userdb_ov_map_max', 'userdb_ov_map_shown'):
            self.assertEqual(len(LANG_IND), len(STR_TABLE_USERDB[key]), key)


class WindowTest(TmpDataDirMixin, unittest.TestCase):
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
        fill_userdb(self.udb, 30)
        for i, ent in enumerate(sorted(self.udb.db.values(), key=lambda e: e.call_str)):
            ent.last_conn = '%02d.12.26 10:00:00' % (i % 28 + 1) if ent.call_str != 'ALL' else None
        self.rw = root_win(self.root, self.udb, make_mh(4))
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=1)
        p.start()
        self.addCleanup(p.stop)

    def _win(self):
        from gui.UserDB.guiUserDBoverview import UserDBtreeview
        win = UserDBtreeview(self.rw)
        self.addCleanup(lambda: (win._map_widget.destroy(), tk.Toplevel.destroy(win)))
        from userdb_facade_bench import map_now
        return map_now(win)         # R75 TW-P147-7: the markers come after the first picture

    def _calls(self, win):
        return [win._tree.item(i)['values'][0] for i in win._tree.get_children()]

    def test_live_filter(self):
        win = self._win()
        everything = self._calls(win)
        self.assertGreater(len(everything), 20)
        win._filter_var.set('md3')
        win._update_tree()
        self.assertTrue(self._calls(win))
        self.assertTrue(all(str(c).startswith('MD3') for c in self._calls(win)))
        win._filter_var.set('ortsname an der musterstraße 7')          # QTH
        win._update_tree()
        self.assertEqual(1, len(self._calls(win)))
        win._filter_var.set('')
        win._update_tree()
        self.assertEqual(everything, self._calls(win))

    def test_cap_newest_first_hint_and_stored(self):
        with mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', return_value=10), \
                mock.patch('gui.UserDB.guiUserDBoverview.gui_cfg_merge') as store:     # Fern-S2: GUI config mirror
            win = self._win()
            self.assertEqual(10, len(win._markers))
            newest = [self.udb.db[k].call_str for k in self.udb.get_sort_entr('last_conn', False)][:10]
            self.assertEqual(sorted(newest), sorted(win._markers))
            self.assertEqual('10 of 30 shown', win._map_shown_var.get())
            win._map_max_var.set('100')
            win._map_max_changed()
            from userdb_facade_bench import map_now
            map_now(win)
            store.assert_called_once_with(self.rw, 'gui_main_parm', {ovm.MAP_MAX_KEY: 100})
        self.assertEqual(30, len(win._markers))
        self.assertEqual('', win._map_shown_var.get())                  # nothing cut: no hint


if __name__ == '__main__':
    unittest.main()
