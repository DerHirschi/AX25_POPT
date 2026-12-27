"""
R73 (live 2.127.90, KOORDINATION PRIO): the beacon text (guiBeaconSettings.BeaconTab._update_byte_c_var_bind)
deleted and inserted the whole text on every key - the cursor jumped to the end, typing in the middle was not
possible. The station texts (guiStationSettings._chk_umbruch) did the same whenever the wrap changed a line.
Now: only when the wrap changes something, cursor (INSERT) and view (yview) kept; the 256-byte cap of the beacon
takes the characters just typed and leaves the cursor where it is.
"""
import tkinter as tk
import unittest
from types import SimpleNamespace

from fnc.str_fnc import zeilenumbruch_lines
from gui.gui_classes.guiCL_text_keep import cut_before_cursor, map_offset, replace_keeping_cursor
from gui.settings.guiBeaconSettings import BeaconTab
from gui.settings.guiStationSettings import StatSetTab

WORDS = ' '.join(f'word{i:02d}' for i in range(30))          # one line of 209 characters, wrapped at 79


class MapTest(unittest.TestCase):
    def test_the_wrap_keeps_every_other_character(self):
        new = zeilenumbruch_lines(WORDS)
        self.assertIn('\n', new)
        for offset in range(len(WORDS) + 1):
            j = map_offset(WORDS, new, offset)
            self.assertEqual(new[:j].replace('\n', ' '), WORDS[:offset], offset)

    def test_hard_break_adds_a_character(self):
        old = 'x' * 100
        new = zeilenumbruch_lines(old)
        self.assertEqual(new, 'x' * 79 + '\n' + 'x' * 21)
        self.assertEqual(map_offset(old, new, 90), 91)
        self.assertEqual(map_offset(old, new, 10), 10)


class TextCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.text = tk.Text(self.root, width=82, height=8)
        self.text.pack()

    def fill(self, text, cursor):
        self.text.delete('1.0', tk.END)
        self.text.insert('1.0', text)
        self.text.mark_set(tk.INSERT, f'1.0+{cursor}c')

    def cursor(self) -> int:
        return len(self.text.get('1.0', tk.INSERT))

    def content(self) -> str:
        return self.text.get('1.0', tk.END)[:-1]

    def type(self, chars):
        self.text.insert(tk.INSERT, chars)


class BeaconTest(TextCase):
    def key(self):
        self.count = tk.StringVar(self.root)
        fake = SimpleNamespace(b_text_ent=self.text, _byte_count_var=self.count, _need_reinit=False)
        BeaconTab._update_byte_c_var_bind(fake)
        return fake

    def test_typing_in_the_middle_keeps_the_cursor(self):
        self.fill('MD2ABC beacon text\nsecond line', 7)
        self.type('X')
        fake = self.key()
        self.assertEqual(self.content(), 'MD2ABC Xbeacon text\nsecond line')
        self.assertEqual(self.cursor(), 8)
        self.assertTrue(fake._need_reinit)
        self.assertEqual(self.count.get(), '31/256 Bytes')

    def settled_top(self) -> str:
        """ the first line shown, once Tk stopped moving it (mapping the window settles the view late) """
        last = None
        for _ in range(20):
            self.root.update()
            top = self.text.index('@0,0')
            if top == last:
                return top
            last = top
        return last

    def test_a_wrap_keeps_the_cursor_at_its_character(self):
        self.fill(WORDS[:120], 20)
        self.type('Q')
        self.key()
        self.assertIn('\n', self.content())
        self.assertEqual(self.content()[self.cursor() - 1], 'Q')           # right after what was typed

    def test_the_view_stays(self):
        lines = '\n'.join(f'line {i}' for i in range(30))         # 229 bytes: under the cap (it would cut)
        self.assertLess(len(lines), 256)
        self.fill(lines, len('\n'.join(f'line {i}' for i in range(20))))
        self.root.deiconify()
        self.text.yview('15.0')                         # well below the top (fractions are only estimates)
        top = self.settled_top()
        self.assertGreater(int(top.split('.')[0]), 5)
        self.key()
        self.assertEqual(self.settled_top(), top)

    def test_the_256_cap_takes_what_was_just_typed(self):
        base = ('abcdefgh ' * 29)[:256]
        self.fill(base, 100)
        self.type('XYZ')
        self.key()
        self.assertEqual(len(self.content()), 256)
        self.assertEqual(self.content().replace('\n', ' '), base)       # XYZ gone, only wrapped again
        self.assertEqual(self.cursor(), 100)
        self.assertEqual(self.count.get(), '256/256 Bytes')

    def test_cut_without_room_before_the_cursor_takes_the_end(self):
        self.fill('abcdef', 1)
        cut_before_cursor(self.text, 3)
        self.assertEqual((self.content(), self.cursor()), ('bcd', 0))

    def test_unchanged_text_is_not_rewritten(self):
        self.fill('MD2ABC', 3)
        self.text.edit_modified(False)
        self.assertFalse(replace_keeping_cursor(self.text, 'MD2ABC'))
        self.assertFalse(self.text.edit_modified())


class KeysTest(TextCase):
    """ KOORDINATION (user): arrows, Home/End, Shift selection and paste in the middle - the handler runs on every
        KeyRelease as on the page (b_text_ent.bind('<KeyRelease>', ...), <<Paste>> after Tk's own binding) """

    def setUp(self):
        super().setUp()
        self.count = tk.StringVar(self.root)
        self.fake = SimpleNamespace(b_text_ent=self.text, _byte_count_var=self.count, _need_reinit=False)
        self.text.bind('<KeyRelease>', lambda e: BeaconTab._update_byte_c_var_bind(self.fake))
        self.root.deiconify()
        self.text.focus_force()
        self.root.update()

    def press(self, key, state=None):
        kw = {} if state is None else {'state': state}
        self.text.event_generate(f'<KeyPress-{key}>', when='tail', **kw)
        self.text.event_generate(f'<KeyRelease-{key}>', when='tail', **kw)
        self.root.update()

    def test_arrows_home_end_and_shift_selection(self):
        self.fill('MD2ABC beacon\nsecond line here', 3)
        self.root.update()
        if self.root.focus_get() is not self.text:
            self.skipTest('no keyboard focus on this display')
        self.press('Right')
        self.assertEqual(self.text.index(tk.INSERT), '1.4')
        self.press('Left')
        self.press('Left')
        self.assertEqual(self.text.index(tk.INSERT), '1.2')
        self.press('Down')
        self.assertEqual(self.text.index(tk.INSERT), '2.2')
        self.press('End')
        self.assertEqual(self.text.index(tk.INSERT), '2.16')
        self.press('Home')
        self.assertEqual(self.text.index(tk.INSERT), '2.0')
        self.press('Up')
        self.assertEqual(self.text.index(tk.INSERT), '1.0')
        self.press('Right', state=1)                    # Shift: selects, the selection stays
        self.press('Right', state=1)
        self.assertEqual(self.text.get(tk.SEL_FIRST, tk.SEL_LAST), 'MD')
        self.assertEqual(self.text.index(tk.INSERT), '1.2')
        self.press('x')                                 # typing over the selection, cursor after it
        self.assertEqual(self.content(), 'x2ABC beacon\nsecond line here')
        self.assertEqual(self.text.index(tk.INSERT), '1.1')

    def test_paste_in_the_middle_keeps_the_cursor_after_it(self):
        self.fill('MD2ABC beacon text', 7)
        self.root.clipboard_clear()
        self.root.clipboard_append('PASTED ')
        self.text.event_generate('<<Paste>>')
        BeaconTab._update_byte_c_var_bind(self.fake)    # BeaconTab._after_edit runs it after Tk's paste
        self.assertEqual(self.content(), 'MD2ABC PASTED beacon text')
        self.assertEqual(self.text.index(tk.INSERT), '1.14')

    def test_long_paste_wraps_and_the_cursor_follows(self):
        self.fill('start end', 6)
        self.root.clipboard_clear()
        self.root.clipboard_append(WORDS[:100] + ' ')
        self.text.event_generate('<<Paste>>')
        BeaconTab._update_byte_c_var_bind(self.fake)
        self.assertIn('\n', self.content())
        self.assertEqual(self.content()[self.cursor():], 'end')


class StationTest(TextCase):
    def test_the_station_texts_keep_the_cursor(self):
        count = tk.StringVar(self.root)
        fake = SimpleNamespace(_update_bytes_counter=StatSetTab._update_bytes_counter)
        self.fill(WORDS[:120], 30)
        self.type('Q')
        StatSetTab._chk_umbruch(fake, self.text, count)
        self.assertIn('\n', self.content())
        self.assertEqual(self.content()[self.cursor() - 1], 'Q')
        self.assertEqual(count.get(), '121 Bytes')


if __name__ == '__main__':
    unittest.main()
