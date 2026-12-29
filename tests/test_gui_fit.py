"""GUI rule "the main frame does not scroll" (user 21.12.): gui/gui_classes/guiCL_fit.py finds, per tab and
size, where a window's main frame would have to scroll."""
import tkinter as tk
import unittest
from tkinter import ttk

from gui.gui_classes import guiCL_fit as fit
from gui.gui_classes.guiCL_scrollframe import ScrollFrame


class TestFit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.top = tk.Toplevel(self.root)

    def tearDown(self):
        self.top.destroy()

    def notebook(self, parent):
        nb = ttk.Notebook(parent)
        nb.pack(fill='both', expand=True)
        return nb

    def test_only_the_tall_tab_is_reported(self):
        nb = self.notebook(self.top)
        small = ttk.Frame(nb)
        ttk.Label(small, text='few fields').pack()
        tall = ttk.Frame(nb)
        scroll = ScrollFrame(tall)
        scroll.pack(fill='both', expand=True)
        # R81 Mac: aqua keeps a window inside the screen (1440x900 gives at most 1440x762) - the big size is what
        # the screen allows, the content lies between the two sizes; the row height is measured
        max_w, max_h = self.top.maxsize()
        big_w, big_h = min(1536, max_w), min(1200, max_h)
        probe = ttk.Label(scroll.inner, text='row 0')
        probe.pack()
        self.top.update_idletasks()
        row_h = max(1, probe.winfo_reqheight())
        for n in range(1, max(2, (400 + big_h) // 2 // row_h)):    # 800 px at 1200: too tall for 400, fits big_h
            ttk.Label(scroll.inner, text=f'row {n}').pack()
        nb.add(small, text='Small')
        nb.add(tall, text='Tall')
        rows = fit.fit_report(self.top, sizes=((1280, 400), (big_w, big_h)))
        self.assertTrue(rows)
        self.assertEqual({r['tab'] for r in rows}, {'Tall'})
        self.assertEqual({r['size'] for r in rows}, {'1280x400'})
        self.assertGreater(rows[0]['dy'], 100)
        self.assertEqual(nb.index(nb.select()), 0, 'selection restored')

    def test_unknown_scroll_container_on_a_later_tab(self):
        """ DEV-Security (SECURITY>GUI-12): a scroll container of its own (canvas + frame, no needs_scroll) on
        the second tab of a fresh window - the leaves only have their place after a full update() """
        nb = self.notebook(self.top)
        ttk.Label(ttk.Frame(nb), text='first').pack()
        nb.add(nb.winfo_children()[0], text='First')
        page = ttk.Frame(nb)
        canvas = tk.Canvas(page, highlightthickness=0)
        canvas.pack(fill='both', expand=True)
        inner = ttk.Frame(canvas)
        canvas.create_window(0, 0, window=inner, anchor='nw')
        for n in range(40):
            ttk.Checkbutton(inner, text=f'rule {n}').pack(anchor='w')
        nb.add(page, text='Rules')
        rows = fit.fit_report(self.top, sizes=((800, 400),))
        self.assertEqual({r['tab'] for r in rows}, {'Rules'})
        self.assertGreater(rows[0]['dy'], 100)

    def test_cut_off_window_is_reported(self):
        ttk.Frame(self.top, height=900, width=200).pack()
        rows = fit.fit_report(self.top, sizes=((800, 600),))
        self.assertEqual([(r['where'][:7], r['dx'], r['dy']) for r in rows], [('window(', 0, 300)])
        self.assertIn('+300y', fit.fit_line('Test', rows[0]))

    def test_page_cut_by_its_own_frame_is_reported(self):
        """ DEV-Plan-Headless 22.12.: a page too small for its content, a footer below it - the cut widgets are still
        inside the window, only under the footer """
        self.top.geometry('400x300')
        page = ttk.Frame(self.top, height=200, width=300)
        page.pack(side='top', fill='x')
        page.pack_propagate(False)
        page.grid_propagate(False)
        for row in range(12):
            ttk.Label(page, text=f'row {row}').grid(row=row, column=0, sticky='w')
        ttk.Label(self.top, text='footer').pack(side='top')
        self.top.update()
        rows = fit.overflow(self.top)
        self.assertTrue(rows, 'cut page not reported')
        self.assertGreater(rows[0][2], fit.TOLERANCE)

    def test_tiles_squeezed_by_grid_weights_are_reported(self):
        """ PLAN-WIZARD>GUI-3: tiles (frame + label + button) in grid rows with weight get squeezed, pack unmaps
        their children - no single widget sticks out, the frames are just smaller than they ask for """
        self.top.geometry('400x150')
        grid = ttk.Frame(self.top)
        grid.pack(fill='both', expand=True)
        for row in range(6):
            tile = ttk.Frame(grid, relief='ridge', borderwidth=2)
            tile.grid(row=row, column=0, sticky='nsew')
            grid.rowconfigure(row, weight=1)
            ttk.Label(tile, text=f'tile {row}').pack()
            ttk.Button(tile, text='go').pack()
        self.top.update()
        rows = fit.overflow(self.top)
        self.assertTrue(rows, 'squeezed tiles not reported')
        self.assertGreater(rows[0][2], 100)

    def test_a_frame_with_a_text_field_may_be_smaller_than_it_asks(self):
        """ the squeeze rule leaves frames alone that hold something that shrinks (Text asks for 24 lines) """
        self.top.geometry('400x150')
        frame = ttk.Frame(self.top)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='head').pack(side='top')
        tk.Text(frame).pack(fill='both', expand=True)
        self.top.update()
        self.assertEqual(fit.overflow(self.top), [])

    def test_unmapped_window_is_reported_not_empty(self):
        """ DEV-Multicast 22.12.: a transient of the withdrawn root stays unmapped - [] would read as 'fits' """
        dialog = tk.Toplevel(self.root)
        dialog.transient(self.root)
        ttk.Frame(dialog, height=900, width=200).pack()
        try:
            rows = fit.fit_report(dialog, sizes=((800, 600),))
            self.assertEqual(len(rows), 1)
            self.assertIn('NOT MAPPED', rows[0]['where'])
        finally:
            dialog.destroy()

    def test_big_text_fields_shrink_and_do_not_count(self):
        """ the main window: monitor text asks for 30 lines, panes and text shrink - no cut """
        pane = ttk.PanedWindow(self.top, orient='vertical')
        pane.pack(fill='both', expand=True)
        for _ in range(2):
            pane.add(tk.Text(pane, height=30))
        bar = ttk.Frame(self.top)
        bar.pack(side='bottom', fill='x')
        ttk.Button(bar, text='OK').pack()
        self.assertEqual(fit.fit_report(self.top, sizes=((800, 400),)), [])

    def test_notebooks_side_by_side_one_after_the_other(self):
        for _ in range(2):
            nb = ttk.Notebook(self.top)
            nb.pack(side='left', fill='both', expand=True)
            for n in range(3):
                nb.add(ttk.Frame(nb), text=f'T{n}')
        self.top.update()
        self.assertEqual(len(list(fit.each_tab(self.top))), 6)

    def test_nested_tabs_have_a_path(self):
        outer = self.notebook(self.top)
        page = ttk.Frame(outer)
        outer.add(page, text='Ports')
        inner = self.notebook(page)
        for name, height in (('P0', 50), ('P1', 900)):
            frame = ttk.Frame(inner)
            ttk.Frame(frame, height=height, width=50).pack()
            inner.add(frame, text=name)
        rows = fit.fit_report(self.top, sizes=((600, 500),))
        self.assertEqual([r['tab'] for r in rows], ['Ports > P1'])

    def test_other_windows_are_not_part_of_this_one(self):
        child = tk.Toplevel(self.top)
        ttk.Frame(child, height=900, width=200).pack()
        ttk.Label(self.top, text='small').pack()
        self.assertEqual(fit.fit_report(self.top, sizes=((400, 300),)), [])
        child.destroy()

    def test_lists_scroll_inside_and_do_not_count(self):
        lb = tk.Listbox(self.top, height=5)
        lb.pack(fill='both', expand=True)
        for n in range(500):
            lb.insert('end', n)
        self.assertEqual(fit.fit_report(self.top, sizes=((400, 300),)), [])



class TestFormScrolls(unittest.TestCase):
    """ user 22.12.: every Canvas with an embedded frame is a form scroll container; lists/text are not """
    def setUp(self):
        try:
            self.top = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.top.geometry('400x300+0+0')

    def tearDown(self):
        self.top.destroy()

    def test_hand_made_canvas_scroller_found_and_tall_one_scrolls(self):
        canvas = tk.Canvas(self.top, width=200, height=100)
        canvas.pack(fill='both', expand=True)
        inner = ttk.Frame(canvas)
        canvas.create_window(0, 0, window=inner, anchor='nw')
        for n in range(40):
            ttk.Label(inner, text=f'row {n}').pack()
        tk.Text(self.top, height=50).pack()            # scrolls itself: no form container
        rows = fit.scroll_report(self.top, sizes=((400, 300),))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['scrolls'])
        self.assertGreater(rows[0]['dy'], 0)
        self.assertIn('SCROLL', fit.scroll_line('win', rows[0]))
        self.assertTrue(fit.scroll_line('win', rows[0]).endswith('BAR'))

    def test_small_content_has_room(self):
        canvas = tk.Canvas(self.top)
        canvas.pack(fill='both', expand=True)
        inner = ttk.Frame(canvas)
        canvas.create_window(0, 0, window=inner, anchor='nw')
        ttk.Label(inner, text='one').pack()
        rows = fit.scroll_report(self.top, sizes=((400, 300),))
        self.assertEqual([r['scrolls'] for r in rows], [False])
        self.assertTrue(fit.scroll_line('win', rows[0]).endswith('room'))

    def test_plain_canvas_is_no_container(self):
        tk.Canvas(self.top).pack()
        self.assertEqual(fit.form_scrolls(self.top), [])

if __name__ == '__main__':
    unittest.main()
