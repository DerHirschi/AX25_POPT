"""User-DB window map (Pi measurement, 10 000 entries): a selection took 4.4 s - the map carried a marker for
every entry and moved up to four times per selection (reset to the own place, then fit_bounding_box), each
move redrawing every marker. Now at most the overview's cap (gui_parm_userdb_map_max), the stations connected
last first, and one move per selection. Logic only, no Tk window; calls invented (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

LET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def _calls(n):
    return ['MD%d%s%s%s' % (i % 10, LET[i % 26], LET[(i // 26) % 26], LET[(i // 676) % 26]) for i in range(n)]


class _UserDB:
    def __init__(self, n, located=True):
        self.db = {c: SimpleNamespace(call_str=c) for c in _calls(n)}
        self.located = located

    def get_database(self):
        return dict(self.db)

    def get_sort_entr(self, flag_str='', reverse=False):
        return list(self.db)

    def get_location(self, call):
        return (50.0, 8.0, 'JO40AA') if self.located else (0, 0, '')


class _Map:
    def __init__(self):
        self.markers, self.moves = 0, []

    def set_marker(self, *a, **k):
        self.markers += 1
        return mock.MagicMock()

    def set_path(self, *a, **k):
        return mock.MagicMock()

    def set_position(self, *a):
        self.moves.append('position')

    def set_zoom(self, *a):
        self.moves.append('zoom')

    def fit_bounding_box(self, *a):
        self.moves.append('fit')


def _window(user_db):
    from gui.UserDB import guiUserDB
    win = guiUserDB.UserDB.__new__(guiUserDB.UserDB)
    win._markers, win._paths, win._current_path = {}, [], None
    win._map_widget = _Map()
    win._own_lat, win._own_lon = 49.0, 7.0
    win.get_userDB = lambda: user_db
    win._get_station_icon = lambda call: None
    win._tree = mock.MagicMock()
    return win


class MapCapTest(unittest.TestCase):
    def test_at_most_the_cap(self):
        from gui.UserDB import overview_model as ovm
        win = _window(_UserDB(1500))
        with mock.patch('gui.UserDB.guiUserDB.POPT_CFG') as cfg:
            cfg.get_guiPARM_main_param_by_key.side_effect = lambda key: 100 if key == ovm.MAP_MAX_KEY else None
            win._update_map()
        self.assertEqual(100, win._map_widget.markers)
        self.assertEqual(set(_calls(100)), set(win._markers))         # the newest first

    def test_one_move_per_selection(self):
        win = _window(_UserDB(20))
        win._tree.selection.return_value = ['i1']
        win._tree.item.return_value = {'values': ['MD1AAA']}
        win._draw_connection()
        win._draw_connection()                                         # a path exists: no reset first any more
        self.assertEqual(['fit', 'fit'], win._map_widget.moves)

    def test_unknown_position_goes_back_once(self):
        win = _window(_UserDB(5, located=False))
        win._current_path = mock.MagicMock()
        win._tree.selection.return_value = ['i1']
        win._tree.item.return_value = {'values': ['MD1AAA']}
        with mock.patch('gui.UserDB.guiUserDB.POPT_CFG') as cfg:
            cfg.get_CFG_aprs_ais.return_value = {'ais_lat': 1.0, 'ais_lon': 2.0}
            win._draw_connection()
        self.assertEqual(['position', 'zoom'], win._map_widget.moves)


if __name__ == '__main__':
    unittest.main()
