"""GUI-193 (R60, Testwache): the sash between the folder tree and the list of the message center lands where the
first layout puts it, not where the timing of the first map leaves it, and it never stands so far right that the
list's fixed columns are cut (at 1040x500 a sash at 420 px cut the list by ~25 px in every language).
Calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest

import test_gui_msgcenter_window as _cw
from tests.display_ok import display_ok

SIZES = ((1040, 500), (1536, 810))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSash(_cw._Base):
    def at(self, win, size):
        win.geometry('{}x{}'.format(*size))
        win.update()

    def list_cut(self, win):
        from gui.gui_classes import guiCL_fit
        return [c for c in guiCL_fit.tree_cuts(win) if c[0] == str(win._list)]

    def test_the_list_fits_with_the_sash_at_420(self):
        """ the red run of the Testwache, behaviour only: sash at 420, the window at its sizes, the list not cut """
        from gui.gui_classes import guiCL_fit
        win = self.open()
        win.show('pms_in')
        self.pump(win)
        self.at(win, SIZES[0])
        win._split.sashpos(0, 420)
        win.update()
        bad = [r for r in guiCL_fit.fit_report(win, sizes=SIZES) if str(win._list) in str(r['where'])]
        self.assertEqual(bad, [])

    def test_a_sash_far_right_is_pulled_back(self):
        """ the red run: the sash at 420 (timing, or the user drags it) - the list still fits, in both folders """
        win = self.open()
        for folder in ('pms_in', 'fwd_q'):
            if not win._tree.exists(folder):
                continue
            win.show(folder)
            self.pump(win)
            for size in SIZES:
                self.at(win, size)
                win._split.sashpos(0, 420)
                win.update()
                self.assertLessEqual(win._split.sashpos(0), win.sash_max(), (folder, size))
                self.assertEqual(self.list_cut(win), [], (folder, size))
                win._split.sashpos(0, 900)          # far right, as a drag would put it
                win.update()
                self.assertEqual(self.list_cut(win), [], (folder, size))

    def test_first_layout_places_the_sash(self):
        """ wherever Tk left the sash before the first layout, it ends where the tree wants it """
        for size in SIZES:
            win = self.open()
            self.at(win, size)
            want = win.sash_want()
            self.assertEqual(win._split.sashpos(0), min(want, win.sash_max()), size)
            win._sash_placed = False                # as if the first layout came only now, the sash elsewhere
            win._split.sashpos(0, 420)
            win._sash_layout()
            win.update()
            self.assertEqual(win._split.sashpos(0), min(want, win.sash_max()), size)
            win.destroy_win()

    def test_a_drag_to_the_left_stays(self):
        """ the clamp only pulls back: a narrower tree the user made is left alone """
        win = self.open()
        self.at(win, SIZES[0])
        win._split.sashpos(0, 150)
        win.update()
        self.at(win, SIZES[1])
        self.assertEqual(win._split.sashpos(0), 150)


if __name__ == '__main__':
    unittest.main()
