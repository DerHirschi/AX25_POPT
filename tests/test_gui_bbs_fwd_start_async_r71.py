"""PRIO 98 rest (R71, KOORDINATION, list check before the release #7): the forward start and the clicks of the
forward queue window wait no more in the Tk thread.

- StartJobs sends bbs.fwd_start over the client's call_async (ui_access.call_async_try); the done of each ticket
  tells the outcome - no round trip for the job id. Only where call_async is not there or refused it the old way
  (core_call, job_done). An answer after the wait (ANSWER_WAIT_S) changes nothing.
- partner_rows: with a polling collector the rows as read last (held_snapshot), never the waiting snapshot;
  partner_rows_soon brings fresh ones over query_async (a refusal: the rows as read last); a stand-in without a
  polling collector reads at once the old way.
- BBS_fwd_Q: delete, timeout reset, port block reset and statistic reset go over call_soon; "forward all" asks the
  partner list over query_async and starts when it came; a list after the window closed starts nothing.
- FwdStartDialog: opens with the rows as read last ("asking the core" before the first list), fills the list when
  the fresh one came (a pick stays), cancels the ticket when it closes.
Counter checks: the old way stays for a stand-in; a refused call_async falls back to core_call. Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.bbs_gui import guiBBS_fwd_start as fs
from tests.display_ok import display_ok

UA = 'gui.bbs_gui.guiBBS_fwd_start.ui_access'
ROWS = ({'call': 'MD2BBS', 'connect': True}, {'call': 'MD3BBS', 'connect': False}, {'call': ''})


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class CallAsync:
    """ ui_access.call_async_try: a ticket per call, the done kept for the test """
    def __init__(self, refuse=()):
        self.sent, self.done, self.refuse = [], {}, set(refuse)

    def __call__(self, _owner, _client, name, args, done, *_a, **_k):
        if args.get('call') in self.refuse:
            return 0
        self.sent.append((name, dict(args)))
        self.done[args['call']] = done
        return 900 + len(self.sent)


class TestStartJobs(unittest.TestCase):
    def test_over_call_async_without_waiting_for_the_job_id(self):
        ca, clock = CallAsync(), Clock()
        with mock.patch(UA + '.client_of', return_value=object()), \
                mock.patch(UA + '.call_async_try', ca), mock.patch(UA + '.core_call') as old:
            jobs = fs.StartJobs('owner', ['MD2BBS', 'MD3BBS'], clock=clock)
        old.assert_not_called()                             # no wait for a job id
        self.assertEqual(ca.sent, [('bbs.fwd_start', {'call': 'MD2BBS'}), ('bbs.fwd_start', {'call': 'MD3BBS'})])
        self.assertFalse(jobs.done())
        ca.done['MD2BBS'](True, '', None)
        self.assertFalse(jobs.done())
        ca.done['MD3BBS'](False, 'bbs_fwd_start_no_connect', None)
        self.assertTrue(jobs.done())
        self.assertEqual(jobs.results, {'MD2BBS': (True, fs.OK), 'MD3BBS': (False, 'bbs_fwd_start_no_connect')})
        jobs.on_event('job_done', {'id': 901, 'ok': False})   # a job_done of somebody else changes nothing
        self.assertEqual(jobs.results['MD2BBS'], (True, fs.OK))

    def test_no_answer_in_time_is_failed_and_a_late_done_changes_nothing(self):
        ca, clock = CallAsync(), Clock()
        with mock.patch(UA + '.client_of', return_value=object()), mock.patch(UA + '.call_async_try', ca):
            jobs = fs.StartJobs('owner', ['MD2BBS'], clock=clock)
        clock.t += fs.ANSWER_WAIT_S + 1
        self.assertTrue(jobs.done())
        self.assertEqual(jobs.results, {'MD2BBS': (False, fs.FAILED)})
        ca.done['MD2BBS'](True, '', None)
        self.assertEqual(jobs.results, {'MD2BBS': (False, fs.FAILED)})
        ca.done['MD2BBS'](False, '', None)                  # an empty error: 'failed'
        self.assertEqual(jobs.results, {'MD2BBS': (False, fs.FAILED)})

    def test_counter_check_refused_or_no_call_async_goes_the_old_way(self):
        ca = CallAsync(refuse={'MD3BBS'})
        with mock.patch(UA + '.client_of', return_value=object()), mock.patch(UA + '.call_async_try', ca), \
                mock.patch(UA + '.core_call_try', side_effect=[(17, '')]) as old:     # R71: with the reason
            jobs = fs.StartJobs('owner', ['MD2BBS', 'MD3BBS'], clock=Clock())
        old.assert_called_once_with('owner', 'bbs.fwd_start', call='MD3BBS')
        self.assertEqual((jobs.pending, jobs.sent), ({17: 'MD3BBS'}, {'MD2BBS'}))
        ca.done['MD2BBS'](True, '', None)
        self.assertFalse(jobs.done())
        jobs.on_event('job_done', {'id': 17, 'ok': True})
        self.assertTrue(jobs.done())
        self.assertEqual(jobs.results, {'MD2BBS': (True, fs.OK), 'MD3BBS': (True, fs.OK)})
        with mock.patch(UA + '.client_of', return_value=None), mock.patch(UA + '.call_async_try') as fast, \
                mock.patch(UA + '.core_call_try', return_value=(0, 'no connection to the core')):
            jobs = fs.StartJobs('owner', ['MD2BBS'], clock=Clock())
        fast.assert_not_called()                             # no client: nothing over call_async
        self.assertEqual(jobs.results, {'MD2BBS': (False, fs.FAILED)})


class TestPartnerRows(unittest.TestCase):
    def test_with_a_polling_collector_no_waiting_snapshot(self):
        with mock.patch.object(fs, '_async_ok', return_value=True), \
                mock.patch(UA + '.held_snapshot', return_value=ROWS) as held, \
                mock.patch(UA + '.snapshot') as wait:
            self.assertEqual(fs.partner_rows('owner'), [dict(ROWS[0]), dict(ROWS[1])])
        held.assert_called_once_with('owner', fs.PARTNERS)
        wait.assert_not_called()

    def test_soon_over_query_async_and_a_refusal_gives_the_held_rows(self):
        asked, got = {}, []

        def ask(_owner, name, done, **_args):
            asked[name] = done
            return 5
        with mock.patch.object(fs, '_async_ok', return_value=True), mock.patch(UA + '.core_query_async', ask), \
                mock.patch(UA + '.held_snapshot', return_value=ROWS[:1]), mock.patch(UA + '.snapshot') as wait:
            self.assertEqual(fs.partner_rows_soon('owner', got.append), 5)
            self.assertEqual(got, [])                        # nothing at once
            asked[fs.PARTNERS](True, '', ROWS[1:])
            asked[fs.PARTNERS](False, 'refused', None)
        wait.assert_not_called()
        self.assertEqual(got, [[dict(ROWS[1])], [dict(ROWS[0])]])

    def test_counter_check_stand_in_reads_at_once(self):
        got = []
        with mock.patch.object(fs, '_async_ok', return_value=False), \
                mock.patch(UA + '.snapshot', return_value=ROWS) as old, mock.patch(UA + '.core_query_async') as fast:
            self.assertEqual(fs.partner_rows_soon('owner', got.append), -1)
            self.assertEqual(fs.partner_rows('owner'), [dict(ROWS[0]), dict(ROWS[1])])
        fast.assert_not_called()
        self.assertEqual(got, [[dict(ROWS[0]), dict(ROWS[1])]])
        self.assertEqual(old.call_count, 2)
        with mock.patch.object(fs, '_async_ok', return_value=True), \
                mock.patch(UA + '.core_query_async', return_value=0), \
                mock.patch(UA + '.snapshot', return_value=()) as old:
            self.assertEqual(fs.partner_rows_soon('owner', got.append), -1)     # no ticket: the old way
        self.assertEqual(got[-1], [])

    def test_watch_after_close_starts_nothing(self):
        watch = fs.StartWatch(widget=None, owner='owner')
        watch.close()
        with mock.patch(UA + '.client_of', return_value=None):
            self.assertFalse(watch.start(['MD2BBS'], lambda _r: self.fail('no start after close')))


class TestFwdQueueClicks(unittest.TestCase):
    """ the click handlers of BBS_fwd_Q on a stand-in self (the window itself needs the whole main window) """
    Q = 'gui.bbs_gui.guiBBS_fwd_q'

    def win(self):
        return NS(_root_win='root', _selected_fwdid=[7, 8], _selected_bbs=['MD2BBS'],
                  _get_bbs_tab=lambda: 'MD4BBS', _port_sel_var=NS(get=lambda: '3'),
                  _update_fwdQ_tree=mock.Mock(), _getTabStr=str, _start_watch=mock.Mock(),
                  _show_fwd_result=mock.Mock())

    def test_the_four_clicks_go_over_call_soon(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        w = self.win()
        with mock.patch(self.Q + '.call_soon') as soon, mock.patch(self.Q + '.ui_access.core_call') as old, \
                mock.patch(self.Q + '.messagebox.askokcancel', return_value=True):
            BBS_fwd_Q._del_fwd_id(w)
            BBS_fwd_Q._do_timeout_reset(w)
            BBS_fwd_Q._do_block_reset(w)
            BBS_fwd_Q._reset_fwd_statistic(w)
        old.assert_not_called()
        self.assertEqual(soon.call_args_list, [
            mock.call('root', 'bbs.fwd_q_delete', fwd_ids=['7', '8'], calls=['MD2BBS']),
            mock.call('root', 'bbs.timeout_reset', call='MD4BBS'),
            mock.call('root', 'bbs.port_block_reset', port_id=3),
            mock.call('root', 'bbs.statistic_reset')])
        self.assertEqual((w._selected_fwdid, w._selected_bbs), ([], []))

    def test_forward_all_starts_when_the_list_came(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        w = self.win()
        later = []
        with mock.patch(self.Q + '.partner_rows_soon', lambda _o, then: later.append(then) or 4):
            BBS_fwd_Q._do_fwd_all(w)
        w._start_watch.start.assert_not_called()             # nothing before the list came
        later[0]([dict(ROWS[0]), dict(ROWS[1])])
        w._start_watch.start.assert_called_once_with(['MD2BBS'], w._show_fwd_result)

    def test_counter_check_no_selection_no_command(self):
        from tests.bbs_fwdq_window import FwdQWindow as BBS_fwd_Q
        w = self.win()
        w._selected_fwdid = []
        w._port_sel_var = NS(get=lambda: '')
        with mock.patch(self.Q + '.call_soon') as soon, \
                mock.patch(self.Q + '.messagebox.askokcancel', return_value=False):
            BBS_fwd_Q._del_fwd_id(w)
            BBS_fwd_Q._do_block_reset(w)
            BBS_fwd_Q._reset_fwd_statistic(w)
        soon.assert_not_called()


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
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

    def open(self, held):
        self.asked, self.cancelled = {}, []

        def ask(_owner, name, done, **_args):
            self.asked[name] = done
            return 6
        for p in (mock.patch.object(fs, '_async_ok', return_value=True),
                  mock.patch(UA + '.held_snapshot', return_value=held),
                  mock.patch(UA + '.core_query_async', ask),
                  mock.patch(UA + '.core_query_cancel', lambda _o, t: self.cancelled.append(t)),
                  mock.patch(UA + '.snapshot', side_effect=AssertionError('waiting snapshot')),
                  mock.patch(UA + '.client_of', return_value=None),
                  mock.patch.object(fs.POPT_CFG, 'get_guiCFG_language', return_value=1)):
            p.start()
            self.addCleanup(p.stop)
        dlg = fs.FwdStartDialog(self.root, 'owner')
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        dlg.update_idletasks()
        return dlg

    def texts(self, dlg):
        return [w.cget('text') for w in dlg._list_box.winfo_children() if isinstance(w, ttk.Label)]

    def test_list_follows_the_answer_and_keeps_a_pick(self):
        dlg = self.open(ROWS[:1])
        self.assertEqual(dlg._calls, ['MD2BBS'])
        dlg._list.selection_set(0)
        self.asked[fs.PARTNERS](True, '', ROWS)
        self.assertEqual(dlg._calls, ['MD2BBS', 'MD3BBS'])
        self.assertEqual(dlg.picked_calls(), ['MD2BBS'])
        self.assertEqual(dlg._rows_ticket, 0)

    def test_waiting_text_before_the_first_list_and_cancel_on_close(self):
        dlg = self.open(None)
        self.assertEqual(self.texts(dlg), ['Asking the core …'])
        self.assertIsNone(dlg._list)
        dlg.destroy()
        self.assertEqual(self.cancelled, [6])
        self.asked[fs.PARTNERS](True, '', ROWS)              # late: the dialog is gone, nothing raises

    def test_counter_check_no_partner_text_when_none_came(self):
        dlg = self.open(None)
        self.asked[fs.PARTNERS](True, '', ())
        self.assertEqual(self.texts(dlg), [fs.get_strTab('bbs_fwd_now_none', 1)])


if __name__ == '__main__':
    unittest.main()
