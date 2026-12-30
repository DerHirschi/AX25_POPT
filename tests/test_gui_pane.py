"""FoldPane (gui/gui_classes/guiCL_pane.py): a pane of a vertical PanedWindow that folds to a grip (user 22.12.,
Direwolf monitor variant B; quick filter bar MODE_PANE). plan() is Tk-free; the rest under xvfb, skipped without a
display. Fit: grip and open pane in the monitor column of 1280x720 and 1536x810, normal and 10 % wider fonts."""
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk

from gui.gui_classes import guiCL_pane
from gui.gui_classes.guiCL_pane import FoldPane, plan
from tests.display_ok import display_ok

# monitor column of the main window (right part, below the QSO area): about 780x330 at 1280x720, 1000x380 at 1536x810
MONITOR_ROOMS = ((780, 330), (1000, 380), (600, 330))
LONG_INFO = '● P3 DW-2m running · PID 4802 · 2 h 13 m · ⚠ 12 warnings ✖ 3 errors since the last start'


class TestPlan(unittest.TestCase):
    def test_opens_with_what_it_wants(self):
        self.assertEqual(plan(110, 18, 300, 100, 120, 18), (True, 110))

    def test_takes_less_when_the_neighbour_keeps_its_minimum(self):
        self.assertEqual(plan(200, 18, 230, 100, 120, 18), (True, 128))

    def test_folds_without_room_for_the_minimum(self):
        self.assertEqual(plan(110, 18, 180, 100, 120, 18), (False, 18))

    def test_never_below_the_minimum(self):
        self.assertEqual(plan(40, 18, 400, 100, 120, 18), (True, 100))


class _Tk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def build(self, size=(780, 330), give='above', **kw):
        """ text monitor, the fold pane, table monitor - as _mon_pw; give='below': pane first (filter bar) """
        top = tk.Toplevel(self.root)
        top.geometry(f'{size[0]}x{size[1]}+0+0')
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        pw = ttk.PanedWindow(top, orient='vertical')
        pw.pack(fill='both', expand=True)
        upper = tk.Text(pw, height=4)
        lower = ttk.Frame(pw, height=60)
        self.changes = []
        kw.setdefault('on_change', lambda o, h: self.changes.append((o, h)))
        pane = FoldPane(pw, title='Direwolf', give=give, **kw)
        ttk.Label(pane.body, text='head line of the view').pack(anchor='w')
        tk.Text(pane.body, height=3).pack(fill='both', expand=True)
        if give == 'above':
            pw.add(upper, weight=1)
            pw.add(pane, weight=0)
            pw.add(lower, weight=0)
        else:
            pw.add(pane, weight=0)
            pw.add(upper, weight=1)
        pane.attached()
        self.settle(top)
        return top, pw, pane, upper

    def settle(self, top):
        for _ in range(4):
            top.update()


class TestFoldPane(_Tk):
    def test_starts_folded_to_the_grip(self):
        _top, _pw, pane, _upper = self.build()
        self.assertFalse(pane.is_open)
        self.assertLessEqual(pane.winfo_height(), pane.grip_height() + guiCL_fit_tolerance())
        self.assertFalse(pane.body.winfo_ismapped())

    def test_open_gives_the_height_and_the_text_above_shrinks(self):
        top, _pw, pane, upper = self.build(other_min=80)
        before = upper.winfo_height()
        pane.open(120)
        self.settle(top)
        self.assertTrue(pane.is_open)
        self.assertAlmostEqual(pane.winfo_height(), 120, delta=guiCL_fit_tolerance())
        self.assertLess(upper.winfo_height(), before)
        self.assertEqual(self.changes, [], 'open() of the caller is no change of the user')

    def test_click_on_the_grip_toggles_and_reports(self):
        top, _pw, pane, _upper = self.build()
        pane._on_grip_click()
        self.settle(top)
        self.assertTrue(pane.is_open)
        pane._on_grip_click()
        self.settle(top)
        self.assertFalse(pane.is_open)
        self.assertEqual([c[0] for c in self.changes], [True, False])

    def test_too_little_room_keeps_it_folded_and_says_so(self):
        top, _pw, pane, _upper = self.build((780, 200), min_height=100, other_min=120, too_small='too small')
        pane.toggle()
        self.settle(top)
        self.assertFalse(pane.is_open)
        self.assertIn('too small', pane._info_full)
        self.assertEqual(self.changes[-1][0], False)

    def test_window_made_smaller_folds_the_open_pane(self):
        top, _pw, pane, _upper = self.build((780, 400), min_height=100, other_min=150)
        pane.open(120)
        self.settle(top)
        self.assertTrue(pane.is_open)
        top.geometry('780x220')
        self.settle(top)
        self.assertFalse(pane.is_open)
        self.assertEqual(self.changes[-1], (False, 120), 'the open height is kept for later')

    def test_drag_below_the_minimum_folds_drag_up_opens(self):
        top, pw, pane, _upper = self.build((780, 400), min_height=100, other_min=80)
        pane.open(150)
        self.settle(top)
        pw.sashpos(0, pw.sashpos(0) + 90)          # pane 60 px: below the minimum
        self.settle(top)
        pane._after_drag()
        self.settle(top)
        self.assertFalse(pane.is_open)
        pw.sashpos(0, pw.sashpos(0) - 130)         # dragged open from the grip
        self.settle(top)
        pane._after_drag()
        self.settle(top)
        self.assertTrue(pane.is_open)
        self.assertGreaterEqual(pane.winfo_height(), 100 - guiCL_fit_tolerance())

    def test_drag_to_another_height_is_kept(self):
        top, pw, pane, _upper = self.build((780, 400), min_height=100, other_min=80)
        pane.open(110)
        self.settle(top)
        pw.sashpos(0, pw.sashpos(0) - 40)
        self.settle(top)
        pane._after_drag()
        self.assertTrue(pane.is_open)
        self.assertAlmostEqual(pane.height, 150, delta=guiCL_fit_tolerance())
        self.assertEqual(self.changes[-1][0], True)

    def test_give_below_as_the_filter_bar(self):
        top, _pw, pane, upper = self.build(give='below', min_height=40, height=60, other_min=80)
        self.assertLessEqual(pane.winfo_height(), pane.grip_height() + guiCL_fit_tolerance())
        pane.open()
        self.settle(top)
        self.assertAlmostEqual(pane.winfo_height(), 60, delta=guiCL_fit_tolerance())
        self.assertGreater(upper.winfo_height(), 80)

    def test_info_is_cut_with_ellipsis_full_text_kept(self):
        top, _pw, pane, _upper = self.build((600, 330))
        # Windows fit (KOORDINATION>GUI-2-156): with a narrower font (Selawik / Segoe UI) the line fit 600 px whole -
        # the window is made narrower than the text in the label's own font, so the cut is always needed
        import tkinter.font as tkfont
        need = tkfont.Font(root=self.root, font=pane._info_label.cget('font') or 'TkDefaultFont').measure(LONG_INFO)
        top.geometry(f'{min(600, max(200, need * 2 // 3))}x330+0+0')
        pane.set_info(LONG_INFO)
        self.settle(top)
        self.assertLess(pane._info_label.winfo_width(), need)          # the case is there
        shown = pane._info_label.cget('text')
        self.assertTrue(shown.endswith('…'), shown)
        self.assertEqual(pane._info_full, LONG_INFO)

    def test_give_must_be_known(self):
        pw = ttk.PanedWindow(self.root, orient='vertical')
        self.addCleanup(pw.destroy)
        with self.assertRaises(ValueError):
            FoldPane(pw, give='left')


def guiCL_fit_tolerance():
    from gui.gui_classes import guiCL_fit
    return guiCL_fit.TOLERANCE + 2      # sash rounding of ttk


class TestFoldPaneFits(_Tk):
    """ no cut in the grip or the open pane in the monitor column; also with 10 % wider fonts """

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        for width, height in MONITOR_ROOMS:
            for opened in (False, True):
                top, _pw, pane, _upper = self.build((width, height), other_min=100, too_small='too little room')
                pane.set_info(LONG_INFO)
                if opened:
                    pane.open(110)
                self.settle(top)
                rows += [(width, height, opened, row) for row in guiCL_fit.overflow(top)]
                top.destroy()
        return rows

    def test_fits(self):
        self.assertEqual(self.misfits(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)

    def test_grip_is_one_line(self):
        top, _pw, pane, _upper = self.build((600, 330))
        pane.set_info(LONG_INFO)
        self.settle(top)
        self.assertLessEqual(pane.grip.winfo_height(), max(guiCL_pane.GRIP_H, pane._title_label.winfo_reqheight()) + 2)


if __name__ == '__main__':
    unittest.main()
