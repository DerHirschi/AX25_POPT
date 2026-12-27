"""R71 user finds in the route audit (KOORDINATION):
1) Overview: the tiles were filled, the route table and the event list below stayed empty ('0 routes') - the
   overview asks only the tiles of every area (model.requests), it never had routes. Now a hint says where the
   routes are, instead of the empty table; the status line no longer says '0 routes'.
2) A call typed into 'Port:' filtered every route away without a word (the providers compare the port number or
   'n name'). model.port_filter: a number or a port name of the configuration is the filter, anything else sets
   NO port filter and marks the field (▲ + tooltip, never colour only). Clearing the field takes the mark and the
   filter away at once (no 'Reload' needed).
3) The rings of the network picture use the width of a wide canvas (FWD schema 'small in the middle').
The port list comes frozen (core/ui_port/plain.freeze), as from the real client. Calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui.route_audit.model import port_filter
from log_assert import assert_no_logs

import test_route_audit_bbs as _bbs

PORTS = freeze({0: {'parm_PortName': 'KISS'}, 1: {'parm_PortName': 'AXIP'}})


class TestPortFilter(unittest.TestCase):
    def test_number_or_name(self):
        ports = {0: 'KISS', 1: 'AXIP'}
        self.assertEqual(port_filter('', ports), ('', True))
        self.assertEqual(port_filter(' 1 ', ports), ('1', True))
        self.assertEqual(port_filter('axip', ports), ('1', True))
        self.assertEqual(port_filter('0 KISS', ports), ('0', True))

    def test_counter_check_no_port_no_filter(self):
        ports = {0: 'KISS', 1: 'AXIP'}
        for text in ('MD2BBB', '7', 'AX'):
            self.assertEqual(port_filter(text, ports), ('', False), text)
        self.assertEqual(port_filter('7', None), ('7', True))           # no port list: a number is taken
        self.assertEqual(port_filter('MD2BBB', {}), ('', False))


class TestWindow(_bbs.TestWindowTables):
    for _n in [n for n in dir(_bbs.TestWindowTables) if n.startswith('test_')]:
        locals()[_n] = None                     # the parent's tests run in their own module
    del _n

    def setUp(self):
        mirror = SimpleNamespace(get_port_CFGs=lambda: PORTS)
        patch = mock.patch('gui.guiMain.ui_access.mirror_of', return_value=mirror)
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()

    def area(self, area, n=None):
        self.win._nav.selection_set(area)
        self.root.update()
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and (n is None or len(self.win._rows) == n)))

    def test_overview_shows_the_hint_not_an_empty_table(self):
        self.root.update()
        self.assertEqual(self.win.model.area, 'overview')
        self.assertEqual(self.win._overview_box.winfo_manager(), 'pack')
        self.assertEqual(self.win._routes_box.winfo_manager(), '')
        self.assertEqual(self.win._overview_hint.cget('text'), self.win._getTabStr('ra_overview_hint'))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))
        self.assertEqual(self.win._status.cget('text'), '')              # no '0 routes'
        self.area('bbs_routes', 3)                                       # counter check: an area has its routes
        self.assertEqual(self.win._routes_box.winfo_manager(), 'pack')
        self.assertEqual(self.win._overview_box.winfo_manager(), '')
        self.assertIn('3', self.win._status.cget('text'))
        self.area('overview')
        self.assertEqual(self.win._overview_box.winfo_manager(), 'pack')

    def test_call_in_port_field_sets_no_filter_and_marks_it(self):
        self.area('bbs_routes', 3)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.win._port_var.set('MD2BBB')
            self.root.update()
        self.assertEqual(self.win.model.port, '')
        self.assertEqual(self.win._port_warn.cget('text'), '▲')
        self.assertIn('MD2BBB', self.win._port_why)
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 3))
        self.win._port_var.set('AXIP')                                   # a port name: port 1 (MD2BBB's 2 paths)
        self.root.update()
        self.assertEqual((self.win.model.port, self.win._port_warn.cget('text')), ('1', ''))
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 2))
        self.win._port_var.set('')                                      # cleared: everything again, no reload
        self.root.update()
        self.assertEqual(self.win.model.port, '')
        self.assertTrue(self.pump(lambda: self.win._pending == 0 and len(self.win._rows) == 3))


class TestWideRings(unittest.TestCase):
    def test_wide_canvas_uses_its_width(self):
        from gui.netmap import model
        from gui.netmap.layout import MARGIN, WIDEN, ring_layout
        from gui.netmap import styles
        from netmap_examples import GRAPH, frozen
        layers = frozenset(styles.DEFAULT_LAYERS | set(model.NETROM_KINDS))
        view = model.build_view(model.parse_graph(frozen(GRAPH)), model.ViewFilter(layers=layers))
        wide, square = ring_layout(view, 1000, 500), ring_layout(view, 500, 500)
        span = lambda pos: max(x for x, _y in pos.values()) - min(x for x, _y in pos.values())    # noqa: E731
        self.assertGreater(span(wide), span(square))
        for x, y in wide.values():
            self.assertTrue(MARGIN - 1 <= x <= 1000 - MARGIN + 1 and MARGIN - 1 <= y <= 500 - MARGIN + 1)
        self.assertLessEqual(span(wide), span(square) * WIDEN + 1)
        self.assertEqual(ring_layout(view, 500, 500), square)                    # deterministic


if __name__ == '__main__':
    unittest.main()
