import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""SY2 (GUI-37): texts of the selection panel, digi box, and the canvas layout (boxes never overlap)."""
import unittest
from types import SimpleNamespace as NS

from gui.schema import model as m
from gui.schema.demo import demo_inputs
from gui.schema.frame import conn_detail, fmt_duration, pick_detail
from gui.schema.canvas import COL_INDEX, COL_WEIGHTS, SchemaCanvas, clip_lines, edge_routes, overlaps, smaller_size


def view():
    return m.build_view(demo_inputs(1000.0, 1))


class TestPanelTexts(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(fmt_duration(3725), '01:02:05')
        self.assertEqual(fmt_duration(None), '')

    def test_conn_detail(self):
        v = view()
        conn = next(c for c in v.conns if c.uid == 'T1')
        text = conn_detail(conn, v, lambda k: k)
        self.assertIn('MD4DEF', text)
        self.assertIn('  P4 TELNET\n  → sy_security\n  → sy_host', text)
        self.assertIn(f'4.0{m.NBSP}kB', text)                         # number and unit stay together
        self.assertIn('Telnet Port 4: schützt, 1 Sperre', text)

    def test_pick_node_and_edge(self):
        v = view()
        self.assertIn('sy_state_warn', pick_detail('node', 'router', v, lambda k: k))
        edge = pick_detail('edge', 'port:3|security', v, lambda k: k)
        self.assertIn('UDP', edge)
        self.assertIn('AXIP Port 3', edge)
        self.assertEqual(pick_detail('node', 'nothing', v, lambda k: k), '')
        self.assertEqual(pick_detail('edge', 'a|b', v, lambda k: k), '')


class TestSecurityClick(unittest.TestCase):
    def _frame(self, win):
        from types import SimpleNamespace as NS
        from gui.schema.frame import SystemSchemaFrame
        inputs = demo_inputs(1000.0, 1)
        shown = []
        frame = NS(_view=m.build_view(inputs), _win=win, _tr=lambda k: k, _detail_var=NS(set=shown.append))
        return SystemSchemaFrame._on_pick.__get__(frame), shown

    def test_circle_opens_events_of_its_service(self):
        calls = []
        pick, shown = self._frame(type('W', (), {'open_events': lambda self, s: calls.append(s)})())
        pick('sec', 'port:4|security')
        self.assertEqual(calls, ['telnet'])
        self.assertEqual(shown, [])

    def test_circle_without_host_window_shows_detail(self):
        pick, shown = self._frame(None)
        pick('sec', 'port:3|security')
        self.assertIn('AXIP Port 3', shown[0])


class TestStrings(unittest.TestCase):
    def test_every_schema_key_has_dutch(self):
        """GUI-56: NL for all sy_* keys; a key added later without NL fails here."""
        from cfg import string_tab_mon as st
        keys = [k for k in st._DE_EN if k.startswith('sy_')]
        self.assertEqual([k for k in keys if k not in st._NL_SY and k not in st._TR_MON], [])
        for k in keys:
            de, en, nl = st.STR_TABLE_MON[k][:3]
            self.assertEqual(de.count('{}'), nl.count('{}'), k)


class TestTabLoop(unittest.TestCase):
    """GUI-47: the tab loop is planned again after any error and cancelled with the frame."""
    def _fake(self, tasker):
        from types import SimpleNamespace as NS
        calls = {'after': [], 'cancel': []}
        fake = NS(_closed=False, _loop_id=None, tasker=tasker, _tab_loop=lambda: None,
                  after=lambda ms, fnc: calls['after'].append(ms) or 'id-1',
                  after_cancel=lambda i: calls['cancel'].append(i))
        return fake, calls

    def test_other_error_keeps_the_loop(self):
        from gui.schema.frame import SystemSchemaFrame

        def boom():
            raise ValueError('source')
        fake, calls = self._fake(boom)
        with self.assertRaises(ValueError):                 # reported by Tk, not swallowed
            SystemSchemaFrame._tab_loop(fake)
        self.assertEqual(calls['after'], [500])
        self.assertEqual(fake._loop_id, 'id-1')

    def test_destroy_cancels(self):
        from types import SimpleNamespace as NS
        from gui.schema.frame import SystemSchemaFrame
        fake, calls = self._fake(lambda: True)
        SystemSchemaFrame._tab_loop(fake)
        SystemSchemaFrame._on_destroy(fake, NS(widget=fake))
        self.assertEqual(calls['cancel'], ['id-1'])
        self.assertTrue(fake._closed)
        SystemSchemaFrame._tab_loop(fake)                  # closed: not planned again
        self.assertEqual(calls['after'], [500])


class TestDigiBox(unittest.TestCase):
    def test_digi_from_snapshot(self):
        v = view()
        self.assertEqual(v.nodes['digi'].state, m.ACTIVE)
        self.assertIn('P0→P0', v.nodes['digi'].lines)

    def test_digi_without_source(self):
        inputs = demo_inputs(1000.0, 1)
        inputs['digi'] = None
        v = m.build_view(inputs)
        self.assertEqual(v.nodes['digi'].state, m.NODATA)

    def test_digi_route_not_yet_up(self):
        inputs = demo_inputs(1000.0, 1)
        inputs['digi'] = {'active': 1, 'routes': [(1, None, 'TEST02', 'TEST03')]}
        self.assertIn('P1→?', m.build_view(inputs).nodes['digi'].lines)


class TestBoxText(unittest.TestCase):
    def test_clip_lines(self):
        self.assertEqual(clip_lines(['Links 3/4  Knoten 57', 'kurz'], 10), 'Links 3/4…\nkurz')
        self.assertEqual(clip_lines(['abc'], 1), 'abc')               # never below 4 characters

    def test_smaller_font(self):
        self.assertEqual((smaller_size(9), smaller_size(7), smaller_size(-12), smaller_size(-9), smaller_size(0)),
                         (8, 7, -11, -9, 8))

    def test_first_sentence(self):
        self.assertEqual(m.first_sentence('Schutz aktiv. Ruhig: 0 Ereignisse in 1 h.'), 'Schutz aktiv.')
        self.assertEqual(m.first_sentence('Sicherheitssystem läuft nicht'), 'Sicherheitssystem läuft nicht')


class TestLayout(unittest.TestCase):
    def test_every_model_column_has_a_place(self):
        self.assertEqual(len(COL_WEIGHTS), max(COL_INDEX.values()) + 1)
        cols = {n.slot[0] for n in view().nodes.values()}
        self.assertTrue(cols <= set(COL_INDEX))

    def test_boxes_do_not_overlap(self):
        for width, height in ((1320, 760), (800, 450)):
            boxes = list(SchemaCanvas._layout(None, view(), width, height).values())
            for i, (x1, y1, w1, h1) in enumerate(boxes):
                for x2, y2, w2, h2 in boxes[i + 1:]:
                    apart = x1 + w1 <= x2 or x2 + w2 <= x1 or y1 + h1 <= y2 or y2 + h2 <= y1
                    self.assertTrue(apart, (width, (x1, y1), (x2, y2)))


class TestCompactSideTab(unittest.TestCase):
    """SY7: the compact view in the side frame opens the full window on any click."""
    def test_click_opens_the_window(self):
        from gui.schema.frame import SystemSchemaFrame
        opened = []
        root = NS(toplevel_manager=NS(open_window=opened.append))
        fake = NS(_compact=True, _gui_root=root, _view=None)
        fake._open_full = lambda: SystemSchemaFrame._open_full(fake)
        SystemSchemaFrame._on_pick(fake, 'node', 'host')
        SystemSchemaFrame._on_pick(fake, 'sec', 'port:1|security')
        self.assertEqual(opened, ['system_schema', 'system_schema'])

    def test_without_a_manager_nothing_happens(self):
        from gui.schema.frame import SystemSchemaFrame
        SystemSchemaFrame._open_full(NS(_gui_root=None))

    def test_tab_text(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual(get_strTab('sy_side_tab', 0), 'Schema')
        self.assertEqual(get_strTab('sy_side_tab', 1), 'Schema')


class TestNoSharedSegments(unittest.TestCase):
    """GUI-61: no two lines run on the same piece of line (the user could not tell P0-P3 apart)."""
    USER = ('KISSTCP', 'AXIP', 'TNC-EMU-TCP-CL', 'TNC-EMU-TCP-SRV', 'TELNET')
    SEC = [{'service': 'tnc_emu', 'port_id': 3, 'proto': 'tcp', 'level': 'full', 'alarm': 'calm', 'sentence': 's'},
           {'service': 'axip', 'port_id': 1, 'proto': 'udp', 'level': 'full', 'alarm': 'calm', 'sentence': 's'},
           {'service': 'telnet', 'port_id': 4, 'proto': 'tcp', 'level': 'full', 'alarm': 'calm', 'sentence': 's'},
           {'service': 'ax25', 'port_id': -1, 'level': 'half', 'alarm': 'calm', 'sentence': 's'}]

    @staticmethod
    def _view(types=None, security=None):
        inp = demo_inputs(1000.0, 3)
        if types is not None:
            inp['ports'] = [dict(id=i, typ=t, name=t, running=True, digi=False, rx_bytes=1, tx_bytes=1)
                            for i, t in enumerate(types)]
        if security is not None:
            inp['security'] = security
        return m.build_view(inp, None, lambda k: k)

    def test_overlap_is_found(self):
        e1, e2 = NS(a='port:0', b='host'), NS(a='port:2', b='host')
        routes = [(e1, (0, 0, 30, 0, 30, 100), None, 'r', 0), (e2, (0, 50, 30, 50, 30, 120), None, 'r', 0)]
        self.assertEqual(overlaps(routes), [('port:0-host', 'port:2-host')])
        routes[1] = (e2, (0, 50, 36, 50, 36, 120), None, 'r', 0)
        self.assertEqual(overlaps(routes), [])

    def test_no_line_shares_a_segment(self):
        cases = {'demo': self._view(), 'user': self._view(self.USER, self.SEC),
                 'radio': self._view(('KISSSER', 'KISSTCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-SRV', 'AX25KERNEL',
                                      'AXIP', 'TELNET'))}
        echo = {'on': True, 'rules': [(0, 1, ()), (1, 0, ()), (0, 2, ()), (3, 0, ())]}     # PRIO 31
        cases['rx_echo'] = m.build_view(dict(demo_inputs(1000.0, 3), rx_echo=echo), None, lambda k: k)
        for name, v in cases.items():
            for width, height in ((1320, 760), (1050, 700), (800, 450), (1600, 1000)):
                boxes = SchemaCanvas._layout(None, v, width, height)
                self.assertEqual(overlaps(edge_routes(v, boxes)), [], (name, width, height))

    def test_ports_of_one_column_have_lanes_of_their_own(self):
        v = self._view(self.USER, self.SEC)
        routes = edge_routes(v, SchemaCanvas._layout(None, v, 1050, 700))
        lanes = {(e.a, e.b): pts[2] for e, pts, _mid, side, _k in routes if e.a.startswith('port:') and side == 'r'}
        mine = [lanes[k] for k in (('port:0', 'host'), ('port:2', 'host'), ('port:3', 'host'), ('port:3', 'security'))]
        self.assertEqual(len(set(mine)), 4)                                  # one vertical each
        self.assertGreater(lanes[('port:3', 'security')], max(mine[:3]))     # security line outside the AX.25 ones


if __name__ == '__main__':
    unittest.main()
