import cli  # noqa: F401  (import order: avoids circular imports)
""" User report 22.12.: in the side frame the tab row showed twice, one half hidden - the upper notebook pane was
lower than its tab row. KOORDINATION>GUI-330 (user 31.12.): the sash goes down / up to the measured tab rows of
the other pane (both levels: Post > BBS / Box / APRS), no longer to a fixed 110 px. Needs a display: xvfb-run -a. """
import inspect
import tkinter as tk
import unittest
from tkinter import ttk

from fit_themes import each_theme
from gui.guiMain.frames import side_pane_guard as guard
from gui.guiMain.frames.side_pages import GROUPS, GROUP_SHORT, SHORT, TAB_PAD, TAB_STYLE

OUTER = ('settings', 'connects', 'mh', 'tracer', 'routing', 'schema', 'monitor', 'post', 'prp', 'plot', 'gpio')
SIZES = (560, 640)          # the side frame at 1280x720 and 1536x810 (window less menu, status lines)


def side_notebook(master, group_first: str, lang: int = 1):
    """ a notebook as the side frame builds it: short tabs, the groups with an inner notebook of full names """
    from fnc.str_fnc import get_strTab
    from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
    ttk.Style(master).configure(TAB_STYLE + '.Tab', padding=TAB_PAD)
    nb = ttk.Notebook(master, style=TAB_STYLE)
    inner = {}
    for page in OUTER:
        if page in GROUPS:
            sub = ttk.Notebook(nb, style=TAB_STYLE)
            for name in GROUPS[page]:
                key = SideTabbedFrame._FULL_KEY.get(name)
                sub.add(ttk.Frame(sub), text=get_strTab(key, lang) if name in ('kanal', 'global') else SHORT[name])
            nb.add(sub, text=GROUP_SHORT[page])
            inner[page] = sub
        else:
            nb.add(ttk.Frame(nb), text=SHORT[page])
    nb.select(inner[group_first])
    return nb, inner[group_first]


class _Side(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.build(560)

    def build(self, height, lang=1):
        if getattr(self, 'top', None) is not None:
            self.top.destroy()
        self.top = tk.Frame(self.root, width=420, height=height)
        self.top.pack_propagate(False)
        self.top.pack()
        self.pw = ttk.PanedWindow(self.top, orient='vertical')
        self.pw.pack(fill='both', expand=True)
        frames = []
        for first in ('settings', 'post'):         # upper: Set > Kanal / Global, lower: Post > BBS / Box / APRS
            frame = ttk.Frame(self.pw)
            nb, sub = side_notebook(frame, first, lang)
            nb.pack(fill='both', expand=True)
            self.pw.add(frame, weight=1)
            frames.append((frame, sub))
        (self.upper, self.upper_sub), (self.lower, self.lower_sub) = frames
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def rows_shown(self, frame, sub):
        """ both tab rows of the pane whole inside it: the inner notebook's page starts inside the pane """
        page = sub.nametowidget(sub.select())
        return page.winfo_rooty() - frame.winfo_rooty() <= frame.winfo_height()

    @staticmethod
    def measured(frame, sub):
        """ the tab rows of the pane, measured here (not by the guard): from its top to the inner page """
        return sub.nametowidget(sub.select()).winfo_rooty() - frame.winfo_rooty()

    def drag(self, pos):
        check = guard.install(self.pw)
        self.pw.sashpos(0, pos)
        self.root.update()
        check()
        self.root.update()


class TestGuard(_Side):
    def test_down_to_the_lower_tab_rows(self):
        """ the upper frame in full height less the lower tab rows (two levels), those whole and visible """
        self.drag(self.pw.winfo_height())
        rows = self.measured(self.lower, self.lower_sub)
        self.assertTrue(self.rows_shown(self.lower, self.lower_sub))
        self.assertLessEqual(self.lower.winfo_height(), rows + guard.TAB_MARGIN_PX + 2)   # was 110 px (GUI-330)
        self.assertGreater(rows, 40)                                    # two tab rows, not one

    def test_up_to_the_upper_tab_rows(self):
        self.drag(0)
        self.assertTrue(self.rows_shown(self.upper, self.upper_sub))
        self.assertLessEqual(self.upper.winfo_height(),
                             self.measured(self.upper, self.upper_sub) + guard.TAB_MARGIN_PX + 2)

    def test_report_22_12_no_half_tab_row(self):
        """ a small saved ratio: the upper pane never lower than its tab rows (the doubled, half hidden row) """
        self.drag(12)
        self.assertGreaterEqual(self.upper.winfo_height(), guard.tab_rows(self.upper) - 1)
        self.assertTrue(self.rows_shown(self.upper, self.upper_sub))

    def test_normal_position_untouched(self):
        check = guard.install(self.pw)
        self.pw.sashpos(0, 250)
        self.root.update()
        self.assertFalse(check())
        self.assertEqual(self.pw.sashpos(0), 250)

    def test_small_window_half_each(self):
        self.assertEqual(guard.min_height(120, 80), 60)
        self.assertEqual(guard.min_height(1000, 52), 52)

    def test_before_the_first_draw(self):
        self.assertEqual(guard.tab_rows(ttk.Frame(self.root)), guard.FALLBACK_PX)


@each_theme
class TestFit(_Side):
    """ 11 languages x 6 themes, +10 % fonts, the side frame at 1280x720 and 1536x810: dragged to either end, the
    other pane's tab rows stay whole """
    def test_tab_rows_fit_every_language(self):
        from test_bbs_settings_bs3 import wider_fonts
        worst = None
        with wider_fonts(self.root):
            for lang in range(11):
                for height in SIZES:
                    self.build(height, lang)
                    for pos, frame, sub in ((self.pw.winfo_height(), self.lower, self.lower_sub),
                                            (0, self.upper, self.upper_sub)):
                        self.drag(pos)
                        page = sub.nametowidget(sub.select())
                        rest = frame.winfo_height() - (page.winfo_rooty() - frame.winfo_rooty())
                        self.assertGreaterEqual(rest, 0, (lang, height, pos))
                        worst = rest if worst is None else min(worst, rest)
        print(f'FIT-REST side pane tab rows (GUI-330): tightest rest {worst} px')


class TestMainWindowUsesIt(unittest.TestCase):
    def test_installed_and_after_restore(self):
        """ the ratio restored at start (gui_parm_side_pan_ratio), then the guard - a collapsed frame stays so """
        from gui.guiMain import guiMain
        src = inspect.getsource(guiMain)
        self.assertIn('side_pane_guard.install(self._side_pw)', src)
        restore = src[src.index('# _side_pw (vertical)'):]
        self.assertLess(restore.index("guiCfg.get('gui_parm_side_pan_ratio')"), restore.index('self._side_guard()'))
        self.assertLess(restore.index('self._side_guard()'), restore.index('# _pw (vertical)'))

    def test_saved_ratio_near_the_end_stays_collapsed(self):
        """ restart: a ratio of a collapsed lower frame comes back collapsed (the guard keeps only the tab rows) """
        case = TestGuard('test_normal_position_untouched')
        case.setUp()
        try:
            total = case.pw.winfo_height()
            case.drag(total)
            ratio = case.pw.sashpos(0) / total
            case.build(560)
            case.drag(int(ratio * case.pw.winfo_height()))
            self.assertLessEqual(case.lower.winfo_height(),
                                 case.measured(case.lower, case.lower_sub) + guard.TAB_MARGIN_PX + 2)
        finally:
            case.tearDown()


def load_tests(loader, _tests, _pattern):
    suite = unittest.TestSuite()
    for cls in (TestGuard, TestFit, TestMainWindowUsesIt):
        suite.addTests(loader.loadTestsFromTestCase(cls))
    return suite


if __name__ == '__main__':
    unittest.main()
