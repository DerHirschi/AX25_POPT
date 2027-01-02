"""
R83-1 C15 (user 02.01.): in 'Negotiate partner' the list of negotiated drafts was read only when the window opened
(or after the partner tab was saved) - a run that ended while the window was open left its new draft unseen until
the window was closed and opened again. Now the drafts are read again when the runs/results of bbs.fwdneg_status
change (fwdneg_model.status_mark); the seconds of a running run do not count. No layout change.
Harness of test_bbs_fwdneg_gui (real dialog, facade over DirectLink). Calls MD<n>xxx only. Needs xvfb.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.bbs_gui.bbs_settings import fwdneg_model as fm
from gui.bbs_gui.bbs_settings import guiBBS_Fwdneg as gf
from tests.test_bbs_fwdneg_gui import DRAFT, FakeBBS, _Tab
from tests.test_bbs_suggest_58c import _wait

RUN = {'running': [{'call': 'MD6RUN', 'side': 'A', 'state': 'auth', 'seconds': 3}], 'results': []}
DONE = {'running': [], 'results': [{'call': 'MD6RUN', 'side': 'A', 'result': 'draft', 'time': 1.0e9}]}


class StatusBBS(FakeBBS):
    def __init__(self):
        super().__init__()
        self.status = dict(RUN)

    def get_fwdneg_status(self):
        return dict(self.status)


class TestMark(unittest.TestCase):
    def test_seconds_do_not_count(self):
        later = {'running': [dict(RUN['running'][0], seconds=9)], 'results': []}
        self.assertEqual(fm.status_mark(RUN), fm.status_mark(later))
        self.assertNotEqual(fm.status_mark(RUN), fm.status_mark(DONE))
        self.assertEqual(fm.status_mark(None), ((), ()))


class TestDraftsLive(_Tab):
    def setUp(self):
        super().setUp()
        bbs = StatusBBS()
        self.link.core.get_bbs = lambda: bbs
        self.bbs = bbs
        p = mock.patch.object(gf, 'STATUS_MS', 20)
        p.start()
        self.addCleanup(p.stop)

    def ticks(self, dlg, n=3):
        asked = len([a for a in self.link.asked if a[0] == 'bbs.fwdneg_status'])
        self.assertTrue(_wait(dlg, lambda: len([a for a in self.link.asked if a[0] == 'bbs.fwdneg_status'])
                              >= asked + n and dlg._worker is None))

    def test_new_draft_of_an_ended_run_shows_without_reopening(self):
        dlg = self.open()
        self.ticks(dlg)
        self.assertEqual(list(dlg._rows), ['MD5NEW'])
        self.bbs.drafts.append(dict(DRAFT, call='MD6RUN'))
        self.bbs.status = dict(DONE)                                   # the run ended with a draft
        self.ticks(dlg)
        self.assertEqual(sorted(dlg._rows), ['MD5NEW', 'MD6RUN'])
        dlg.close()

    def test_no_reload_while_nothing_changes(self):
        dlg = self.open()
        self.ticks(dlg)
        before = len([c for c in self.bbs.calls if c[0] == 'drafts'])
        self.ticks(dlg, 4)
        self.assertEqual(len([c for c in self.bbs.calls if c[0] == 'drafts']), before)
        dlg.close()


if __name__ == '__main__':
    unittest.main()
