import cli  # noqa: F401  (import order: avoids circular imports)
""" Sketch accepted by the user 22.12.: the dead time stamp checkbox works - per channel, a stamp before each line
of the QSO window, not before wrapped continuation lines and not in text to speech. Tk part: xvfb-run -a. """
import inspect
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from gui.guiMain.frames import qso_timestamp as ts
from test_gui_main_status_bars import _Base

S = '12:34 '


class TestStamp(unittest.TestCase):
    def test_each_line(self):
        self.assertEqual(ts.stamp('a\rb\r', True, S), (f'{S}a\r{S}b\r', True))
        self.assertEqual(ts.stamp('a\r\nb', True, S), (f'{S}a\r\n{S}b', False))

    def test_line_continues_over_packets(self):
        text, start = ts.stamp('Hal', True, S)
        text2, start = ts.stamp('lo\rnext', start, S)
        self.assertEqual(text + text2, f'{S}Hallo\r{S}next')

    def test_empty_lines_get_no_stamp(self):
        self.assertEqual(ts.stamp('\r\r', True, S), ('\r\r', True))
        self.assertEqual(ts.stamp('', False, S), ('', False))

    def test_format(self):
        now = time.mktime((2026, 12, 22, 4, 5, 6, 0, 0, -1))
        self.assertEqual(ts.now_text(now), '04:05 ')


class TestStamper(unittest.TestCase):
    def test_per_channel(self):
        st = ts.Stamper()
        now = time.mktime((2026, 12, 22, 4, 5, 6, 0, 0, -1))
        self.assertEqual(st.apply(1, 'ab', now), '04:05 ab')
        self.assertEqual(st.apply(2, 'x\r', now), '04:05 x\r')
        self.assertEqual(st.apply(1, 'c\r', now), 'c\r')          # channel 1 still in its line

    def test_segments_keep_their_style_the_stamp_has_none(self):
        # R82 (user screenshot): the stamp a segment of its own without style - a colour without reset goes on
        st = ts.Stamper()
        now = time.mktime((2026, 12, 22, 4, 5, 6, 0, 0, -1))
        got = st.apply_segments(3, [('red\r', 'r'), ('blue', 'b')], now)
        self.assertEqual(got, [('04:05 ', None), ('red\r', 'r'), ('04:05 ', None), ('blue', 'b')])
        got = st.apply_segments(3, [(' more\nnext', 'r')], now)
        self.assertEqual(got, [(' more\n', 'r'), ('04:05 ', None), ('next', 'r')])
        self.assertEqual(''.join(s for s, _ in got), ts.stamp(' more\nnext', False, '04:05 ')[0])

    def test_reset(self):
        st = ts.Stamper()
        st.apply(1, 'ab', time.time())
        st.reset(1)
        self.assertTrue(st.apply(1, 'c', time.time()).endswith(' c'))


class TestCheckbox(_Base):
    """ ANSI and time per channel: in the side frame's channel tab (user 22.12., KOORDINATION>GUI-100) """
    def setUp(self):
        super().setUp()
        from tkinter import ttk
        from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
        self.ch_var = SimpleNamespace(timestamp_opt=False, ansi_opt=False, rx_beep_opt=False)
        self.gui.channel_index = 1
        self.gui.get_ch_var = lambda ch_index=None: self.ch_var
        self.resets = []
        self.gui.qso_frame = SimpleNamespace(stamper=ts.Stamper(), reset_ansi=self.resets.append)
        side = SideTabbedFrame.__new__(SideTabbedFrame)
        side._root_class = self.gui
        side._ansi_var, side._ts_var = tk.BooleanVar(self.root), tk.BooleanVar(self.root)
        side._rx_beep_var = tk.BooleanVar(self.root)
        side._rx_beep_box = ttk.Checkbutton(self.root, variable=side._rx_beep_var, command=side._chk_rx_beep)
        side._ansi_box = ttk.Checkbutton(self.root, variable=side._ansi_var, command=side._chk_ansi)
        side._ts_box = ttk.Checkbutton(self.root, variable=side._ts_var, command=side._chk_timestamp)
        self.side = side

    def test_box_switches_the_channel(self):
        self.side._ts_var.set(True)
        self.side._chk_timestamp()
        self.assertTrue(self.ch_var.timestamp_opt)
        self.side._ts_var.set(False)
        self.side._chk_timestamp()
        self.assertFalse(self.ch_var.timestamp_opt)
        self.side._ansi_var.set(True)
        self.side._chk_ansi()
        self.assertTrue(self.ch_var.ansi_opt)
        self.assertEqual(self.resets, [1])
        self.side._rx_beep_var.set(True)
        self.side._chk_rx_beep()
        self.assertTrue(self.ch_var.rx_beep_opt)

    def test_not_on_the_monitor_channel(self):
        self.gui.channel_index = 0
        self.side._ts_var.set(True)
        self.side._chk_timestamp()
        self.assertFalse(self.side._ts_var.get())
        self.assertFalse(self.ch_var.timestamp_opt)
        self.side._rx_beep_var.set(True)
        self.side._chk_rx_beep()
        self.assertFalse(self.ch_var.rx_beep_opt)
        self.side.show_channel_checks()
        self.assertIn('disabled', self.side._ansi_box.state())
        self.assertIn('disabled', self.side._rx_beep_box.state())

    def test_channel_change_shows_the_channel(self):
        self.ch_var.timestamp_opt, self.ch_var.ansi_opt, self.ch_var.rx_beep_opt = True, False, True
        self.assertTrue(self.side.show_channel_checks())
        self.assertEqual((self.side._ts_var.get(), self.side._ansi_var.get(), self.side._rx_beep_var.get()),
                         (True, False, True))
        self.assertNotIn('disabled', self.side._ts_box.state())
        self.assertFalse(self.side.show_channel_checks())          # nothing changed

    def test_in_the_channel_tab(self):
        # since 8f1f8494 the Kanal page is built in side_kanal.py (one view like dev since N149)
        from gui.guiMain.frames import guiMain_TabbedSideFrame as m, side_kanal
        self.assertIn('build_kanal(tab1_kanal, self)', inspect.getsource(m))
        src = inspect.getsource(side_kanal._build_rtt_and_switches)
        for box in ('_ts_box', '_ansi_box', '_rx_beep_box'):
            self.assertIn(f"side.{box} = _cell(left", src)


class TestQsoUsesIt(unittest.TestCase):
    def test_tx_rx_stamped_speech_not(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        tx = inspect.getsource(QsoFrame._update_qso_tx)
        rx = inspect.getsource(QsoFrame._update_qso_rx)
        self.assertIn('self.stamper.apply_segments(', tx)       # R82: the TX echo with ANSI segments too
        self.assertIn('self.stamper.apply_segments(', rx)
        self.assertNotIn("t2speech_buf += out", rx)
        # PRIO 184 (rest a): the wrap at 100 characters can be switched off (text_wrap.hard_wrap)
        self.assertLess(rx.index('self.stamper.apply_segments('), rx.index('text_wrap.hard_wrap('))


if __name__ == '__main__':
    unittest.main()
