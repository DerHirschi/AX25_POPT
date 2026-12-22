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
    """ user 22.12. ~17:00: RX-BEEP, ANSI and time show their state alike - tick and green - also after a
        channel change and a restart (show_channel_checks from update_qso_Vars) """
    def setUp(self):
        super().setUp()
        self.ch = SimpleNamespace(rx_beep_opt=False, ansi_opt=False, timestamp_opt=False)
        self.gui.get_ch_var = lambda ch_index=None: self.ch
        self.gui.qso_frame = None
        self.bar = AX25StatusFrame(self.gui, self.root)
        self.bg = self.bar._get_colorMap()[1]

    def boxes(self):
        return ((self.bar.rx_beep_var, self.bar.rx_beep_box), (self.bar.ansi_var, self.bar.ansi_box),
                (self.bar.ts_box_var, self.bar.ts_box))

    def test_tick_visible(self):
        """ the indicator takes the bar colour, not Tk's default white select colour """
        for _var, box in self.boxes():
            self.assertEqual(str(box.cget('selectcolor')), str(box.cget('bg')))

    def test_show_channel_checks(self):
        self.bar.show_channel_checks(rx_beep=True, ansi=True, timestamp=True)
        for var, box in self.boxes():
            self.assertEqual(var.get(), 1)
            self.assertEqual(box.cget('bg'), 'green')
        self.bar.show_channel_checks(rx_beep=False, ansi=False, timestamp=False)
        for var, box in self.boxes():
            self.assertEqual(var.get(), 0)
            self.assertEqual(box.cget('bg'), self.bg)

    def test_clicks_colour_and_store(self):
        for var, box in self.boxes():
            var.set(1)
        self.bar._chk_rx_beep()
        self.bar._chk_ansi()
        self.bar._chk_timestamp()
        self.assertTrue(self.ch.rx_beep_opt and self.ch.ansi_opt and self.ch.timestamp_opt)
        self.assertEqual({box.cget('bg') for _v, box in self.boxes()}, {'green'})

    def test_monitor_channel_stays_off(self):
        self.gui.channel_index = 0
        self.bar.ansi_var.set(1)
        self.bar._chk_ansi()
        self.bar.ts_box_var.set(1)
        self.bar._chk_timestamp()
        self.assertEqual((self.bar.ansi_var.get(), self.bar.ts_box_var.get()), (0, 0))
        self.assertEqual(self.bar.ansi_box.cget('bg'), self.bg)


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
