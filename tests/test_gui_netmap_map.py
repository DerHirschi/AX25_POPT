import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 N177.3 (sketch section 4): the map of the network picture, gui/netmap/map_view.py.
  * map_items: only stations with a position, the rest counted; a locator position hollow with '≈'; NET/ROM routes
    (logical) never drawn; a found way orange; at most 300 markers / 600 lines, the own surroundings first;
  * LagebildFrame: no map (no tile thread) before "Karte" is chosen; built once, switching keeps it; a click names
    the origin of the position; the frame destroyed: the map stops, its threads go to the thread GC;
  * the compact frame (MH tab) has no map button (the MH window has its own map).
The tiles: a cache without a single tile (no network), as in test_gui_userdb_mh_fit. Invented calls (MD<n>xxx)."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from log_assert import assert_no_logs
from netmap_examples import GRAPH, NOW, frozen
from gui.netmap import map_view, model
from tests.display_ok import display_ok


def view_of(answer, view='all', netrom=True):
    layers = {'ax25', 'onward'} | (set(model.NETROM_KINDS) if netrom else set())
    return model.build_view(model.parse_graph(frozen(answer)),
                            model.ViewFilter(view=view, layers=frozenset(layers), show_uncertain=True))


class TestMapItems(unittest.TestCase):
    def test_positions_and_without(self):
        markers, _paths, missing = map_view.map_items(view_of(GRAPH))
        self.assertEqual(sorted(markers), ['MD1OWN', 'MD2DIG', 'MD3NOD', 'MD4NOD', 'MD5NOD'])
        self.assertEqual(missing, 2)                                # MD6USR, MD7XYZ: scheme and list only
        lat, lon, label, colour, hollow, src = markers['MD2DIG']
        self.assertEqual((lat, lon, hollow, src), (51.6, 7.2, True, 'locator'))
        self.assertTrue(label.startswith('≈ '))
        self.assertFalse(markers['MD3NOD'][4])
        self.assertEqual(markers['MD3NOD'][2], 'NODE3:MD3NOD')
        self.assertEqual(markers['MD1OWN'][3], map_view.TYP_COLOURS['own'])

    def test_lines(self):
        _markers, paths, _missing = map_view.map_items(view_of(GRAPH))
        pairs = {frozenset(k[:2]) for k in paths}
        self.assertIn(frozenset(('MD1OWN', 'MD2DIG')), pairs)
        self.assertIn(frozenset(('MD4NOD', 'MD5NOD')), pairs)
        self.assertNotIn('netrom_route', {k[2] for k in paths})     # logical: no radio path
        self.assertFalse({'MD6USR', 'MD7XYZ'} & {c for p in pairs for c in p})
        self.assertNotIn(map_view.MARKED, {p[2] for p in paths.values()})

    def test_counter_check_route_drawn_in_the_scheme_view(self):
        v = view_of(GRAPH)
        self.assertIn('netrom_route', {e.layer for e in v.edges})   # the scheme has it: only the map leaves it out

    def test_marked_way(self):
        _m, paths, _n = map_view.map_items(view_of(GRAPH), marked={('MD2DIG', 'MD1OWN')})
        marked = [k for k, p in paths.items() if p[2] == map_view.MARKED]
        self.assertTrue(marked)
        self.assertEqual({frozenset(k[:2]) for k in marked}, {frozenset(('MD1OWN', 'MD2DIG'))})
        self.assertEqual({paths[k][3] for k in marked}, {4})

    def test_uncertain_grey_and_thin(self):
        answer = {'version': 1, 'built': NOW, 'stations': [['MD1OWN', '', 'own', 51.0, 7.0, 'userdb', NOW, ''],
                                                           ['MD2ABC', '', 'user', 51.2, 7.1, 'userdb', NOW, '']],
                  'edges': [['MD1OWN', 'MD2ABC', 'onward', 'uncertain', NOW, 90, 1, None, None, 'ab', '']]}
        _m, paths, _n = map_view.map_items(view_of(answer))
        (item,) = paths.values()
        self.assertEqual(item[2:], (map_view.styles.UNCERTAIN_COLOUR, 1))

    def test_limits_own_surroundings_first(self):
        stations = [['MD1OWN', '', 'own', 50.0, 7.0, 'userdb', NOW, '']]
        edges = []
        for i in range(400):
            call = 'MD%dA%03d' % (2 + i % 7, i)
            stations.append([call, '', 'user', 50.0 + i / 1000, 7.0, 'userdb', NOW - i, ''])
            edges.append(['MD1OWN', call, 'ax25', 'proven', NOW, 1, 1, None, None, 'both', ''])
        answer = {'version': 1, 'built': NOW, 'stations': stations, 'edges': edges}
        v = model.build_view(model.parse_graph(frozen(answer)),
                             model.ViewFilter(view='all', show_uncertain=True, max_nodes=1500))
        markers, paths, _n = map_view.map_items(v)
        self.assertEqual(len(markers), map_view.MAX_MARKERS)
        self.assertIn('MD1OWN', markers)
        self.assertLessEqual(len(paths), map_view.MAX_PATHS)


class _Threads:
    """ stand-in for the thread GC of the main window """
    def __init__(self):
        self.threads = []

    def add_thread_gc(self, thread):
        self.threads.append(thread)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMapInTheFrame(unittest.TestCase):
    def setUp(self):
        import test_gui_userdb_mh_fit as fit
        from gui.MapView import tkMapView_override as mv
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        patcher = mock.patch.object(mv, 'shared_cache', lambda: fit._NoTiles())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.built = []
        real = mv.SafeTkinterMapView

        def counting(*a, **k):
            m = real(*a, **k)
            self.built.append(m)
            return m
        patcher = mock.patch.object(mv, 'SafeTkinterMapView', counting)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.main = _Threads()

    def frame(self, compact=False):
        from gui.netmap.frames import LagebildFrame
        f = LagebildFrame(self.root, self.main, compact=compact)
        f.pack(fill=tk.BOTH, expand=True)
        self.root.geometry('900x600')
        f._done(True, '', frozen(GRAPH))
        f.netrom_var.set(True)
        f.redraw()
        self.root.update()
        return f

    def fit_afters(self) -> list:
        scripts = [str(self.root.tk.call('after', 'info', i)) for i in self.root.tk.splitlist(
            self.root.tk.call('after', 'info'))]
        return [x for x in scripts if 'fit' in x]

    def mode(self, f, name):
        f.mode_var.set(name)
        f._mode()
        self.root.update()

    def test_no_map_before_it_is_chosen(self):
        f = self.frame()
        self.mode(f, 'list')
        self.mode(f, 'schema')
        self.assertIsNone(f.netmap)
        self.assertEqual(self.built, [])                            # no tile thread for nothing

    def test_built_once_and_drawn(self):
        f = self.frame()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.mode(f, 'map')
            self.mode(f, 'schema')
            self.mode(f, 'map')
        self.assertEqual(len(self.built), 1)
        self.assertEqual(f.netmap.winfo_manager(), 'pack')
        self.assertEqual(f.schema.winfo_manager(), '')
        self.assertEqual(sorted(f.netmap._markers), ['MD1OWN', 'MD2DIG', 'MD3NOD', 'MD4NOD', 'MD5NOD'])
        self.assertEqual(len(self.built[0].canvas_marker_list), 5)
        self.assertIn(f.s('nm_map_missing').format(n=f.netmap.missing), f.status.cget('text'))

    def test_redraw_keeps_unchanged_markers(self):
        f = self.frame()
        self.mode(f, 'map')
        before = {c: m for c, (_i, m) in f.netmap._markers.items()}
        f.redraw()
        self.assertEqual({c: m for c, (_i, m) in f.netmap._markers.items()}, before)

    def test_click_names_the_origin(self):
        f = self.frame()
        self.mode(f, 'map')
        f._selected('MD2DIG')
        self.assertEqual(f.dest_var.get(), 'MD2DIG')
        self.assertEqual(f.route_lbl.cget('text'),
                         f.s('nm_map_origin').format(call='MD2DIG', src=f.s('nm_src_locator')))

    def test_destroyed_frame_stops_the_map(self):
        patcher = mock.patch.object(map_view, 'FIT_WAIT_MS', 60000)   # the fit still waits when the frame goes
        patcher.start()
        self.addCleanup(patcher.stop)
        f = self.frame()
        self.mode(f, 'map')
        m = self.built[0]
        threads = list(m.get_threads())
        self.assertTrue(threads)
        self.assertTrue(self.fit_afters())                         # the fit is waiting (100 ms)
        f.destroy()
        self.assertFalse(m.running)
        self.assertEqual(self.fit_afters(), [])                     # counter-check: no dead after left behind
        for t in threads:
            t.join(5)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertLessEqual(set(self.main.threads), set(threads))

    def test_compact_has_no_map(self):
        f = self.frame(compact=True)
        texts = [w.cget('text') for bar in f.winfo_children() for w in bar.winfo_children()
                 if isinstance(w, ttk.Radiobutton)]
        self.assertNotIn(f.s('nm_mode_map'), texts)
        self.assertIn(f.s('nm_mode_schema'), texts)
        self.mode(f, 'map')                                         # even if set: no map in the compact frame
        self.assertIsNone(f.netmap)


if __name__ == '__main__':
    unittest.main()
