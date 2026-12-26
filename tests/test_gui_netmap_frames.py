import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 Netz-Lagebild (SKIZZE_PRIO101.md, N177): the Tk frames of gui/netmap against the frozen example answers
(tests/netmap_examples.py) - asked only over query_async (no query, no wait in the Tk thread), never twice while
one is on the way, a refusal keeps the last picture, route search marks the way, the NET/ROM frame proposes nodes
toward an area and the connect chain by hand (clipboard only, nothing sent), the FWD frame lists the boxes, a
closed frame takes no answer. Counter checks: without query_async the status says so and nothing is drawn."""
import tkinter as tk
import unittest
from types import SimpleNamespace

from core.ui_port.client import UiClient
from log_assert import assert_no_logs
from netmap_examples import FWD_NET, GRAPH, LIVE_EDGES, ROUTE, frozen


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class _Client(UiClient):
    origin, role, client_id = 'local', 'admin', 'local1'

    def __init__(self, can_async=True):
        self.asked, self.waits, self.cancelled = [], [], []
        self.can_async = can_async
        self.version = 1

    def query_async(self, name, args=None, done=None, owner=None):
        if not self.can_async:
            raise NotImplementedError
        self.asked.append((name, dict(args or {}), done))
        return len(self.asked)

    def query(self, name, /, **args):
        self.waits.append(name)
        return None

    def snapshot_version(self, name):
        return self.version

    def cancel(self, ticket):
        self.cancelled.append(ticket)

    def cancel_owner(self, owner):
        self.cancelled.append(owner)

    def names(self):
        return [a[0] for a in self.asked]

    def answer(self, name, value, ok=True):
        """ the collector's beat: done of the last query_async of that name """
        for asked in reversed(self.asked):
            if asked[0] == name:
                asked[2](ok, '' if ok else 'timeout', value)
                return
        raise AssertionError(f'{name} not asked')


class Base(unittest.TestCase):
    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.client = _Client()
        self.main = SimpleNamespace(ui_client=self.client)
        from cfg.popt_config import POPT_CFG
        lang = POPT_CFG.get_guiCFG_language
        POPT_CFG.get_guiCFG_language = lambda: 1          # English
        self.addCleanup(setattr, POPT_CFG, 'get_guiCFG_language', lang)

    def frame(self, cls, **kw):
        frame = cls(self.root, self.main, **kw)
        frame.pack(fill=tk.BOTH, expand=True)
        self.root.geometry('900x600')
        self.root.update_idletasks()
        return frame


class TestLagebild(Base):
    def setUp(self):
        super().setUp()
        from gui.netmap.frames import LagebildFrame
        self.f = self.frame(LagebildFrame)

    def test_asked_async_once_drawn(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.f.start()
            self.f.ask(force=True)                  # one on its way: not again
            self.assertEqual(self.client.names(), ['net.graph'])
            self.assertEqual(self.client.asked[0][1]['since_h'], 24)
            self.assertIn('Asking', self.f.status.cget('text'))
            self.client.answer('net.graph', frozen(GRAPH))
            self.root.update_idletasks()
            self.root.update()
        self.assertEqual(self.client.waits, [])
        self.assertEqual(len(self.f.view.stations), 7)
        self.assertIn('7 stations', self.f.status.cget('text'))
        self.assertTrue(self.f.schema.canvas.find_withtag('st:MD1OWN'))
        self.assertTrue(self.f.schema.canvas.find_withtag('edge'))

    def test_list_mode(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.f.mode_var.set('list')
        self.f._mode()
        self.assertEqual(len(self.f.list.get_children('')), 7)
        self.assertTrue(self.f.list.winfo_ismapped() or self.f.list.winfo_manager() == 'pack')
        self.assertEqual(self.f.schema.winfo_manager(), '')
        self.f.list.selection_set('0')
        self.f._list_selected()
        self.assertEqual(self.f.dest_var.get(), 'MD1OWN')

    def test_refusal_keeps_the_picture(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.f.ask(force=True)
        self.client.answer('net.graph', None, ok=False)
        self.assertEqual(len(self.f.view.stations), 7)
        self.assertIn('timeout', self.f.status.cget('text'))

    def test_route_search_marks_the_way(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.f.dest_var.set('md7xyz')
        self.f.find_route()
        self.f.find_route()                          # on its way: not again
        self.assertEqual(self.client.names(), ['net.graph', 'net.route'])
        self.assertEqual(self.client.asked[1][1]['dest'], 'MD7XYZ')
        self.client.answer('net.route', frozen(ROUTE))
        self.assertIn('C MD3NOD → C MD7XYZ', self.f.route_lbl.cget('text'))
        self.assertIn('(+1)', self.f.route_lbl.cget('text'))
        self.assertEqual(self.f._marked(), {('MD1OWN', 'MD3NOD'), ('MD3NOD', 'MD7XYZ')})
        self.root.update()
        self.assertTrue(self.f.schema.canvas.find_withtag('edge_marked'))

    def test_no_route_names_the_nearest(self):
        self.f.dest_var.set('MD9ZZZ')
        self.f.find_route()
        self.client.answer('net.route', {'dest_known': False, 'paths': [], 'nearest': 'MD5NOD'})
        self.assertIn('MD9ZZZ', self.f.route_lbl.cget('text'))
        self.assertIn('MD5NOD', self.f.route_lbl.cget('text'))

    def test_live_view_asks_the_live_edges(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.f.view_var.set('live')
        self.f.redraw()
        self.assertIn('livepath.edges', self.client.names())
        self.client.answer('livepath.edges', frozen(LIVE_EDGES))
        self.assertEqual(len(self.f.view.edges), 4)
        self.assertEqual({e.layer for e in self.f.view.edges}, {'ax25', 'netrom_link', 'onward'})

    def test_views_filter(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.f.view_var.set('ax25')
        self.f.redraw()
        self.assertEqual({e.layer for e in self.f.view.edges}, {'ax25'})
        self.f.view_var.set('netrom')
        self.f.redraw()
        self.assertEqual({e.layer for e in self.f.view.edges}, {'netrom_link', 'netrom_route'})

    def test_click_selects_a_station(self):
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.root.update()
        x, y = self.f.schema.positions['MD3NOD']
        self.assertEqual(self.f.schema.call_at(x, y), 'MD3NOD')
        self.f.schema._click(SimpleNamespace(x=x, y=y))
        self.assertEqual(self.f.dest_var.get(), 'MD3NOD')

    def test_closed_frame_takes_no_answer(self):
        self.f.start()
        done = self.client.asked[0][2]
        self.f.destroy()
        self.assertIn(1, self.client.cancelled)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            done(True, '', frozen(GRAPH))           # late answer: nothing happens

    def test_new_version_asks_again_but_not_too_often(self):
        from gui.netmap import frames
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))
        self.client.version = 2
        self.f.ask()                                 # within MIN_ASK_S: not yet
        self.assertEqual(self.client.names(), ['net.graph'])
        self.f._asked_at -= frames.MIN_ASK_S + 1
        self.f.ask()
        self.assertEqual(self.client.names(), ['net.graph', 'net.graph'])


class TestCounterChecks(Base):
    def test_without_query_async_nothing_waits(self):
        from gui.netmap.frames import LagebildFrame
        self.client.can_async = False
        f = self.frame(LagebildFrame)
        with assert_no_logs(self, 'PoPT', 'ERROR'):
            f.start()
        self.assertEqual(self.client.waits, [])
        self.assertIn('not available', f.status.cget('text'))
        self.assertIsNone(f.answer)

    def test_compact_has_no_legend(self):
        from gui.netmap.frames import LagebildFrame
        f = self.frame(LagebildFrame, compact=True)
        self.assertEqual(f.legend.winfo_manager(), '')
        g = self.frame(LagebildFrame)
        self.assertEqual(g.legend.winfo_manager(), 'pack')


class TestNetrom(Base):
    def setUp(self):
        super().setUp()
        from gui.netmap.frames import NetromFrame
        self.f = self.frame(NetromFrame)
        self.f.start()
        self.assertEqual(self.client.asked[0][1]['layers'], ['netrom_link', 'netrom_route'])
        self.client.answer('net.graph', frozen(GRAPH))

    def test_nodes_toward_an_area_and_the_chain(self):
        self.assertIn('3 NET/ROM nodes', self.f.status.cget('text'))
        self.f.target_var.set('JN58')
        self.f.find()
        first = self.f.nodes.item('0', 'values')
        self.assertEqual(first[0], 'MD5NOD')
        self.assertEqual(model_cmds(self.f), ['C MD4NOD', 'C MD5NOD'])
        self.assertEqual(self.f.chain_lbl.cget('text'), 'C MD4NOD → C MD5NOD')
        self.f.copy()
        self.assertEqual(self.root.clipboard_get(), 'C MD4NOD\nC MD5NOD')
        self.assertEqual(self.client.names(), ['net.graph'])       # nothing sent, nothing else asked

    def test_known_node_and_none(self):
        self.f.target_var.set('md3nod')
        self.f.find()
        self.assertEqual(model_cmds(self.f), ['C MD3NOD'])
        self.f.show_chain('MD7XYZ')                  # only an uncertain onward edge: no chain
        self.assertIn('MD7XYZ', self.f.chain_lbl.cget('text'))
        self.assertEqual(self.f.links.get_children(''), ())
        self.f.target_var.set('?!')
        self.f.find()
        self.assertEqual(self.f.nodes.get_children(''), ())


def model_cmds(f):
    return [f.links.item(i, 'values')[0] for i in f.links.get_children('')]


class TestFwd(Base):
    def test_boxes_listed_by_traffic(self):
        from gui.netmap.frames import FwdFrame
        f = self.frame(FwdFrame)
        f.start()
        self.assertEqual(self.client.asked[0][:2], ('bbs.fwd_net', {'days': 30, 'partner': ''}))
        self.client.answer('bbs.fwd_net', frozen(FWD_NET))
        rows = [f.list.item(i, 'values') for i in f.list.get_children('')]
        self.assertEqual([r[0] for r in rows], ['MD2BBS', 'MD1BBS', 'MD3BBS', 'MD4BBS'])
        self.assertEqual(str(rows[0][3]), '1200')
        self.assertIn('4 boxes, 3 edges', f.status.cget('text'))
        f.days_var.set('7')
        self.assertEqual(f.query_args(), {'days': 7, 'partner': ''})


if __name__ == '__main__':
    unittest.main()
