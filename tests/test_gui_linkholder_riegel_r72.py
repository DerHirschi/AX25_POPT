"""R72 (KOORDINATION, user report of 2.127.69 - not reproduced, behaviour as dev a445e84c9 stays: interval and text
per connection, default 30 min and '\\r'). Bolt tests of the link holder, from the window to the bytes sent:

  (1) the interval set in the window stays when the side frame's box (SET>CH) goes off and on again
  (2) the text goes out regularly: after 3 intervals of quiet 3 sendings more (the first at once when switched on)
  (3) without own text - the field left empty or the window never used - '\\r' goes out, never nothing; a field
      emptied after an own text sets '\\r' again (KOORDINATION R72: not the old text, not nothing as in dev)
  (4) after OK in the window the box under SET>CH is set, also after a switch to another channel and back

Real LocalClient (admin), the real command chan.linkholder, the real Tk window LinkHolderSettings, the side frame's
real _chk_link_holder / on_ch_stat_change and AX25Conn._link_holder_cron on a virtual clock. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from core.ui_port import LocalClient
from gui.guiMain.frames.guiMain_TabbedSideFrame import SideTabbedFrame
from gui.guiMain.ui_events_tk import TkUiCollector
from gui.settings.guiLinkholderSettings import LinkHolderSettings
from test_ui_port_s2_facade import Conn, fake_core, tasker_round

T0 = 1_800_000_000.0


class Clock:
    def __init__(self):
        self.t = T0

    def time(self):
        return self.t


def holder_conn(ch):
    """ a connection as AX25Conn.__init__ leaves its link holder (default 30 min, text '\\r', off) """
    conn = Conn(ch, to_call=f'MD{ch}ABC')
    conn.link_holder_on, conn.link_holder_interval, conn.link_holder_timer = False, 30, T0
    conn.link_holder_text = '\r'
    conn.sent = []
    conn.tx_buf_rawData = SimpleNamespace(buffer_write=conn.sent.append)
    conn.user_db_ent = None
    return conn


class Base(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.tk.withdraw()
        self.addCleanup(self.tk.destroy)
        self.clock = Clock()
        patcher = mock.patch.object(ax25Connection, 'time', self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conns = {3: holder_conn(3), 4: holder_conn(4)}
        self.core = fake_core(self.conns)
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        client = LocalClient(self.core)
        self.main = SimpleNamespace(
            main_win=self.tk, ui_client=client, channel_index=3, style=None, style_name='x',
            link_holder_var=tk.BooleanVar(self.tk), toplevel_manager=SimpleNamespace(settings_win=None),
            sysMsg_to_qso=lambda *a: None, sysMsg_to_monitor=lambda *a: None, on_channel_status_change=lambda: None,
            get_ch_var=mock.MagicMock())
        self.main.ui_collector = TkUiCollector(self.main, client)
        self.addCleanup(self.main.ui_collector.close)
        self.side = mock.MagicMock()
        self.side._root_class = self.main
        self.side._page_now.return_value = 'kanal'
        self.side._ch_is_disc = True
        self.side._ch_with_link = lambda: int(self.main.channel_index)

    def pump(self):
        for _ in range(4):
            tasker_round(self.core)
            self.main.ui_collector.drain()
            self.tk.update()

    def window(self, interval=None, text=None, on=None):
        """ the window opened on the main window's channel, changed and OK """
        win = LinkHolderSettings(self.main)
        self.pump()
        if interval is not None:
            win.intervall_var.set(interval)
        if text is not None:
            win.text.delete('1.0', tk.END)
            win.text.insert('1.0', text)
        if on is not None:
            win.l_holder_chk_var.set(on)
        win.ok_btn_cmd()
        self.pump()

    def box(self, on):
        """ the box under SET>CH clicked """
        self.main.link_holder_var.set(on)
        SideTabbedFrame._chk_link_holder(self.side)
        self.pump()

    def side_round(self):
        """ the side frame's state round (what it shows of the channel now) """
        SideTabbedFrame.on_ch_stat_change(self.side)
        return bool(self.main.link_holder_var.get())

    def runs(self, conn, minutes, step_s=10.0):
        """ the connection's rounds over minutes of quiet on the virtual clock (a round every step_s: a sending
        is due once the interval has passed, so 3 intervals plus a minute hold 3 of them) """
        end = self.clock.t + minutes * 60
        while self.clock.t < end:
            self.clock.t += step_s
            AX25Conn._link_holder_cron(conn)


class TestLinkHolderBolts(Base):
    def test_1_interval_stays_after_the_box_off_and_on(self):
        conn = self.conns[3]
        self.window(interval=5, text='hold', on=True)
        self.assertEqual((conn.link_holder_on, conn.link_holder_interval), (True, 5))
        self.box(False)
        self.assertEqual((conn.link_holder_on, conn.link_holder_interval), (False, 5))
        self.box(True)
        self.assertEqual((conn.link_holder_on, conn.link_holder_interval), (True, 5))
        win = LinkHolderSettings(self.main)
        self.pump()
        self.assertEqual((win.intervall_var.get(), win.l_holder_chk_var.get()), (5, True))
        win.destroy_win()

    def test_2_text_goes_out_regularly(self):
        conn = self.conns[3]
        self.window(interval=5, text='hold', on=True)
        AX25Conn._link_holder_cron(conn)
        self.assertEqual(conn.sent, [b'hold'])                # switched on: the first at once
        self.runs(conn, 3 * 5 + 1)
        self.assertEqual(conn.sent, [b'hold'] * 4)            # then one after each of the 3 intervals
        self.box(False)
        self.runs(conn, 3 * 5 + 1)
        self.assertEqual(len(conn.sent), 4)                     # off: nothing more

    def test_3_without_text_a_line_break(self):
        conn = self.conns[3]
        self.window(interval=5, text='', on=True)               # the field left empty
        AX25Conn._link_holder_cron(conn)
        self.runs(conn, 3 * 5 + 1)
        self.assertEqual(conn.sent, [b'\r'] * 4)
        other = self.conns[4]                                   # the window never used: only the box
        self.main.channel_index = 4
        self.box(True)
        AX25Conn._link_holder_cron(other)
        self.runs(other, 3 * 30 + 1)
        self.assertEqual(other.sent, [b'\r'] * 4)               # at once, then every 30 min (the default)

    def test_3b_emptied_field_after_own_text_is_a_line_break(self):
        conn = self.conns[3]
        self.window(interval=5, text='hold', on=True)
        self.assertEqual(conn.link_holder_text, 'hold')
        self.window(text='')                                    # opened again, the field emptied, OK
        self.assertEqual(conn.link_holder_text, '\r')
        AX25Conn._link_holder_cron(conn)
        self.runs(conn, 5 + 1)
        self.assertEqual(conn.sent, [b'\r'] * 2)

    def test_4_box_shows_it_after_ok_and_a_channel_switch(self):
        self.window(interval=5, text='hold', on=True)
        self.assertTrue(self.main.link_holder_var.get())
        self.assertTrue(self.side_round())
        self.main.channel_index = 4                             # another channel: its own (off)
        self.assertFalse(self.side_round())
        self.main.channel_index = 3                             # and back
        self.assertTrue(self.side_round())


if __name__ == '__main__':
    unittest.main()
