import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Converse network plan (N140, KOORDINATION>CONVERSE-44): the model of the detail schema D3 with the kind of
link on its line, channels per host, the channel filter, switched off / dead partners in red, no partner twice;
the drawing frame moved out of SchemaDetailWin (no labels below 900 px) and the page in the converse window.
Callsigns invented (MD<n>xxx), the TCP partner has a documentation address and is never shown."""
import os
import time
import unittest
from types import SimpleNamespace as NS

from cfg.string_tab_converse import STR_TABLE_CONVERSE
from gui.schema import detail_converse as dv
from gui.schema.detail_view import ACTIVE, ERROR, OFF, WARN
from tests.display_ok import display_ok

ROWS = [{'name': 'md2nod', 'call': 'MD2NOD', 'mode': 'l2', 'port_id': 1, 'via': [], 'state': 'up', 'locked': False},
        {'name': 'md3nod', 'call': 'MD3NOD', 'mode': 'accept', 'port_id': 1, 'via': [], 'state': 'up',
         'locked': False},
        {'name': 'md4cvs', 'call': '', 'mode': 'tcp', 'port_id': -1, 'via': [], 'state': 'connecting',
         'locked': False, 'addr': '192.0.2.20', 'tcp_port': 10094},
        {'name': 'md5nod', 'call': 'MD5NOD', 'mode': 'l4', 'port_id': 0, 'via': [], 'state': 'idle',
         'locked': False},
        {'name': 'md6nod', 'call': 'MD6NOD', 'mode': 'l2', 'port_id': 1, 'via': [], 'state': 'off', 'locked': False},
        {'name': 'md9nod', 'call': 'MD9NOD', 'mode': 'l2', 'port_id': 1, 'via': [], 'state': 'held',
         'locked': False}]
LINKS = [{'peer': 'md2nod', 'host': 'md2nod', 'rev': 'PoPT-cv2', 'outgoing': True, 'users': 2},
         {'peer': 'md3nod', 'host': 'md3nod', 'rev': 'PoPT-cv2', 'outgoing': False, 'users': 2},
         {'peer': '', 'host': 'md8gst', 'rev': 'pp-3.13', 'outgoing': False, 'users': 0}]
# the partners are in DEST too (rtt 1), as the engine has them
DESTS = [{'name': 'md2nod', 'rtt': 1, 'via': 'md2nod'}, {'name': 'md3nod', 'rtt': 1, 'via': 'md3nod'},
         {'name': 'md7nod', 'rtt': 2, 'via': 'md2nod'}, {'name': 'md8nod', 'rtt': 0, 'via': 'md3nod'}]
USERS = [{'name': 'md1aaa', 'channel': 0, 'channels': [0]}, {'name': 'md1bbb', 'channel': 7, 'channels': [7, 9]}]
REMOTE = [{'name': 'md2ccc', 'host': 'md2nod', 'channels': [7]}, {'name': 'md7eee', 'host': 'md7nod', 'channels': [100]},
          {'name': 'md3ddd', 'host': 'md3nod', 'channels': [0]}]
DATA = {'hostname': 'md1nod', 'partners': ROWS, 'links': LINKS, 'dests': DESTS, 'users': USERS,
        'remote_users': REMOTE}


def tr(key):
    texts = {'cw_schema_chan_short': 'Ch.', 'cw_schema_no_users': 'no users', 'sy_d_conv_summary': '{} {} {}',
             'cw_schema_filter_sum': 'channel {}: {} hosts'}
    return texts.get(key, key)


def all_text(view) -> str:
    return '\n'.join([' '.join(n.lines) for n in view.nodes.values()] + list(view.details.values()) + [view.summary]
                     + [e.label for e in view.edges])


class TestModel(unittest.TestCase):

    def test_kind_of_link_on_its_line(self):
        view = dv.build(DATA, tr)
        labels = {e.b: e.label for e in view.edges if e.a == 'own'}
        self.assertEqual(labels, {'p:md2nod': 'L2', 'p:md3nod': 'accept', 'p:md4cvs': 'TCP', 'p:md5nod': 'L4',
                                  'p:md6nod': 'L2', 'p:md9nod': 'L2', 'p:md8gst': 'in'})
        arrows = {e.b: e.arrow for e in view.edges if e.a == 'own'}
        self.assertEqual((arrows['p:md2nod'], arrows['p:md3nod']), ('b', 'a'))     # who dialed

    def test_states_switched_off_and_dead_in_red(self):
        view = dv.build(DATA, tr)
        edges = {e.b: e for e in view.edges if e.a == 'own'}
        state = {n: (view.nodes[n].state, edges[n].state, edges[n].dash) for n in edges}
        self.assertEqual(state['p:md2nod'], (ACTIVE, ACTIVE, False))
        self.assertEqual(state['p:md4cvs'], (WARN, WARN, False))
        self.assertEqual(state['p:md5nod'], (ERROR, ERROR, False))         # dead: red, solid
        self.assertEqual(state['p:md6nod'], (ERROR, ERROR, True))          # switched off: red, dashed
        self.assertEqual(state['p:md9nod'], (ERROR, ERROR, True))          # held by the sysop: as off (N140 2)

    def test_partner_is_no_destination_behind_itself(self):
        view = dv.build(DATA, tr)
        self.assertEqual(sorted(n for n in view.nodes if n.startswith('d:')), ['d:md7nod', 'd:md8nod'])
        parents = {e.b: e.a for e in view.edges if e.b.startswith('d:')}
        self.assertEqual(parents, {'d:md7nod': 'p:md2nod', 'd:md8nod': 'p:md3nod'})
        self.assertEqual(view.nodes['d:md8nod'].state, ERROR)               # rtt 0: not reachable
        self.assertEqual(view.summary, '3 7 2')                             # 2 hosts behind, not 4

    def test_channels_per_host_numbers_only(self):
        view = dv.build(DATA, tr)
        self.assertEqual(view.nodes['own'].lines[2], 'Ch. 0 · 7 · 9')
        self.assertEqual(view.nodes['p:md2nod'].lines[2], 'Ch. 7')
        self.assertEqual(view.nodes['d:md7nod'].lines[2], 'Ch. 100')
        self.assertEqual(view.nodes['p:md8gst'].lines[2], 'no users')
        self.assertEqual(view.nodes['p:md6nod'].lines[2], 'MD6NOD')         # not connected: its call
        many = dict(DATA, users=[{'name': 'md1aaa', 'channels': list(range(8))}])
        self.assertEqual(dv.build(many, tr).nodes['own'].lines[2], 'Ch. 0 · 1 · 2 · 3 · 4 …')
        # never a user call, never the address of the TCP partner (N140 4: numbers only)
        text = all_text(view).lower()
        for secret in ('md1aaa', 'md1bbb', 'md2ccc', 'md7eee', 'md3ddd', '192.0.2.20', '10094'):
            self.assertNotIn(secret, text)

    def test_channel_filter(self):
        view = dv.build(DATA, tr, channel=7)
        self.assertEqual(view.nodes['own'].state, ACTIVE)                   # md1bbb is in 7
        self.assertEqual(view.nodes['p:md2nod'].state, ACTIVE)
        self.assertEqual(view.nodes['p:md3nod'].state, OFF)                 # nobody in 7 there: grey
        self.assertEqual(view.nodes['d:md7nod'].state, OFF)
        edges = {e.b: e.state for e in view.edges}
        self.assertEqual(edges['p:md3nod'], ACTIVE)                         # the line keeps its state
        self.assertEqual(view.nodes['p:md5nod'].state, ERROR)               # not connected: as without filter
        self.assertTrue(view.summary.endswith('channel 7: 2 hosts'))
        self.assertEqual(dv.build(DATA, tr, channel=None).nodes['p:md3nod'].state, ACTIVE)

    def test_goto_link_page(self):
        view = dv.build(DATA, tr)
        self.assertEqual(view.goto['p:md2nod'], ('converse', 'md2nod'))
        self.assertEqual(view.goto['p:md8gst'], ('converse',))

    def test_texts_all_languages(self):
        for key in ('cw_tab_schema', 'cw_schema_channel', 'cw_schema_all', 'cw_schema_chan_short',
                    'cw_schema_no_users', 'cw_schema_filter_sum', 'cw_tip_schema_chan'):
            texts = STR_TABLE_CONVERSE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(t.strip() for t in texts), key)
        self.assertTrue(all(t.count('{}') == 2 for t in STR_TABLE_CONVERSE['cw_schema_filter_sum']))


def _wait_canvas(win, canvas, seconds=10.0):
    deadline = time.monotonic() + seconds
    while (canvas.winfo_width() < 50 or canvas.winfo_height() < 50) and time.monotonic() < deadline:
        win.update()
        time.sleep(0.01)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFrame(unittest.TestCase):

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)

    def frame(self, width, label_min_width=None):
        from gui.schema.detail_frame import DetailSchemaFrame, LABEL_MIN_WIDTH
        gone = []
        frame = DetailSchemaFrame(self.root, lambda k: k, on_goto=gone.append,
                                  label_min_width=LABEL_MIN_WIDTH if label_min_width is None else label_min_width)
        frame.pack(fill='both', expand=True)
        self.root.geometry(f'{width}x500+0+0')
        _wait_canvas(self.root, frame.canvas)
        frame.set_view(dv.build(DATA, tr))
        frame.redraw(force=True)
        return frame, gone

    def labels(self, frame):
        c = frame.canvas
        return {c.itemcget(i, 'text') for i in c.find_all() if c.type(i) == 'text' and 'node' not in c.gettags(i)}

    def test_labels_only_from_900_px(self):
        from gui.schema.detail_frame import LABEL_MIN_WIDTH
        wide, _gone = self.frame(1300)
        self.assertGreaterEqual(wide.canvas.winfo_width(), LABEL_MIN_WIDTH)
        self.assertTrue({'L2', 'TCP', 'accept'} <= self.labels(wide))
        wide.destroy()
        narrow, _gone = self.frame(800)
        self.assertLess(narrow.canvas.winfo_width(), LABEL_MIN_WIDTH)
        self.assertEqual(self.labels(narrow), set())
        self.assertTrue(narrow.canvas.find_withtag('n:p:md2nod'))         # the boxes are there
        narrow.destroy()
        # D1/D2 (default 0): labels also on a narrow canvas, as before (DEV-GUI review SOLL)
        always, _gone = self.frame(800, label_min_width=0)
        self.assertTrue({'L2', 'TCP'} <= self.labels(always))

    def test_detail_windows_keep_their_labels(self):
        from gui.schema import detail_win
        from gui.schema.detail_frame import LABEL_MIN_WIDTH
        self.assertEqual(detail_win.CircuitsDetailWin.LABEL_MIN_WIDTH, 0)
        self.assertEqual(detail_win.McastDetailWin.LABEL_MIN_WIDTH, 0)
        self.assertEqual(detail_win.ConverseDetailWin.LABEL_MIN_WIDTH, LABEL_MIN_WIDTH)

    def test_click_and_double_click(self):
        frame, gone = self.frame(1300)
        frame.select('p:md2nod')
        self.assertIn('md2nod', frame._detail.text.get('1.0', 'end'))
        frame._node_at = lambda: 'p:md2nod'
        frame._double_click()
        self.assertEqual(gone, [('converse', 'md2nod')])
        frame.zoom_by(2.0)
        self.assertEqual(frame._zoom_label.cget('text'), '200 %')
        frame.zoom_fit()
        self.assertEqual(frame._zoom_label.cget('text'), '100 %')


from tests.test_converse_window_b import _Stations  # noqa: E402  (two real stations, cfg mocked)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestWindowPage(_Stations, unittest.TestCase):
    """ The page in the converse window: first in the tree, the picture of the model, the channel filter,
    double-click to the link page. Two real stations as in test_converse_window_b. """

    def setUp(self):
        super().setUp()
        from tests.test_converse_window import _tk_root
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.manager = NS(converse_win=None)
        from converse_win_facade import use_facade
        use_facade(self, lambda: self.A.lc)        # R64: the window reads over converse.*
        self.root_win = NS(main_win=self.tk_root, toplevel_manager=self.manager)
        self.connect()
        self.tick(70)
        self.users()

    def open(self):
        from gui.converse_win.window import ConverseWin
        win = ConverseWin(self.root_win, start=lambda target: target())
        self.addCleanup(lambda: self.manager.converse_win and self.manager.converse_win.destroy_win())
        return win

    def test_page(self):
        win = self.open()
        win.geometry('1280x720+0+0')
        win._refresh()
        self.assertEqual(win._nav.get_children('')[0], 'schema')
        win._goto('schema')
        for _ in range(20):
            win.update()
        self.assertEqual(win._page, 'schema')
        _wait_canvas(win, win._schema.canvas)
        win._show_schema()
        win._schema.redraw(force=True)
        canvas = win._schema.canvas
        self.assertTrue(canvas.find_withtag('n:p:md2nod'))
        self.assertTrue(canvas.find_withtag('n:own'))
        values = list(win._schema_chan.cget('values'))
        self.assertEqual(values, [STR_TABLE_CONVERSE['cw_schema_all'][1], '5'])
        win._schema_chan.set('5')
        win._show_schema()
        self.assertTrue(win._schema._view.summary.endswith('2 hosts'))
        win._schema_goto(('converse', 'md2nod'))
        for _ in range(5):
            win.update()
        self.assertEqual(win._nav.selection(), ('link:md2nod',))
        self.assertEqual(win._page, 'link')


if __name__ == '__main__':
    unittest.main()
