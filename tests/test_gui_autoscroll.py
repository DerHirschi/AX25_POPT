import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""G5: autoscroll for monitor, QSO and dual-port – follow while at the end, otherwise stay + hint."""
import tkinter as tk
import unittest

from gui.gui_classes.autoscroll_model import AutoScrollState, is_end, count_lines
from gui.gui_classes.guiCL_autoscroll import AutoScroll


class TestModel(unittest.TestCase):
    def test_decision(self):
        st = AutoScrollState()
        self.assertTrue(st.after_insert(always=False, new_lines=3))       # follows from the start
        st.view_changed(end_visible=False)                                  # user scrolled up
        self.assertFalse(st.after_insert(always=False, new_lines=3))
        self.assertFalse(st.after_insert(always=False, new_lines=2))
        self.assertEqual(st.pending, 5)
        self.assertTrue(st.after_insert(always=True, new_lines=1))
        self.assertEqual(st.pending, 0)
        st.after_insert(False, 4)
        st.view_changed(end_visible=True)                                   # back at the end
        self.assertTrue(st.following)
        self.assertEqual(st.pending, 0)
        st.view_changed(False)
        st.at_end()
        self.assertTrue(st.following)

    def test_helpers(self):
        self.assertTrue(is_end(1.0))
        self.assertTrue(is_end('0.99999'))
        self.assertFalse(is_end(0.8))
        self.assertTrue(is_end(None))
        self.assertEqual(count_lines('a\nb\n'), 2)
        self.assertEqual(count_lines(''), 0)


class TestWidget(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.geometry('300x200')
        frame = tk.Frame(self.root)
        frame.pack(fill='both', expand=True)
        self.txt = tk.Text(frame, height=5)
        self.txt.pack(fill='both', expand=True)
        self.always = False
        self.sc = AutoScroll([self.txt], always=lambda: self.always, hint_text=lambda n: f'{n} new')
        self.txt.configure(yscrollcommand=self.sc.on_yview)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def add(self, n):
        was = self.sc.at_end()
        self.txt.insert('end', ''.join(f'line {i}\n' for i in range(n)))
        self.sc.after_insert(was, n)
        self.root.update()

    def test_follows_at_end(self):
        self.add(50)
        self.assertTrue(self.sc.at_end())
        self.add(10)
        self.assertTrue(self.sc.at_end())
        self.assertEqual(self.sc.pending, 0)
        self.assertFalse(self.sc._hint_shown)

    def test_stays_when_scrolled_up_and_shows_hint(self):
        self.add(50)
        self.txt.yview('10.0')
        self.root.update()
        top = self.txt.index('@0,0')
        self.add(7)
        self.assertEqual(self.txt.index('@0,0'), top)        # did not jump
        self.assertEqual(self.sc.pending, 7)
        self.assertTrue(self.sc._hint_shown)
        self.assertEqual(self.sc._hint.cget('text'), '7 new')
        self.sc._hint.invoke()                              # "to the end"
        self.root.update()
        self.assertTrue(self.sc.at_end())
        self.assertEqual(self.sc.pending, 0)
        self.assertFalse(self.sc._hint_shown)

    def test_scrolling_back_to_end_clears_hint(self):
        self.add(50)
        self.txt.yview('5.0')
        self.root.update()
        self.add(3)
        self.assertTrue(self.sc._hint_shown)
        self.txt.see('end')
        self.root.update()
        self.assertFalse(self.sc._hint_shown)
        self.add(2)
        self.assertTrue(self.sc.at_end())                   # follows again

    def test_always_jumps(self):
        self.add(50)
        self.txt.yview('5.0')
        self.root.update()
        self.always = True
        self.add(1)
        self.assertTrue(self.sc.at_end())

    def test_insert_mark_does_not_matter(self):
        """Before (M4): a click into the text (INSERT mark) decided about scrolling."""
        self.add(50)
        self.txt.mark_set('insert', '1.0')
        self.add(5)
        self.assertTrue(self.sc.at_end())

    def test_cut_top_keeps_reading_position(self):
        for i in range(100):
            self.txt.insert('end', f'L{i}\n')
        self.root.update()
        self.txt.yview('40.0')
        self.root.update()
        first_visible = self.txt.get('@0,0', '@0,0 lineend')
        self.sc.cut_top(20)
        self.root.update()
        self.assertEqual(self.txt.get('1.0', '1.0 lineend'), 'L20')
        self.assertEqual(self.txt.get('@0,0', '@0,0 lineend'), first_visible)

    def test_many_inserts_in_one_tick_keep_following(self):
        """Tk updates yview() only on redraw: several inserts without update must not stop following."""
        self.add(50)
        for _ in range(10):
            self.txt.insert('end', 'x\n')
            self.sc.after_insert(self.sc.at_end(), 1)                    # no update in between
        self.root.update()
        self.assertTrue(is_end(self.txt.yview()[1]))
        self.assertEqual(self.sc.pending, 0)
        self.assertFalse(self.sc._hint_shown)

    def test_shrinking_the_window_is_not_a_user_scroll(self):
        """Tk keeps the top line on a resize, so the end leaves the view: must still follow, no hint."""
        self.root.geometry('300x400')
        self.add(80)
        self.assertTrue(is_end(self.txt.yview()[1]))
        self.root.geometry('300x120')
        self.root.update()
        self.add(1)
        self.assertTrue(is_end(self.txt.yview()[1]))
        self.assertEqual(self.sc.pending, 0)
        self.assertFalse(self.sc._hint_shown)

    def test_cut_top_at_end_stays_at_end(self):
        self.add(100)
        self.sc.cut_top(30)
        self.root.update()
        self.assertTrue(self.sc.at_end())

    def test_two_texts_scroll_together(self):
        t2 = tk.Text(self.root, height=3)
        t2.pack(before=self.txt.master)
        self.root.geometry('300x300')
        sc = AutoScroll([self.txt, t2], always=lambda: False, hint_text=str)
        for t in (self.txt, t2):
            t.insert('end', ''.join(f'{i}\n' for i in range(60)))
        sc.to_end()
        self.root.update()
        self.assertTrue(is_end(self.txt.yview()[1]) and is_end(t2.yview()[1]))


if __name__ == '__main__':
    unittest.main()
