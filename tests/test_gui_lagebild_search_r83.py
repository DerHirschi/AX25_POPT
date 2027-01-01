import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83 user finding (route audit > Netz-Lagebild, list): "a search without a hit still shows the old result; are the
results right?" - "surroundings of" a call, depth 3: the list showed the own station at hop 0 and its neighbours, the
call itself was missing, the details line was of a station chosen before, the way search said "1 hops ... (+1)".

  1. no hit for the surroundings: list, pictures and details line empty, "No hit for ..." - never the old picture or
     the own surroundings; a refused / failed picture for another filter empties it too (the same filter: kept);
  2. lower case and an alias: found as the call (the core upper-cases, the GUI looks up the alias too);
  3. the hops count from the call of the surroundings (hop 0), the own station only when it is in them - on a
     P147-like x20 picture of the real core: a call 1 hop away by net.route has the own station at hop 1 and every
     station within the depth; "(+1)" of the way line explained in its tooltip;
  4. the details line belongs to the station chosen: emptied by a new filter and when the station is no longer
     shown (a tick of the same filter keeps it);
  5. (user, R83 addendum: "never seen on port 0, so nothing should show there") a port filter: "surroundings of" a
     call without an edge on the port is no hit ("... not seen on port 0"), and the way search keeps the same port
     filter (net.route has none: the GUI keeps the ways leaving on the port, says when only other ports have one).
Counter check: on R83 before, the list counted from the own station and kept the old picture. Calls MD<n>xxx."""
import json
import os
import sys
import tkinter as tk
import unittest
from unittest import mock

from gui.netmap import model
from tests.display_ok import display_ok

HERE = os.path.dirname(os.path.abspath(__file__))
ALL = frozenset(model.LAYERS)


def g_small():
    """ own MD1NOD - MD5ZIE (alias ZIEL) - MD6XYZ - MD7XYZ, and MD1NOD - MD2NBA """
    return model.parse_graph({
        'version': 1, 'built': 0, 'truncated': 0,
        'stations': [['MD1NOD', '', 'own'], ['MD5ZIE', 'ZIEL', 'node'], ['MD6XYZ'], ['MD7XYZ'], ['MD2NBA']],
        'edges': [['MD1NOD', 'MD5ZIE', 'ax25', 'proven', 0, 3, 1], ['MD5ZIE', 'MD6XYZ', 'ax25', 'proven', 0, 3, 1],
                  ['MD6XYZ', 'MD7XYZ', 'ax25', 'proven', 0, 3, 1], ['MD1NOD', 'MD2NBA', 'ax25', 'proven', 0, 3, 1]]})


class TestViewAroundACall(unittest.TestCase):
    def view(self, center='', depth=0, graph=None):
        return model.build_view(graph or g_small(), model.ViewFilter(layers=ALL, center=center, depth=depth))

    def test_hops_count_from_the_call(self):
        v = self.view('MD5ZIE', 3)
        self.assertEqual(v.center, 'MD5ZIE')
        self.assertEqual(v.rings, {'MD5ZIE': 0, 'MD1NOD': 1, 'MD6XYZ': 1, 'MD7XYZ': 2, 'MD2NBA': 2})
        self.assertEqual(next(iter(v.stations)), 'MD5ZIE')                 # the call first in the list

    def test_depth_one_leaves_the_own_station_out_when_not_near(self):
        v = self.view('MD6XYZ', 1)
        self.assertEqual(set(v.stations), {'MD6XYZ', 'MD5ZIE', 'MD7XYZ'})    # no own station forced in

    def test_lower_case_and_alias(self):
        for name in ('md5zie', 'MD5ZIE-0', 'ziel', 'ZIEL'):
            with self.subTest(name=name):
                self.assertEqual(self.view(name, 3).center, 'MD5ZIE')

    def test_no_hit(self):
        v = self.view('md9xyz', 3)
        self.assertEqual((v.no_hit, v.stations, v.edges), ('MD9XYZ', {}, []))

    def test_port_the_call_was_never_seen_on(self):
        g = g_small()
        v = model.build_view(g, model.ViewFilter(layers=ALL, center='md5zie', depth=3, port=0))
        self.assertEqual((v.no_hit, v.no_hit_port, v.stations), ('MD5ZIE', 0, {}))
        v = model.build_view(g, model.ViewFilter(layers=ALL, center='md5zie', depth=3, port=1))
        self.assertEqual((v.no_hit, v.rings['MD5ZIE']), ('', 0))

    def test_ways_on_the_port(self):
        r = model.RouteResult(dest='MD7USR', paths=[model.Path(port=1), model.Path(port=2), model.Path(port=1)])
        self.assertEqual([p.port for p in model.on_port(r, 1).paths], [1, 1])
        self.assertEqual(model.on_port(r, 3).paths, [])
        self.assertIs(model.on_port(r, -1), r)

    def test_without_center_the_own_surroundings(self):
        v = self.view()
        self.assertEqual(v.rings['MD1NOD'], 0)
        self.assertEqual(v.no_hit, '')


class TestAgainstTheCoreX20(unittest.TestCase):
    """ point 3: net.graph (call, depth 3) and net.route of the real core on a x20 picture (P147) agree """
    def test_route_one_hop_means_hop_one_in_the_surroundings(self):
        from core.netgraph import ax25_route
        from core.netgraph import netgraph_ui_port as ng
        from core.ui_port.wire import dumps, loads
        from tests.test_netgraph_route_p144 import NOW, big_graph
        g, calls = big_graph()
        for c in calls:                     # the sources add a station row for every end (sources.add_mh / add_live)
            if c not in g.stations:
                g.add_station(c, 'mh', typ='user', last=NOW)
        layers = ng._layers(['ax25', 'onward', 'live', 'netrom'])
        near = sorted({e.b if e.a == 'MD1NOD' else e.a for e in g.edges.values() if 'MD1NOD' in (e.a, e.b)})
        checked = 0
        for target in near[:12]:
            res = ax25_route.search(g, {'MD1NOD'}, target, now=NOW)
            if not res['paths'] or len(res['paths'][0]['hops']) != 1:
                continue
            ans = loads(dumps(ng.fit(ng._view(g, -1, target, 3, layers), 'MD1NOD', layers, 1500, 4000)))
            v = model.build_view(model.parse_graph(ans), model.ViewFilter(layers=ALL, center=target.lower(),
                                                                          depth=3, max_nodes=5000))
            with self.subTest(target=target):
                self.assertEqual(v.rings.get(target), 0)
                self.assertEqual(v.rings.get('MD1NOD'), 1)
                self.assertTrue(all(r is not None and r <= 3 for r in v.rings.values()), v.rings)
            checked += 1
        self.assertGreater(checked, 3)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFrame(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        p = mock.patch('gui.netmap.frames.ui_access.core_query_async', return_value=0)
        self.asked = p.start()
        self.addCleanup(p.stop)
        from gui.netmap.frames import LagebildFrame
        self.f = LagebildFrame(self.root, None)
        self.f.pack()
        self.f.mode_var.set('list')
        self.f._mode()

    def answer(self, near='', ok=True, value=None, error='timeout'):
        """ the frame asks with the filter typed, the core answers """
        self.f.near_var.set(near)
        self.f.depth_var.set('3')
        self.f._asked_args = self.f.query_args()
        graph = g_small() if value is None else value
        wire = {'version': 1, 'built': 0, 'truncated': 0,
                'stations': [[c, st.alias, st.typ] for c, st in graph.stations.items()],
                'edges': [[e.a, e.b, e.layer, e.cert, 0, e.n, e.port] for e in graph.edges]}
        self.f._done(ok, error, wire if ok else None)
        self.root.update()

    def calls(self):
        return [self.f.list.item(i, 'values')[0] for i in self.f.list.get_children('')]

    def test_surroundings_list_starts_at_the_call(self):
        self.answer('md5zie')
        self.assertEqual(self.calls()[0], 'MD5ZIE')
        self.assertEqual(self.f.list.item(self.f.list.get_children('')[0], 'values')[3], '0')

    def test_no_hit_empties_list_and_details(self):
        self.answer('')
        self.f.ask_station('MD2NBA')
        self.f.station_lbl.configure(text='MD2NBA · user · …')
        self.answer('md9xyz', value=model.Graph())                 # the core: nothing around MD9XYZ
        self.assertEqual(self.calls(), [])
        text = self.f.s('nm_no_hit').format(call='MD9XYZ')
        self.assertEqual(self.f.station_lbl.cget('text'), text)
        self.assertEqual(self.f.status.cget('text'), text)

    def test_refused_for_a_new_filter_empties_the_old_picture(self):
        self.answer('')
        self.assertTrue(self.calls())
        self.answer('md6xyz', ok=False)
        self.assertEqual(self.calls(), [])
        self.assertIn('timeout', self.f.status.cget('text'))

    def test_refused_for_the_same_filter_keeps_it(self):
        self.answer('md5zie')
        shown = self.calls()
        self.answer('md5zie', ok=False)
        self.assertEqual(self.calls(), shown)

    def test_details_line_follows_the_choice(self):
        self.answer('')
        self.f.ask_station('MD2NBA')
        self.f.station_lbl.configure(text='MD2NBA details')
        self.answer('')                             # a tick, the same filter: the choice and its details stay
        self.assertEqual(self.f.station_lbl.cget('text'), 'MD2NBA details')
        self.assertEqual([self.f.list.item(i, 'values')[0] for i in self.f.list.selection()], ['MD2NBA'])
        self.answer('md5zie')                       # a new filter: MD2NBA is still shown, but no longer chosen
        self.assertEqual(self.f.station_lbl.cget('text'), '')
        self.assertEqual(self.f.list.selection(), ())

    def test_details_line_emptied_when_the_station_goes(self):
        self.answer('')
        self.f.ask_station('MD2NBA')
        self.f.station_lbl.configure(text='MD2NBA details')
        self.f._asked_args = dict(self.f._graph_args)       # a tick whose answer lacks MD2NBA
        g = g_small()
        self.f._done(True, '', {'version': 1, 'built': 0, 'truncated': 0,
                                'stations': [[c] for c in ('MD1NOD', 'MD5ZIE', 'MD6XYZ')],
                                'edges': [[e.a, e.b, e.layer, e.cert, 0, e.n, e.port] for e in g.edges
                                          if {e.a, e.b} <= {'MD1NOD', 'MD5ZIE', 'MD6XYZ'}]})
        self.root.update()
        self.assertEqual(self.f.station_lbl.cget('text'), '')

    def route(self, n=2):
        with open(os.path.join(HERE, 'fixtures', 'netgraph', 'net_route_ax25.json'), encoding='utf-8') as fh:
            ans = json.load(fh)['answer']
        return model.parse_route(dict(ans, paths=list(ans['paths']) * n), 'MD7USR')

    def test_surroundings_on_a_port_the_call_was_never_seen_on(self):
        self.f.port_var.set('0')
        self.answer('md5zie')                       # every edge of the made-up picture is on port 1
        self.assertEqual(self.calls(), [])
        text = self.f.s('nm_no_hit_port').format(call='MD5ZIE', port=0)
        self.assertEqual((self.f.station_lbl.cget('text'), self.f.status.cget('text')), (text, text))
        self.f.port_var.set('1')
        self.answer('md5zie')
        self.assertEqual(self.calls()[0], 'MD5ZIE')

    def test_the_way_keeps_the_port_filter(self):
        self.f.port_var.set('0')
        self.f.show_route(self.route())             # both ways leave on port 1
        self.assertEqual(self.f.route_lbl.cget('text'),
                         self.f.s('nm_no_route_port').format(dest='MD7USR', port=0))
        self.assertEqual(self.f._route.paths, [])
        self.assertIn(self.f.s('nm_route_other_ports').format(n=2, port=0), self.f._route_tip())
        self.f.port_var.set(self.f.s('nm_f_port_all'))
        self.f.filter_changed()                     # the port filter back to all: the way again, at once
        self.assertTrue(self.f.route_lbl.cget('text').endswith('  (+1)'))
        self.f.port_var.set('1')
        self.f.filter_changed()
        self.assertEqual(len(self.f._route.paths), 2)
        self.assertEqual(self.f._route_tip(), self.f.s('nm_path_more').format(n=1))

    def test_more_ways_in_words(self):
        with open(os.path.join(HERE, 'fixtures', 'netgraph', 'net_route_ax25.json'), encoding='utf-8') as fh:
            ans = json.load(fh)['answer']
        self.f.show_route(self.route())
        self.assertTrue(self.f.route_lbl.cget('text').endswith('  (+1)'))
        tip = self.f._route_tip()
        self.assertEqual(tip, self.f.s('nm_path_more').format(n=1))
        self.assertIn('(+1)', tip)
        self.f.show_route(model.parse_route(dict(ans, paths=list(ans['paths'])[:1]), 'MD7USR'))
        self.assertEqual(self.f._route_tip(), '')                   # one way: no "(+n)", no tooltip



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestNewTextsFit(unittest.TestCase):
    """ the new text in the Lagebild pane of the route audit window: "No hit for <call>" in the details line, and the
        way line with "(+2)" are not cut - 11 languages x the themes, fonts +10 %, 1280 and 1536 px (a line with
        "more ways: 2" in words was up to 71 px too wide at 1280: the words went to the tooltip); also the texts of
        a port filter ("not seen on port", "no way over port") """

    def test_no_hit_and_more_ways_fit(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        from gui.route_audit.window import RouteAuditWindow
        from tests.test_gui_route_audit_fit import LANG, TestRouteAuditFits, _find
        import fit_themes
        TestRouteAuditFits.setUpClass()
        self.addCleanup(TestRouteAuditFits.tearDownClass)
        root, root_win = TestRouteAuditFits.root, TestRouteAuditFits.root_win
        with open(os.path.join(HERE, 'fixtures', 'netgraph', 'net_route_ax25.json'), encoding='utf-8') as fh:
            ans = json.load(fh)['answer']
        route = model.parse_route(dict(ans, paths=list(ans['paths']) * 3), 'MD7USR')
        style = ttk.Style(root)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        cut, rests, lost, elided = [], [], [], []
        try:
            guiCL_fit.scale_fonts(root, 1.1)
            for theme in list(fit_themes.ready(style)):
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    with mock.patch(LANG, return_value=lang), \
                            mock.patch('gui.netmap.frames.ui_access.core_query_async', return_value=0):
                        win = RouteAuditWindow(root_win)
                        try:
                            win.geometry('1280x720+0+0')
                            win._nav.selection_set('net_lagebild')
                            for _ in range(3):
                                win.update()
                            frame = _find(win, 'lagebildwinframe')
                            frame.show_route(route)
                            # a way over 7 digis is wider than any window: cut with … on every host (the tooltip
                            # has it whole, "(+2)" stays) - the NL/clam line of the fit run R83 was 16 px too wide
                            long_way = frame.s('nm_path').format(n=8, u=1) + ':  C MD7USR via ' + \
                                ' '.join('MD9DG%d-15' % i for i in range(7)) + '  (+2)'
                            texts = (('route_lbl', frame.route_lbl.cget('text')),
                                     ('route_lbl', long_way),
                                     ('route_lbl', frame.s('nm_no_route_port').format(dest='MD9XYZ-15', port=255)),
                                     ('station_lbl', frame.s('nm_no_hit').format(call='MD9XYZ-15')),
                                     ('station_lbl', frame.s('nm_no_hit_port').format(call='MD9XYZ-15', port=255)))
                            for width, height in ((1280, 720), (1536, 810)):
                                win.geometry(f'{width}x{height}+0+0')
                                for name, text in texts:
                                    lbl = getattr(frame, name)
                                    if name == 'route_lbl':
                                        frame.set_route_text(text)      # the window's way: cut with … to the room
                                    else:
                                        lbl.configure(text=text)
                                    for _ in range(3):
                                        win.update()
                                    rest = lbl.winfo_width() - lbl.winfo_reqwidth()
                                    rests.append((rest, theme, lang, width, text))
                                    if rest < 0:
                                        cut.append((theme, lang, width, text, rest))
                                    shown = str(lbl.cget('text'))
                                    if name == 'route_lbl' and shown != text:
                                        elided.append((theme, lang, width))
                                        # cut: the whole line in the tooltip, "(+n)" still on the line
                                        if text not in frame._route_tip() or \
                                                ('  (+' in text and not shown.endswith(text[text.rindex('  (+'):])):
                                            lost.append((theme, lang, width, text, shown))
                        finally:
                            win.destroy_win()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        print('\nFIT-REST Lagebild new texts: tightest %s' % (min(rests),), file=sys.stderr)
        print('FIT-ELIDED Lagebild way line cut with …: %d %s' % (len(elided), elided[:6]), file=sys.stderr)
        self.assertEqual(cut, [])
        self.assertEqual(lost, [])
        self.assertTrue(elided, 'the long way line was never cut - the … path is not tested')


if __name__ == '__main__':
    unittest.main()
