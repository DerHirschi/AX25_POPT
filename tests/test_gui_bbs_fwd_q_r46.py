"""BBS forward queue window (gui/bbs_gui/guiBBS_fwd_q.py), R46 review of the old windows (PRIO 28; the window stays
open for days in live operation):
- the FWD list and the statistics shared their sort column: after sorting the statistics by 'Mail-RX' every queue
  change re-sorted the FWD list by a column it has not -> TclError in the 1 s tasker, the list unsorted
- the connection history only grew (rows inserted, never removed): now the newest CONN_HIS_MAX_ROWS
- 'Total:' showed the rows added in the last round ('Total: 1' after one new connection)
- sorting the km column raised ValueError (distances are floats)
- the Next-Q / FWD-Q lists of a BBS were rebuilt every second (selection and scrolling jumped)
Calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import unittest
from unittest import mock

from cfg.constant import CLI_TYP_BOX
from cfg.popt_config import POPT_CFG
from bbs_facade_world import FacadeWorld


class FakeMH:
    """ get_conn_hist_seq(start) -> (generation, end, entries from start) """
    def __init__(self):
        self.hist = []

    def add(self, n, dist=12.5):
        for _ in range(n):
            self.hist.append({'typ': CLI_TYP_BOX, 'port_id': 1, 'ch_id': 1, 'from_call': f'MD{len(self.hist) % 9 + 1}ABC',
                              'own_call': 'MD1BBS', 'distance': dist, 'via': [], 'time': None})

    def get_conn_hist_seq(self, start):
        return 1, len(self.hist), self.hist[start:]


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestFwdQueueR46(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        bbs = mock.MagicMock()
        bbs.get_fwdPort_vars.return_value = {}
        bbs.get_bbsQ_vars.return_value = {}
        bbs.get_active_fwd_q_tab.return_value = []
        self.bbs = bbs
        self.world = FacadeWorld(self, bbs)         # Fern-GUI S2 order 6: the window reads through the facade
        self.root_win = mock.MagicMock(main_win=self.root, style=None, ui_client=self.world.client)
        self.root_win.guiIcon.get_conn_typ_icon_16.return_value = {}
        self.root_win.guiIcon.get_fwd_q_icon_16.return_value = {}
        self.mh = FakeMH()
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 0),
                      mock.patch('gui.bbs_gui.guiBBS_fwd_q.BBS_fwd_Q.tasker', lambda _self: None),
                      mock.patch('gui.bbs_gui.guiBBS_fwd_q.BBS_fwd_Q._get_mh', lambda _self: self.mh)):
            patch.start()
            self.addCleanup(patch.stop)
        from gui.bbs_gui.guiBBS_fwd_q import BBS_fwd_Q
        self.win = BBS_fwd_Q(self.root_win)
        self.addCleanup(self.win.destroy)
        self.win.update()

    def test_statistics_sort_does_not_break_the_fwd_list(self):
        win = self.win
        win._stat_tree.insert('', 'end', values=('MD1BBS',) + ('1',) * 19)
        win._sort_entry(win._stat_tree, 'MAILRX')                   # the user sorts the statistics
        win._sort_entry(win._tree, 'from')                          # ... and the FWD list before
        win._sort_entry(win._stat_tree, 'MAILRX')
        row = (('7', 'BID7', 'MD2ABC', 'MD3ABC', 'MD1BBS', 'P', 'Test', '100', 'F', '0'), None)
        win._update_fwdQ_tree(force_update=True)                  # S2: the table loads in the core
        self.world.pump()
        with mock.patch.object(type(win), '_format_tree_data', lambda _self: setattr(_self, '_tree_data', [row])):
            win._update_fwdQ_tree(force_update=True)              # the queue changes: was TclError ('MAILRX')
        self.assertEqual(len(win._tree.get_children()), 1)

    def test_fwd_list_read_filtered_and_not_every_second(self):
        # R46 (KOORDINATION>BBS-71): the DB filters by flag, and the list is read every FWD_Q_POLL_S seconds
        from gui.bbs_gui import guiBBS_fwd_q as fq
        win = self.win
        bbs = self.bbs
        self.world.pump()
        bbs.get_active_fwd_q_tab.reset_mock()
        win._fwd_q_filter_var.set('active')
        with mock.patch.object(fq.time, 'monotonic', return_value=1000.0):
            win._update_fwdQ_tree()
            self.world.pump()
            win._update_fwdQ_tree()                                 # 1 s tasker: not read again at once
            self.world.pump()
        self.assertEqual(bbs.get_active_fwd_q_tab.call_args_list, [mock.call(active_only=True)])
        with mock.patch.object(fq.time, 'monotonic', return_value=1000.0 + fq.FWD_Q_POLL_S):
            win._update_fwdQ_tree()
            self.world.pump()
        self.assertEqual(bbs.get_active_fwd_q_tab.call_count, 2)
        win._fwd_q_filter_var.set(' all')
        with mock.patch.object(fq.time, 'monotonic', return_value=1001.0 + fq.FWD_Q_POLL_S):
            win._update_fwdQ_tree(force_update=True)              # a filter change reads at once
            self.world.pump()
        self.assertEqual(bbs.get_active_fwd_q_tab.call_args, mock.call(active_only=False))

    def test_fwd_list_rows_from_the_facade(self):
        """ S2 order 6: the DB rows come as text from bbs.fwd_queue; deleted (DL) rows stay hidden """
        rows = [(7, 'BID7', 'MD2ABC', 'MD1BBS', 'MD3ABC', 'MD4BBS', 'MD4BBS', 'P', 'Test', 100, 'F', None),
                (8, 'BID8', 'MD2ABC', 'MD1BBS', 'MD3ABC', 'MD4BBS', 'MD4BBS', 'P', 'Gone', 50, 'DL', None)]
        self.bbs.get_active_fwd_q_tab.return_value = rows
        self.win._update_fwdQ_tree(force_update=True)
        self.world.pump()
        self.win._update_fwdQ_tree()
        values = [self.win._tree.item(i, 'values') for i in self.win._tree.get_children()]
        self.assertEqual([v[1] for v in values], ['BID7'])
        self.assertEqual(values[0][2:4], ('MD2ABC@MD1BBS', 'MD3ABC@MD4BBS'))

    def test_ports_partners_and_resets_through_the_facade(self):
        """ S2 order 6: port block and partner counters from bbs.fwd_q_state; the reset buttons are commands """
        from gui.bbs_gui.guiBBS_fwd_q import BBS_fwd_Q
        bbs = mock.MagicMock()
        bbs.get_fwdPort_vars.return_value = {1: {'block_timer': 0, 'block_byte_c': 2048,
                                                 'block_fwd_tasks': ['a', 'b']}}
        bbs.get_bbsQ_vars.return_value = {'MD4BBS': {
            'bbs_fwd_q': {'B1': {'bid': 'B1', 'typ': 'P', 'msg_size': 10, 'bytes_to_send': 5, 'flag': 'F'},
                          'B2': {'bid': 'B2', 'flag': 'S+'}},
            'bbs_fwd_done_c': 3, 'bbs_fwd_next_q': ['B1'], 'bbs_fwd_statistic': {'mail_pn_rx': 4},
            'bbs_fwd_byte_c': 0, 'bbs_fwd_error_c': 2, 'bbs_fwd_timeout': 0}}
        bbs.get_fwdCfg.return_value = {'port_id': 1}
        bbs.get_active_fwd_q_tab.return_value = []
        world = FacadeWorld(self, bbs)
        root_win = mock.MagicMock(main_win=self.root, style=None, ui_client=world.client)
        win = BBS_fwd_Q(root_win)
        self.addCleanup(win.destroy)
        win.update()
        self.assertEqual(list(win._port_vars), [1])
        self.assertEqual(list(win._bbs_vars), ['MD4BBS'])
        win._update_port_tab()
        self.assertEqual(win._port_vars[1]['block_fwd_tasks_var'].get(), 'Block Tasks: 2')
        gui_vars = win._bbs_vars['MD4BBS']
        self.assertEqual((gui_vars['bbs_q_var'].get(), gui_vars['bbs_q_done_var'].get(),
                          gui_vars['bbs_error_c_var'].get(), gui_vars['mail_pn_rx_var'].get()),
                         ('FWD-Q: 1', 'FWD-Q Done: 4', 'Errors: 2', 'Private RX: 4'))
        win._do_timeout_reset()
        win._do_block_reset()
        with mock.patch('gui.bbs_gui.guiBBS_fwd_q.messagebox.askokcancel', return_value=True):
            win._reset_fwd_statistic()
        world.pump()
        bbs.reset_bbs_timeout_fnc.assert_called_once_with('MD4BBS')
        bbs.reset_port_block_fnc.assert_called_once_with(1)
        bbs.reset_bbs_statistic.assert_called_once_with()

    def test_delete_goes_to_the_core(self):
        self.win._selected_fwdid = ['BID7-MD4BBS']
        self.win._selected_bbs = ['MD4BBS']
        self.win._del_fwd_id()
        self.world.pump()
        self.bbs.del_fwd_q_by_FWD_ID.assert_called_once_with(['BID7-MD4BBS'])
        self.bbs.del_bbs_fwdQ.assert_called_once_with('MD4BBS')

    def test_connection_history_keeps_the_newest_rows(self):
        from gui.bbs_gui import guiBBS_fwd_q as fq
        with mock.patch.object(fq, 'CONN_HIS_MAX_ROWS', 30):
            self.mh.add(25)
            self.win._update_conn_his()
            self.mh.add(25)
            self.win._update_conn_his()
            rows = self.win._conn_his_tab.get_children()
            self.assertEqual(len(rows), 30)
            self.assertEqual(self.win._conn_hist_label_var.get(), 'Total: 30')
            self.mh.add(1)
            self.win._update_conn_his()
            self.assertEqual(self.win._conn_hist_label_var.get(), 'Total: 30')    # was 'Total: 1'
            self.win._on_filter_select()                                            # rebuilt: the cap holds
            self.assertEqual(len(self.win._conn_his_tab.get_children()), 30)

    def _offer_conn_hist(self):
        """ a stand-in for DEV-Statistik's mh.conn_hist (ax25/ax25_util/mh_ui_port.py, not merged here; the real
            one comes with R54): same name, role, arguments and answer {gen, seq, entries, more, store}, entries
            pack()ed, at most 500 per read. The duration goes out in seconds (pack() takes no timedelta) """
        import datetime
        from core.ui_port import queries
        from core.ui_port.streams import pack
        self.assertNotIn('mh.conn_hist', queries.QUERIES)       # the real one would make this stand-in wrong

        def conn_hist(core, since):
            """ test stand-in of mh.conn_hist """
            gen, nxt, entries = core.get_mh().get_conn_hist_seq(since)
            more = len(entries) > 500
            if more:
                nxt -= len(entries) - 500
                entries = entries[:500]
            out = []
            for ent in entries:
                ent = dict(ent)
                if isinstance(ent.get('duration'), datetime.timedelta):
                    ent['duration'] = ent['duration'].total_seconds()
                out.append(pack(ent))
            return {'gen': gen, 'seq': nxt, 'entries': out, 'more': more, 'store': {}}
        queries.query('mh.conn_hist', role='operator', local_only=True, args={'since': (int, 0)})(conn_hist)
        self.addCleanup(queries.QUERIES.pop, 'mh.conn_hist', None)
        self.world.core.get_mh = lambda: self.mh
        self.win._get_mh = mock.Mock(side_effect=AssertionError('the window read the MH list itself'))

    def test_connection_history_through_mh_conn_hist(self):
        """ Fern-GUI S2 order 6: the history comes from the facade query in pages; BOX / FWD only (the window
            filters), a new gen (reset) clears the table, times and durations as before """
        import datetime
        from cfg.constant import CLI_TYP_TASK_FWD
        self._offer_conn_hist()
        self.mh.add(1100)
        self.mh.hist[0].update(typ='SYSOP')
        self.mh.hist[1].update(typ=CLI_TYP_TASK_FWD, disco=True, duration=datetime.timedelta(seconds=3725),
                               time=datetime.datetime(2026, 12, 24, 17, 30, 5))
        self.win._update_conn_his()
        tab = self.win._conn_his_tab
        self.assertEqual(len(tab.get_children()), 1099)          # three pages in one update, SYSOP left out
        self.assertEqual(self.win._old_conn_hist_len, 1100)
        fwd = tab.get_children()[-1]                              # newest on top: the oldest kept row is last
        self.assertEqual(tab.set(fwd, 'typ'), CLI_TYP_TASK_FWD)
        self.assertIn('01:02:05', tab.item(fwd, 'values'))
        self.assertTrue(any('17:30' in str(v) for v in tab.item(fwd, 'values')))
        self.mh.add(2)
        self.win._update_conn_his()
        self.assertEqual(len(tab.get_children()), 1101)
        self.mh.hist = self.mh.hist[-3:]
        self.mh.get_conn_hist_seq = lambda start: (2, len(self.mh.hist), self.mh.hist[start:])
        self.win._update_conn_his()                               # reset: table cleared, read again from 0
        self.assertEqual((len(tab.get_children()), self.win._old_conn_hist_len), (3, 3))

    def test_distance_column_sorts(self):
        self.mh.add(1, dist=120.5)
        self.mh.add(1, dist=7.5)
        self.mh.add(1, dist=33.0)
        self.win._update_conn_his()
        self.win._rev_conn_his = False
        self.win._sort_conn_his('dist')                             # was ValueError: int('120.5')
        tab = self.win._conn_his_tab
        self.assertEqual([float(tab.set(k, 'dist')) for k in tab.get_children()], [7.5, 33.0, 120.5])


    def test_bbs_lists_rebuilt_only_on_change_selection_stays(self):
        from tkinter import ttk
        tree = ttk.Treeview(self.win, columns=('a', 'b'))
        rows = [('1', 'MD1ABC'), ('2', 'MD2ABC')]
        self.assertTrue(self.win._fill_if_changed(tree, rows))
        first = tree.get_children()
        tree.selection_set(first[1])
        self.assertFalse(self.win._fill_if_changed(tree, list(rows)))     # every second: same rows, untouched
        self.assertEqual(tree.get_children(), first)
        self.assertTrue(self.win._fill_if_changed(tree, rows + [('3', 'MD3ABC')]))
        self.assertEqual([tree.item(i, 'values')[1] for i in tree.selection()], ['MD2ABC'])

if __name__ == '__main__':
    unittest.main()
