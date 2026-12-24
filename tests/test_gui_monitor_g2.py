import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-GUI G2 monitor fixes with Tk widgets under xvfb, the main GUI is not started:
M1 tree filter skips only the non-matching frame, M2 tree rebuild skips ports switched off, M3 SYS lines always at the end of the monitor;
QSO window: tag ranges of SYS/PRP lines, QSO text copied into ChVars only on demand; M6 dual-port monitor limits;
MH window rebuilds the tree only when its rows changed."""
import tkinter as tk
import unittest
from datetime import datetime
from unittest import mock
from types import SimpleNamespace
from tkinter import ttk

from gui.guiMain.frames.guiMain_MonFrame import MonitorFrame
from gui.guiMain.frames.guiMain_MonTreeFrame import MonitorTreeFrame
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class _AnyIcon(dict):
    """rx_tx_icons stand-in: one image for every icon key."""
    def __init__(self, image):
        super().__init__()
        self._image = image

    def get(self, _key, _default=None):
        return self._image


def frame(port=0, fm='MD1TES', to='TEST01'):
    return dict(port=port, from_call_str=fm, to_call_str=to, rx_time=datetime(2026, 12, 19, 12, 0, 0),
                payload=b'hello', ctl_flag='I', pid_flag='F0', tx=False)


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()


class TestMonitorTree(TkCase):
    def fake_tree_frame(self, port_filter='', fm_filter='', to_filter='', ports_on=None):
        tree = ttk.Treeview(self.root, columns=tuple(range(11)))
        queued = []
        gui_root = SimpleNamespace(
            guiIcon=SimpleNamespace(rx_tx_icons=_AnyIcon(tk.PhotoImage(master=self.root, width=2, height=2))),
            mon_port_on_vars={p: _Var(on) for p, on in (ports_on or {0: True, 1: True}).items()},
            monitor_tree_update=lambda batch: queued.append(list(batch)),
        )
        fake = SimpleNamespace(
            _mon_tree=tree,
            _popt_handler=SimpleNamespace(get_userDB=lambda: SimpleNamespace(get_distance=lambda _c: 0)),
            _mh=SimpleNamespace(is_dx_alarm_f_call=lambda _c: False),
            _mon_tree_port_filter_var=_Var(port_filter),
            _mon_tree_fm_call_filter_var=_Var(fm_filter),
            _mon_tree_to_call_filter_var=_Var(to_filter),
            _gui_root=gui_root,
            mon_pack_buff=[],
        )
        return fake, tree, queued

    def calls_in_tree(self, tree):
        return [tree.item(i, 'values')[2] for i in tree.get_children()]

    def test_m1_non_matching_frame_skips_only_itself(self):
        fake, tree, _q = self.fake_tree_frame(fm_filter='MD1TES MD2TES')
        batch = [frame(fm='MD1TES'), frame(fm='MD9TES'), frame(fm='MD2TES')]
        MonitorTreeFrame.monitor_tree_update_task(fake, batch)
        # newest on top; before the fix the batch stopped at MD9TES and MD2TES was lost
        self.assertEqual(self.calls_in_tree(tree), ['MD2TES', 'MD1TES'])

    def test_m1_port_filter(self):
        fake, tree, _q = self.fake_tree_frame(port_filter='1')
        MonitorTreeFrame.monitor_tree_update_task(fake, [frame(port=0), frame(port=1, fm='MD2TES'),
                                                         frame(port=0)])
        self.assertEqual(self.calls_in_tree(tree), ['MD2TES'])

    def test_eax_frame_shows_the_modulo_128_reading(self):
        fake, tree, _q = self.fake_tree_frame()
        eax = frame(fm='MD2TES')
        eax.update(ctl_flag='I', ctl_nr=2, ctl_ns=1, ctl_pf=False, payload=b'ab',
                   eax=dict(mon_str='I', ctl_hex='0x0', nr=100, ns=99, pf=True, pid_hex='0xf0', pid_flag='Text',
                            payload=b'abc', payload_len=3, netrom_cfg={}))
        plain = frame(fm='MD1TES')
        plain.update(ctl_flag='RR', ctl_nr=3, ctl_ns=-1)
        MonitorTreeFrame.monitor_tree_update_task(fake, [plain, eax])
        rows = {tree.item(i, 'values')[2]: tree.item(i, 'values') for i in tree.get_children()}
        self.assertEqual(rows['MD2TES'][5], 'I [EAX]')
        self.assertEqual(rows['MD2TES'][7], '100/99')
        self.assertEqual(rows['MD2TES'][8][-1], '+')                 # P/F of the modulo-128 reading
        self.assertEqual((rows['MD2TES'][9], rows['MD2TES'][10]), ('3', 'abc'))
        self.assertEqual((rows['MD1TES'][5], rows['MD1TES'][7]), ('RR', '3/'))
        self.assertEqual(eax['ctl_nr'], 2)                          # the frame itself is unchanged

    def test_m2_rebuild_skips_ports_switched_off(self):
        fake, tree, queued = self.fake_tree_frame(ports_on={0: True, 1: False})
        fake.mon_pack_buff = [frame(port=0), frame(port=1, fm='MD2TES'), frame(port=7, fm='MD3TES'),
                              frame(port=0, fm='MD4TES')]
        tree.insert('', 0, values=('old',))
        MonitorTreeFrame._monitor_tree_on_filter_chg(fake)
        self.assertEqual(tree.get_children(), ())           # cleared
        sent = [conf['from_call_str'] for batch in queued for conf in batch]
        self.assertEqual(sent, ['MD1TES', 'MD4TES'])         # port 1 off, port 7 unknown


class TestMonitorSysMsg(TkCase):
    def test_m3_sys_line_goes_to_the_end(self):
        text = tk.Text(self.root)
        text.insert('end', 'line 1\nline 2\nline 3\n')
        text.mark_set(tk.INSERT, '1.2')                 # a click into the monitor
        text.configure(state='disabled')
        fake = SimpleNamespace(mon_txt=text, _see_end_mon_win=lambda: None,
                               _scroller=mock.Mock(at_end=lambda: True))     # G5 autoscroll helper
        MonitorFrame.sysMsg_to_monitor_task(fake, 'port up')
        lines = text.get('1.0', 'end-1c').split('\n')
        self.assertEqual(lines[:3], ['line 1', 'line 2', 'line 3'])
        self.assertTrue(lines[3].startswith('SYS ') and lines[3].endswith('*** port up'), lines)
        ranges = [str(i) for i in text.tag_ranges('sys-msg')]
        self.assertEqual(ranges, ['4.0', '5.0'])


class TestQsoFrame(TkCase):
    def fake_qso(self, text='old 1\nold 2\n'):
        qso = tk.Text(self.root)
        qso.insert('end', text)
        qso.mark_set(tk.INSERT, '1.1')                  # a click into the QSO window
        qso.configure(state='disabled')
        ch_var = SimpleNamespace(output_win=text, new_tags=[], autoscroll=False, rx_beep_tr=False,
                                 new_data_tr=False)
        gui_root = SimpleNamespace(channel_index=1, get_ch_var=lambda ch_index=None: ch_var,
                                   ch_status_update=lambda: None)
        fake = SimpleNamespace(_qso_txt=qso, _gui_root=gui_root, _qso_line_limit=lambda: None,
                               see_end_qso_win=lambda: None,
                               _scroller=mock.Mock(at_end=lambda: True))       # G5 autoscroll helper
        fake._ansi_dec, fake._ansi_tags = {}, set()                                  # G8 ANSI helpers
        fake._ansi_segments = lambda *a: QsoFrame._ansi_segments(fake, *a)
        fake._config_ansi_tags = lambda: QsoFrame._config_ansi_tags(fake)
        fake._tag_call = lambda *a: QsoFrame._tag_call(fake, *a)                   # CORE-53 tag helper
        return fake, qso, ch_var

    def test_sys_msg_tag_covers_the_new_lines(self):
        fake, qso, _ch = self.fake_qso()
        QsoFrame.sysMsg_to_qso_task(fake, ('hello', 1))
        start, end = [str(i) for i in qso.tag_ranges('SYS-MSG')]
        self.assertEqual(start, '3.0')
        self.assertIn('hello', qso.get(start, end))
        self.assertEqual(qso.get('1.0', start), 'old 1\nold 2\n')

    def test_rx_in_active_channel_does_not_copy_the_text(self):
        fake, qso, ch_var = self.fake_qso()
        fake._all_tag_calls = ['MD1TES']
        ch_var.last_tag_name = 'MD1TES'
        ch_var.t2speech = False
        ch_var.output_win = 'STALE'
        conn = SimpleNamespace(user_db_ent=None, my_call_str='MD1TES', my_call='MD1TES', ch_index=1)
        QsoFrame._update_qso_rx(fake, conn, b'new line\n')
        self.assertTrue(qso.get('1.0', 'end-1c').endswith('new line\n'))
        self.assertEqual(ch_var.output_win, 'STALE')        # no O(n) copy per packet
        QsoFrame.sync_output_win(fake, ch_var)
        self.assertEqual(ch_var.output_win, qso.get('1.0', 'end-1c'))

    def test_rx_in_other_channel_still_buffers(self):
        fake, qso, ch_var = self.fake_qso()
        fake._gui_root.channel_index = 2
        fake._all_tag_calls = ['MD1TES']
        ch_var.last_tag_name = 'MD1TES'
        ch_var.t2speech = False
        conn = SimpleNamespace(user_db_ent=None, my_call_str='MD1TES', my_call='MD1TES', ch_index=1)
        QsoFrame._update_qso_rx(fake, conn, b'other\n')
        self.assertTrue(ch_var.output_win.endswith('other\n'))
        self.assertEqual(ch_var.new_tags, [('RX-MD1TES', len('other\n'))])


class TestChannelSwitchSync(TkCase):
    def test_switch_copies_widget_text_before_rebuild(self):
        """Also a click on the channel already shown: the rebuild must not use stale ChVars text."""
        from gui.guiMain.guiMain import PoPT_GUI_Main
        qso = tk.Text(self.root)
        qso.insert('end', 'live text\n')
        inp = tk.Text(self.root)
        ch_var = SimpleNamespace(output_win='stale', output_win_tags={})
        order = []
        qso_frame = SimpleNamespace(sync_output_win=lambda cv: (order.append('sync'),
                                                                 QsoFrame.sync_output_win(
                                                                     SimpleNamespace(_qso_txt=qso), cv)))
        fake = SimpleNamespace(
            channel_index=1, get_ch_var=lambda ch_index=None: ch_var, inp_txt=inp, qso_txt=qso,
            qso_frame=qso_frame, update_qso_Vars=lambda: order.append(('rebuild', ch_var.output_win)),
            ch_status_update=mock.Mock(), conn_btn_update=mock.Mock(), _reset_noty_bell=mock.Mock(),
            Pacman=mock.Mock(), _kanal_switch=mock.Mock())
        PoPT_GUI_Main._ch_btn_clk(fake, 1)
        self.assertEqual(order, ['sync', ('rebuild', 'live text\n')])


class TestDualPortLimits(TkCase):
    def test_m6_text_keeps_the_newest_lines(self):
        from gui import guiDualPortMon as dp
        text = tk.Text(self.root)
        text.insert('end', ''.join(f'l{i}\n' for i in range(30)))
        with mock.patch.object(dp, 'DP_MAX_LINES', 10):
            dp.DP_MonitorTab._limit_lines(text)
        lines = text.get('1.0', 'end-1c').split('\n')
        self.assertLessEqual(len(lines), 10)
        self.assertEqual(lines[-2], 'l29')                  # newest kept

    # Fern-GUI S2 (Auftrag 3): the pairs come from the core's ring (stream query 'dualport_monitor' with a sequence
    # number) - the port buffer, take()/clear() of the GUI and the window history (_HISTORY) are gone
    @staticmethod
    def _tab(ui, port_id=7):
        from gui import guiDualPortMon as dp
        fake = SimpleNamespace(_ui=ui, port_id=port_id, _since=0, _pending=[],
                               _primPort_text=mock.MagicMock(), _secPort_text=mock.MagicMock())
        return dp, fake

    @staticmethod
    def _compact(n, tx=False):
        return {'tx': tx, 'raw': f'{n:02x}', 'time': None, 'mod': 8}

    def test_reads_from_the_ring_by_sequence_number(self):
        from tests.fake_ui_client import FakeUiClient
        c = self._compact
        ring = {7: [(1, (c(1), None)), (2, (None, c(2, tx=True)))]}

        def stream(port_id, since):
            return {'seq': ring[port_id][-1][0], 'dropped': 0, 'more': False,
                    'entries': tuple(pair for seq, pair in ring[port_id] if seq > since)}
        ui = FakeUiClient(queries={'dualport_monitor': stream})
        dp, fake = self._tab(ui)
        with mock.patch.object(dp, 'decode_side', lambda side: {'n': int(side['raw'], 16)}):
            got = dp.DP_MonitorTab._get_mon_buf(fake)
            self.assertEqual(got, [[{'tx': False, 'ax25frame': {'n': 1}}, {}],
                                   [{}, {'tx': True, 'ax25frame': {'n': 2}}]])
            self.assertEqual(fake._since, 2)
            self.assertEqual(dp.DP_MonitorTab._get_mon_buf(fake), [])  # nothing new
            ring[7].append((3, (c(3), None)))
            self.assertEqual(len(dp.DP_MonitorTab._get_mon_buf(fake)), 1)
        self.assertEqual(ui.asked[-1], ('dualport_monitor', {'port_id': 7, 'since': 2}))

    def test_more_reads_the_next_page_at_once(self):
        from tests.fake_ui_client import FakeUiClient
        pages = {0: (2, True), 2: (4, True), 4: (6, True), 6: (8, True), 8: (9, False)}

        def stream(port_id, since):
            seq, more = pages[since]
            return {'seq': seq, 'dropped': 0, 'more': more, 'entries': tuple((self._compact(n), None)
                                                                               for n in range(since, seq))}
        dp, fake = self._tab(FakeUiClient(queries={'dualport_monitor': stream}))
        with mock.patch.object(dp, 'decode_side', lambda side: {'n': int(side['raw'], 16)}):
            first = dp.DP_MonitorTab._get_mon_buf(fake)
            self.assertEqual(len(first), 2 * dp.DP_READ_PAGES)          # at most DP_READ_PAGES pages per tick
            self.assertEqual(len(dp.DP_MonitorTab._get_mon_buf(fake)), 1)  # the rest next tick
        self.assertEqual(fake._since, 9)

    def test_real_codec_round_trip(self):
        # the compact side of the core (hex of the AX.25 frame) back into a frame conf the formatter can show
        from ax25.ax25_util.ax25monitor import monitor_frame_inp
        from core.ui_port.dualport import compact_side
        from gui import guiDualPortMon as dp
        from tests.device_fakes import ui_frame_bytes
        raw = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'hallo')
        side = compact_side({'tx': True, 'ax25frame': {}, 'frame_rawData': raw})
        drawn = dp._side(side)
        self.assertTrue(drawn['tx'])
        text = monitor_frame_inp(drawn['ax25frame'], {'port_name': 'P1', 'distance': False, 'aprs_dec': False,
                                                      'nr_dec': False, 'hex_out': False, 'decoding': 'Auto'})
        self.assertIn('MD1ABC', text)
        self.assertIn('hallo', text)
        self.assertEqual(dp._side(None), {})

    def test_core_says_no_nothing_drawn(self):
        from tests.fake_ui_client import FakeUiClient
        dp, fake = self._tab(FakeUiClient())                    # query unknown -> refused
        self.assertEqual(dp.DP_MonitorTab._get_mon_buf(fake), [])
        self.assertEqual(fake._since, 0)

    def test_clear_is_a_command_and_empties_the_texts(self):
        from tests.fake_ui_client import FakeUiClient
        ui = FakeUiClient()
        dp, fake = self._tab(ui)
        fake._pending = ['x']
        dp.DP_MonitorTab.del_mon_buf(fake)
        self.assertEqual(ui.calls_named('portgroup.monitor_clear'), [{'port_id': 7}])
        self.assertEqual(fake._pending, [])
        fake._primPort_text.delete.assert_called_once_with('1.0', tk.END)
        fake._secPort_text.delete.assert_called_once_with('1.0', tk.END)

    def test_clear_refused_still_empties_the_window(self):
        from tests.fake_ui_client import FakeUiClient
        ui = FakeUiClient(refuse={'portgroup.monitor_clear'})
        dp, fake = self._tab(ui)
        dp.DP_MonitorTab.del_mon_buf(fake)
        fake._primPort_text.delete.assert_called_once_with('1.0', tk.END)

    def test_no_live_port_access_left(self):
        import inspect
        from gui import guiDualPortMon as dp
        src = inspect.getsource(dp)
        for name in ('dualPort_monitor_buf', 'dualPort_monitor_take', 'get_PH_mainGUI', '_HISTORY', 'check_dualPort'):
            self.assertNotIn(name, src)


class TestMhCompare(unittest.TestCase):
    def test_unchanged_rows_do_not_rebuild(self):
        from gui.guiMH.guiMH import MHWin
        rows = [(('MD1TES', '0 P', '', '', '1', '0', '', '', '0', 'a', 'b'), False)]
        calls = []
        fake = SimpleNamespace(_tree_data=list(rows), _old_mh_data={},
                               _update_tree=lambda: calls.append('tree'), _update_map=lambda: calls.append('map'))
        MHWin._update_mh(fake)
        MHWin._update_mh(fake)                              # same rows: nothing to do
        self.assertEqual(calls, ['tree', 'map'])
        fake._tree_data = rows + [(('MD2TES',) + rows[0][0][1:], True)]
        MHWin._update_mh(fake)
        self.assertEqual(calls, ['tree', 'map', 'tree', 'map'])


if __name__ == '__main__':
    unittest.main()
