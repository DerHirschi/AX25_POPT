"""Statistics window, R46 review of the old windows (PRIO 28; the window stays open for long):
- matplotlib gives every new chart the keyboard focus: after the first view the arrow keys left the nav tree
- each visit of the audit view added one more trace on a search variable, freed only when the window closed
Stand-in providers from test_statistics_audit_window (invented links MD<n>xxx)."""
import unittest

from tests.test_statistics_audit_window import TestAuditArea


class TestStatWindowR46(unittest.TestCase):
    setUp = TestAuditArea.setUp
    tearDown = TestAuditArea.tearDown
    pump = TestAuditArea.pump

    def search_traces(self):
        return [v for v, _t in self.win._traces if getattr(v, '_popt_audit_search', False)]

    def visit(self, area):
        self.assertTrue(self.win.model.select(area))
        self.assertTrue(self.pump(lambda: self.win._pending == 0))

    def test_audit_visits_keep_one_search_trace(self):
        from gui.plots.statistic.model import AUDIT, OVERVIEW
        for _ in range(4):
            self.visit(OVERVIEW)
            self.visit(AUDIT)
        self.assertEqual(len(self.search_traces()), 1)
        self.assertIs(self.search_traces()[0], self.win._search_var)

    def test_new_charts_leave_the_focus_in_the_nav_tree(self):
        from gui.plots.statistic.model import AUDIT, OVERVIEW
        self.win.deiconify()
        self.win._nav.focus_force()
        self.pump(lambda: self.win.focus_get() is self.win._nav, timeout=2.0)
        if self.win.focus_get() is not self.win._nav:
            self.skipTest('no keyboard focus under this X server')
        self.visit(OVERVIEW)
        self.visit(AUDIT)               # the audit view has a chart (FigureCanvasTk takes the focus)
        self.root.update()
        self.assertIs(self.win.focus_get(), self.win._nav)


if __name__ == '__main__':
    unittest.main()
