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

    def test_m6_buffer_is_bounded(self):
        from gui import guiDualPortMon as dp
        port = SimpleNamespace(check_dualPort=lambda: True, dualPort_monitor_buf=list(range(50)))
        fake = SimpleNamespace(_port=port, _port_mon_buf=list(range(-20, 0)))
        with mock.patch.object(dp, 'DP_MAX_BUF', 30):
            got = dp.DP_MonitorTab._get_mon_buf(fake)
        self.assertEqual(got, list(range(50)))
        self.assertEqual(port.dualPort_monitor_buf, [])
        self.assertEqual(fake._port_mon_buf, list(range(20, 50)))

    @staticmethod
    def _tab(port, buf=None):
        from gui import guiDualPortMon as dp
        fake = SimpleNamespace(_port=port, _port_mon_buf=list(buf or []), _restore=[],
                               _primPort_text=mock.MagicMock(), _secPort_text=mock.MagicMock())
        fake._takes = lambda: dp.DP_MonitorTab._takes(fake)
        return dp, fake

    @staticmethod
    def _port(calls, entries):
        return SimpleNamespace(port_id=7, check_dualPort=lambda: True, dualPort_monitor_buf=['never touched'],
                               dualPort_monitor_take=lambda: calls.append('take') or list(entries),
                               dualPort_monitor_clear=lambda: calls.append('clear'))

    def test_m6_takes_from_a_locked_port_buffer(self):
        # port group D1-5 (DEV-AX25): take()/clear() instead of re-assigning the port's list
        calls = []
        port = self._port(calls, [1, 2, 3])
        dp, fake = self._tab(port, [0])
        self.assertEqual(dp.DP_MonitorTab._get_mon_buf(fake), [1, 2, 3])
        self.assertEqual(fake._port_mon_buf, [0, 1, 2, 3])
        dp.DP_MonitorTab.close_tab(fake)
        self.assertEqual(port.dualPort_monitor_buf, ['never touched'])
        self.assertEqual(calls, ['take'])
        dp._HISTORY.clear()

    def test_history_comes_back_after_reopening(self):
        # KOORDINATION>GUI-67: closing and opening the monitor again keeps what was shown
        calls = []
        port = self._port(calls, ['b'])
        dp, first = self._tab(port, ['a'])
        dp.DP_MonitorTab.close_tab(first)
        self.assertEqual(list(dp._HISTORY), [7])
        _dp, second = self._tab(port)
        second._restore = dp.take_history(port)
        self.assertEqual(dp.DP_MonitorTab._get_mon_buf(second), ['a', 'b'])
        self.assertEqual(dp.DP_MonitorTab._get_mon_buf(second), ['b'])        # the history only once
        self.assertEqual(second._port_mon_buf, ['a', 'b', 'b'])
        dp._HISTORY.clear()

    def test_history_not_for_a_new_port_with_the_same_number(self):
        # review R17: a port created anew (reinit, new config) under the same number starts empty
        calls = []
        old_port = self._port(calls, [])
        dp, tab = self._tab(old_port, ['a'])
        dp.DP_MonitorTab.close_tab(tab)
        new_port = self._port(calls, [])
        self.assertEqual(dp.take_history(new_port), [])
        self.assertEqual(dp._HISTORY, {})                     # dropped, not kept for later
        dp.keep_history(old_port, ['a'])
        self.assertEqual(dp.take_history(old_port), ['a'])
        self.assertEqual(dp.take_history(old_port), [])       # once

    def test_history_without_weak_references(self):
        from gui import guiDualPortMon as dp

        class Slotted:
            __slots__ = ('port_id',)

            def __init__(self):
                self.port_id = 3
        port = Slotted()
        dp.keep_history(port, ['x'])
        self.assertEqual(dp.take_history(Slotted()), [])
        dp.keep_history(port, ['x'])
        self.assertEqual(dp.take_history(port), ['x'])

    def test_clear_empties_port_and_history(self):
        calls = []
        port = self._port(calls, [])
        dp, fake = self._tab(port, ['x'])
        dp.keep_history(port, ['old'])
        fake._restore = ['old']
        dp.DP_MonitorTab.del_mon_buf(fake)
        self.assertEqual(calls, ['clear'])
        self.assertEqual((fake._port_mon_buf, fake._restore, dp._HISTORY), ([], [], {}))
        self.assertEqual(port.dualPort_monitor_buf, ['never touched'])

    def test_clear_on_an_old_port_resets_its_list(self):
        port = SimpleNamespace(port_id=8, check_dualPort=lambda: True, dualPort_monitor_buf=[1, 2])
        dp, fake = self._tab(port, ['x'])
        dp.DP_MonitorTab.del_mon_buf(fake)
        self.assertEqual((port.dualPort_monitor_buf, fake._port_mon_buf), ([], []))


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
