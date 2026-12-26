""" APRS symbols in the text monitor (GUI-103 point 6): the image of the MH / map icon table, inserted backwards so
the offsets stay right; off with the switch or without APRS decoding. R69 (user wish): in the SYMBOL line of the
APRS block, no longer in front of the frame header. Calls MD<n>xxx. """
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.guiMain import mon_format
from gui.guiMain.frames import guiMain_MonFrame as mf


class TestKey(unittest.TestCase):
    def test_position_packet_has_a_symbol(self):
        frame = {'ctl_flag': 'UI', 'from_call_str': 'MD1ABC', 'to_call_str': 'APRS', 'via_calls_str_c_bit': [],
                 'payload': b'!4903.50N/07201.75W-Test'}
        self.assertIsNotNone(mon_format.aprs_symbol_key(frame))

    def test_no_symbol(self):
        self.assertIsNone(mon_format.aprs_symbol_key({'ctl_flag': 'I', 'payload': b'!4903.50N/07201.75W-'}))
        self.assertIsNone(mon_format.aprs_symbol_key({'ctl_flag': 'UI', 'payload': b'\xff\xfe broken'}))

    def test_symbol_offsets(self):
        """ the offset of the SYMBOL field per frame (None without the line), counted in the whole batch """
        from ax25aprs.aprs_dec import SYMBOL_FIELD
        at = []
        frames = [{'nr': 0}, {'nr': 1}, {'nr': 2}]
        head = '┌──┴─▶ APRS▽    : MD1ABC\n'
        texts = ['ab\n', f"hd\n{head}{SYMBOL_FIELD}(/-)\n", f"{head}{SYMBOL_FIELD}(/>)\n"]
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=texts):
            text, _spans = mon_format.format_batch(frames, {}, None, at)
        self.assertEqual(text, ''.join(texts))
        self.assertIsNone(at[0])
        self.assertEqual(text[at[1]:at[1] + 4], '(/-)')
        self.assertEqual(text[at[2]:at[2] + 4], '(/>)')

    def test_real_frame_symbol_in_the_block_not_the_header(self):
        """ a real position frame through the monitor text: the offset sits in the SYMBOL line, not on line 1 """
        frame = {'ctl_flag': 'UI', 'from_call_str': 'MD1ABC', 'to_call_str': 'APDW17', 'via_calls_str_c_bit': [],
                 'payload': b'!4903.50N/07201.75W-Test', 'nr': 0}
        at = []
        head = 'DW 12:00:00: MD1ABC to APDW17 ctl UI\n'
        from ax25aprs.aprs_dec import format_aprs_f_monitor
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=lambda f, c: head + format_aprs_f_monitor(f)):
            text, _spans = mon_format.format_batch([frame], {}, None, at)
        self.assertGreater(at[0], len(head))
        line = text[:at[0]].rsplit('\n', 1)[1]
        self.assertTrue(line.startswith('├►SYMBOL'))
        self.assertEqual(text[at[0]:at[0] + 4], '(/-)')


class TestInsert(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.text = tk.Text(self.root)
        self.img = tk.PhotoImage(master=self.root, width=4, height=4)
        self.sym = NS(value=True, get=lambda: self.sym.value)
        self.dec = NS(value=True, get=lambda: self.dec.value)
        icons = NS(get_aprs_icon_tab_16=lambda: {('/', '-'): self.img})
        self.mon = NS(mon_txt=self.text, _mon_aprs_sym_var=self.sym, _mon_dec_aprs_var=self.dec,
                      _gui_root=NS(guiIcon=icons))

    def tearDown(self):
        self.root.destroy()

    def run_batch(self, at=(10, None, 32)):
        self.text.insert('end', 'old\n')
        end_idx = self.text.index('end-1c')
        # frame 0: head + SYMBOL line (offset 10 = after 'S: '), frame 1 no line, frame 2: head + line (32)
        self.text.insert('end', 'head a\nS: (/-)\nhead b\nhead c\nS: (/-)\n')
        frames = [{'nr': 0}, {'nr': 1}, {'nr': 2}]
        keys = {0: ('/', '-'), 1: ('/', '-'), 2: ('/', '-')}
        with mock.patch.object(mf, 'aprs_symbol_key', side_effect=lambda f: keys[f['nr']]):
            mf.insert_aprs_symbols(self.mon, frames, list(at), end_idx)
        return [index for key, _value, index in self.text.dump('1.0', 'end', image=True) if key == 'image']

    def test_images_in_the_symbol_line_not_the_header(self):
        self.assertEqual(self.run_batch(), ['3.3', '6.3'])
        self.assertEqual(self.text.get('2.0', '2.end'), 'head a')       # the header has no image
        self.assertEqual(self.text.get('3.4', '3.end'), '(/-)')         # the text is untouched behind the image

    def test_no_symbol_line_no_image(self):
        self.assertEqual(self.run_batch(at=(None, None, None)), [])

    def test_switch_off(self):
        self.sym.value = False
        self.assertEqual(self.run_batch(), [])

    def test_needs_aprs_decoding(self):
        self.dec.value = False
        self.assertEqual(self.run_batch(), [])

    def test_no_icon_table(self):
        self.mon._gui_root = NS()
        self.assertEqual(self.run_batch(), [])


if __name__ == '__main__':
    unittest.main()
