"""ScrollNotebook (KOORDINATION>GUI-2-151, user 29.12.: per-object tabs keep their row, arrows ◀ ▶ when it overflows,
the active tab always shown, the look hardly changes): gui/gui_classes/guiCL_scroll_notebook.py.

  * window(): the pure choice of the shown tabs - the selected one inside, filled to the right, room left over
    takes tabs from the left
  * the widget in every theme (built-in + awthemes on the test hosts, tests/fit_themes): 12 tabs with long RU / FR
    names in a narrow window - arrows, the selected tab shown, the shown row not cut (guiCL_fit.tab_cuts empty);
    counter-check: a plain ttk.Notebook in the same place IS reported by tab_cuts
  * notebook-compatible: add / insert / select / tab / forget / hide, tab(.., 'state') answers the caller's state,
    a tab the caller hid stays hidden, select() of a paged-out tab shows it, <<NotebookTabChanged>>
  * arrows / Ctrl+Page Up/Down / wheel page by selecting the tab before / after; a wide window: no arrows, all shown
Calls MD<n>xxx.
"""
import os
import sys
import tkinter as tk
import unittest
from tkinter import ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fit_themes  # noqa: E402
from gui.gui_classes import guiCL_fit as fit  # noqa: E402
from gui.gui_classes import guiCL_scroll_notebook as snb  # noqa: E402

RU = ['{} · Порт длинное имя MD{}ABC'.format(i, i % 9 + 1) for i in range(12)]
FR = ['{} · Port très long nom MD{}XYZ'.format(i, i % 9 + 1) for i in range(12)]


class TestWindow(unittest.TestCase):
    def test_all_fit(self):
        self.assertEqual(snb.window([50] * 4, 1000, 0, 2), (0, 3))

    def test_selected_always_inside(self):
        for selected in range(10):
            first, last = snb.window([100] * 10, 330, 0, selected)
            self.assertTrue(first <= selected <= last, selected)
            self.assertLessEqual(100 * (last - first + 1) + snb.SELECTED_EXPAND, 330)

    def test_keeps_first_while_selected_inside(self):
        self.assertEqual(snb.window([100] * 10, 330, 4, 5), (4, 6))     # no jump while the selected one is shown

    def test_room_at_the_end_takes_tabs_from_the_left(self):
        self.assertEqual(snb.window([100] * 10, 330, 9, 9), (7, 9))

    def test_margin_and_one_wide_tab(self):
        self.assertEqual(snb.window([400, 50, 50], 300, 0, 0, margin=2), (0, 0))   # too wide alone: still shown
        self.assertEqual(snb.window([], 300, 0, 0), (0, -1))


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestScrollNotebook(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.geometry('520x200')
        self.style = ttk.Style(self.root)
        self.themes = fit_themes.ready(self.style)

    def book(self, texts, cls=snb.ScrollNotebook):
        nb = cls(self.root)
        pages = []
        for text in texts:
            page = ttk.Frame(nb, width=20, height=20)
            nb.add(page, text=text)
            pages.append(page)
        nb.pack(fill='both', expand=True)
        self.settle()
        return nb, pages

    def settle(self):
        for _ in range(3):
            self.root.update()

    def test_overflow_in_every_theme_and_language(self):
        """ 12 long RU / FR tabs in 520 px: arrows, selected shown, the row as shown is not cut; counter-check:
            the plain notebook there is reported by tab_cuts """
        for theme in self.themes:
            self.style.theme_use(theme)
            for texts in (RU, FR):
                with self.subTest(theme=theme, lang=texts[0][4:8]):
                    nb, pages = self.book(texts)
                    self.assertTrue(nb.overflowing())
                    self.assertEqual(fit.tab_cuts(self.root), [])
                    self.assertTrue(nb._arrows.winfo_ismapped())
                    for index in (11, 5, 0):
                        nb.select(pages[index])
                        self.settle()
                        self.assertIn(str(pages[index]), nb.shown_tabs())
                        self.assertEqual(fit.tab_cuts(self.root), [], index)
                        self.assertLessEqual(nb._arrows.winfo_x() + nb._arrows.winfo_width(), nb.winfo_width())
                    nb.destroy()
                    plain, _ = self.book(texts, cls=ttk.Notebook)
                    self.assertNotEqual(fit.tab_cuts(self.root), [], 'counter-check: the plain notebook is cut')
                    plain.destroy()

    def test_wide_window_no_arrows(self):
        nb, pages = self.book(FR)
        self.root.geometry('4000x200')
        self.settle()
        self.assertFalse(nb.overflowing())
        self.assertEqual(nb.shown_tabs(), [str(p) for p in pages])
        self.assertFalse(nb._arrows.winfo_ismapped())
        self.root.geometry('520x200')
        self.settle()
        self.assertTrue(nb.overflowing())
        self.assertEqual(fit.tab_cuts(self.root), [])

    def test_caller_width_wider_than_the_room(self):
        """ Port / beacon settings ask width=win_width-40: wider than the room it is capped (tab_cuts saw 21 px) """
        nb = snb.ScrollNotebook(self.root, width=2000)
        for text in ('A', 'B'):
            nb.add(ttk.Frame(nb, width=20, height=20), text=text)
        nb.pack(fill='both', expand=True)
        self.settle()
        self.assertFalse(nb.overflowing())
        self.assertEqual(fit.tab_cuts(self.root), [])
        self.root.geometry('4000x200')
        self.settle()
        self.assertEqual(int(str(nb.cget('width'))), 2000)                # room enough: the caller's width again

    def test_few_tabs_plain(self):
        nb, pages = self.book(['A', 'B', 'C'])
        self.assertFalse(nb.overflowing())
        self.assertEqual(len(nb.shown_tabs()), 3)

    def test_notebook_compatible(self):
        nb, pages = self.book(RU)
        changed = []
        nb.bind('<<NotebookTabChanged>>', lambda _e: changed.append(nb.index('current')), add='+')
        out = [p for p in pages if str(p) not in nb.shown_tabs()]
        self.assertTrue(out)
        self.assertEqual(nb.tab(out[0], 'state'), 'normal')                 # paging is not the caller's state
        self.assertEqual(nb.tab(out[0])['state'], 'normal')
        nb.select(out[-1])
        self.settle()
        self.assertEqual(nb.select(), str(out[-1]))
        self.assertIn(nb.index(out[-1]), changed)
        nb.tab(pages[3], state='hidden')                                    # the caller hides one: stays hidden
        nb.hide(pages[4])
        nb.select(pages[0])
        self.settle()
        self.assertNotIn(str(pages[3]), nb.shown_tabs())
        self.assertEqual(nb.tab(pages[3], 'state'), 'hidden')
        self.root.geometry('4000x200')
        self.settle()
        self.assertNotIn(str(pages[3]), nb.shown_tabs())                    # also when all would fit
        self.assertNotIn(str(pages[4]), nb.shown_tabs())
        nb.tab(pages[3], state='normal')
        self.settle()
        self.assertIn(str(pages[3]), nb.shown_tabs())
        nb.tab(pages[5], text='MD1ABC')                                     # a new text is measured again
        nb.forget(pages[11])
        page = ttk.Frame(nb)
        nb.insert(0, page, text='MD2ABC')
        self.root.geometry('520x200')
        self.settle()
        self.assertEqual(nb.tabs()[0], str(page))
        self.assertEqual(fit.tab_cuts(self.root), [])
        self.assertEqual(len(nb.tabs()), 12)

    def test_add_restores_a_hidden_tab(self):
        """ KOORDINATION>GUI-304: ttk's add() of a hidden tab restores it (the side frame shows a page or a group
            so) - the notebook counts it as shown again """
        nb, pages = self.book(['A', 'B', 'C'])
        nb.hide(pages[1])
        self.settle()
        self.assertNotIn(str(pages[1]), nb.shown_tabs())
        nb.add(pages[1])
        self.settle()
        self.assertEqual(nb.tab(pages[1], 'state'), 'normal')
        self.assertIn(str(pages[1]), nb.shown_tabs())
        nb.tab(pages[2], state='hidden')
        nb.add(pages[2], state='hidden')                                    # with a state: that one counts
        self.settle()
        self.assertNotIn(str(pages[2]), nb.shown_tabs())

    def test_arrows_keys_and_wheel_select_neighbours(self):
        nb, pages = self.book(RU)
        nb.select(pages[0])
        self.settle()
        self.assertEqual(str(nb._prev.state()), "('disabled',)")
        nb._next.invoke()
        self.settle()
        self.assertEqual(nb.index('current'), 1)
        pages[1].focus_force()
        self.settle()
        pages[1].event_generate('<Control-Next>')
        self.settle()
        self.assertEqual(nb.index('current'), 2)
        nb.focus_force()
        self.settle()
        nb.event_generate('<Control-Prior>')
        self.settle()
        self.assertEqual(nb.index('current'), 1)
        for _ in range(20):
            nb.step(1)
        self.settle()
        self.assertEqual(nb.index('current'), 11)
        self.assertEqual(str(nb._next.state()), "('disabled',)")
        self.assertIn(str(pages[11]), nb.shown_tabs())
        nb.event_generate('<Button-4>', x=5, y=5)                         # wheel up over the tab row
        self.settle()
        self.assertEqual(nb.index('current'), 10)
        nb.event_generate('<Button-5>', x=5, y=150)                       # over the page: not paged
        self.settle()
        self.assertEqual(nb.index('current'), 10)

    def test_keys_only_for_the_innermost(self):
        outer, pages = self.book(['A', 'B'])
        inner = snb.ScrollNotebook(pages[0])
        inner_pages = [ttk.Frame(inner) for _ in range(3)]
        for i, page in enumerate(inner_pages):
            inner.add(page, text=f'I{i}')
        inner.pack()
        self.settle()
        inner_pages[0].focus_force()
        self.settle()
        inner_pages[0].event_generate('<Control-Next>')
        self.settle()
        self.assertEqual(inner.index('current'), 1)
        self.assertEqual(outer.index('current'), 0)

    def test_window_by_content_does_not_shrink(self):
        """ a window sized by its content (no geometry) but limited: hiding tabs must not shrink it step by step """
        top = tk.Toplevel(self.root)
        nb = snb.ScrollNotebook(top)
        for text in RU:
            nb.add(ttk.Frame(nb, width=20, height=20), text=text)
        # the limit from the measured tabs (R82 vps: a RU tab is 234 px there, two did not fit into 500): room for
        # two and a half tabs and the arrows, whatever the fonts of the host
        widths, margin = nb._widths(nb._shown_by_caller())
        nb._arrows.update_idletasks()
        top.maxsize(int(margin + 2.5 * max(widths) + nb._arrows.winfo_reqwidth() + snb.SELECTED_EXPAND + 8), 300)
        nb.pack(fill='both', expand=True)
        self.settle()
        width = top.winfo_width()
        self.settle()
        self.assertGreaterEqual(top.winfo_width(), width - 2)
        self.assertGreaterEqual(len(nb.shown_tabs()), 2)


if __name__ == '__main__':
    unittest.main()
