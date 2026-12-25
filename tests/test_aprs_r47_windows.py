"""R47 (GUI>KOORDINATION-243, A1-A6): APRS message window and APRS monitor under xvfb, with fakes and
invented calls. Nothing is sent: only the GUI side is checked.
A1 the open conversation is not rebuilt every second (selection, place, Tcl commands stay)
A2 the opening fill keeps every station row (own queue, not the bounded live queue)
A3 a hidden monitor does not warn every minute about the full queue
A4 IGate/Digi trees: 'Direction' sorts by direction, one state per tree, numbers and dates as such
A5 after a port change queued rows of the old port do not come back
A6 the analysis text is not rewritten while unchanged or marked; a failing build leaves no window
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import gc
import tkinter as tk
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

from log_assert import assert_no_logs
from test_aprs_mon_window import _AIS, _Chat, _Map, pk
from test_aprs_msg_window import FakeAIS, _m


class TestMessageWindowRefresh(unittest.TestCase):
    """ A1 """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.geometry('1280x720')
        self.ais = FakeAIS()
        # Fern-GUI S2 order 5: the window reaches the fake core over the facade (tests/aprs_ui_client.py)
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        self.client = AprsUiClient(aprs_core(self.ais))
        self.win_root = aprs_gui(self.client, main_win=self.root, style=None, style_name='default')
        self.mgr = self.win_root.toplevel_manager
        patch = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_stat_CFG_keys',
                           return_value=['MD9OWN', 'MD9DIG'])
        patch.start()
        self.addCleanup(patch.stop)
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        self.win = APRSMessageWindow(self.win_root)
        self.win._conv_tree.selection_set('MD9OWN|MD1AAA')
        self.root.update()

    def tearDown(self):
        if hasattr(self, 'root'):
            self.win._destroy_win()
            self.root.destroy()

    def commands(self):
        return len(self.root.tk.call('info', 'commands'))

    def test_spooler_tick_keeps_marking_and_commands(self):
        txt = self.win._text
        txt.tag_add('sel', '1.0', '1.4')
        before = self.commands()
        for _ in range(5):
            self.win.update_spooler_tree()           # the GUI tasker calls this once a second
        self.root.update()
        self.assertTrue(txt.tag_ranges('sel'), 'marking lost: thread was rebuilt')
        self.assertEqual(self.commands(), before)

    def test_new_message_is_shown_and_click_selects(self):
        self.ais.pool['message'].append(_m('MD1AAA', 'MD9OWN', 'noch eine', 1020, port_id='1'))
        self.win.update_spooler_tree()
        self.root.update()
        self.assertIn('noch eine', self.win._text.get('1.0', 'end'))
        before = self.commands()
        self.ais.pool['message'].append(_m('MD1AAA', 'MD9OWN', 'und noch', 1030, port_id='1'))
        self.win.update_spooler_tree()
        self.assertEqual(self.commands(), before)    # no Tcl command per bubble
        txt = self.win._text
        txt.see('b0.first')
        self.root.update()
        x, y, _w, _h = txt.bbox(txt.tag_ranges('b0')[0])
        self.win._on_text_click(SimpleNamespace(x=x + 1, y=y + 1))
        self.assertEqual(self.win._sel_bubble, 0)
        self.assertTrue(txt.tag_ranges('sel_bubble'))
        self.ais.pool['message'].append(_m('MD1AAA', 'MD9OWN', 'dritte', 1040, port_id='1'))
        self.win.update_spooler_tree()
        self.assertTrue(txt.tag_ranges('sel_bubble'))  # chosen bubble stays marked after a rebuild


class TestTreeSort(unittest.TestCase):
    """ A4 """

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_sort_key(self):
        from gui.aprs.guiAPRS_Monitor.tree_sort import sort_key
        self.assertLess(sort_key('2'), sort_key('10'))
        self.assertLess(sort_key('31.12.25 23:59:59'), sort_key('01.01.26 00:00:00'))
        self.assertLess(sort_key('md1abc'), sort_key('MD2ABC'))
        self.assertLess(sort_key('zzz'), sort_key(''))

    def _digi_tab(self):
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon_DIGI_Tab import APRSmonDIGIMonTree
        mon_root = SimpleNamespace(port_filter_var=tk.StringVar(self.root, value=''))
        tab = APRSmonDIGIMonTree(self.root, mon_root)
        tree = tab.digi_tree
        rows = [('MD1AAA', '10', '1', 'RF>RF', '', '02.01.26 10:00:00', 'a'),
                ('MD2BBB', '2', '3', 'IS>RF', '', '01.01.26 12:00:00', 'b'),
                ('MD3CCC', '1', '2', 'RF>IS', '', '31.12.25 09:00:00', 'c')]
        for row in rows:
            tree.insert('', 'end', values=row)
        return tree

    @staticmethod
    def column(tree, col):
        return [tree.set(iid, col) for iid in tree.get_children()]

    @staticmethod
    def click(tree, col):
        tree.tk.call(tree.heading(col, 'command'))

    def test_heading_sorts_its_own_column(self):
        tree = self._digi_tab()
        self.click(tree, 'dir')
        self.assertEqual(self.column(tree, 'dir'), ['IS>RF', 'RF>IS', 'RF>RF'])
        self.click(tree, 'port')                                     # new column: ascending, as numbers
        self.assertEqual(self.column(tree, 'port'), ['1', '2', '10'])
        self.click(tree, 'port')
        self.assertEqual(self.column(tree, 'port'), ['10', '2', '1'])
        self.click(tree, 'rx_time')                                  # date, not text
        self.assertEqual(self.column(tree, 'node_id'), ['MD3CCC', 'MD2BBB', 'MD1AAA'])

    def test_igate_trees_too(self):
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon_ownIGate_Mon import APRSmonIGateMonTree
        mon_root = SimpleNamespace(port_filter_var=tk.StringVar(self.root, value=''))
        tab = APRSmonIGateMonTree(self.root, mon_root)
        tree = tab.own_igate_tree
        for row in (('MD1AAA', '1', '', 'RF>IS', 'MD1DIG', '', ''), ('MD2BBB', '2', '', 'IS>RF', 'MD9DIG', '', '')):
            tree.insert('', 'end', values=row)
        self.click(tree, 'dir')
        self.assertEqual(self.column(tree, 'dir'), ['IS>RF', 'RF>IS'])


class _MonCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        patches = [mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.SafeTkinterMapView', _Map),
                   mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.APRSChatFrame', _Chat),
                   mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.load_filter_cfg', return_value={}),
                   mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.save_filter_cfg')]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.ais = _AIS()
        # Fern-GUI S2 order 5: the monitor reaches this APRS object only over the facade (aprs_ui_client.py)
        from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
        self.client = AprsUiClient(aprs_core(self.ais), slow_jobs=True)     # R58: aprs.mon_text is slow
        self.gc_wins = []
        self.root_win = aprs_gui(self.client, main_win=self.root, text_size=10,
                                 guiIcon=SimpleNamespace(get_aprs_icon_tab_16=lambda: {},
                                                         get_aprs_icon_tab_24=lambda: {}),
                                 add_win_gc=self.gc_wins.append, add_thread_gc=lambda t: None)
        self.manager = self.root_win.toplevel_manager
        self.mon = None

    def make_mon(self):
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        self.mon = AISmonitor(self.root_win)
        self.drain()
        return self.mon

    def tearDown(self):
        if getattr(self, 'mon', None) is not None:
            self.mon.destroy_win()
            tk.Toplevel.destroy(self.mon)
            self.mon = None
        if hasattr(self, 'root'):
            self.root.destroy()
        gc.collect()

    def drain(self):
        for _ in range(200):
            more = self.mon.tasker()
            self.client.deliver(self.root_win)              # R58: the answers of aprs.mon_text
            if (not more or not (self.mon._tasker_q or self.mon._tasker_q_prio
                                 or getattr(self.mon, '_tasker_q_init', None))) and not self.client.slow_results:
                break
        self.root.update()


class TestMonitorQueues(_MonCase):
    def test_opening_fill_keeps_station_rows(self):
        """ A2: the live queue is small here; the RX buffer used to push the stations out of it """
        with mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.APRS_MAX_TREE_ITEMS', 5):
            mon = self.make_mon()
        self.assertEqual(sorted(mon._tables['nodes'].column_values('node_id')), ['MD3ABC', 'MD4POS'])

    def test_hidden_window_warns_not(self):
        """ A3 """
        mon = self.make_mon()
        mon._tasker_q_prio = deque(maxlen=3)
        mon._on_close()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            for n in range(10):
                mon.pack_to_mon(pk(f'MD{n % 9 + 1}HID'))
                mon._tasker_q_drop_log_time = 0.0                    # 'a minute later'
        with self.assertLogs('PoPT', level='INFO') as logs:
            mon.lift()
        self.assertTrue(any('7' in line for line in logs.output), logs.output)
        self.assertEqual(mon._tasker_q_dropped, 0)

    def test_port_change_drops_queued_rows_of_old_port(self):
        """ A5 """
        mon = self.make_mon()
        bar = mon._filter_bar
        bar.port_var.set('1')
        bar.apply()
        self.drain()
        mon._igate_mon_cl.igate_tree_update(pk('MD1OLD', port='1'))
        mon._digi_mon_cl.digi_tree_update(pk('MD2OLD', port='1'))
        self.assertTrue(mon._tasker_q_prio)
        bar.port_var.set('2')
        bar.apply()
        self.drain()
        self.assertEqual(mon._igate_mon_cl.own_igate_tree.get_children(), ())
        self.assertEqual(mon._digi_mon_cl.digi_tree.get_children(), ())


class TestMonitorAnalysisAndBuild(_MonCase):
    def test_analysis_text_kept_while_unchanged_or_marked(self):
        """ A6 """
        from gui.aprs.guiAPRS_Monitor.mon_stats_tab import MonStatsFrame
        frame = MonStatsFrame(self.root, get_stats=lambda: None)
        frame.pack()
        lines = [[[('Pakete 1', None)]]]
        with mock.patch('gui.aprs.guiAPRS_Monitor.mon_stats_tab.stats_model.analysis_lines',
                        side_effect=lambda *_a: lines[0]):
            frame.refresh()
            txt = frame.text
            txt.tag_add('mine', '1.0', '1.3')
            frame.refresh()                                          # same lines: not rewritten
            self.assertTrue(txt.tag_ranges('mine'))
            txt.tag_add('sel', '1.0', '1.3')
            lines[0] = [[('Pakete 2', None)]]
            frame.refresh()                                          # marked: kept for copying
            self.assertIn('Pakete 1', txt.get('1.0', 'end'))
            txt.tag_remove('sel', '1.0', 'end')
            frame.refresh()
            self.assertIn('Pakete 2', txt.get('1.0', 'end'))

    def test_failing_build_leaves_no_window(self):
        """ A6 """
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        with mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.MonStatsFrame', side_effect=RuntimeError('boom')), \
                assert_no_logs(self, 'PoPT', level='ERROR'):
            with self.assertRaises(RuntimeError):
                AISmonitor(self.root_win)
        self.root.update()
        left = [w for w in self.root.winfo_children() if isinstance(w, AISmonitor)]
        self.assertEqual(left, [])
        self.assertIsNone(self.manager.aprs_mon_win)


class TestDeadModuleGone(unittest.TestCase):
    def test_old_pn_window_removed(self):
        import importlib.util
        self.assertIsNone(importlib.util.find_spec('gui.aprs.guiAPRS_SMS.guiAPRS_pn_msg'))


if __name__ == '__main__':
    unittest.main()
