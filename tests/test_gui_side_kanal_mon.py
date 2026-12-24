import cli  # noqa: F401  (import order: avoids circular imports)
"""
Side frame pages 'Kanal' and 'Monitor' as inner tabs (user rule 22.12.: the main frame never scrolls; sketch
GUI-2>GUI-18 accepted). Before, both were placed by x/y down to y~276 - 123...164 px below the edge at 1280x720.
"""
import tkinter as tk
from tkinter import ttk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.guiMain.frames import side_kanal as sk
from gui.guiMain.frames import side_monitor as sm
from tests.test_gui_side_pages import _themes

MAX_W, MAX_H = 425, 130           # Global tab: inside the group 'Einstellungen' (~130 px at 1280x720)
# Kanal: the look of the branch dev (user decision N149, KOORDINATION>GUI-2-41) even where it does not fit the side
# frame; dev asked ~600 x 275 px. The bound only keeps the page from growing beyond that look.
DEV_W, DEV_H = 800, 340         # measured R48: at most 758 x 320 px (ES, classic, +10 %, vps)
# Monitor (R50, user KOORDINATION>GUI-2-49): fits the LOWER notebook at its factory divider position (page 993 x 399 px
# at 1280x720, measured on ws); in the upper notebook (178 px) the user moves the divider, nothing scrolls there
MAX_H_MON = 399


class _Base(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.root.withdraw()
        r = self.root
        sv = lambda v='': tk.StringVar(r, value=v)          # noqa: E731
        bv = lambda v=False: tk.BooleanVar(r, value=v)      # noqa: E731
        noop = lambda *a: None                              # noqa: E731
        self.opened = []
        self.frozen = []
        self.main = NS(link_holder_var=bv(), setting_rx_echo=bv(), guiChannels=NS(clear_channel_vars=noop),
                       ft_progress_var=sv('100 %'), ft_size_var=sv('Size: 10.000,0 / 20.000,0 kb'),
                       ft_duration_var=sv('Time: 00:00:00 / 00:00:00'), ft_bps_var=sv('BPS: 100.000'),
                       ft_next_tx_var=sv('Next TX: 00:00:10'),
                       mon_to_add_var=sv('CQ'), mon_pid_var=sv(), mon_port_var=sv('0'), mon_call_var=sv(),
                       mon_cmd_var=bv(), mon_poll_var=bv(), mon_scroll_var=bv(), mon_dec_aprs_var=bv(True),
                       mon_aprs_sym_var=bv(True), mon_dec_nr_var=bv(), mon_dec_dist_var=bv(), mon_dec_hex_var=bv(),
                       setting_mon_encoding=sv('Auto'), mon_prp_dec_var=sv(''),
                       setting_mon_freeze=bv(), mon_freeze=None, set_mon_frozen=self.frozen.append,
                       mon_port_on_vars={i: bv(True) for i in range(8)},
                       toplevel_manager=NS(open_window=self.opened.append))
        self.side = NS(
            _getTabStr=lambda k: k, _root_class=self.main, _get_colorMap=lambda: ('black', 'white'),
            _toplevelMng=NS(open_link_holder_sett=noop, open_ft_manager=noop),
            _max_frame_var=sv('2'), _pac_len_var=tk.IntVar(r, value=128), _t2_var=sv('1700'), _t2_auto_var=bv(),
            _rnr_var=bv(), _t2speech_var=bv(), _autoscroll_var=bv(True), _ansi_var=bv(), _ts_var=bv(),
            _rx_beep_var=bv(), _cliRemote_var=bv(True),
            _rtt_best_var=sv('RTT best: 1.23 s'), _rtt_worst_var=sv('RTT worst: 12.34 s'),
            _rtt_avg_var=sv('RTT avg: 4.56 s'), _rtt_last_var=sv('RTT last: 2.34 s'),
            _conn_duration_var=sv('00:12:34'), _tx_buff_var=sv('TX-Buffer: 1.234 B'),
            _tx_count_var=sv('TX: 123.456 B'), _rx_count_var=sv('RX: 123.456 B'), _status_label_var=sv('PIPE'),
            _set_max_frame=noop, _set_pac_len=noop, _set_t2=noop, _chk_t2auto=noop, _chk_rnr=noop,
            _chk_cliRemote=noop, _chk_link_holder=noop, _chk_t2speech=noop, _chk_autoscroll=noop, _chk_ansi=noop,
            _chk_timestamp=noop, _chk_rx_beep=noop, _set_rx_echo=noop, _chk_mon_port=noop,
            _on_mon_filter_toggle=noop)

    def tearDown(self):
        self.root.destroy()

    def build_kanal(self, parent):
        return sk.build_kanal(parent, self.side)

    def build_monitor(self, parent):
        nb = ttk.Notebook(parent)
        nb.pack(padx=2, pady=0, anchor='nw')
        sm.build_mon_tx(nb, self.side, ['0XF0>NO L3', '0XCF>NETROM'], ['0', '1', '2'])
        sm.build_mon_options(nb, self.side, list(range(8)))
        return nb


class TestContent(_Base):
    def test_kanal_keeps_every_widget(self):
        view = self.build_kanal(tk.Frame(self.root))
        # user decision N149 (KOORDINATION>GUI-2-41): one view like the branch dev, no inner tabs
        stack, books = [view], []
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            books += [w] if isinstance(w, ttk.Notebook) else []
        self.assertEqual(books, [])
        self.assertIs(self.side.kanal_view, view)
        for name in ('_max_frame', '_pac_len', '_t2', '_t2_auto', '_rnr', '_cliRemote', '_link_holder', 't2speech',
                     '_ansi_box', '_ts_box', '_rx_beep_box', 'ft_progress'):
            self.assertIsInstance(getattr(self.side, name), tk.Widget, name)
        # the side frame's tasker switches these (connected / not connected)
        for name in ('_max_frame', '_pac_len', '_t2', '_t2_auto', '_rnr', '_cliRemote', '_link_holder'):
            self.assertIn('disabled', str(getattr(self.side, name).cget('state')), name)

    def test_monitor_keeps_every_option(self):
        nb = self.build_monitor(tk.Frame(self.root))
        self.assertEqual([nb.tab(t, 'text') for t in nb.tabs()], ['mon_sub_display + mon_sub_filter', 'TX (UI)'])
        self.assertEqual(self.main.mon_pid_var.get(), '0XF0>NO L3')
        filt = nb.nametowidget(nb.tabs()[0]).grid_slaves(row=1, column=0)[0]       # R50: frame 'Filter'
        self.assertEqual(str(filt.cget('text')), 'mon_sub_filter')
        ports = [w for w in filt.grid_slaves() if isinstance(w, ttk.Checkbutton) and w.cget('text').startswith('Port')]
        self.assertEqual(len(ports), 8)
        self.assertLessEqual(max(int(w.grid_info()['row']) for w in ports), sm.PORTS_A_COLUMN - 1)
        self.assertTrue(hasattr(self.side, '_mon_filter_info_var') and hasattr(self.side, '_mon_filter_tip'))


class TestMovedSwitches(_Base):
    """ user 23.12.: RX echo is global and left CH > switches (GUI-128); the monitor pause came from Set > GL to
        Monitor > Display (GUI-129), same variable and behaviour """
    def test_rx_echo_not_in_the_channel_tab(self):
        nb = self.build_kanal(tk.Frame(self.root))
        texts = []
        stack = [nb]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if isinstance(w, ttk.Checkbutton):
                texts.append(w.cget('text'))
        self.assertNotIn('RX-Echo', texts)
        self.assertFalse(hasattr(self.side, '_rx_echo_box'))

    def test_monitor_pause_in_display(self):
        nb = self.build_monitor(tk.Frame(self.root))
        box = self.side.mon_pause_box
        # R50: in the frame 'Display' of the first inner tab (a path prefix alone: '.!frame2' starts with '.!frame')
        display = nb.nametowidget(nb.tabs()[0]).grid_slaves(row=0, column=0)[0]
        self.assertIsInstance(display, ttk.LabelFrame)
        self.assertEqual(str(display.cget('text')), 'mon_sub_display')
        self.assertTrue(str(box).startswith(str(display) + '.'))
        self.assertEqual(str(box.cget('variable')), str(self.main.setting_mon_freeze))
        box.invoke()
        self.assertEqual(self.frozen, [True])

    def test_monitor_pause_tip_and_alert(self):
        self.build_monitor(tk.Frame(self.root))
        self.assertEqual(sm.mon_pause_tip(self.main, lambda k: k), 'gtab_glb_monp_tip')
        self.main.mon_freeze = NS(frozen=True, held=7)
        self.assertIn('gtab_glb_monp_held', sm.mon_pause_tip(self.main, lambda k: k))
        sm.sync_mon_pause(self.side)
        self.assertEqual(str(self.side.mon_pause_box.cget('style')), sm.ALERT_STYLE)
        self.main.mon_freeze = NS(frozen=False, held=0)
        sm.sync_mon_pause(self.side)
        self.assertEqual(str(self.side.mon_pause_box.cget('style')), sm.CHECK_STYLE)


class TestFits(_Base):
    def test_both_fit_in_every_language_theme_and_font_size(self):
        """ Kanal <= the dev look (DEV_W x DEV_H), Monitor <= DEV_W x MAX_H_MON px (notebook with its tab row; R50: never wider than Set > CH); 11 languages,
        all themes, +10 % """
        from tkinter import font
        self.root.deiconify()
        bad = {}
        fonts = [font.nametofont(n) for n in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont')]
        sizes = [f.cget('size') for f in fonts]
        try:
            for theme in _themes(self.root):
                ttk.Style(self.root).theme_use(theme)
                for scale in (1.0, 1.1):
                    for f, size in zip(fonts, sizes):
                        f.configure(size=int(round(size * scale)))
                    for lang in range(11):
                        self.side._getTabStr = lambda k, lang=lang: get_strTab(k, lang)
                        with mock.patch('gui.prp.prp_mon_option.POPT_CFG.get_guiCFG_language', return_value=lang):
                            for name, build in (('kanal', self.build_kanal), ('monitor', self.build_monitor)):
                                frame = tk.Frame(self.root)
                                nb = build(frame)
                                self.root.update()
                                w, h = nb.winfo_reqwidth(), nb.winfo_reqheight()
                                if (w > DEV_W or h > DEV_H) if name == 'kanal' else (w > DEV_W or h > MAX_H_MON):
                                    bad[f'{name} {theme} x{scale} lang {lang}'] = (w, h)
                                frame.destroy()
        finally:
            for f, size in zip(fonts, sizes):
                f.configure(size=size)
        if bad:
            self.fail(repr(bad))


class TestSideFrameUsesThem(unittest.TestCase):
    def test_source(self):
        import inspect
        from gui.guiMain.frames import guiMain_TabbedSideFrame as m
        src = inspect.getsource(m.SideTabbedFrame.__init__)
        self.assertIn('build_kanal(tab1_kanal, self)', src)
        self.assertIn('build_mon_tx(mon_nb', src)
        self.assertIn('build_mon_options(mon_nb', src)
        self.assertNotIn('text="Options/Filter"', src)


if __name__ == '__main__':
    unittest.main()
