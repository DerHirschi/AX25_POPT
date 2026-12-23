""" APRS symbols in the text monitor (GUI-103 point 6): the image of the MH / map icon table in front of an APRS
frame, inserted backwards so the offsets stay right; off with the switch or without APRS decoding. """
import cli  # noqa: F401  (import order: avoids circular imports)
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.guiMain import mon_format
from gui.guiMain.frames import guiMain_MonFrame as mf


class TestKey(unittest.TestCase):
    def test_position_packet_has_a_symbol(self):
        frame = {'ctl_flag': 'UI', 'from_call_str': 'MD1TES', 'to_call_str': 'APRS', 'via_calls_str_c_bit': [],
                 'payload': b'!4903.50N/07201.75W-Test'}
        self.assertIsNotNone(mon_format.aprs_symbol_key(frame))

    def test_no_symbol(self):
        self.assertIsNone(mon_format.aprs_symbol_key({'ctl_flag': 'I', 'payload': b'!4903.50N/07201.75W-'}))
        self.assertIsNone(mon_format.aprs_symbol_key({'ctl_flag': 'UI', 'payload': b'\xff\xfe broken'}))

    def test_starts(self):
        starts = []
        frames = [{'nr': 0}, {'nr': 1}]
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=['ab\n', 'cde\n']):
            text, _spans = mon_format.format_batch(frames, {}, None, starts)
        self.assertEqual((text, starts), ('ab\ncde\n', [0, 3]))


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

    def run_batch(self):
        self.text.insert('end', 'old\n')
        end_idx = self.text.index('end-1c')
        self.text.insert('end', 'line a\nline b\nline c\n')
        frames = [{'nr': 0}, {'nr': 1}, {'nr': 2}]
        keys = {0: ('/', '-'), 1: None, 2: ('/', '-')}
        with mock.patch.object(mf, 'aprs_symbol_key', side_effect=lambda f: keys[f['nr']]):
            mf.insert_aprs_symbols(self.mon, frames, [0, 7, 14], end_idx)
        return [index for key, _value, index in self.text.dump('1.0', 'end', image=True) if key == 'image']

    def test_images_in_front_of_aprs_frames(self):
        self.assertEqual(self.run_batch(), ['2.0', '4.0'])
        self.assertEqual(self.text.get('2.0', '2.end'), 'line a')       # the text is untouched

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
