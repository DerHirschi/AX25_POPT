"""PRIO 101 a (KOORDINATION 26.12., review REVIEW_PACMAN_PRIO101 F1-F10): the Pacman tab draws the core's live
edges (net.live_edges over query_async) and the running path of the channel (snapshot channels), learns nothing
itself and sends nothing (F3: mh.netplan_add, F4: gui_pacman written by two GUIs). Needs a display; calls MD<n>xxx."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from tkinter import ttk
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from log_assert import assert_no_logs

OWN = 'MD1OWN'


def edge(a, b, port=1, kind='digi', last=10.0, proven=True):
    return [a, b, port, kind, 1.0, last, 1, proven]


class World:
    """ the core side of the tab: the edge list with its version, the channels, query_async with tickets """

    def __init__(self):
        self.edges, self.version = [], 1
        self.rows = {}
        self.asked, self.cancelled, self.calls = [], [], []
        self.answer_ok = True

    def query_async(self, _owner, name, done, **_args):
        self.asked.append((name, done))
        return len(self.asked)

    def deliver(self):
        asked, self.asked = self.asked, []
        for _name, done in asked:
            value = MappingProxyType({'edges': tuple(tuple(e) for e in self.edges), 'total': len(self.edges)})
            done(self.answer_ok, '' if self.answer_ok else 'refused', value if self.answer_ok else None)

    def channel(self, _owner, ch_id):
        return self.rows.get(ch_id)

    def set_path(self, ch_id, path, port=1):
        self.rows[ch_id] = MappingProxyType({'ch_id': ch_id, 'my_call': OWN, 'port_id': port, 'path': tuple(
            MappingProxyType({'call': c, 'kind': 'digi', 'proven': True, 'since': 1.0}) for c in path)})


class _Tab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from gui.plots import guiLiveConnPath as lcp
        self.lcp = lcp
        self.w = w = World()
        mirror = SimpleNamespace(get_stat_CFG_keys=lambda: [OWN])
        for p in (mock.patch.object(lcp, 'mirror_of', return_value=mirror),
                  mock.patch.object(lcp, 'core_query_async', side_effect=w.query_async),
                  mock.patch.object(lcp, 'core_query_cancel', side_effect=lambda _o, t: w.cancelled.append(t)),
                  mock.patch.object(lcp, 'snapshot_version', side_effect=lambda _o, _n: w.version),
                  mock.patch.object(lcp, 'channel_snap', side_effect=w.channel),
                  mock.patch('gui.guiMain.ui_access.core_call_then', side_effect=lambda *a, **k: w.calls.append(a)),
                  mock.patch('gui.guiMain.ui_access.core_call', side_effect=lambda *a, **k: w.calls.append(a))):
            p.start()
            self.addCleanup(p.stop)
        self.gui = SimpleNamespace(channel_index=1)
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.tab = lcp.LiveConnPath(self.gui, nb)
        nb.add(self.tab, text='x')
        p = mock.patch.object(self.tab, '_visible', return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def draw(self, ch_id=1):
        """ what the tab draws now: the answer of the core delivered, the redraw run """
        self.tab._update_graph(ch_id)
        self.w.deliver()
        self.tab._redraw()
        return {frozenset((a, b)): s for a, b, s in self.tab._g.edges(data='style')}

    def labels(self):
        return {t.get_text(): t.get_bbox_patch().get_facecolor() for t in self.tab._plot1.texts
                if t.get_bbox_patch() is not None}


class TestView(_Tab):
    def test_start_shows_the_running_path(self):
        """ F2/F6: right after the start the channel's path from the core, its start the own call """
        self.w.edges = [edge(OWN, 'MD9DIG'), edge('MD9DIG', 'MD2DST', kind='dest', last=11)]
        self.w.set_path(1, ['MD9DIG', 'MD2DST'])
        drawn = self.draw()
        self.assertEqual(drawn, {frozenset((OWN, 'MD9DIG')): 'red', frozenset(('MD9DIG', 'MD2DST')): 'red'})
        self.assertNotIn('HOME', self.tab._g)
        labels = self.labels()
        self.assertEqual(labels['MD2DST'][:3], (247 / 255, 5 / 255, 5 / 255))     # the last hop red
        self.assertEqual(labels[OWN][:3], (0.0, 0.0, 0.0))

    def test_delete_keeps_the_running_path(self):
        """ F1: 'delete' during a connection hid the path and the next hop learnt HOME -> hop """
        self.w.edges = [edge(OWN, 'MD9DIG'), edge('MD9DIG', 'MD2DST', last=11), edge(OWN, 'MD5OLD', last=5)]
        self.w.set_path(1, ['MD9DIG', 'MD2DST'])
        self.assertIn(frozenset((OWN, 'MD5OLD')), self.draw())
        with mock.patch.object(self.lcp.time, 'time', return_value=50.0):
            self.tab._reset_btn()
        drawn = self.draw()
        self.assertEqual(drawn, {frozenset((OWN, 'MD9DIG')): 'red', frozenset(('MD9DIG', 'MD2DST')): 'red'})
        self.w.edges.append(edge('MD2DST', 'MD3NEW', last=60, proven=False))
        self.w.version += 1
        self.tab.add_LivePath_plot_task(('MD3NEW', 1, 1, []))
        self.assertEqual(self.draw()[frozenset(('MD2DST', 'MD3NEW'))], 'unsure')     # F7: dashed

    def test_unsure_edges_drawn_dashed(self):
        """ F7: a digi and an onward connect looked the same """
        self.w.edges = [edge(OWN, 'MD9DIG'), edge('MD9DIG', 'MD3NOD', kind='node_ax25', last=11, proven=False)]
        styles = []
        real = self.lcp.nx.draw_networkx_edges
        with mock.patch.object(self.lcp.nx, 'draw_networkx_edges',
                               side_effect=lambda *a, **k: styles.append((k['style'], sorted(map(sorted,
                                                                         k['edgelist'])))) or real(*a, **k)):
            self.draw()
        self.assertIn(('dashed', [['MD3NOD', 'MD9DIG']]), styles)
        self.assertIn(('solid', [[OWN, 'MD9DIG']]), styles)

    def test_at_most_40_nodes_with_the_count(self):
        self.w.edges = [edge(OWN, f'MD{n % 9 + 1}S{n:02d}', last=n) for n in range(60)]
        self.draw()
        self.assertEqual(len(self.tab._g), 40)
        self.assertIn('40 / 61', [t.get_text() for t in self.tab._plot1.texts])

    def test_channel_in_the_key(self):
        """ F10: channel 2 with the same graph and seed as channel 1 is drawn all the same """
        self.w.edges = [edge(OWN, 'MD9DIG')]
        self.draw(1)
        self.tab._store._seeds[2] = self.tab._store.seed(1)
        with mock.patch.object(self.tab, '_draw') as draw:
            self.tab._update_graph(2)
        draw.assert_called_once()

    def test_button_text_per_language(self):
        """ F8: 'Refresh' was English in every language """
        from fnc.str_fnc import get_strTab
        lang = POPT_CFG.get_guiCFG_language()
        self.addCleanup(POPT_CFG.set_guiCFG_language, lang)
        POPT_CFG.set_guiCFG_language(0)
        tab = self.lcp.LiveConnPath(self.gui, self.root)
        texts = [b.cget('text') for f in tab.winfo_children() for b in f.winfo_children() if isinstance(b, ttk.Button)]
        self.assertEqual(texts, ['Neu anordnen', 'Löschen'])
        for n in range(11):
            self.assertNotIn(get_strTab('pacman_relayout', n, warning=False), ('', 'pacman_relayout', 'Refresh'))


class TestNothingLearntOrSent(_Tab):
    def test_events_send_nothing(self):
        """ F3/F4: no mh.netplan_add, no gui_pacman any more: the core learnt the event itself (D4) """
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            for n in range(30):
                self.tab.add_LivePath_plot_task((f'MD{n % 9 + 1}X{n:02d}', 1, 1, ['MD9DIG']))
                self.tab.resetHome_LivePath_plot_task(1)
            self.draw()
        self.assertEqual(self.w.calls, [])
        self.assertIsNone(self.tab.path_config())

    def test_save_all_writes_no_gui_pacman(self):
        from gui.guiMain import guiMain as gm
        with mock.patch.object(gm, 'gui_cfg_set') as gset:
            gm.PoPT_GUI_Main._save_pacman(SimpleNamespace(Pacman=self.tab))
        gset.assert_not_called()


class TestEdgesAsync(_Tab):
    def test_asked_once_per_version(self):
        self.draw()
        self.tab._update_graph(1)
        self.assertEqual(self.w.asked, [])               # same version: not asked again
        self.w.version += 1
        self.tab._update_graph(1)
        self.assertEqual(len(self.w.asked), 1)
        self.tab._update_graph(1)                        # one ticket at a time
        self.assertEqual(len(self.w.asked), 1)

    def test_answer_draws(self):
        self.w.edges = [edge(OWN, 'MD9DIG')]
        self.tab._update_graph(1)
        self.assertEqual(len(self.tab._g), 0)            # nothing waits in the Tk thread
        self.w.deliver()
        self.assertIsNotNone(self.tab._redraw_job)
        self.tab._redraw()
        self.assertEqual(set(self.tab._g), {OWN, 'MD9DIG'})

    def test_event_reads_again(self):
        """ a live path event: read again even if the version event comes later """
        self.draw()
        self.tab.add_LivePath_plot_task(('MD9DIG', 1, 1, []))
        self.tab._redraw()
        self.assertEqual(len(self.w.asked), 1)

    def test_refused_logged_not_asked_again(self):
        self.w.answer_ok = False
        with self.assertLogs('PoPT', level='WARNING') as logs:
            self.draw()
        self.assertIn('live edges not read', logs.output[0])
        self.tab._update_graph(1)
        self.assertEqual(self.w.asked, [])

    def test_destroy_cancels_the_ticket(self):
        self.tab._update_graph(1)
        self.tab.destroy()
        self.assertEqual(self.w.cancelled, [1])

    def test_without_query_async_the_snapshot(self):
        """ a client without query_async (ticket 0): the snapshot read the old way """
        self.lcp.core_query_async.side_effect = lambda *a, **k: 0
        with mock.patch.object(self.lcp, 'snapshot', return_value={'edges': [edge(OWN, 'MD9DIG')]}):
            self.tab._update_graph(1)
        self.tab._redraw()
        self.assertEqual(set(self.tab._g), {OWN, 'MD9DIG'})


class TestFit(_Tab):
    # the side frame as narrow as its tracer tab lets it be (2 x minsize 150) and as low as side_pane_guard keeps it
    SIZES = ((300, 110), (360, 220))

    def test_buttons_fit_the_side_frame_in_every_language(self):
        """ no scroll: the button row fits a narrow, low side frame in every GUI language """
        from gui.gui_classes import guiCL_fit as F
        lang = POPT_CFG.get_guiCFG_language()
        self.addCleanup(POPT_CFG.set_guiCFG_language, lang)
        for n in range(11):
            POPT_CFG.set_guiCFG_language(n)
            top = tk.Toplevel(self.root)
            self.lcp.LiveConnPath(self.gui, top)
            rows = F.fit_report(top, sizes=self.SIZES)
            self.assertEqual(rows, [], f'language {n}')
            top.destroy()


if __name__ == '__main__':
    unittest.main()
