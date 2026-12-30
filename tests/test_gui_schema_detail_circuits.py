import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 49 D0/D1: detail schema 'routing circuits' (model Tk-free, window with Tk), right-click menu of the boxes
of the overall system, ToplevelManager.open_schema_detail."""
import os
import time
import unittest
from types import SimpleNamespace as NS

from fnc.str_fnc import get_strTab
from gui.schema import detail_circuits as dc
from gui.schema.detail_view import ACTIVE, WARN, spread
from tests.display_ok import display_ok


def cir(index, l3node, outgoing=True, state='Conn', user='MD2XYZ', local='MD1TES', busy=False):
    return {'index': index, 'my_id': index + 16, 'part_idx': 1, 'part_id': 2, 'state': state, 'outgoing': outgoing,
            'l3node': l3node, 'local_call': local, 'user_call': user, 'origin_node': 'TEST09', 'uplink': '',
            'downlink': '', 'window': 4, 'vs': 1, 'vr': 2, 'rxvs': 0, 'unacked': 1, 'txq': 0, 'rx_os': 0,
            'busy': busy, 'peer_busy': False, 'srtt': 120, 'timeout': 0, 'created': 0.0, 'session': '', 'link': '',
            'ch': 0, 'stats': {'rx_bytes': 10, 'tx_bytes': 20, 'retries': 0, 'naks': 0, 'chokes': 0}}


SNAP = {'status': {'node_call': 'MD1TES'},
        'peers': [{'call': 'TEST01-1'}, {'call': 'TEST02-1'}],
        'nodes': [{'call': 'TEST03-1', 'best_peer': 'TEST01-1'}],
        'circuits': [cir(0, 'TEST03-1'), cir(1, 'TEST01-1', outgoing=False, user='MD3ABC'),
                     cir(2, 'TEST02-1', busy=True), cir(3, 'TEST03-1', state='Setup')]}


class TestModel(unittest.TestCase):
    def test_columns_and_bundles(self):
        view = dc.build(SNAP)
        self.assertEqual(view.empty, '')
        self.assertEqual(view.summary, 'sy_d_cir_summary')
        self.assertEqual(sorted(k for k in view.nodes if k.startswith('n:')), ['n:TEST01-1', 'n:TEST02-1'])
        self.assertEqual(view.nodes['n:TEST01-1'].lines, ['TEST01-1', '3 Circuits'])  # 0, 1 and 3 run over it
        self.assertIn('d:TEST01-1:TEST03-1', view.nodes)                             # the node behind it
        self.assertNotIn('d:TEST01-1:TEST01-1', view.nodes)                          # direct neighbour: no extra
        edge = next(e for e in view.edges if e.b == 'n:TEST01-1')
        self.assertEqual((edge.label, edge.width, edge.state), ('3×', 4, WARN))     # one circuit in setup

    def test_circuit_ends(self):
        view = dc.build(SNAP)
        self.assertEqual(view.nodes['c:0'].lines, ['MD2XYZ', 'User'])
        self.assertEqual(view.nodes['c:1'].lines, ['MD1TES', 'sy_d_cir_local'])     # incoming: local station
        self.assertEqual(view.nodes['c:0'].state, ACTIVE)
        self.assertEqual(view.nodes['c:2'].state, WARN)                             # choked
        edges = {e.a: e for e in view.edges if e.b == 'own'}
        self.assertEqual((edges['c:0'].label, edges['c:0'].arrow), ('Conn w4/1', 'b'))
        self.assertEqual((edges['c:1'].arrow, edges['c:2'].label), ('a', 'Conn w4/1 Choke'))
        self.assertIn('SRTT 120', view.details['c:0'])
        self.assertEqual(view.goto['c:3'], ('routing', 'operation', 'circuits', '3'))

    def test_empty_and_no_data(self):
        self.assertEqual(dc.build(None).empty, 'sy_no_data')
        self.assertEqual(dc.build({'status': {}}).empty, 'sy_no_data')       # part not published yet
        self.assertEqual(dc.build(dict(SNAP, circuits=[])).empty, 'sy_d_cir_none')
        self.assertEqual(dc.build(dict(SNAP, circuits=[None, 'x'])).empty, 'sy_d_cir_none')

    def test_unknown_way_and_signature(self):
        view = dc.build(dict(SNAP, circuits=[cir(5, 'TEST07-1')]))
        self.assertIn('n:?', view.nodes)                                     # no known way to the L3 partner
        self.assertEqual(dc.build(SNAP).signature(), dc.build(SNAP).signature())
        self.assertNotEqual(dc.build(SNAP).signature(), view.signature())

    def test_spread(self):
        self.assertEqual(spread(0), [])
        self.assertEqual(spread(1), [0.5])
        self.assertEqual(spread(3, 0.0, 1.0), [0.0, 0.5, 1.0])

    def test_texts(self):
        for key in ('sy_d_open', 'sy_d_routing', 'sy_d_converse_win', 'sy_d_hint', 'sy_d_select', 'sy_d_cir_title',
                    'sy_d_cir_none', 'sy_d_cir_summary', 'sy_d_cir_local'):
            texts = [get_strTab(key, lang) for lang in (0, 1, 2)]
            self.assertTrue(all(t and t != key for t in texts), key)
        self.assertEqual(get_strTab('sy_d_cir_summary', 2).count('{}'), 2)


class TestMenuAndManager(unittest.TestCase):
    def _frame(self, compact=False):
        from gui.schema.frame import SystemSchemaFrame
        calls = []
        manager = NS(open_schema_detail=lambda box: calls.append(('detail', box)))
        frame = NS(_gui_root=NS(toplevel_manager=manager), _compact=compact,
                   _on_open=lambda box: calls.append(('open', box)))
        return SystemSchemaFrame.menu_items.__get__(frame), calls

    def test_router_menu(self):
        items, calls = self._frame()
        menu = items('router')
        self.assertEqual([k for k, _cb in menu], ['sy_d_open', 'sy_d_routing'])
        for _key, callback in menu:
            callback()
        self.assertEqual(calls, [('detail', 'router'), ('open', 'router')])

    def test_no_menu(self):
        items, _calls = self._frame()
        self.assertEqual(items('digi'), [])
        items, _calls = self._frame(compact=True)
        self.assertEqual(items('router'), [])

    def test_detail_panel_hint(self):
        from gui.schema import model as m
        from gui.schema.demo import demo_inputs
        from gui.schema.frame import pick_detail
        view = m.build_view(demo_inputs(1000.0, 1))
        self.assertIn('sy_d_hint', pick_detail('node', 'router', view, lambda k: k))
        self.assertNotIn('sy_d_hint', pick_detail('node', 'digi', view, lambda k: k))

    def test_open_goto(self):
        from gui.schema.detail_win import open_goto
        calls = []
        manager = NS(open_RoutingTab_win=lambda *a, **k: calls.append((a, k)),
                     open_converse_win=lambda: calls.append('conv'))
        self.assertTrue(open_goto(manager, ('routing', 'operation', 'circuits', '3')))
        self.assertTrue(open_goto(manager, ('converse',)))
        self.assertFalse(open_goto(manager, None))
        self.assertEqual(calls, [(('operation', 'circuits'), {'select': '3'}), 'conv'])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.manager = NS(schema_detail_circuits=None, open_RoutingTab_win=lambda *a, **k: self.opened.append(a))
        self.opened = []
        self.root_win = NS(main_win=self.root, toplevel_manager=self.manager, style=None)
        self.data = dict(SNAP)

    def tearDown(self):
        win = self.manager.schema_detail_circuits
        if win is not None:
            win.destroy_win()
        self.root.destroy()

    def test_open_draw_click_close(self):
        from gui.schema.detail_win import CircuitsDetailWin
        win = CircuitsDetailWin(self.root_win, source=lambda: self.data)
        self.assertIs(self.manager.schema_detail_circuits, win)
        win.geometry('900x560')
        # the picture needs a canvas of at least 50 px: wait for the window manager with a deadline instead of
        # one update() (on a busy host the canvas was sometimes still 1 px - flaky, KOORDINATION>NETROM-90)
        deadline = time.monotonic() + 10.0
        win.update()
        while (win.frame.canvas.winfo_width() < 50 or win.frame.canvas.winfo_height() < 50) and time.monotonic() < deadline:
            win.update()
            time.sleep(0.01)
        self.assertGreaterEqual(win.frame.canvas.winfo_width(), 50)
        # the window draws itself after(50) - on a slow host already inside update(): then this call finds the
        # same data (False); with a canvas still too small the draw was skipped, so draw at the size it has now.
        drew = win.tasker()
        if not win.frame.canvas.find_withtag('n:c:0'):
            win.frame.redraw(force=True)
        win.update()
        items = win.frame.canvas.find_withtag('n:c:0')
        self.assertTrue(items, f'no picture (tasker returned {drew})')
        self.assertFalse(win.tasker())                      # within 2 s: nothing
        win._next = 0.0
        self.assertFalse(win.tasker())                      # same data: no redraw
        win.frame.select('c:0')
        self.assertIn('SRTT 120', win.frame._detail.text.get('1.0', 'end'))
        win.frame.zoom_by(2.0)
        self.assertEqual(win.frame._zoom_label.cget('text'), '200 %')
        win.frame.zoom_fit()
        self.data = dict(SNAP, circuits=[])
        win._next = 0.0
        self.assertTrue(win.tasker())
        win.destroy_win()
        self.assertIsNone(self.manager.schema_detail_circuits)


if __name__ == '__main__':
    unittest.main()
