import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 69 S4e (DEV-Scheduler): field 'Next: …' in the lower status bar, off by default; short text in the bar,
the full one in the tooltip; a click opens the planner at the entry. """
import inspect
import unittest
from types import SimpleNamespace

from gui.guiMain.frames import status_next as sn


def tab(key):
    return {'pl_sb_next': 'Next: {what} {t}'}.get(key, key)


class TestModel(unittest.TestCase):
    def test_off_by_default(self):
        called = []
        self.assertEqual(sn.next_text(None, {}, tab, status_next=lambda *a: called.append(a)), ('', '', None))
        self.assertEqual(sn.next_text(None, None, tab), ('', '', None))
        self.assertEqual(called, [], 'off: the planner is not asked (no "not running" hint)')

    def test_on_short_text_and_eid(self):
        planner = object()
        ph = SimpleNamespace(get_scheduled_tasker=lambda: SimpleNamespace(get_planner=lambda: planner))
        seen = []

        def status_next(p, now, tr):
            seen.append(p)
            return 'Next: Beacon MD1ABC with a rather long title in 4 min', 'beacon:1'
        shown, full, eid = sn.next_text(ph, {'status_next': True}, tab, status_next=status_next)
        self.assertEqual(seen, [planner])
        self.assertEqual(eid, 'beacon:1')
        self.assertTrue(full.endswith('in 4 min'))
        self.assertLessEqual(len(shown), sn.MAX_CHARS)
        self.assertTrue(shown.endswith(sn.ELLIPSIS))

    def test_shorten(self):
        self.assertEqual(sn.shorten('short'), 'short')
        self.assertEqual(len(sn.shorten('x' * 100)), sn.MAX_CHARS)

    def test_no_planner(self):
        self.assertIsNone(sn.planner_of(None))
        self.assertIsNone(sn.planner_of(SimpleNamespace()))

    def test_real_status_next_without_planner(self):
        self.assertEqual(sn.next_text(None, {'status_next': True}, tab), ('', '', None))


class TestWiring(unittest.TestCase):
    def test_bar_and_tasker(self):
        from gui.guiMain.frames import guiMain_ConnStatusFrame as bar
        from gui.guiMain import guiMain_Tasker as t
        src = inspect.getsource(bar.ConnStatusBar)
        self.assertIn('def update_next', src)
        self.assertIn("open_window('planner')", src)
        self.assertIn('show_entry', src)
        self.assertIn('ConnStatusBar.update_next', inspect.getsource(t.GuiTasker._tasker_1_sec))

    def test_click_opens_planner_at_entry(self):
        from gui.guiMain.frames.guiMain_ConnStatusFrame import ConnStatusBar
        shown = []
        win = SimpleNamespace(show_entry=lambda eid: shown.append(eid) or True)
        tm = SimpleNamespace(planner_win=None)
        tm.open_window = lambda key: setattr(tm, 'planner_win', win) if key == 'planner' else None
        fake = SimpleNamespace(_toplevelMng=tm, _next_eid='beacon:1')
        ConnStatusBar._open_next(fake)
        self.assertEqual(shown, ['beacon:1'])
        fake._next_eid = None
        ConnStatusBar._open_next(fake)
        self.assertEqual(shown, ['beacon:1'])


if __name__ == '__main__':
    unittest.main()
