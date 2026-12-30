"""PRIO 127 a F1/F6/F7 (doc/protokolle/bbs_netx.md 3.1): the FWDNEG window shows runs and results of
bbs.fwdneg_status (asked by its own request, never locking the buttons), the masked transcript of the chosen row, and
'taken, not saved yet' for a taken draft until the partner tab was saved. Calls MD<n>xxx only. Needs xvfb."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from tkinter import ttk

from cfg.constant import LANG_IND
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import fwdneg_model as fm
from gui.bbs_gui.bbs_settings.bbs_link import OffLink
from tests import test_bbs_fwdneg_gui as base
from tests.test_bbs_suggest_58c import _shown, _wait

T0 = 1.8e9
STATUS = dict(
    running=[dict(call='MD3BBS', side='A', state='OFFER', seconds=7)],
    results=[dict(call='MD3BBS', side='A', result='timeout', time=T0 - 60),       # older than the running one
             dict(call='MD4BBS', side='B', result='NO auth', time=T0 - 30),
             dict(call='MD5NEW', side='A', result='done', time=T0 - 90)],
    auth_tries={'MD4BBS': 3},
    transcripts=[dict(call='MD4BBS', side='B', result='NO auth', time=T0 - 30,
                      lines=['< NEG HELLO **********', '> NEG AUTH ***', '< NEG NO auth']),
                 dict(call='MD4BBS', side='B', result='timeout', time=T0 - 900, lines=['old run'])],
    auth_pn_held=0)


def tr(key):
    return get_strTab(key, 0, warning=False)


class TestRows(unittest.TestCase):
    def test_running_wins_and_tries_go_to_side_b(self):
        rows = fm.status_rows(STATUS, tr)
        self.assertEqual([r['iid'] for r in rows], ['MD3BBS/A', 'MD4BBS/B', 'MD5NEW/A'])
        self.assertTrue(rows[0]['running'])
        self.assertIn('OFFER', rows[0]['state'])
        self.assertIn('7', rows[0]['state'])
        self.assertEqual(rows[0]['time'], '')
        self.assertTrue(rows[1]['state'].startswith('NO auth · 3 '), rows[1]['state'])
        self.assertEqual(rows[2]['state'], 'done')
        self.assertTrue(rows[2]['time'])

    def test_newest_transcript_of_call_and_side(self):
        self.assertEqual(fm.transcript_lines(STATUS, 'MD4BBS', 'B')[-1], '< NEG NO auth')
        self.assertEqual(fm.transcript_lines(STATUS, 'MD4BBS', 'A'), [])
        self.assertEqual(fm.transcript_lines(STATUS, 'MD3BBS', 'A'), [])

    def test_foreign_shapes_never_raise(self):
        for status in (None, [], 'x', dict(running='x', results=[1, None, {}], auth_tries=[1], transcripts=[{}]),
                       dict(results=[dict(call='MD2BBS\n<x>', side='ZZ', result=['a'] * 99, time='bad')])):
            rows = fm.status_rows(status, tr)
            self.assertIsInstance(rows, list)
            for row in rows:
                self.assertNotIn('\n', row['call'] + row['state'])
                self.assertLessEqual(len(row['state']), 80)
        lines = fm.transcript_lines(dict(transcripts=[dict(call='MD2BBS', side='A', lines=['x' * 999] * 999)]),
                                    'MD2BBS', 'A')
        self.assertEqual(len(lines), fm.LINES_MAX)
        self.assertTrue(all(len(line) <= 200 for line in lines))


class FakeBBS(base.FakeBBS):
    def __init__(self):
        base.FakeBBS.__init__(self)
        self.status = dict(STATUS)

    def get_fwdneg_status(self):
        self._rec('status')
        return dict(self.status)


class _Tab(base._Tab):
    def setUp(self):
        base._Tab.setUp(self)
        self.bbs = FakeBBS()
        self.link.core.get_bbs = lambda: self.bbs

    def open(self):
        dlg = base._Tab.open(self)
        self.assertTrue(_wait(dlg, lambda: dlg._run_rows))
        return dlg


class TestRuns(_Tab):
    def test_status_through_the_facade_rows_and_transcript(self):
        dlg = self.open()
        self.assertIn(('bbs.fwdneg_status', {}), self.link.asked)
        self.assertEqual(list(dlg._runs.get_children()), ['MD3BBS/A', 'MD4BBS/B', 'MD5NEW/A'])
        dlg._runs.selection_set('MD4BBS/B')
        dlg.update()
        self.assertEqual(dlg._call_var.get(), 'MD4BBS')               # F1: negotiate this one again
        text = dlg._transcript.get('1.0', 'end')
        self.assertIn('NEG NO auth', text)
        self.assertNotIn('old run', text)
        self.assertEqual(str(dlg._transcript.cget('state')), 'disabled')
        dlg.close()

    def test_a_pending_status_never_locks_the_buttons(self):
        dlg = self.open()
        self.link.hold = True
        dlg._st_worker = None
        dlg._status_tick()                      # the next status request waits for the core
        self.assertTrue(self.link.held)
        self.assertTrue(dlg._btn['start'].instate(['!disabled']))
        dlg._call_var.set('MD5NEW')
        dlg._start()                            # a start goes out while the status is pending
        self.assertIn('bbs.fwdneg_start', [n for n, _a, _r in self.link.held])
        self.link.hold = False
        dlg.close()

    def test_new_results_keep_the_chosen_row(self):
        dlg = self.open()
        dlg._runs.selection_set('MD4BBS/B')
        dlg.update()
        self.bbs.status = dict(STATUS, running=[])
        dlg._show_status(self.bbs.get_fwdneg_status())
        self.assertEqual(dlg._runs.selection(), ('MD4BBS/B',))
        self.assertIn('MD3BBS/A', dlg._run_rows)                       # the last result shows again
        self.assertFalse(dlg._run_rows['MD3BBS/A']['running'])
        dlg.close()

    def test_close_stops_asking(self):
        dlg = self.open()
        dlg.close()
        asked = len(self.link.asked)
        self.root.after(50)
        self.root.update()
        self.assertEqual(len(self.link.asked), asked)


class TestTaken(_Tab):
    def test_take_keeps_the_window_and_marks_until_the_save(self):
        dlg = self.open()
        dlg._tree.selection_set('MD5NEW')
        dlg._draft_action('take')
        self.assertIs(self.tab._fwdneg_win, dlg)                       # F7: stays open
        self.assertTrue(dlg._tree.set('MD5NEW', 'info').startswith(dlg._tr('bbs_fwdneg_taken')))
        self.assertIn('MD5NEW', self.cfg['fwd_bbs_cfg'])
        self.assertNotIn(('drop', 'MD5NEW'), self.bbs.calls)
        self.tab.save_config()
        self.tab.saved()
        self.assertTrue(_wait(self.root, lambda: ('drop', 'MD5NEW') in self.bbs.calls))
        dlg._st_worker = None
        dlg._status_tick()                                             # the next tick reads the drafts again
        self.assertTrue(_wait(dlg, lambda: 'MD5NEW' not in dlg._rows))
        dlg.close()

    def test_not_taken_has_no_mark(self):
        dlg = self.open()
        self.assertFalse(dlg._tree.set('MD5NEW', 'info').startswith(dlg._tr('bbs_fwdneg_taken')))
        dlg.close()


class TestFitWithRuns(base.TestFit):
    """ the window with runs, a transcript and drafts still fits (no main-frame scrolling) """
    def _misfits(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Fwdneg import BBSFwdnegDialog
        from gui.gui_classes.guiCL_fit import fit_report
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        many = dict(STATUS, results=[dict(call=f'MD{n % 9 + 1}B{chr(65 + n)}', side='AB'[n % 2], result='NO auth',
                                          time=T0 - n) for n in range(20)],
                    auth_tries={f'MD{n % 9 + 1}B{chr(65 + n)}': 99 for n in range(20)})
        bad = []
        try:
            for theme in list(__import__('fit_themes').ready(style)):      # TESTWACHE-174: all 6
                style.theme_use(theme)
                for lang in sorted(LANG_IND.values()):
                    holder = ttk.Frame(self.root)
                    holder.fwdneg_closed = lambda: None
                    holder._fwdneg_taken = {'MD2NEW'}
                    dlg = BBSFwdnegDialog(holder, OffLink(), lambda k, _l=lang: get_strTab(k, _l, warning=False),
                                          {'0 Port-0': '0', '1 Port-1': '1'}, '0 Port-0')
                    dlg._loaded([dict(base.DRAFT, call=f'MD{n}NEW') for n in range(2, 10)])
                    dlg._show_status(many)
                    first = dlg._runs.get_children()[0]
                    dlg._runs.selection_set(first)
                    long_run = dict(call=first[:-2], side=first[-1], lines=['< NEG ' + 'X' * 150] * 48)
                    dlg._status = dict(many, transcripts=[long_run])
                    dlg._show_transcript()
                    _shown(dlg)
                    bad += [dict(r, theme=theme, lang=lang) for r in fit_report(dlg)]
                    dlg.destroy()
                    holder.destroy()
        finally:
            style.theme_use(theme0)
        return bad


if __name__ == '__main__':
    unittest.main()
