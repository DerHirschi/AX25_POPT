import cli  # noqa: F401  (import order: avoids circular imports)
""" PRIO 69 S4e (DEV-Scheduler): field 'Next: …' in the lower status bar, off by default; short text in the bar,
the full one in the tooltip; a click opens the planner at the entry. S2 (GUI-177): from the snapshot sched.next. """
import inspect
import unittest
from types import SimpleNamespace

from gui.guiMain.frames import status_next as sn


def tab(key):
    return {'pl_sb_next': 'Next: {what} {t}'}.get(key, key)


NOW = 1_800_000_000.0


def snap(**kw):
    """ DEV-Scheduler's sched.next (schedule/sched_ui_port.py) """
    return dict({'available': True, 'running': True, 'eid': None, 'kind': '', 'title': '', 'next_due': None}, **kw)


class TestModel(unittest.TestCase):
    def test_off_by_default(self):
        asked = []
        self.assertEqual(sn.next_text(lambda: asked.append(1), {}, tab), ('', '', None))
        self.assertEqual(sn.next_text(None, None, tab), ('', '', None))
        self.assertEqual(asked, [], 'off: the snapshot is not read (no "not running" hint)')

    def test_on_short_text_and_eid(self):
        s = snap(eid='beacon:1', kind='beacon', title='MD1ABC with a rather long title', next_due=NOW + 240)
        shown, full, eid = sn.next_text(lambda: s, {'status_next': True}, tab, now=NOW)
        self.assertEqual(eid, 'beacon:1')
        self.assertTrue(full.startswith('Next: '))
        self.assertIn('MD1ABC with a rather long title', full)
        self.assertTrue(full.endswith('pl_in'), full)              # fmt_in: tab('pl_in').format(...)
        self.assertLessEqual(len(shown), sn.MAX_CHARS)
        self.assertTrue(shown.endswith(sn.ELLIPSIS))

    def test_same_text_as_plan_view(self):
        """ the pick of plan_view.status_next() on the planner, rebuilt from the snapshot """
        from schedule.plan_view import fmt_in, kind_text
        s = snap(eid='b:2', kind='beacon', title='MD2ABC', next_due=NOW + 61)
        what = f"{kind_text('beacon', tab)} MD2ABC"
        self.assertEqual(sn.status_text(s, tab, now=NOW), (tab('pl_sb_next').format(what=what, t=fmt_in(61, tab)),
                                                            'b:2'))

    def test_not_running_and_nothing_planned(self):
        self.assertEqual(sn.status_text(snap(running=False), tab), ('⚠ pl_sb_not_running', None))
        self.assertEqual(sn.status_text(snap(), tab), ('', None))
        self.assertEqual(sn.status_text(snap(available=False, running=False), tab), ('', None))
        self.assertEqual(sn.status_text(None, tab), ('', None))     # no answer (start-up, no client)

    def test_shorten(self):
        self.assertEqual(sn.shorten('short'), 'short')
        self.assertEqual(len(sn.shorten('x' * 100)), sn.MAX_CHARS)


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
