import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""A18 (gap audit R82, P101 N175a): the BBS forward network of the route audit had no map and no view 'Partner'
(SKIZZE_PRIO101 0 d / 3.2) - FwdFrame.VIEWS: schema, boxes, edges, origins only.
  * Partner: one row per own forward partner from bbs.fwd_net 'partners' (bit/s, sessions, aborts, down since,
    last good session, PM balance, BL group), read only, down first; a double click opens the forward window on it;
  * Map: the places of the boxes - lat/lon as DEV-BBS sends them, else the locator (approximate); the status counts
    the boxes without a place (until now bbs.fwd_net sends none: every box);
  * counter check: VIEWS without 'map' / 'partners' on the head before. Calls made up (MD<n>xxx)."""
import tkinter as tk
import unittest
from unittest import mock

from gui.netmap import model
from netmap_examples import FWD_NET, NOW, frozen
from tests.display_ok import display_ok


def fwd(**nodes_extra):
    """ FWD_NET with a second partner (down) and extra node fields per call """
    net = dict(FWD_NET)
    net['nodes'] = [dict(n, **nodes_extra.get(n['call'], {})) for n in FWD_NET['nodes']]
    net['partners'] = dict(FWD_NET['partners'], MD3BBS={'bps': None, 'runs': 3, 'aborts': 2, 'down': True,
                                                        'fail_since': NOW - 86400, 'last_good': None,
                                                        'balance_pn': False, 'bl_group': '', 'held': True})
    return net


class TestModel(unittest.TestCase):
    def test_places_of_the_boxes(self):
        net = model.parse_fwd_net(frozen(fwd(MD2BBS={'lat': 51.5, 'lon': 7.2, 'pos_src': 'aprs'},
                                             MD3BBS={'locator': 'JN58td'}, MD4BBS={'lat': 99, 'lon': 7})))
        st = net.graph.stations
        self.assertEqual((st['MD2BBS'].lat, st['MD2BBS'].lon, st['MD2BBS'].pos_src), (51.5, 7.2, 'aprs'))
        self.assertTrue(st['MD3BBS'].has_pos and st['MD3BBS'].approx)
        self.assertEqual(st['MD3BBS'].pos_src, 'locator')
        self.assertFalse(st['MD4BBS'].has_pos)                     # lat 99: no place
        self.assertFalse(st['MD1BBS'].has_pos)                     # the own box: no node row, no place

    def test_no_place_sent(self):
        net = model.parse_fwd_net(frozen(FWD_NET))
        self.assertFalse(any(s.has_pos for s in net.graph.stations.values()))

    def test_partner_rows(self):
        rows = model.partner_rows(model.parse_fwd_net(frozen(fwd())))
        self.assertEqual([r[0] for r in rows], ['MD3BBS', 'MD2BBS'])        # down first
        self.assertEqual(rows[1][:4], ['MD2BBS', 1200, 40, 1])
        self.assertEqual(rows[0][4:10], [True, NOW - 86400, None, False, '', True])


class _FakeMap(tk.Frame):
    """ NetMap without tiles: what was shown, how many without a place """
    def __init__(self, master, _root_win, on_select=None, **_kw):
        super().__init__(master)
        self.shown, self.missing, self.on_select = [], 0, on_select

    def show(self, view, marked=frozenset()):
        self.shown.append(view)
        self.missing = sum(1 for s in view.stations.values() if not s.has_pos)

    def origin(self, _call):
        return ''


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFrame(unittest.TestCase):
    def setUp(self):
        from tests.test_gui_netmap_frames import Base
        self.base = Base()
        Base.setUp(self.base)
        self.addCleanup(self.base.doCleanups)
        p = mock.patch('gui.netmap.frames.NetMap', _FakeMap)
        p.start()
        self.addCleanup(p.stop)
        from gui.netmap.frames import FwdFrame
        self.f = self.base.frame(FwdFrame)
        self.f.start()
        self.base.client.answer('bbs.fwd_net', frozen(fwd(MD2BBS={'locator': 'JO31'})))
        self.base.root.update()

    def test_views(self):
        self.assertEqual(list(self.f.VIEWS), ['schema', 'map', 'list', 'edges', 'origins', 'partners'])

    def test_partners_view(self):
        self.f.mode_var.set('partners')
        self.f._mode()
        self.base.root.update()
        self.assertTrue(self.f.partners.winfo_manager())
        rows = [self.f.partners.item(i, 'values') for i in self.f.partners.get_children('')]
        self.assertEqual([r[0] for r in rows], ['MD3BBS', 'MD2BBS'])
        self.assertEqual([str(v) for v in rows[1][1:4]] + [rows[1][6], rows[1][7]], ['1200', '40', '1', 'Yes', 'A'])
        self.assertEqual((rows[0][1], rows[0][5], rows[0][6], rows[0][7]), ('-', '-', 'No', '-'))
        self.assertTrue(rows[0][4])                                  # down since
        with mock.patch('gui.bbs_gui.bbs_fwd_jump.open_bbs_fwd', return_value=object()) as jump:
            self.f.partners.selection_set(self.f.partners.get_children('')[1])
            self.f._list_double(self.f.partners)
        self.assertEqual(jump.call_args[0][1:], ('routes', 'MD2BBS'))

    def test_map_view(self):
        self.assertIsNone(self.f.netmap)                             # no map (no tiles) before it is shown
        self.f.mode_var.set('map')
        self.f._mode()
        self.base.root.update()
        m = self.f.netmap
        self.assertTrue(m.winfo_manager())
        self.assertEqual(sorted(c for c, s in m.shown[-1].stations.items() if s.has_pos), ['MD2BBS'])
        self.assertIn(self.f.s('nm_map_missing').format(n=m.missing), self.f.status.cget('text'))
        self.base.client.answer('bbs.fwd_net', frozen(fwd()))        # a new answer: the map shows it
        self.assertEqual(len(m.shown), 2)
        self.f.mode_var.set('schema')
        self.f._mode()
        self.assertNotIn(self.f.s('nm_map_missing').format(n=m.missing), self.f.status.cget('text'))


if __name__ == '__main__':
    unittest.main()
