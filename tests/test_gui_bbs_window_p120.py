"""
PRIO 120 cut 1 (sketch SKIZZE_PRIO120_BBS_FENSTER, KOORDINATION>BBS-588): the BBS window - the model (rows of the
diagnose tables, the event buffer) without Tk, the window with Tk and a stand-in facade (core_query_async answers at
once): only the tab in front asks, one query a tab at a time, the answers fill the tables, delete asks first and
says the result, a failure goes into the status line, the window registers and leaves the manager. Every point
with its counter test. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_window import model as bm
from tests.bbs_fwdq_fake import FwdQFake, icons

EN = lambda key: get_strTab(key, 1)     # noqa: E731
DE = lambda key: get_strTab(key, 0)     # noqa: E731


def ev(seq, kind='fwd', sev='info', partner='MD2BBS', text='ok'):
    return {'seq': seq, 'ts': 1_800_000_000 + seq, 'kind': kind, 'partner': partner, 'bid': '', 'text': text,
            'severity': sev, 'detail': {}}


class Model(unittest.TestCase):
    def test_event_row_level_word_and_colour(self):
        iid, values, tags = bm.event_row(ev(7, 'error', 'error', text='timeout'), EN)
        self.assertEqual((iid, values[1], values[2], values[3], values[4], tags),
                         ('e7', 'Error', 'MD2BBS', 'timeout', 'error', ('down',)))
        self.assertEqual(bm.event_row(ev(8), EN)[2], ())                        # info: no colour
        self.assertEqual(bm.event_row(ev(9, 'md9odd', 'md9odd'), EN)[1][1], 'md9odd')     # unknown: as it is

    def test_buffer_polls_by_seq_and_keeps_the_newest(self):
        buf = bm.EventBuffer(kept=3)
        self.assertTrue(buf.add({'events': [ev(1), ev(2)], 'last_seq': 2}))
        self.assertFalse(buf.add({'events': [ev(2)], 'last_seq': 2}))          # counter: nothing twice
        buf.add({'events': [ev(3), ev(4), ev(5)], 'last_seq': 5})
        self.assertEqual([e['seq'] for e in buf.events], [3, 4, 5])
        self.assertEqual(buf.last_seq, 5)
        buf.clear()
        self.assertEqual((buf.events, buf.last_seq), ([], 5))                   # clear hides, polling goes on
        self.assertFalse(buf.add(None))
        self.assertIsNone(buf.by_iid('e3'))

    def test_hold_reason_in_the_language_else_the_core_words(self):
        row = {'ts': 1, 'bid': '1_MD2BBS', 'action': 'hold', 'reason_key': 'rule', 'reason_arg': '3',
               'reason_text': 'held: rule 3', 'by_call': '', 'via': 'MD3BBS'}
        _iid, values, _t = bm.hold_row(row, 0, DE)
        self.assertEqual((values[2], values[3]), ('gehalten', 'Regel 3'))
        self.assertEqual(bm.hold_reason(dict(row, reason_key='md9new'), DE), 'held: rule 3')     # counter
        self.assertEqual(bm.hold_row(dict(row, action='md9act'), 0, DE)[1][2], 'md9act')

    def test_pages_rx_counters_ports(self):
        self.assertEqual(bm.page_text({'rows': [{}] * 3, 'offset': 100}, EN), 'Entries 101–103')
        self.assertEqual(bm.page_text({'rows': []}, EN), '')
        iid, values, _t = bm.rx_row({'name': 'a.mail', 'size': 2048, 'partner': 'MD2BBS', 'bid': 'X', 'reason': 'r'})
        self.assertEqual((iid, values[4]), ('a.mail', '2.0 KiB'))
        self.assertEqual(bm.rx_text({'text': 'abc', 'cut': True}, EN), 'abc\n… (cut)')
        self.assertEqual(bm.rx_text({'text': 'abc', 'cut': False}, EN), 'abc')
        stats = {'drop_dup': 2, 'rx_P': 5, 'rx_B': 1, 'md9': 3, 'drop_x': True}
        self.assertEqual([r[1][0] for r in bm.counter_rows(stats)], ['rx_B', 'rx_P', 'drop_dup'])
        self.assertEqual(bm.counter_sum(stats, EN), 'taken 6, dropped 2')
        rows = bm.port_rows({'ports': {1: {'block_timer': 200, 'block_byte_c': 9, 'block_tasks': 1},
                                       2: {'block_timer': 50}}}, EN, now=100)
        self.assertEqual([(r[1][0], r[2]) for r in rows], [('1', ('wait',)), ('2', ())])
        self.assertEqual(rows[1][1][1], 'free')

    def test_every_text_in_11_languages(self):
        from cfg.string_tab_bbs_window import STR_TABLE_BBS_WINDOW
        for key, row in STR_TABLE_BBS_WINDOW.items():
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
        for kind in bm.KINDS:
            self.assertIn(f'bw_ev_k_{kind}', STR_TABLE_BBS_WINDOW)
        for act in bm.HOLD_ACTIONS:
            self.assertIn(f'bw_act_{act}', STR_TABLE_BBS_WINDOW)


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class Window(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.asked = []
        self.answers = {'bbs.events': {'events': [ev(1), ev(2, 'error', 'error', text='timeout')], 'last_seq': 2},
                        'bbs.hold_log': {'rows': [{'ts': 1, 'bid': '1_MD2BBS', 'action': 'release'}], 'offset': 0,
                                         'next': 100},
                        'bbs.rx_errors': [{'name': 'a.mail', 'size': 10}],
                        'bbs.rx_error_read': {'name': 'a.mail', 'text': 'Hello', 'cut': False},
                        'bbs.passive_stats': {'rx_P': 4}}
        self.hold = False

        def query_async(_owner, name, done, /, **args):
            self.asked.append((name, args))
            if self.hold:
                return 7
            value = self.answers.get(name)
            done(value is not None, '' if value is not None else 'refused', value)
            return 7

        def snapshot(_owner, name):
            return {'bbs.state': {'on': True, 'bbs_call': 'MD1BBS', 'partners': [], 'events': []},
                    'bbs.fwd_q_state': {'ports': {1: {'block_timer': 0}}, 'partners': {}}}.get(name)
        from gui.guiMain import ui_access
        for patch in (mock.patch.object(ui_access, 'core_query_async', query_async),
                      mock.patch.object(ui_access, 'snapshot', snapshot),
                      mock.patch.object(ui_access, 'core_query_cancel', lambda *_a: None),
                      mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1)):
            patch.start()
            self.addCleanup(patch.stop)
        self.manager = SimpleNamespace(bbs_win=None, opened=[], open_msg_center=lambda f: self.manager.opened.append(f))
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager, style=None,
                                        guiIcon=icons())
        self.fwdq = FwdQFake(n_partners=3, ports=(1,), n_queue=4).start(self)
        from gui.bbs_gui.bbs_window.window import BBSWindow
        self.win = BBSWindow(self.root_win)
        self.addCleanup(lambda: self.win.destroy_win() if self.win.winfo_exists() else None)
        self.tk_root.update_idletasks()

    def names(self):
        return [n for n, _a in self.asked]

    def test_registers_and_overview_first_asks_nothing_else(self):
        self.assertIs(self.manager.bbs_win, self.win)
        self.assertEqual(self.win.visible_tab(), ('operation', 'overview'))
        self.assertEqual(self.names(), [])                                       # the overview is the snapshot
        self.win.destroy_win()
        self.assertIsNone(self.manager.bbs_win)

    def test_only_the_tab_in_front_asks(self):
        self.win.show('diag', 'events')
        self.assertEqual(self.names(), ['bbs.events'])
        self.assertEqual(len(self.win._ev_table.tree.get_children()), 2)
        self.assertEqual(self.win._ev_table.tree.get_children()[0], 'e2')     # newest on top
        self.win.show('diag', 'hold')
        self.assertEqual(self.names()[-1], 'bbs.hold_log')
        self.assertNotIn('bbs.rx_errors', self.names())                          # counter: not asked unseen
        self.win.show('diag', 'rx')
        self.win.show('diag', 'counters')
        self.assertEqual(self.names()[-2:], ['bbs.rx_errors', 'bbs.passive_stats'])
        self.assertEqual(len(self.win._port_table.tree.get_children()), 1)

    def test_events_poll_by_seq_and_a_filter_starts_anew(self):
        self.win.show('diag', 'events')
        self.win.refresh()
        self.assertEqual(self.asked[-1][1]['since_seq'], 2)
        self.win._ev_sev.current(3)                                              # error
        self.win._ask_events()
        self.assertEqual((self.asked[-1][1]['since_seq'], self.asked[-1][1]['severity']), (0, 'error'))
        self.win._ev_pause.set(True)
        n = len(self.asked)
        self.win.refresh()
        self.assertEqual(len(self.asked), n)                                     # paused: no ask

    def test_one_query_a_tab_at_a_time_and_busy(self):
        self.hold = True
        self.win.show('diag', 'events')
        self.assertTrue(self.win.busy())
        self.win.refresh()
        self.assertEqual(self.names().count('bbs.events'), 1)

    def test_hold_pages_and_open(self):
        self.win.show('diag', 'hold')
        self.assertIn('disabled', self.win._hold_newer.state())
        self.assertNotIn('disabled', self.win._hold_older.state())
        self.win._hold_page(1)
        self.assertEqual(self.asked[-1][1]['offset'], 100)
        self.win.open_hold()
        self.assertEqual(self.manager.opened, ['hold'])

    def test_rx_view_and_delete_asks_first(self):
        self.win.show('diag', 'rx')
        self.win._rx_table.tree.selection_set('a.mail')
        self.tk_root.update()
        self.win.view_rx()
        self.assertEqual(self.win._rx_text.get('1.0', 'end-1c'), 'Hello')
        from gui.guiMain import ui_access
        calls = []
        with mock.patch('gui.bbs_gui.bbs_window.window.messagebox.askyesno', return_value=False), \
                mock.patch.object(ui_access, 'core_call_result', lambda *a, **k: calls.append(k) or 1):
            self.win.delete_rx()
        self.assertEqual(calls, [])                                              # no: nothing sent
        with mock.patch('gui.bbs_gui.bbs_window.window.messagebox.askyesno', return_value=True), \
                mock.patch.object(ui_access, 'core_call_result',
                                  lambda _o, name, done, /, **k: calls.append((name, k)) or done(True, '', True) or 1):
            self.win.delete_rx()
        self.assertEqual(calls[0], ('bbs.rx_error_delete', {'name': 'a.mail'}))
        self.assertIn('Deleted: a.mail', self.win._status_var.get())
        self.assertEqual(self.win._rx_text.get('1.0', 'end-1c'), '')

    # ---------------------------------------------------------------- cut 2: Operation > Queue / Partner / Statistics
    def test_cut2_tabs_read_only_in_front(self):
        self.assertEqual(self.fwdq.started, [])                                  # the overview: nothing read
        self.win.show('operation', 'queue')
        self.assertEqual(self.fwdq.started, ['bbs.fwd_queue_page'])
        self.assertEqual(len(self.win.fwdq()._tree.get_children()), 4)
        self.win.show('operation', 'statistic')
        self.assertEqual(self.fwdq.started[-1], 'bbs.fwd_q_stats')
        self.assertEqual(len(self.win.fwdq()._stat_tree.get_children()), 3)
        self.assertEqual(self.win.visible_tab(), ('operation', 'statistic'))

    def test_cut2_jump_to_a_partner(self):
        call = sorted(self.fwdq.state['partners'])[1]
        self.assertTrue(self.win.select_partner(call))
        self.assertEqual(self.win.visible_tab(), ('operation', 'partner'))
        self.assertEqual(self.win.fwdq()._bbs_sel_var.get(), call)
        self.assertFalse(self.win.select_partner('MD9NIX'))
        self.win.show('operation', 'overview')
        self.win._overview_select('partner', call)                               # a click in the overview
        self.assertEqual(self.win.visible_tab(), ('operation', 'partner'))
        self.win._overview_select('other', '')
        self.assertEqual(self.win.visible_tab(), ('operation', 'queue'))

    def test_cut2_statistic_reset_asks_first(self):
        sent = []
        with mock.patch('gui.bbs_gui.guiBBS_fwd_q.call_soon', lambda _o, name, **k: sent.append(name)):
            with mock.patch('gui.bbs_gui.guiBBS_fwd_q.messagebox.askokcancel', return_value=False):
                self.win.fwdq()._reset_fwd_statistic()
            self.assertEqual(sent, [])
            with mock.patch('gui.bbs_gui.guiBBS_fwd_q.messagebox.askokcancel', return_value=True):
                self.win.fwdq()._reset_fwd_statistic()
        self.assertEqual(sent, ['bbs.statistic_reset'])

    def test_cut2_close_stops_the_readers(self):
        panel = self.win.fwdq()
        self.win.destroy_win()
        self.assertTrue(panel._conn_closed)
        self.assertTrue(panel._q_reader._closed)

    def test_failure_and_no_connection_in_the_status_line(self):
        del self.answers['bbs.hold_log']
        self.win.show('diag', 'hold')
        self.assertIn('Failed: refused', self.win._status_var.get())
        from gui.guiMain import ui_access
        with mock.patch.object(ui_access, 'core_query_async', lambda *a, **k: 0):
            self.win._pending.clear()
            self.win.show('diag', 'rx')
        self.assertIn('No connection', self.win._status_var.get())


if __name__ == '__main__':
    unittest.main()
