"""
Mac fit F1 (R82, MAC_FIT_R82): Digipeater > basic settings was 52..97 px too wide on aqua in every language - each
group hint wrapped at a fixed 440 px, so the two uniform columns asked for 2 x 440 px plus padding. The hints now
start at HINT_WRAP_MIN (they do not set the width) and wrap at the width their group really gets. Needs a display
(xvfb).
"""
import cli  # noqa: F401  (import order)
import tkinter as tk
import unittest
from tkinter import ttk


def hints(widget):
    """ the group hints: labels inside a LabelFrame with a wrap length """
    found = []
    for child in widget.winfo_children():
        if isinstance(child, ttk.Label) and isinstance(child.master, ttk.LabelFrame) \
                and str(child.cget('wraplength')) not in ('', '0'):
            found.append(child)
        found += hints(child)
    return found


class DigiHintWrap(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)

    def _tab(self):
        from gui.settings.guiDigiSettings import DIGI_cfg_Tab
        tab = DIGI_cfg_Tab(self.root, {})
        tab.pack(fill='both', expand=True)
        return tab

    def test_hints_do_not_set_the_width(self):
        from gui.settings import guiDigiSettings as mod
        tab = self._tab()
        found = hints(tab)
        self.assertGreaterEqual(len(found), 6)          # mode, via, limits, more, ui, tnn
        for hint in found:
            self.assertEqual(int(hint.cget('wraplength')), mod.HINT_WRAP_MIN, hint)

    def test_hints_wrap_at_the_group_width(self):
        from gui.settings import guiDigiSettings as mod
        self.root.geometry('1000x600')
        tab = self._tab()
        for _ in range(3):
            self.root.update()
        basic = [h for h in hints(tab) if h.winfo_ismapped()]
        self.assertTrue(basic)
        for hint in basic:
            group = hint.master.winfo_width()
            self.assertGreater(group, mod.HINT_WRAP_MIN + mod.HINT_WRAP_PAD)
            self.assertEqual(int(hint.cget('wraplength')), group - mod.HINT_WRAP_PAD, hint)
            self.assertLessEqual(hint.winfo_reqwidth(), group, hint)


if __name__ == '__main__':
    unittest.main()
