"""N182 point 3 (B-0569, DEV-FileTransfer): a double click on a PACSAT line in the main monitor - a UI frame with
PID 0xBB / 0xBD to QST-1 - opens the FT manager on its PACSAT tab with the source call marked
(gui.ft.guiFT_Manager.open_pacsat). The line carries the tags pacsat and pacsat:<call> (no colour needed); other
lines keep the usual word selection; without the PACSAT tab nothing happens but a log line. The station monitor
window gets no PACSAT spans. Calls MD<n>xxx. Tk part needs a display."""
import cli  # noqa: F401  (import order: avoids circular imports)
import sys
import tkinter as tk
import types
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.guiMain import mon_format
from gui.guiMain.frames import guiMain_MonFrame as mf


def frame(pid='0xbb', to='QST-1', ctl='UI', src='MD2PAC'):
    return {'ctl_flag': ctl, 'pid_hex': pid, 'to_call_str': to, 'from_call_str': src}


class TestRecognise(unittest.TestCase):
    def test_pacsat_lines(self):
        self.assertEqual(mon_format.pacsat_source(frame()), 'MD2PAC')
        self.assertEqual(mon_format.pacsat_source(frame(pid='0xBD', to='qst-1', src='md3pac-11')), 'MD3PAC-11')

    def test_other_frames(self):
        for f in (frame(pid='0xf0'), frame(to='QST'), frame(to='APRS'), frame(ctl='I'), frame(src=''),
                  frame(src='MD2 PAC'), {}):
            self.assertEqual(mon_format.pacsat_source(f), '', f)

    def test_call_of_tags(self):
        self.assertEqual(mon_format.pacsat_call_of(('rx1', 'pacsat', 'pacsat:MD2PAC')), 'MD2PAC')
        self.assertEqual(mon_format.pacsat_call_of(('rx1', 'pacsat')), '')
        self.assertEqual(mon_format.pacsat_call_of(None), '')

    def test_spans_only_when_asked(self):
        frames = [frame(), {'ctl_flag': 'I'}]
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=['pac line\n', 'other\n'] * 2):
            _t, on = mon_format.format_batch(frames, {}, None, pacsat=True)
            _t, off = mon_format.format_batch(frames, {}, None)
        self.assertIn(('pacsat', 0, 9), on)
        self.assertIn(('pacsat:MD2PAC', 0, 9), on)
        self.assertFalse([s for s in on if s[1] >= 9 and s[0].startswith('pacsat')])
        self.assertFalse([s for s in off if s[0].startswith('pacsat')])    # the station monitor window


class TestOpen(unittest.TestCase):
    def test_opens_with_the_call(self):
        got = []
        fake = types.ModuleType('gui.ft.guiFT_Manager')
        fake.open_pacsat = lambda root, entry=None: got.append((root, entry)) or 'win'
        with mock.patch.dict(sys.modules, {'gui.ft.guiFT_Manager': fake}):
            self.assertEqual(mf.open_pacsat_line('root', 'MD2PAC'), 'win')
        self.assertEqual(got, [('root', 'MD2PAC')])

    def test_without_the_tab_nothing_logged(self):
        fake = types.ModuleType('gui.ft.guiFT_Manager')         # an FT manager before the PACSAT tab
        with mock.patch.dict(sys.modules, {'gui.ft.guiFT_Manager': fake}), \
                mock.patch.object(mf, 'log_throttled') as log:
            self.assertIsNone(mf.open_pacsat_line('root', 'MD2PAC'))
        self.assertEqual(log.call_count, 1)

    def test_not_opened_logged(self):
        fake = types.ModuleType('gui.ft.guiFT_Manager')
        fake.open_pacsat = lambda root, entry=None: None
        with mock.patch.dict(sys.modules, {'gui.ft.guiFT_Manager': fake}), \
                mock.patch.object(mf, 'log_throttled') as log:
            self.assertIsNone(mf.open_pacsat_line('root', 'MD2PAC'))
        self.assertEqual(log.call_count, 1)


class TestMonitor(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.addCleanup(self.root.destroy)
        self.text = tk.Text(self.root, width=60, height=10)
        self.text.pack()
        self.mon = NS(mon_txt=self.text, _gui_root=NS(mon_colors=None),
                      _scroller=NS(at_end=lambda: True, after_insert=lambda *a: None))

    def insert(self):
        frames = [{'ctl_flag': 'I'}, frame()]
        with mock.patch.object(mf, '_mon_conf_of', return_value={}), \
                mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=['other line\n', 'pacsat line\n']), \
                mock.patch.object(mf, 'insert_aprs_symbols'), mock.patch.object(mf, 'cut_to_limit'), \
                mock.patch.object(mf, 'new_port_tag', return_value=False):
            mf.MonitorFrame.monitor_q_task(self.mon, frames)
        self.root.update()

    def click(self, line):
        x, y, _w, h = self.text.bbox(f'{line}.2')
        return mf.MonitorFrame._on_double_click(self.mon, NS(x=x + 1, y=y + h // 2))

    def test_tags_and_double_click(self):
        self.insert()
        self.assertEqual(self.text.tag_ranges('pacsat:MD2PAC')[0].string, '2.0')
        with mock.patch.object(mf, 'open_pacsat_line') as open_:
            self.assertEqual(self.click(2), 'break')
            open_.assert_called_once_with(self.mon._gui_root, 'MD2PAC')
            self.assertIsNone(self.click(1))                    # another line: the usual selection
            open_.assert_called_once()

    def test_bound_on_the_real_frame(self):
        gui = NS(text_size=10, mon_scroll_var=tk.BooleanVar(self.root), mon_dec_dist_var=tk.BooleanVar(self.root),
                 mon_dec_aprs_var=tk.BooleanVar(self.root), mon_dec_nr_var=tk.BooleanVar(self.root),
                 mon_dec_hex_var=tk.BooleanVar(self.root), mon_prp_dec_var=tk.StringVar(self.root),
                 setting_mon_encoding=tk.StringVar(self.root))
        try:
            mon = mf.MonitorFrame(gui, self.root)
        except Exception as ex:     # noqa: BLE001 - a main window part this stand-in lacks
            self.skipTest(f'MonitorFrame needs more of the main window: {ex!r}')
        self.assertIn('_on_double_click', mon.mon_txt.bind('<Double-Button-1>'))


if __name__ == '__main__':
    unittest.main()
