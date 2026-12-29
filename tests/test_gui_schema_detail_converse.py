import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 49 D3: detail schema 'converse host network' - partners (link_rows + running links), hosts behind them
(dests by via), accepted links without a partner; the window reads in a thread of its own."""
import os
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.schema import detail_converse as dv
from gui.schema.detail_view import ACTIVE, ERROR, WARN
from test_gui_schema_detail_mcast import facade
from tests.display_ok import display_ok

ROWS = [{'name': 'md2xyz', 'call': 'MD2XYZ-3', 'mode': 'l2', 'port_id': 1, 'via': [], 'state': 'up',
         'locked': False, 'reason': ''},
        {'name': 'test02', 'call': 'TEST02-1', 'mode': 'l4', 'port_id': 0, 'via': [], 'state': 'idle',
         'locked': True, 'reason': 'Refused.'},
        {'name': 'test03', 'call': 'TEST03-1', 'mode': 'l2', 'port_id': 1, 'via': ['TEST01'], 'state': 'off',
         'locked': False, 'reason': ''}]
LINKS = [{'peer': 'md2xyz', 'host': 'hosta', 'rev': 3, 'features': 'x', 'outgoing': True, 'users': 2,
          'lines_rx': 5, 'lines_tx': 6, 'bytes_rx': 50, 'bytes_tx': 60},
         {'peer': '', 'host': 'guest', 'rev': 1, 'features': '', 'outgoing': False, 'users': 0}]
DESTS = [{'name': 'hostb', 'rtt': 120, 'rev': 3, 'via': 'hosta'}, {'name': 'hostc', 'rtt': 0, 'rev': 2, 'via': 'hosta'},
         {'name': 'hostd', 'rtt': 300, 'rev': 1, 'via': 'nowhere'}]
DATA = {'hostname': 'test01', 'partners': ROWS, 'links': LINKS, 'dests': DESTS}


class TestModel(unittest.TestCase):
    def test_partners(self):
        view = dv.build(DATA)
        self.assertEqual(view.nodes['own'].lines, ['test01', 'Converse', 'cw_schema_no_users'])
        self.assertEqual(view.nodes['p:md2xyz'].lines, ['md2xyz', '2 sy_users', 'cw_schema_no_users'])
        self.assertEqual(view.nodes['p:md2xyz'].state, ACTIVE)
        self.assertEqual(view.nodes['p:test02'].state, WARN)               # locked
        self.assertEqual((view.nodes['p:test03'].state, view.nodes['p:test03'].lines[1]), (ERROR, 'sy_conv_st_off'))   # N140: switched off in red
        self.assertIn('p:guest', view.nodes)                                # accepted, no configured partner
        edges = {e.b: e for e in view.edges if e.a == 'own'}
        self.assertEqual((edges['p:md2xyz'].arrow, edges['p:md2xyz'].width), ('b', 2))
        self.assertEqual((edges['p:guest'].dash, edges['p:guest'].arrow), (True, 'a'))
        self.assertIn('Refused.', view.details['p:test02'])
        self.assertIn('sy_d_conv_accepted', view.details['p:guest'])
        self.assertEqual(view.goto['p:md2xyz'], ('converse', 'md2xyz'))
        self.assertEqual(view.goto['p:guest'], ('converse',))

    def test_hosts_behind_partners(self):
        view = dv.build(DATA)
        parents = {e.b: e.a for e in view.edges if e.b.startswith('d:')}
        self.assertEqual(parents, {'d:hostb': 'p:md2xyz', 'd:hostc': 'p:md2xyz', 'd:hostd': 'own'})
        self.assertEqual(view.nodes['d:hostb'].lines, ['hostb', 'rtt 120', 'cw_schema_no_users'])
        self.assertEqual(view.nodes['d:hostc'].state, ERROR)                # no rtt: not reachable now (red, N140)
        self.assertEqual(view.summary, 'sy_d_conv_summary')

    def test_empty_no_data_and_many(self):
        self.assertEqual(dv.build(None).empty, 'sy_no_data')
        self.assertEqual(dv.build({'hostname': 'x'}).empty, 'sy_conv_none')
        many = dict(DATA, dests=[{'name': f'h{i}', 'rtt': 1, 'via': 'hosta'} for i in range(70)])
        view = dv.build(many, tr=lambda k: '{} {} {}' if k == 'sy_d_conv_summary' else k)
        self.assertEqual(sum(1 for k in view.nodes if k.startswith('d:')), dv.MAX_DESTS)
        self.assertTrue(view.summary.endswith('(+10)'))
        self.assertEqual(ERROR, dv.PARTNER_STATE['idle'])

    def test_texts(self):
        for key in ('sy_d_conv_title', 'sy_d_conv_summary', 'sy_d_conv_accepted'):
            texts = [get_strTab(key, lang) for lang in (0, 1, 2)]
            self.assertTrue(all(t and t != key for t in texts), key)
        self.assertEqual(get_strTab('sy_d_conv_summary', 2).count('{}'), 3)

    def test_menu_has_converse(self):
        from gui.schema.frame import SystemSchemaFrame
        frame = NS(_gui_root=NS(toplevel_manager=NS(open_schema_detail=lambda b: None)), _compact=False,
                   _on_open=lambda b: None)
        self.assertEqual([k for k, _c in SystemSchemaFrame.menu_items(frame, 'converse')],
                         ['sy_d_open', 'sy_d_converse_win'])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindow(unittest.TestCase):
    """ over the facade (GUI-2-68): the slow query answers here at once """
    def test_read_in_background_and_draw(self):
        import tkinter as tk
        from gui.schema.detail_win import ConverseDetailWin
        root = tk.Tk()
        root.withdraw()
        conv = mock.Mock()
        conv.host_status.return_value = {'hostname': 'test01'}
        conv.snapshot.return_value = {'links': LINKS, 'dests': DESTS}
        conv.link_rows.return_value = ROWS
        manager = NS(schema_detail_converse=None)
        root_win = NS(main_win=root, toplevel_manager=manager, style=None)     # no core: schema.converse
        asked = []
        patch = mock.patch('gui.schema.detail_win.core_query_then', facade(NS(get_loConverse=lambda: conv), asked))
        patch.start()
        try:
            win = ConverseDetailWin(root_win)
            self.assertIs(manager.schema_detail_converse, win)
            # the picture needs a canvas with its size: wait for the window manager instead of a fixed time
            # (on a busy host one update() was sometimes not enough - flaky, KOORDINATION>CONVERSE-34)
            deadline = time.monotonic() + 10.0
            win.deiconify()
            while (win.frame.canvas.winfo_width() < 50 or win.frame.canvas.winfo_height() < 50) \
                    and time.monotonic() < deadline:
                win.update()
                time.sleep(0.01)
            self.assertGreaterEqual(win.frame.canvas.winfo_width(), 50)
            win._next = 0.0
            win.tasker()                    # the first get() starts the read (here at once) ...
            win._next = 0.0
            win.tasker()                    # ... and the picture follows
            win.frame.redraw(force=True)          # drawn at the size the canvas has now
            self.assertTrue(win.frame.canvas.find_withtag('n:p:md2xyz'))
            self.assertEqual(set(asked), {'schema.converse'})
            win.destroy_win()
            self.assertIsNone(manager.schema_detail_converse)
        finally:
            patch.stop()
            root.destroy()


if __name__ == '__main__':
    unittest.main()
