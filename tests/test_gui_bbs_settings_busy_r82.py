""" KOORDINATION>BBS-271 (PRIO 176, P176 flake test_sett_pms_all_sett): the BBS settings window is busy() while one
of its questions is out - a Request of its BbsLink (the mail server state ...) or the passive counters of the tab
(bbs.passive_stats); the comparison takes the window only after their answers (a remote one comes a round later).
An answer or a deadline (both finish the Request) ends it; a Request never finished counts at most OPEN_MAX_S. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from types import SimpleNamespace
from unittest import mock

from gui.bbs_gui.bbs_settings import bbs_link as bl
from gui.bbs_gui.bbs_settings import guiBBS_Passive_Settings as ps
from gui.bbs_gui.bbs_settings import guiBBS_Settings_Main as sm


class _Link(bl.BbsLink):
    """ a link whose questions stay out until the test answers them """
    def __init__(self):
        super().__init__(None)
        self.asked = []

    def _ask(self, name, req, **args):
        self.asked.append((name, req))


class TestLinkWaiting(unittest.TestCase):
    def test_request_out_until_answered(self):
        link = _Link()
        self.assertFalse(link.waiting())
        req = link.request('bbs.mailsrv_state')
        self.assertTrue(link.waiting())
        req.finish(True, '', {'pop3': {}})
        self.assertFalse(link.waiting())

    def test_deadline_ends_it_too(self):
        link = _Link()
        req = link.query_then('bbs.mid')
        req.finish(False, 'query timed out')
        self.assertFalse(link.waiting())

    def test_answered_at_once_is_not_out(self):
        link = _Link()
        link._ask = lambda name, req, **args: req.finish(True, '', 1)
        link.request('bbs.mid')
        self.assertFalse(link.waiting())

    def test_never_finished_counts_at_most_open_max(self):
        link = _Link()
        now = [1000.0]
        with mock.patch.object(bl.time, 'monotonic', lambda: now[0]):
            link.request('bbs.mailsrv_state')
            self.assertTrue(link.waiting())
            now[0] += link.OPEN_MAX_S + 1
            self.assertFalse(link.waiting())

    def test_closed_link_is_not_waiting(self):
        link = _Link()
        link.request('bbs.mailsrv_state')
        link._closed = True
        self.assertFalse(link.waiting())


class TestWindowBusy(unittest.TestCase):
    def win(self, link_waiting=False, tabs=()):
        win = SimpleNamespace(_bbs_link=SimpleNamespace(waiting=lambda: link_waiting),
                              _tab_list={str(i): t for i, t in enumerate(tabs)})
        return sm.BBSSettingsMain.busy(win)

    def test_busy_by_link_or_tab(self):
        self.assertFalse(self.win())
        self.assertTrue(self.win(link_waiting=True))
        self.assertTrue(self.win(tabs=[SimpleNamespace(busy=lambda: True)]))
        self.assertFalse(self.win(tabs=[SimpleNamespace(busy=lambda: False), SimpleNamespace()]))

    def test_an_error_is_not_busy(self):
        def boom():
            raise RuntimeError('x')
        self.assertFalse(self.win(tabs=[SimpleNamespace(busy=boom)]))


class TestPassiveBusy(unittest.TestCase):
    def tab(self):
        cls = [c for c in vars(ps).values() if isinstance(c, type) and hasattr(c, 'load_stats')][0]
        tab = cls.__new__(cls)
        tab._root_win = object()
        tab.show_stats = lambda stats: None
        return tab

    def test_busy_while_the_counters_are_asked(self):
        tab, got = self.tab(), []
        with mock.patch.object(bl, 'async_ok', lambda _o: True), \
                mock.patch.object(ps.ui_access, 'core_query_async', lambda _o, _n, done: got.append(done) or 1):
            tab.load_stats()
        self.assertTrue(tab.busy())
        got[0](True, '', {'rx_ok': 1})
        self.assertFalse(tab.busy())

    def test_no_answer_ends_busy_too(self):
        tab, got = self.tab(), []
        with mock.patch.object(bl, 'async_ok', lambda _o: True), \
                mock.patch.object(ps.ui_access, 'core_query_async', lambda _o, _n, done: got.append(done) or 1), \
                mock.patch.object(ps, 'after_again', lambda *a: True):
            tab.load_stats()
            got[0](False, 'query timed out', None)
        self.assertFalse(tab.busy())

    def test_without_async_not_busy(self):
        tab = self.tab()
        tab.passive_stats = lambda: {}
        with mock.patch.object(bl, 'async_ok', lambda _o: False):
            tab.load_stats()
        self.assertFalse(tab.busy())


if __name__ == '__main__':
    unittest.main()
