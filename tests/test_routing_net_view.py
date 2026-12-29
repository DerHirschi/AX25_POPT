import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Routing > Netz, schema and map (PRIO list, R35): options 'measured routes only' and 'hide destinations without
route' (kept in the GUI settings, off by default = as before), zoom toolbar of the schema."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg import default_config
from cfg.string_tab_routing import STR_TABLE_ROUTING
from gui.routing.topology import build_network, view_prune, measured_routes, normalize_view_cfg, VIEW_CFG_KEY, \
    VIEW_CFG_DEFAULT
from tests.display_ok import display_ok

KEYS = ('rt_f_measured_only', 'rt_f_hide_no_route', 'rt_tip_measured_only', 'rt_tip_hide_no_route', 'rt_zoom_fit',
        'rt_tip_zoom')


def snap():
    return dict(
        status=dict(node_call='MD1TES', alias='TESTN'),
        peers=[dict(call='TEST01', port_id=1, typ='I', enabled=True, link_state='up', quality=42, my_quality=40,
                    last_rtt=0),
               dict(call='TEST02', port_id=1, typ='L', enabled=True, link_state='up', quality=60, last_rtt=0)],
        nodes=[dict(call='MD2XYZ', alias='', best_quality=80, best_peer='TEST01', hops=2,
                    routes=[dict(peer='TEST01', quality=80, lt=2), dict(peer='TEST02', quality=90, lt=3)]),
               dict(call='MD3ABC', alias='', best_quality=90, best_peer='TEST02', hops=1,
                    routes=[dict(peer='TEST02', quality=90, lt=1)]),
               dict(call='MD4DEF', alias='', best_quality=0, best_peer='', hops=0,
                    routes=[dict(peer='TEST01', quality=0, lt=4)]),
               dict(call='MD5GHI', alias='', best_quality=0, best_peer='', hops=0, routes=[])])


def dests(net):
    return sorted(c for c, n in net.nodes.items() if n.kind == 'dest')


class TestModel(unittest.TestCase):

    def test_default_unchanged(self):
        before = build_network(snap())
        after = view_prune(build_network(snap()), snap())
        self.assertEqual(dests(after), dests(before))
        self.assertEqual(len(after.edges), len(before.edges))

    def test_measured(self):
        self.assertEqual(measured_routes(snap()),
                         {'MD2XYZ': {'TEST01'}, 'MD3ABC': set(), 'MD4DEF': set(), 'MD5GHI': set()})
        net = view_prune(build_network(snap()), snap(), measured_only=True)
        self.assertEqual(dests(net), ['MD2XYZ'])
        ways = sorted((e.a, e.b, e.kind) for e in net.edges if e.kind != 'link')
        self.assertEqual(ways, [('TEST01', 'MD2XYZ', 'best')])          # the way over L link TEST02 is gone
        self.assertIn('TEST02', net.nodes)                              # links stay

    def test_link_kinds_and_learnt_route(self):
        from gui.routing.topology import link_measured, ROUTE_LEARN
        self.assertTrue(link_measured({'typ': 'N+', 'my_quality': 5, 'last_rtt': 0}))
        self.assertTrue(link_measured({'typ': 'F', 'my_quality': 5}))
        self.assertTrue(link_measured({'typ': 'L+', 'last_rtt': 3}))
        self.assertFalse(link_measured({'typ': 'L+', 'my_quality': 5, 'last_rtt': 0}))
        self.assertFalse(link_measured({'typ': 'N-', 'my_quality': 5}))
        self.assertFalse(link_measured({'typ': 'I', 'my_quality': 0, 'last_rtt': 9}))
        s = snap()
        s['nodes'][0]['routes'][0]['route_quality'] = ROUTE_LEARN          # only learnt, not yet reported
        self.assertEqual(measured_routes(s)['MD2XYZ'], set())

    def test_hide_no_route(self):
        net = view_prune(build_network(snap()), snap(), hide_no_route=True)
        self.assertEqual(dests(net), ['MD2XYZ', 'MD3ABC'])
        self.assertFalse([e for e in net.edges if 'MD4DEF' in (e.a, e.b)])

    def test_cfg(self):
        self.assertEqual(normalize_view_cfg(None), VIEW_CFG_DEFAULT)
        self.assertEqual(normalize_view_cfg({'measured_only': True, 'x': 1, 'hide_no_route': 'yes'}),
                         {'measured_only': True, 'hide_no_route': False})
        self.assertFalse(any(VIEW_CFG_DEFAULT.values()))                # default: as before
        self.assertIn(VIEW_CFG_KEY, default_config.getNew_maniGUI_parm())

    def test_texts_all_languages(self):
        for key in KEYS:
            texts = STR_TABLE_ROUTING[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
        self.assertEqual(len(set(STR_TABLE_ROUTING['rt_f_measured_only'])), 11)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTab(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.stored = {}
        self.patches = [
            mock.patch('gui.routing.tab_network.POPT_CFG.get_guiPARM_main_param_by_key',
                       side_effect=lambda k: self.stored.get(k)),
            mock.patch('gui.routing.tab_network.gui_cfg_merge', side_effect=lambda _owner, _area, values: self.stored.update(values))]
        for p in self.patches:
            p.start()
        from gui.routing.tab_network import NetworkTab
        win = SimpleNamespace(own_station_calls=lambda: ['MD1TES'], popt=None)
        self.tab = NetworkTab(self.root, win)
        self.tab.pack(fill='both', expand=True)
        self.root.geometry('900x600')
        self.tab._views.select(1)
        self.root.update()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.root.destroy()

    def drawn(self):
        c = self.tab._canvas
        return sorted({t[2:] for i in c.find_withtag('node') for t in c.gettags(i) if t.startswith('n:')})

    def test_options_kept_and_applied(self):
        self.tab.update_snapshot(snap())
        self.root.update()
        self.assertIn('MD5GHI', self.drawn())
        self.tab._v_no_route.set(True)
        self.tab._view_option()
        self.tab.update_snapshot(snap())
        self.root.update()
        self.assertNotIn('MD5GHI', self.drawn())
        self.assertEqual(self.stored[VIEW_CFG_KEY], {'measured_only': False, 'hide_no_route': True})
        self.tab._v_measured.set(True)
        self.tab._view_option()
        self.tab.update_snapshot(snap())
        self.root.update()
        self.assertEqual([c for c in self.drawn() if c.startswith('MD') and c != 'MD1TES'], ['MD2XYZ'])
        self.tab._views.select(0)                                       # the list shows every destination
        self.tab.update_snapshot(snap())
        self.assertEqual(len(self.tab._list.tree.get_children()), 7)

    def test_zoom(self):
        self.tab.update_snapshot(snap())
        self.root.update()
        c = self.tab._canvas

        def own_xy():
            x1, y1, x2, y2 = c.coords(c.find_withtag('n:MD1TES')[0])
            return (x1 + x2) / 2, (y1 + y2) / 2

        def link_dist():
            x1, y1, x2, y2 = c.coords(c.find_withtag('n:TEST01')[0])
            ox, oy = own_xy()
            return abs((x1 + x2) / 2 - ox) + abs((y1 + y2) / 2 - oy)

        base = link_dist()
        self.tab._zoom_by(2.0)
        self.assertEqual(self.tab._zoom_label.cget('text'), '200 %')
        self.assertAlmostEqual(link_dist(), 2 * base, delta=1)
        self.tab._zoom_by(100.0)
        self.assertEqual(self.tab._zoom, 8.0)                            # at most ZOOM_MAX
        at = own_xy()
        self.tab._zoom_by(0.5, at=at)                                    # the point under the pointer stays
        self.assertAlmostEqual(own_xy()[0], at[0], delta=1)
        self.tab._zoom_fit()
        self.assertEqual((self.tab._zoom, self.tab._pan), (1.0, (0.0, 0.0)))
        self.assertAlmostEqual(link_dist(), base, delta=1)


if __name__ == '__main__':
    unittest.main()
