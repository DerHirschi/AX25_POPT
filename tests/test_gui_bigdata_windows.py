import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>USERDB-26: UserDB and MH windows with many entries (10 000 user DB, 5 000 MH, measured under xvfb).
* map: tkintermapview lifts all canvas items after every single marker draw (manage_z_order); every move, zoom or
  fit_bounding_box was O(n^2) - one click on an entry of the user DB window took 257 s with 10 000 markers.
  SafeTkinterMapView now lifts once, when Tk is idle.
* MH window: the map is matched to the MH list (only new, gone, moved markers change) instead of being rebuilt on
  every change and every sort; the connection graph holds the newest GRAPH_MAX_PATHS paths (spring_layout of
  1 250 stations took 31 s).
Calls invented (MD<n>xxx); no map tiles are loaded (cache stand-in)."""
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from gui.guiMH.gui_ConnPath_plot import GRAPH_MAX_PATHS, newest_paths


class _NoTiles:
    def get(self, *_a, **_k):
        return None


class TestZOrderOncePerIdle(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        from gui.MapView import tkMapView_override as mv
        patcher = mock.patch.object(mv, 'shared_cache', lambda: _NoTiles())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.mv = mv

    def test_many_markers_lift_once(self):
        mv = self.mv
        lifts = []
        orig = mv.TkinterMapView.manage_z_order
        with mock.patch.object(mv.TkinterMapView, 'manage_z_order', lambda s: (lifts.append(1), orig(s))):
            m = mv.SafeTkinterMapView(root_win=None, master=self.root, width=400, height=300, corner_radius=0)
            m.pack()
            self.root.update()
            for i in range(300):
                m.set_marker(50 + (i % 30) * 0.01, 8 + (i // 30) * 0.01, text='MD%dAAA' % (i % 10))
            m.set_position(50.1, 8.05)
            m.set_zoom(9)
            self.assertLessEqual(len(lifts), 2)                 # old: one lift per marker draw (> 600)
            self.root.update()
            self.assertLessEqual(len(lifts), 3)
            order = m.canvas.find_all()
            marker = [order.index(i) for i in m.canvas.find_withtag('marker')]
            button = [order.index(i) for i in m.canvas.find_withtag('button')]
            self.assertTrue(marker and button)
            self.assertLess(max(marker), min(button))          # the order of the library is kept
            m.set_zoom(10)                                      # pending lift, then closed: no error
            m.destroy()
            self.root.update()


class TestGraphNewestPaths(unittest.TestCase):
    def test_newest_within_age_limited(self):
        now = datetime(2026, 12, 22, 12, 0)
        data = {'MD%dAA%d' % (i % 10, i): {'lastUpdate': now - timedelta(hours=i)} for i in range(1000)}
        data['MD1OLD'] = {'lastUpdate': now - timedelta(days=40)}
        data['MD1BAD'] = {'lastUpdate': None}                   # no time: counts as now
        keys = newest_paths(data, now, 30)
        self.assertEqual(GRAPH_MAX_PATHS, len(keys))
        self.assertEqual(['MD0AA0', 'MD1BAD'], sorted(keys[:2]))
        self.assertNotIn('MD1OLD', newest_paths(data, now, 30, limit=10 ** 6))
        self.assertEqual(['MD0AA0', 'MD1AA1'], newest_paths({k: data[k] for k in ('MD1AA1', 'MD0AA0')}, now, 30))


class _Marker:
    def __init__(self, log, call):
        self.log, self.call = log, call

    def delete(self):
        self.log.append(('del', self.call))


class _Var:
    def __init__(self, value=''):
        self.value = value

    def get(self):
        return self.value


class TestMHMapMatched(unittest.TestCase):
    def _win(self, entries, pos):
        from gui.guiMH.guiMH import MHWin
        log = []
        mh = SimpleNamespace(get_sort_mh_entry=lambda flag_str, reverse: {f'{e.port_id}:{e.own_call}': e
                                                                           for e in entries})
        f = SimpleNamespace(_markers={}, _jitter={}, _port_filter_var=_Var(''), icons={}, log=log,
                            get_mh=lambda: mh,
                            _location=lambda c: pos.get(c, (0, 0, ''))[:2],     # Fern-S2: from the mh.list row
                            _map_widget=SimpleNamespace(set_marker=lambda lat, lon, text, icon: (
                                log.append(('set', text)), _Marker(log, text))[1]))
        f._get_station_icon = lambda call: f.icons.get(call, 'node')
        f._update_map = MHWin._update_map.__get__(f)
        return f

    def test_only_changes_touch_the_map(self):
        ents = [SimpleNamespace(own_call='MD%dAAA' % i, port_id=i % 2) for i in range(6)]
        ents.append(SimpleNamespace(own_call='MD0AAA', port_id=1))       # same call on a second port
        pos = {e.own_call: (50.0 + int(e.own_call[2]), 8.0, 'JO40') for e in ents}
        pos.pop('MD5AAA')                                                # no location: no marker
        f = self._win(ents, pos)
        f._update_map()
        self.assertEqual(5, len(f.log))
        f.log.clear()
        f._update_map()                                                  # nothing changed (e.g. sorted)
        self.assertEqual([], f.log)
        pos['MD1AAA'] = (60.0, 9.0, 'JO50')                              # moved
        f.icons['MD2AAA'] = 'bbs'                                        # other station type
        f._update_map()
        self.assertEqual(sorted([('del', 'MD1AAA'), ('set', 'MD1AAA'), ('del', 'MD2AAA'), ('set', 'MD2AAA')]),
                         sorted(f.log))
        f.log.clear()
        f._port_filter_var.value = '1'                                   # MD0AAA stays: heard on port 1 too
        f._update_map()
        self.assertEqual([('del', 'MD2AAA'), ('del', 'MD4AAA')], sorted(f.log))
        self.assertEqual({'MD0AAA', 'MD1AAA', 'MD3AAA'}, set(f._markers))


if __name__ == '__main__':
    unittest.main()
