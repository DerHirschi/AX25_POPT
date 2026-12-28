"""
DEV-Testwache R79 (KOORDINATION>TESTWACHE-120, seen on the mac smoke 28.12.): the APRS message window registers
update_aprs_msg as on_new of its kept answers (aprs.msg_pool, aprs.read_marks; aprs_kept.KeptAnswers). An answer
that arrives after the window was closed calls it anyway -> after_idle(_refresh) on the destroyed window ->
TclError 'invalid command name ...treeview' (Tk callback). The fault is behind POPT_FUNK_TW_APRS_LATE_OPEN; the
counter-check (answer while open: redrawn, no error) always runs. Calls MD<n>xxx, fake core.
"""
import cli  # noqa: F401  (test convention: import cli first)
import os
import unittest
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
from test_aprs_msg_window import FakeAIS, _m

OPEN = bool(os.environ.get('POPT_FUNK_TW_APRS_LATE_OPEN'))


class LateAnswer(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        self.ais = FakeAIS()
        self.win_root = aprs_gui(AprsUiClient(aprs_core(self.ais)), main_win=self.root, style=None,
                                 style_name='default')
        p = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_stat_CFG_keys',
                       return_value=['MD9OWN', 'MD9DIG'])
        p.start()
        self.addCleanup(p.stop)
        from gui.aprs import aprs_ui
        from gui.aprs.aprs_kept import KeptAnswers
        self.asked = []         # (name, done): the refreshes on the way, answered by the test
        core = aprs_core(self.ais)
        self.kept = KeptAnswers(lambda name, **a: AprsUiClient(core).query(name, **a),
                                lambda name, args, done: self.asked.append((name, done)) or len(self.asked),
                                lambda ticket: None)
        p2 = mock.patch.object(aprs_ui, '_kept_of', lambda owner: self.kept)
        p2.start()
        self.addCleanup(p2.stop)

    def open_win(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow
        win = APRSMessageWindow(self.win_root)
        self.root.update()
        self.assertTrue(any(n == 'aprs.msg_pool' for n, _ in self.asked), self.asked)
        return win

    def answer_pool(self):
        self.ais.pool['message'].append(_m('MD1BBB', 'MD9OWN', 'spaet', 2000, port_id='1'))
        pool = AprsUiClient(aprs_core(self.ais)).query('aprs.msg_pool')      # the core's form of the answer
        done_ = set()
        page = pool
        while True:     # a paged query (aprs_pages.PAGED): the value counts once the empty last page came
            todo = [(i, d) for i, (n, d) in enumerate(self.asked) if n == 'aprs.msg_pool' and i not in done_]
            if not todo:
                break
            i, done = todo[-1]
            done_.update(j for j, _ in todo)
            done(True, '', page)
            page = {key: [] for key in pool}
        self.root.update()

    def test_answer_while_open_redraws(self):
        win = self.open_win()
        self.answer_pool()
        self.assertEqual(self.errors, [])
        self.assertIn('MD9OWN|MD1BBB', win._conv_tree.get_children())
        win._destroy_win()

    @unittest.skipUnless(OPEN, 'TW-APRS-LATE (APRS-GUI): red until fixed; POPT_FUNK_TW_APRS_LATE_OPEN=1 runs it')
    def test_answer_after_close_no_tk_error(self):
        win = self.open_win()
        win._destroy_win()
        self.root.update()
        self.answer_pool()
        self.assertEqual([repr(e) for e in self.errors], [])


if __name__ == '__main__':
    unittest.main()
