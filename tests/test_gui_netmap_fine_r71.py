import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 R71 Feinschliff (KOORDINATION, SKIZZE_PRIO101 1.1-1.4), package A1+A3 of the Lagebild frame:
A1 the filter row - time span 24 h / 7 d / 30 d, port (from the ports seen in the answers), surroundings of a
call with depth - each change asks net.graph again with since_h / port_id / call / depth, also while an answer is
on the way (asked again after it, never two at once); the route search takes the same time span.
A3 the schema - mouse wheel and the zoom bar zoom 1-8x around the point (the station under it stays), dragging the
empty canvas moves the picture (also at 100 %, user 27.12.), a double click on it or 0 resets, + - and the arrows
after a click into it (gui/gui_classes/zoom_pan, shared with the routing schema), a tooltip names a station (type, last heard, origin of its place) or an
edge (layer, certainty, 'probably NET/ROM', times seen, port, RTT), the right click offers the way there and the
surroundings. Counter checks: the compact frame (MH tab) has no filter row; zoom at 1x does not move.
A2 a chosen station asks net.station (one line: sources, last heard, links, last NRR); "Connect..." fills the connect
dialog with the found way (target first, then the digis, the port) or the chosen station - nothing is sent.
A6 no way found: the nearest reached node gets a dashed ring in the schema and is named in the line; counter check:
a found way clears it.
A5 the legend: drawn samples over the picture behind the 'Legend' button (placed, takes no height), a click on it
hides it; every layer and certainty of styles.LEGEND has its line.
A4 the BBS-partner layer: off by default (bbs.fwd_net not asked), switched on it asks once and draws the own box's
partners as 'bbs' edges (dash-dot violet), the own box hung at the own node.
C1 the FWD frame: KPI row (boxes, edges, partners, median run time, down), sub-views boxes / edges / origins.
C2 edge colour by run time (green < 1 h, yellow < 6 h, red above), passive boxes hollow, a down partner crossed
red, a held one with a lock. C3 a double click on a partner opens the BBS forward window on it (not on a box that
is no partner), 'Network picture' opens the audit on the Lagebild around the chosen box (Lagebild.mark).
C4 (DEV-BBS BBS>GUI-2-28) the open audit findings of kind 'bbs' as a button "n findings -> suggestions" and a small
number at the box; 'Explain the route' asks bbs.route_why_box(address=<H address or call>; the answer names it at) for the chosen box and
shows partner, reason, the checked partners, the others and the ones not taken (texts bbs_rw_<reason>), with a
jump to the forwarding of the partner. Counter checks: no box chosen - no query; no route; a refusal.
D1 the NET/ROM frame fills the connect dialog with the first link of the chain."""
import tkinter as tk
import unittest

from log_assert import assert_no_logs
from netmap_examples import FWD_NET, GRAPH, fixture, frozen
from test_gui_netmap_frames import Base


class _Lagebild(Base):
    def setUp(self):
        super().setUp()
        from gui.netmap.frames import LagebildFrame
        self.f = self.frame(LagebildFrame)

    def graphs(self):
        return [a[1] for a in self.client.asked if a[0] == 'net.graph']

    def loaded(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.root.update()


class TestFilters(_Lagebild):
    def test_span_port_and_surroundings_ask_again(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.loaded()
            self.assertEqual(self.graphs()[0]['since_h'], 24)
            self.assertEqual(self.f.port_box.cget('values'), ('all', '1', '2'))     # the ports of the answer
            self.f.span_var.set(168)
            self.f.filter_changed()
            self.assertEqual((self.graphs()[-1]['since_h'], self.graphs()[-1]['port_id']), (168, -1))
            self.client.answer('net.graph', frozen(GRAPH))
            self.f.port_var.set('2')
            self.f.filter_changed()
            self.assertEqual(self.graphs()[-1]['port_id'], 2)
            self.client.answer('net.graph', frozen(GRAPH))
            self.f.near_var.set('md3nod')
            self.f.depth_var.set('2')
            self.f.filter_changed()
            self.assertEqual((self.graphs()[-1]['call'], self.graphs()[-1]['depth']), ('MD3NOD', 2))
            self.client.answer('net.graph', frozen(GRAPH))
            self.f.near_clear()
            self.assertNotIn('call', self.graphs()[-1])

    def test_change_while_one_is_on_the_way_asked_after_it(self):
        self.f.start()                                   # first net.graph on the way
        self.f.span_var.set(720)
        self.f.filter_changed()
        self.assertEqual(len(self.graphs()), 1)          # never two at once
        self.client.answer('net.graph', frozen(GRAPH))
        self.assertEqual(len(self.graphs()), 2)
        self.assertEqual(self.graphs()[-1]['since_h'], 720)

    def test_route_search_takes_the_span(self):
        self.loaded()
        self.f.span_var.set(168)
        self.f.dest_var.set('MD4NOD')
        self.f.find_route()
        route = [a[1] for a in self.client.asked if a[0] == 'net.route'][-1]
        self.assertEqual(route['since_h'], 168)

    def test_counter_check_compact_frame_has_no_filter_row(self):
        from gui.netmap.frames import LagebildFrame
        compact = self.frame(LagebildFrame, compact=True)
        self.assertFalse(hasattr(compact, 'filter_row'))
        self.assertEqual(compact.query_args()['since_h'], 24)


def ev(x, y):
    return type('E', (), {'x': x, 'y': y})()


class TestSchema(_Lagebild):
    def canvas(self):
        self.loaded()
        nc = self.f.schema
        nc.draw()
        return nc

    def test_wheel_zooms_around_the_point(self):
        nc = self.canvas()
        x, y = nc.positions['MD3NOD']
        nc.zoom_by(2.0, at=(x, y))
        nc.draw()
        self.assertEqual(nc.zoom, 2.0)
        nx, ny = nc.positions['MD3NOD']
        self.assertAlmostEqual(nx, x, delta=1.0)        # the station under the wheel stays in place
        self.assertAlmostEqual(ny, y, delta=1.0)
        self.assertEqual(nc.zoom_label.cget('text'), '200 %')
        nc.zoom_by(100)
        self.assertEqual(nc.zoom, 8.0)                  # at most 8x
        nc.zoom_fit()
        nc.draw()
        self.assertEqual((nc.zoom, nc.pan), (1.0, (0.0, 0.0)))

    def test_drag_moves_also_at_100_percent_and_double_click_resets(self):
        # user 27.12. (via KOORDINATION): move like the old Netplan plot - also unzoomed
        nc = self.canvas()
        x0, y0 = nc.positions['MD1OWN']
        ev = lambda x, y: type('E', (), {'x': x, 'y': y})()
        self.press(nc, 5, 5)
        nc.view.drag(ev(45, 25))
        nc.view.release(ev(45, 25))
        self.assertEqual((nc.zoom, nc.pan), (1.0, (40.0, 20.0)))
        nc.draw()
        self.assertEqual(nc.positions['MD1OWN'], (x0 + 40, y0 + 20))
        nc.view.double(ev(5, 5))                         # the empty canvas: back to 100 %, centred
        self.assertEqual((nc.zoom, nc.pan), (1.0, (0.0, 0.0)))

    def test_counter_check_drag_on_a_station_moves_nothing(self):
        nc = self.canvas()
        x, y = nc.positions['MD3NOD']
        ev = lambda a, b: type('E', (), {'x': a, 'y': b})()
        self.press(nc, x, y)
        nc.view.drag(ev(x + 40, y + 20))
        nc.view.release(ev(x + 40, y + 20))
        self.assertEqual(nc.pan, (0.0, 0.0))
        self.assertEqual(nc.selected, 'MD3NOD')          # a click on it chose it
        self.assertEqual(nc.view.double(ev(x, y)), None)
        nc.zoom_by(2.0)
        nc.view.double(ev(x, y))                         # a double click on a station does not reset
        self.assertEqual(nc.zoom, 2.0)

    @staticmethod
    def press(nc, x, y):
        """ what <ButtonPress-1> runs: ZoomPan first (bound first), then the station click """
        nc.view.press(ev(x, y))
        nc._press(ev(x, y))

    def test_keys_after_a_click_into_the_picture(self):
        from unittest import mock
        from gui.gui_classes import zoom_pan
        nc = self.canvas()
        with mock.patch.object(nc.canvas, 'focus_set') as focus:
            self.press(nc, 5, 5)
        focus.assert_called_once_with()                  # the keys only after a click into the picture
        for seq in zoom_pan.ZOOM_IN_KEYS + zoom_pan.ZOOM_OUT_KEYS + zoom_pan.FIT_KEYS + tuple(zoom_pan.ARROWS):
            self.assertIn('break', nc.canvas.bind(seq) or '', seq)     # bound, the window does not see them
        self.assertTrue(nc.canvas.bind('<MouseWheel>'))

    def test_tooltips_of_station_and_edge(self):
        self.loaded()
        tip = self.f.tip_text('station', 'MD2DIG')
        self.assertIn('MD2DIG', tip)
        self.assertIn('digi', tip)
        self.assertIn('(≈)', tip)                       # a place from a locator is approximate
        edge = next(e for e in self.f.graph.edges if e.layer == 'onward')
        text = self.f.tip_text('edge', edge)
        self.assertIn('MD3NOD – MD7XYZ', text)
        self.assertIn('Only assumed', text)             # uncertain
        self.assertIn('Port 2', text)
        nr = next(e for e in self.f.graph.edges if e.layer == 'netrom_link' and e.rtt_ms)
        self.assertIn('RTT 80 ms', self.f.tip_text('edge', nr))
        self.assertEqual(self.f.tip_text('station', 'MD9ODD'), '')

    def test_probably_netrom_hint(self):
        from gui.netmap import model
        self.loaded()
        e = model.Edge('MD3NOD', 'MD7XYZ', 'onward', 'reported', None, 1, 2, None, None, 'ab', 'netrom')
        self.assertIn('probably NET/ROM', self.f.tip_text('edge', e))

    def test_tip_finds_the_item_under_the_mouse(self):
        nc = self.canvas()
        self.root.update()
        x, y = nc.positions['MD3NOD']
        self.assertEqual(nc.tip._text_of.key_at(x, y), ('station', 'MD3NOD'))
        a, b = nc.positions['MD1OWN'], nc.positions['MD2DIG']
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        key = nc.tip._text_of.key_at(*mid)
        self.assertEqual(key[0] if key else None, 'edge')

    def test_menu_route_and_surroundings(self):
        self.loaded()
        self.f.route_to('MD4NOD')
        self.assertEqual([a[1]['dest'] for a in self.client.asked if a[0] == 'net.route'], ['MD4NOD'])
        self.f.show_near('md4nod')
        self.assertEqual(self.graphs()[-1]['call'], 'MD4NOD')



class TestNearest(_Lagebild):
    def test_no_way_marks_the_nearest_node(self):
        self.loaded()
        self.f.dest_var.set('MD8FAR')
        self.f.find_route()
        self.client.answer('net.route', frozen({'dest': 'MD8FAR', 'dest_known': True, 'paths': [],
                                                'nearest': {'call': 'MD3NOD', 'reason': 'no_route'}}))
        self.assertIn('nearest known: MD3NOD', self.f.route_lbl.cget('text'))
        nc = self.f.schema
        self.assertEqual(nc.nearest, 'MD3NOD')
        nc.draw()
        ring = nc.canvas.find_withtag('nearest')
        self.assertEqual(len(ring), 1)
        self.assertIn('st:MD3NOD', nc.canvas.gettags(ring[0]))
        self.f.dest_var.set('MD7USR')
        self.f.find_route()
        self.client.answer('net.route', fixture('net_route_ax25'))
        nc.draw()
        self.assertEqual((nc.nearest, nc.canvas.find_withtag('nearest')), ('', ()))


class TestLegend(_Lagebild):
    def test_button_shows_and_click_hides(self):
        from gui.netmap import styles
        self.loaded()
        self.assertIsNone(self.f.legend)
        h = self.f.body.winfo_height()
        self.f.legend_var.set(True)
        self.f.toggle_legend()
        self.root.update()
        box = self.f.legend
        self.assertEqual(box.winfo_manager(), 'place')
        self.assertEqual(self.f.body.winfo_height(), h)                # over the picture, no height taken
        texts = {box.canvas.itemcget(i, 'text') for i in box.canvas.find_all() if box.canvas.type(i) == 'text'}
        for _what, key in styles.LEGEND:
            self.assertIn(self.f.s(key), texts)
        self.assertLessEqual(box.winfo_reqwidth(), 900 * 0.6)                 # leaves most of the picture free
        box.hide()                                                      # the click on it
        self.assertEqual(box.winfo_manager(), '')
        self.assertFalse(self.f.legend_var.get())


def _fwd_net():
    net = dict(FWD_NET)
    net['edges'] = [dict(e) for e in FWD_NET['edges']]
    net['edges'][2]['med_s'] = 7200                  # MD2BBS -> MD3BBS: yellow
    net['edges'][3]['med_s'] = 30000                 # MD3BBS -> MD4BBS: red
    net['partners'] = {'MD2BBS': dict(FWD_NET['partners']['MD2BBS'], down=True, fail_since=1.8e9),
                       'MD4BBS': {'held': True}}
    return net


class TestBbsLayer(_Lagebild):
    def test_off_by_default_then_partners_as_bbs_edges(self):
        from gui.netmap import styles
        self.loaded()
        self.assertNotIn('bbs.fwd_net', self.client.names())
        self.assertFalse([e for e in self.f.view.edges if e.layer == 'bbs'])
        self.f.bbs_var.set(True)
        self.f.toggle_bbs()
        self.client.answer('bbs.fwd_net', frozen(_fwd_net()))
        bbs = sorted((e.a, e.b) for e in self.f.view.edges if e.layer == 'bbs')
        self.assertEqual(bbs, [('MD1BBS', 'MD2BBS'), ('MD1BBS', 'MD4BBS'), ('MD1OWN', 'MD1BBS')])
        self.f.schema.draw()
        st = styles.edge_style('bbs', 'proven')
        self.assertEqual((st.colour, st.dash), ('#9b59b6', (8, 3, 2, 3)))
        self.assertIn('#9b59b6', {self.f.schema.canvas.itemcget(i, 'fill')
                                  for i in self.f.schema.canvas.find_withtag('edge')})
        self.f.toggle_bbs()                                             # again: no second query
        self.assertEqual(self.client.names().count('bbs.fwd_net'), 1)
        self.f.bbs_var.set(False)
        self.f.toggle_bbs()
        self.assertFalse([e for e in self.f.view.edges if e.layer == 'bbs'])


class _Fwd(Base):
    def setUp(self):
        super().setUp()
        from gui.netmap.frames import FwdFrame
        self.f = self.frame(FwdFrame)
        self.f.start()
        self.client.answer('bbs.fwd_net', frozen(_fwd_net()))
        self.root.update()


class TestFwd(_Fwd):
    def test_kpi_row_and_sub_views(self):
        text = self.f.kpi_lbl.cget('text')
        for part in ('4 boxes', '3 edges', '2 partners', 'run time (median) 60 min', '1 down'):
            self.assertIn(part, text)                    # med_s 25, 30, 7200, 30000: (30 + 7200) / 2 s
        rows = [tuple(map(str, self.f.edges.item(i, 'values'))) for i in self.f.edges.get_children('')]
        self.assertEqual(len(rows), 4)                   # one row per direction
        self.assertEqual(rows[0][:3], ('MD1BBS', 'MD2BBS', '120'))
        origins = [tuple(map(str, self.f.origins.item(i, 'values'))) for i in self.f.origins.get_children('')]
        self.assertEqual(origins, [('MD4BBS', 'MD2BBS', '3', '2.0')])
        for view, widget in (('edges', self.f.edges), ('origins', self.f.origins), ('list', self.f.list),
                             ('schema', self.f.schema)):
            self.f.mode_var.set(view)
            self.f._mode()
            self.assertEqual(widget.winfo_manager(), 'pack')

    def test_schema_look(self):
        from gui.netmap.frames import RUN_COLOURS
        nc = self.f.schema
        nc.draw()
        colours = {}
        for e in self.f.net.graph.edges:
            colours[(e.a, e.b)] = self.f.edge_colour(e)
        self.assertEqual(colours[('MD1BBS', 'MD2BBS')], RUN_COLOURS[0])
        self.assertEqual(colours[('MD2BBS', 'MD3BBS')], RUN_COLOURS[1])
        self.assertEqual(colours[('MD3BBS', 'MD4BBS')], RUN_COLOURS[2])
        drawn = {nc.canvas.itemcget(i, 'fill') for i in nc.canvas.find_withtag('edge')
                 if nc.canvas.type(i) == 'line'}
        self.assertTrue(set(RUN_COLOURS) <= drawn, drawn)
        self.assertEqual(len(nc.canvas.find_withtag('badge_down')), 2)       # the cross over MD2BBS
        self.assertTrue(nc.canvas.find_withtag('badge_held'))                 # the lock at MD4BBS
        passive = [i for i in nc.canvas.find_withtag('st:MD3BBS') if 'shape' in nc.canvas.gettags(i)]
        self.assertEqual(nc.canvas.itemcget(passive[0], 'fill'), '')         # passive: hollow

    def test_double_click_on_partner_opens_the_forward_window(self):
        from unittest import mock
        with mock.patch('gui.bbs_gui.bbs_fwd_jump.open_bbs_fwd', return_value=object()) as jump:
            self.assertTrue(self.f.open_partner('md2bbs'))
            self.assertEqual(jump.call_args[0][1:], ('routes', 'MD2BBS'))
            self.assertFalse(self.f.open_partner('MD3BBS'))                   # counter check: no partner
            self.assertEqual(jump.call_count, 1)

    def test_lagebild_button_jumps_to_the_chosen_box(self):
        from unittest import mock
        self.f._chosen('MD3BBS')
        with mock.patch('gui.netmap.open.open_in_route_audit') as jump:
            self.f.to_lagebild()
        self.assertEqual(jump.call_args[0][1:], ('net_lagebild',))
        self.assertEqual(jump.call_args[1], {'call': 'MD3BBS'})


WHY_BOX = {     # DEV-BBS BBS>GUI-2-28: made with the real bbs.route_why_box (spec bbs_forward 3.21)
    "at": "MD5BBS.#BY.DEU.EU", "box": "MD5BBS", "kind": "pn", "partner": "MD4HUB", "reason": "rule_h",
    "refused": "",
    "steps": [{"partner": "MD7BLK", "reason": "h_block", "arg": "BY"}, {"partner": "MD2OFF", "reason": "pn_off",
              "arg": ""}, {"partner": "MD4HUB", "reason": "rule_h", "arg": "DEU"},
              {"partner": "MD6HUB", "reason": "after_pick", "arg": ""}],
    "alternatives": [],
    "blocked": [{"partner": "MD7BLK", "why": "h_block"}, {"partner": "MD2OFF", "why": "pn_off"},
                {"partner": "MD2OFF", "why": "down"}, {"partner": "MD6HUB", "why": "held"}]}


class TestFwdC4(_Fwd):
    def test_explain_the_route_of_the_chosen_box(self):
        self.assertEqual(str(self.f.why_btn.cget('state')), 'disabled')
        n = len(self.client.asked)
        self.f.explain()
        self.assertEqual(len(self.client.asked), n)                   # counter check: no box chosen
        self.f._chosen('MD3BBS')
        self.assertEqual(self.f.why_address(), 'MD3BBS.#BAY.DEU.EU')   # its H address
        self.f.explain()
        self.assertEqual(self.client.asked[-1][:2], ('bbs.route_why_box', {'address': 'MD3BBS.#BAY.DEU.EU'}))
        self.client.answer('bbs.route_why_box', frozen(WHY_BOX))
        text = self.f.why_lbl.cget('text')
        for part in ('A PM to MD5BBS.#BY.DEU.EU goes via MD4HUB', 'rule: H address',
                     'MD7BLK: H address blocked (BY)', 'MD4HUB: rule: H address (DEU)'):
            self.assertIn(part, text)
        blocked = next(line for line in text.splitlines() if line.startswith('Not taken:'))
        for call in ('MD7BLK', 'MD2OFF', 'MD6HUB'):      # held/down: DEV-BBS's new texts (or the key word before)
            self.assertIn(call + ': ', blocked)
        self.assertEqual(self.f.why_lbl.winfo_manager(), 'pack')
        self.assertEqual(self.f.why_open.winfo_manager(), 'pack')
        from unittest import mock
        with mock.patch.object(self.f, 'open_partner') as op:
            self.f._why_partner()
        op.assert_called_once_with('MD4HUB')

    def test_counter_check_no_route_and_refusal(self):
        self.f._chosen('MD4BBS')
        self.assertEqual(self.f.why_address(), 'MD4BBS')               # no H address: the call
        self.f.explain()
        self.client.answer('bbs.route_why_box', frozen({'at': 'MD4BBS', 'partner': '', 'reason': 'no_route',
                                                        'steps': [], 'alternatives': [], 'blocked': []}))
        self.assertIn('No route for a PM to MD4BBS', self.f.why_lbl.cget('text'))
        self.assertEqual(self.f.why_open.winfo_manager(), '')
        self.f.explain()
        self.client.answer('bbs.route_why_box', None, ok=False)
        self.assertIn('timeout', self.f.why_lbl.cget('text'))

    def test_findings_button_and_number_at_the_box(self):
        self.assertEqual(self.f.findings_btn.winfo_manager(), '')
        jumped = []
        self.f.on_findings = lambda: jumped.append(1)
        self.f.set_findings(3, {'MD2BBS': 2})
        self.assertEqual(self.f.findings_btn.cget('text'), '3 findings → suggestions')
        self.assertEqual(self.f.findings_btn.winfo_manager(), 'pack')
        self.f.findings_btn.invoke()
        self.assertEqual(jumped, [1])
        nc = self.f.schema
        nc.draw()
        nums = [nc.canvas.itemcget(i, 'text') for i in nc.canvas.find_withtag('badge_findings')]
        self.assertEqual(nums, ['2'])
        self.f.set_findings(0, {})
        self.assertEqual(self.f.findings_btn.winfo_manager(), '')


class TestStationMenuPopup(_Lagebild):
    def test_right_click_menu_opens_through_the_popup_helper(self):
        # test_gui_popup: every menu through guiCL_popup.popup_menu (X11 keeps the grab, a click beside closes it)
        from unittest import mock
        ev = type('E', (), {'x_root': 10, 'y_root': 20})()
        with mock.patch('gui.netmap.frames.popup_menu') as pop:
            self.f._station_menu('MD3NOD', ev)
        menu, x, y = pop.call_args[0]
        self.assertEqual((x, y), (10, 20))
        labels = [menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)]
        self.assertIn(self.f.s('nm_zoom_fit'), labels)
        self.assertTrue(any('MD3NOD' in label for label in labels))


class TestLagebildMark(_Lagebild):
    def test_mark_shows_the_surroundings_and_empty_keeps_the_filter(self):
        self.loaded()
        self.f.mark('md3nod')
        self.assertEqual((self.graphs()[-1]['call'], self.f.dest_var.get()), ('MD3NOD', 'MD3NOD'))
        self.client.answer('net.graph', frozen(GRAPH))
        n = len(self.graphs())
        self.f.mark('')
        self.assertEqual((len(self.graphs()), self.f.near_var.get()), (n, 'MD3NOD'))


class _ConnWin:
    def __init__(self):
        self.preset = []

    def preset_ent(self, call, port_id):
        self.preset.append((call, port_id))


class _Manager:
    def __init__(self):
        self.new_conn_win = None
        self.opened = 0

    def open_new_conn_win(self):
        self.opened += 1
        self.new_conn_win = self.new_conn_win or _ConnWin()


class TestConnect(_Lagebild):
    def setUp(self):
        super().setUp()
        self.manager = self.main.toplevel_manager = _Manager()

    def presets(self):
        return self.manager.new_conn_win.preset if self.manager.new_conn_win else []

    def test_found_way_into_the_dialog_nothing_sent(self):
        self.loaded()
        self.assertEqual(str(self.f.connect_btn.cget('state')), 'disabled')
        self.f.dest_var.set('MD7USR')
        self.f.find_route()
        self.client.answer('net.route', fixture('net_route_ax25'))
        self.assertEqual(str(self.f.connect_btn.cget('state')), 'normal')
        names = self.client.names()
        self.f.connect()
        self.assertEqual(self.presets(), [('MD7USR MD9DIG', 1)])       # target, then its digi, port 1
        self.assertEqual(self.client.names(), names)                   # nothing asked or sent by the button
        self.f.copy()
        self.assertEqual(self.root.clipboard_get(), 'C MD7USR via MD9DIG')

    def test_station_click_asks_net_station(self):
        self.loaded()
        self.f._selected('MD3NOD')
        self.assertEqual(self.client.asked[-1][:2], ('net.station', {'call': 'MD3NOD'}))
        self.client.answer('net.station', frozen({
            'call': 'MD3NOD', 'known': True, 'alias': 'NODE3', 'typ': 'node', 'sources': ['mh', 'netrom'],
            'last': 1799999700.0, 'pos': [51.9, 8.1, 'userdb'], 'flags': '', 'edges': [], 'edges_total': 4,
            'nrr': {'status': 'ok', 'finished': 1799999000.0, 'rtt_ms': 900, 'hops': ['MD3NOD']}}))
        text = self.f.station_lbl.cget('text')
        for part in ('NODE3:MD3NOD', 'mh, netrom', '4 links', 'NRR ok 900 ms'):
            self.assertIn(part, text)
        self.f.connect()                                               # no way searched: the station directly
        self.assertEqual(self.presets(), [('MD3NOD', 0)])

    def test_counter_check_unknown_station_and_no_dialog(self):
        self.loaded()
        self.f._selected('MD8NEW')
        self.client.answer('net.station', frozen({'call': 'MD8NEW', 'known': False}))
        self.assertIn('not in the picture', self.f.station_lbl.cget('text'))
        self.assertEqual(str(self.f.connect_btn.cget('state')), 'disabled')
        del self.main.toplevel_manager                                  # no main window: the button does nothing
        from gui.netmap.open import connect_dialog
        self.assertFalse(connect_dialog(self.main, 'MD3NOD'))

    def test_compact_frame_asks_no_station(self):
        from gui.netmap.frames import LagebildFrame
        compact = self.frame(LagebildFrame, compact=True)
        n = len(self.client.asked)
        compact._selected('MD3NOD')
        self.assertEqual(len(self.client.asked), n)


class TestNetromFirstLink(Base):
    def test_first_link_into_the_dialog(self):
        from gui.netmap.frames import NetromFrame
        manager = self.main.toplevel_manager = _Manager()
        f = self.frame(NetromFrame)
        f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.assertEqual(str(f.first_btn.cget('state')), 'disabled')
        f.target_var.set('JN58')
        f.find()
        self.client.answer('net.nr_route', fixture('net_nr_route_chain'))
        self.assertEqual(str(f.first_btn.cget('state')), 'normal')
        f.connect_first()
        self.assertEqual(manager.new_conn_win.preset, [('MD2NBA', 2)])


if __name__ == '__main__':
    unittest.main()
