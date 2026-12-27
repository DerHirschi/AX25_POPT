import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 101 Netz-Lagebild (NETZ_LAGEBILD.md, N177): the Tk frames of gui/netmap against DEV-Core's frozen fixtures
and tests/netmap_examples.py - asked only over query_async (no query, no wait in the Tk thread), never twice while
one is on the way, a refusal keeps the last picture, route search shows the core's connect text and marks the way,
the NET/ROM frame proposes nodes toward an area and shows the core's chain of hand connects (clipboard only,
nothing sent; NRR only on its button and only when possible), the FWD frame lists the boxes, a closed frame takes
no answer. Counter checks: without query_async the status says so and nothing is drawn."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.client import UiClient
from log_assert import assert_no_logs
from netmap_examples import FWD_NET, GRAPH, fixture, frozen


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

    def call_async(self, name, args=None, done=None, owner=None):
        self.asked.append((name, dict(args or {}), done))
        return len(self.asked)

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
        # English; patch.object removes the attribute again (setattr of the bound method left it on the object:
        # test_zzzz_lang_leak_guard red in full run 4, R72)
        lang = mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1)
        lang.start()
        self.addCleanup(lang.stop)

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

    def loaded(self, answer=None):
        self.f.start()
        self.client.answer('net.graph', answer if answer is not None else frozen(GRAPH))
        self.root.update()

    def test_asked_async_once_drawn(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.f.start()
            self.f.ask(force=True)                  # one on its way: not again
            self.assertEqual(self.client.names(), ['net.graph'])
            self.assertEqual(self.client.asked[0][1], {'since_h': 24, 'port_id': -1,
                                                       'layers': ['ax25', 'onward', 'live', 'netrom']})
            self.assertIn('Asking', self.f.status.cget('text'))
            self.client.answer('net.graph', frozen(GRAPH))
            self.root.update()
        self.assertEqual(self.client.waits, [])
        self.assertEqual(len(self.f.view.stations), 5)          # NET/ROM off: MD4NOD, MD5NOD not reached
        self.assertIn('5 stations', self.f.status.cget('text'))
        self.assertIn('core cut 2', self.f.status.cget('text'))
        self.assertTrue(self.f.schema.canvas.find_withtag('st:MD1OWN'))
        self.assertTrue(self.f.schema.canvas.find_withtag('edge'))

    def test_core_fixture(self):
        self.loaded(fixture('net_graph_with_netrom'))
        self.assertNotIn('MD4DST', self.f.view.stations)        # only over NET/ROM, off by default
        self.f.netrom_var.set(True)
        self.f.redraw()
        self.assertIn('MD4DST', self.f.view.stations)

    def test_list_mode(self):
        self.loaded()
        self.f.mode_var.set('list')
        self.f._mode()
        self.assertEqual(len(self.f.list.get_children('')), 5)
        self.assertEqual(self.f.list.winfo_manager(), 'pack')
        self.assertEqual(self.f.schema.winfo_manager(), '')
        self.f.list.selection_set('0')
        self.f._list_selected()
        self.assertEqual(self.f.dest_var.get(), 'MD1OWN')

    def test_refusal_keeps_the_picture(self):
        self.loaded()
        self.f.ask(force=True)
        self.client.answer('net.graph', None, ok=False)
        self.assertEqual(len(self.f.view.stations), 5)
        self.assertIn('timeout', self.f.status.cget('text'))

    def test_route_search_shows_the_connect_text(self):
        self.loaded(fixture('net_graph_default'))
        self.f.dest_var.set('md7usr')
        self.f.find_route()
        self.f.find_route()                          # on its way: not again
        self.assertEqual(self.client.names(), ['net.graph', 'net.route'])
        self.assertEqual(self.client.asked[1][1], {'dest': 'MD7USR', 'mode': 'all', 'since_h': 24, 'max_hops': 12})
        self.client.answer('net.route', fixture('net_route_ax25'))
        self.assertIn('C MD7USR via MD9DIG', self.f.route_lbl.cget('text'))
        self.assertEqual(self.f._marked(), {('MD1NOD', 'MD9DIG'), ('MD9DIG', 'MD7USR')})
        self.root.update()
        self.assertTrue(self.f.schema.canvas.find_withtag('edge_marked'))

    def test_no_route_says_why(self):
        self.f.dest_var.set('MD4DST')
        self.f.find_route()
        self.client.answer('net.route', fixture('net_route_not_found'))
        text = self.f.route_lbl.cget('text')
        self.assertIn('MD4DST', text)
        self.assertIn('no way within the limits', text)

    def test_live_view_shows_the_live_edges(self):
        self.loaded()
        self.f.view_var.set('live')
        self.f.redraw()
        self.assertTrue(self.f.view.edges and all(e.live for e in self.f.view.edges))
        self.assertEqual(self.client.names(), ['net.graph'])     # no second query: live is a layer of net.graph

    def test_views_filter(self):
        self.loaded()
        self.f.view_var.set('ax25')
        self.f.redraw()
        self.assertEqual({e.layer for e in self.f.view.edges}, {'ax25'})
        self.f.view_var.set('netrom')
        self.f.redraw()
        self.assertEqual({e.layer for e in self.f.view.edges}, {'netrom_link', 'netrom_route'})

    def test_click_selects_a_station(self):
        self.loaded()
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

    def graphs(self):
        return self.client.names().count('net.graph')

    def test_new_version_asks_again_but_not_too_often(self):
        # R70: net.version is asked without waiting in the tick (no snapshot_version outside ui_access)
        from gui.netmap import frames
        self.loaded()
        self.f.winfo_viewable = lambda: 1                    # the test root is withdrawn
        self.f._tick()
        self.client.answer('net.version', {'n_mh': 3})       # the first: only remembered
        self.assertEqual(self.graphs(), 1)
        self.f._tick()
        self.client.answer('net.version', {'n_mh': 3})       # the same: nothing
        self.assertEqual(self.graphs(), 1)
        self.f._tick()
        self.client.answer('net.version', {'n_mh': 4})       # new, but within MIN_ASK_S: not yet
        self.assertEqual(self.graphs(), 1)
        self.f._asked_at -= frames.MIN_ASK_S + 1
        self.f._tick()                                       # the change is not lost: asked in the next tick
        self.assertEqual(self.graphs(), 2)
        self.assertEqual(self.client.waits, [])

    def test_counter_check_version_asked_once_at_a_time(self):
        self.loaded()
        self.f.winfo_viewable = lambda: 1
        self.f._tick()
        self.f._tick()                                       # no answer yet: not asked again
        self.assertEqual(self.client.names().count('net.version'), 1)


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
        # R71 A5: the legend is drawn over the picture behind the 'Legend' button (test_gui_netmap_fine_r71)
        from gui.netmap.frames import LagebildFrame
        f = self.frame(LagebildFrame, compact=True)
        self.assertIsNone(f.legend)
        self.assertFalse(hasattr(f, 'legend_var'))


class TestNetrom(Base):
    def setUp(self):
        super().setUp()
        from gui.netmap.frames import NetromFrame
        self.f = self.frame(NetromFrame)
        self.f.start()
        self.client.answer('net.graph', frozen(GRAPH))

    def search(self, target, answer):
        self.f.target_var.set(target)
        self.f.find()
        name, args, _done = self.client.asked[-1]
        self.assertEqual(name, 'net.nr_route')
        self.client.answer('net.nr_route', answer)
        return args

    def cmds(self):
        return [self.f.links.item(i, 'values')[0] for i in self.f.links.get_children('')]

    def test_area_nodes_then_the_core_chain(self):
        self.assertIn('3 NET/ROM nodes', self.f.status.cget('text'))
        args = self.search('JN58', fixture('net_nr_route_chain'))
        self.assertEqual(self.f.nodes.item('0', 'values')[0], 'MD5NOD')     # nearest to the area, searched first
        self.assertEqual(args, {'dest': 'MD5NOD', 'mode': 'all', 'since_h': 24, 'max_links': 8})
        self.assertEqual(self.cmds(), ['C MD2NBA', 'C MD4DST', 'C MD7USR'])
        self.assertEqual(self.f.chain_lbl.cget('text'), 'C MD2NBA → C MD4DST → C MD7USR')
        reason = self.f.links.item('0', 'values')[3]
        self.assertIn('own NET/ROM link up', reason)
        self.assertIn('quality 20', reason)
        self.f.copy()
        self.assertEqual(self.root.clipboard_get(), 'C MD2NBA\nC MD4DST\nC MD7USR')
        self.assertEqual(str(self.f.nrr_btn.cget('state')), 'disabled')    # nrr_hint possible false

    def test_alias_searched_as_typed(self):
        args = self.search('dst', fixture('net_nr_route_ambiguous'))
        self.assertEqual(args['dest'], 'DST')
        self.assertEqual([self.f.nodes.item(i, 'values')[0] for i in self.f.nodes.get_children('')],
                         ['MD5DST', 'MD6DST'])
        self.assertIn('ambiguous', self.f.chain_lbl.cget('text'))
        self.assertEqual(self.cmds(), [])
        self.assertEqual(self.f.chain_text(), '')

    def test_not_found_says_why(self):
        self.search('MD8USR', fixture('net_nr_route_not_found'))
        self.assertIn('not in the table', self.f.chain_lbl.cget('text'))
        self.assertEqual(self.cmds(), [])

    def test_nrr_only_on_its_button(self):
        answer = dict(fixture('net_nr_route_chain'))
        answer['nrr_hint'] = {'node': 'MD4DST', 'possible': True}
        self.search('MD7USR', answer)
        self.assertNotIn('routing.trace', self.client.names())             # a search sends nothing
        self.assertEqual(str(self.f.nrr_btn.cget('state')), 'normal')
        with mock.patch('gui.guiMain.ui_access.core_call_result_try', return_value=(5, '')) as call:
            self.f.nrr_check()
        self.assertEqual(call.call_args[0][1], 'routing.trace')
        self.assertEqual(call.call_args[1], {'dest': 'MD4DST'})
        call.call_args[0][2](True, '', [5, ''])
        self.assertIn('NRR sent to MD4DST', self.f.status.cget('text'))
        # R71: refused at once - the core's reason; no connection - the old line
        with mock.patch('gui.guiMain.ui_access.core_call_result_try', return_value=(0, 'routing.trace: busy')):
            self.f.nrr_check()
        self.assertIn('routing.trace: busy', self.f.status.cget('text'))
        with mock.patch('gui.guiMain.ui_access.core_call_result_try', return_value=(0, 'no connection to the core')):
            self.f.nrr_check()
        self.assertEqual(self.f.status.cget('text'), self.f.s('nm_no_core'))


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

    def chosen(self, f):
        return [f.list.item(i, 'values')[0] for i in f.list.selection()]

    def test_mark_before_the_answer_marks_when_it_comes(self):
        from gui.netmap.frames import FwdFrame
        f = self.frame(FwdFrame)
        f.start()
        f.mark('md3bbs')                                            # DEV-BBS jump: the answer is still on the way
        self.assertEqual(self.chosen(f), [])
        self.client.answer('bbs.fwd_net', frozen(FWD_NET))
        self.assertEqual(self.chosen(f), ['MD3BBS'])
        self.assertEqual(f.schema.selected, 'MD3BBS')
        self.assertEqual(self.client.names().count('bbs.fwd_net'), 1)  # marking asks nothing

    def test_mark_after_the_answer_and_taken_away(self):
        from gui.netmap.frames import FwdFrame
        f = self.frame(FwdFrame)
        f.start()
        self.client.answer('bbs.fwd_net', frozen(FWD_NET))
        f.mark('MD4BBS')
        self.assertEqual((self.chosen(f), f.schema.selected), (['MD4BBS'], 'MD4BBS'))
        f.mark('')
        self.assertEqual((self.chosen(f), f.schema.selected), ([], ''))

    def test_counter_check_unknown_partner_marks_nothing(self):
        from gui.netmap.frames import FwdFrame
        f = self.frame(FwdFrame)
        f.start()
        self.client.answer('bbs.fwd_net', frozen(FWD_NET))
        f.mark('MD4BBS')
        f.mark('MD9XXX')                                            # not in the network: the old mark goes too
        self.assertEqual(self.chosen(f), [])


if __name__ == '__main__':
    unittest.main()
