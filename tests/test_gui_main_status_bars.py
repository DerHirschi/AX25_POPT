import cli  # noqa: F401  (import order: avoids circular imports)
""" Main window review (KOORDINATION 22.12., findings 1-3): the upper status bar shows V(S)/V(R) the right way round,
N2 turns orange above 10, and the lower bar's state field has no click left over from an earlier connection.
Needs a display: xvfb-run -a. """
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from ax25.ax25_l3.ax25_L3_StateTab import AX25L3_STATE_TAB
from gui.guiMain.frames.guiMain_AX25StatusFrame import AX25StatusFrame
from gui.guiMain.frames.guiMain_ConnStatusFrame import ConnStatusBar
from gui_fake_client import CoreRowsClient

READY = next(i for i, row in AX25L3_STATE_TAB.items() if row[1] == 'BEREIT')


def _station(**kw):
    st = SimpleNamespace(my_call_str='MD1ABC', l3_state_id=READY, n2=0, get_unACK_buff_len=0, vs=0, vr=0,
                         t1=time.time(), t3=time.time(), RTT_Timer=SimpleNamespace(rtt_last=0.0, rtt_average=0.0),
                         get_port_cfg={}, get_param_T2=1.0, is_link=False, pipe=None, ft_obj=None,
                         link_holder_on=False, is_RNR=False, user_db_ent=None,
                         cli=SimpleNamespace(sysop_priv=False, time_start=time.time()))
    st.__dict__.update(kw)
    return st


class _Gui:
    style_name = 'default'
    channel_index = 1

    def __init__(self, root):
        self.conn = None
        self.priv_clicks = 0
        self.ft_clicks = 0
        self.stat_info_encoding_var = tk.StringVar(root)
        self.toplevel_manager = SimpleNamespace(open_user_db_win=lambda e=None: None,
                                                open_ft_manager=self._ft)
        # Fern-GUI S2: the bars read channel rows over the UI client, built by the core's own row builders
        self.ui_client = CoreRowsClient(lambda: {self.channel_index: self.conn} if self.conn is not None else {})

    def _ft(self, event=None):
        self.ft_clicks += 1

    def get_PH_mainGUI(self):
        return None

    def get_conn(self, _ch=None):
        return self.conn

    def do_priv(self, event=None):
        self.priv_clicks += 1


class _Base(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        self.gui = _Gui(self.root)

    def tearDown(self):
        self.root.destroy()


class TestUpperBar(_Base):
    def setUp(self):
        super().setUp()
        self.bar = AX25StatusFrame(self.gui, self.root)

    def test_vs_vr_in_the_order_of_the_label(self):
        self.gui.conn = _station(vs=1, vr=3)            # sent 1, received 3
        self.bar.update_status_bar()
        self.assertEqual(self.bar._status_vs_var.get(), 'VS/VR: 1/3')

    def n2_bg(self, n2):
        self.gui.conn = _station(n2=n2)
        self.bar.update_status_bar()
        return self.bar._status_n2.cget('bg')

    def test_n2_colours(self):
        normal = self.n2_bg(0)
        self.assertEqual(self.n2_bg(5), 'yellow')
        self.assertEqual(self.n2_bg(10), 'yellow')
        self.assertEqual(self.n2_bg(11), 'orange')
        self.assertEqual(self.n2_bg(4), normal)


class TestChannelChecks(_Base):
    """ user 22.12. (KOORDINATION>GUI-100 / GUI-102): RX-BEEP, ANSI and time moved to the side frame's channel tab;
        the status bar shows values only """
    def test_no_switches_in_the_bar(self):
        self.gui.get_ch_var = lambda ch_index=None: SimpleNamespace(rx_beep_opt=False)
        self.gui.qso_frame = None
        bar = AX25StatusFrame(self.gui, self.root)
        for name in ('rx_beep_box', 'ansi_box', 'ts_box', 'show_channel_checks'):
            self.assertFalse(hasattr(bar, name), name)
        stack = [bar]
        while stack:
            widget = stack.pop()
            self.assertNotIsInstance(widget, tk.Checkbutton)
            stack.extend(widget.winfo_children())


class TestLowerBarClick(_Base):
    def setUp(self):
        super().setUp()
        self.bar = ConnStatusBar(self.gui, self.root)
        self.bar.pack()
        self.root.deiconify()                           # a click needs a mapped widget
        self.root.update()

    def click(self):
        self.bar.status_label.event_generate('<Button-1>', x=1, y=1)
        self.root.update()

    def test_normal_connection_click_opens_priv(self):
        self.gui.conn = _station()
        self.bar.update_station_info()
        self.assertEqual(self.bar._stat_info_status_var.get(), '-------')
        self.click()
        self.assertEqual(self.gui.priv_clicks, 1)

    def test_no_priv_click_left_after_the_connection(self):
        for later in (_station(is_link=True), _station(pipe=object()), None):
            with self.subTest(later=later):
                self.gui.conn = _station()
                self.bar.update_station_info()
                self.gui.conn = later
                self.bar.update_station_info()
                before = self.gui.priv_clicks
                self.click()
                self.assertEqual(self.gui.priv_clicks, before)

    def test_no_ft_click_left_after_a_transfer(self):
        self.gui.conn = _station(ft_obj=SimpleNamespace(dir='TX'))
        self.bar.update_station_info()
        self.click()
        self.assertEqual(self.gui.ft_clicks, 1)
        self.gui.conn = None
        self.bar.update_station_info()
        self.click()
        self.assertEqual(self.gui.ft_clicks, 1)


if __name__ == '__main__':
    unittest.main()
