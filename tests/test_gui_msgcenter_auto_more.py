"""KOORDINATION>GUI-168 (user wish 24.12.): the message center loads the next page by itself when the list is scrolled
to (near) its end - wheel, scrollbar and keys alike, one query at a time, nothing at the end of the data, nothing
for a list that fits without scrolling (the button 'load more' stays as the fallback). Calls MD<n>xxx only. Needs a
display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from unittest import mock

import test_gui_msgcenter_window as tw


def _rows(start, n):
    return [{'mid': start - i, 'bid': f'{start - i}_MD2BBS', 'typ': 'P', 'from_call': 'MD2ABC', 'to_call': 'MD1HST',
             'subject': f'Nr {start - i}'.encode(), 'size': 10, 'time': '2026-12-23 18:04:00', 'new': False}
            for i in range(n)]


class PagedFacade(tw.FakeFacade):
    """ pms_in with PAGES pages of 50 (the last one smaller); 'gate' holds the answer of a later page """
    PAGES = 2
    FIRST = 50
    gate = None
    calls = []

    def list(self, folder, before_id=None, limit=50, rubric=None, partner=None, query=None):
        PagedFacade.calls.append(before_id)
        if folder != 'pms_in':
            return super().list(folder, before_id, limit, rubric, partner, query)
        if before_id is None:
            return {'items': _rows(1000, self.FIRST), 'next': 1000 - self.FIRST + 1 if self.PAGES > 1 else None,
                    'total': 1000}
        if PagedFacade.gate is not None:
            PagedFacade.gate.wait(5)
        return {'items': _rows(before_id - 1, 10), 'next': None, 'total': None}


class TestAutoMore(tw._Base):
    def setUp(self):
        super().setUp()
        PagedFacade.calls, PagedFacade.gate, PagedFacade.PAGES, PagedFacade.FIRST = [], None, 2, 50
        patch = mock.patch('bbs.bbs_center_facade.BbsCenterRead', PagedFacade)
        patch.start()
        self.addCleanup(patch.stop)
        self.read_cls = PagedFacade         # R62b / R65 B2: the old path's seam of tw._Base
        self.addCleanup(lambda: PagedFacade.gate and PagedFacade.gate.set())

    def more_calls(self):
        return [b for b in PagedFacade.calls if b is not None]

    def to_end(self, win):
        win._list.yview_moveto(1.0)
        win.update()

    def test_end_reached_loads_once(self):
        win = self.open()
        self.assertEqual(len(win._rows), 50)
        self.assertEqual(self.more_calls(), [])
        top = win._list.yview()
        self.assertTrue(top[0] <= 0.0 < top[1] < 1.0)            # it scrolls: the automatic is on
        self.to_end(win)
        self.pump(win)
        self.assertEqual(self.more_calls(), [951])
        self.assertEqual(len(win._rows), 60)
        self.assertGreater(win._list.yview()[0], 0.5)             # the view stayed down there
        self.assertEqual(win._more.cget('text'), win._getTabStr('mc_more'))     # 'loading …' is over

    def test_no_second_query_while_loading(self):
        PagedFacade.gate = threading.Event()
        win = self.open()
        self.to_end(win)
        win.update()
        self.assertEqual(win._more.cget('text'), win._getTabStr('mc_loading'))
        self.assertIn('disabled', win._more.state())
        for _ in range(3):                                      # scrolled on while it loads, and the button
            win._list.yview_moveto(0.5)
            self.to_end(win)
            win._load_more()
        PagedFacade.gate.set()
        self.pump(win)
        self.assertEqual(self.more_calls(), [951])

    def test_end_of_data_asks_no_more(self):
        win = self.open()
        self.to_end(win)
        self.pump(win)
        self.to_end(win)
        win._list.yview_moveto(0.0)
        win.update()
        self.to_end(win)
        self.pump(win)
        self.assertEqual(self.more_calls(), [951])
        self.assertIn('disabled', win._more.state())

    def test_list_that_fits_loads_by_button_only(self):
        PagedFacade.FIRST = 3
        win = self.open()
        self.assertEqual(win._list.yview(), (0.0, 1.0))
        self.to_end(win)
        win.event_generate('<Configure>')
        self.pump(win)
        self.assertEqual(self.more_calls(), [])
        self.assertNotIn('disabled', win._more.state())
        win._more.invoke()
        self.pump(win)
        self.assertEqual(self.more_calls(), [998])

    def test_close_leaves_no_timer(self):
        """ TW-158: after closing, nothing of the window is left in Tk's timer list - a timer of it would call a
        deleted command in a later test or after PoPT closed the window ('invalid command name ..._reap') """
        before = set(self.root.tk.splitlist(self.root.tk.call('after', 'info')))
        win = self.open()
        self.to_end(win)
        self.pump(win)
        win.destroy_win()
        self.root.update()
        left = set(self.root.tk.splitlist(self.root.tk.call('after', 'info'))) - before
        self.assertEqual([self.root.tk.call('after', 'info', i) for i in left], [])


if __name__ == '__main__':
    unittest.main()
