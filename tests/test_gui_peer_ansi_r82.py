import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""CORE>GUI-2-14 (R82, user correction): the channel's ANSI display follows the peer - UI event peer_ansi.

  * guiMain.set_peer_ansi(ch_id, uid, gen): ansi_opt of the channel on, the side frame boxes follow when the
    channel is shown; refused while uid / gen name another connection (P151); a snapshot without the connection
    yet does not refuse; once per connection (switched off by hand it stays off); ch 0 / no uid: nothing
  * a new connection on the channel starts off: the RX path (QsoFrame._ansi_segments) drops a switch of another
    uid - set by the event or by hand (_chk_ansi binds it to the connection shown)
  * TkUiCollector._ev_peer_ansi reaches it (when the core's branch brings the event)
Calls MD<n>xxx. Tk only where the QSO text is used.
"""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import guiMain as gm
from gui.guiMain.guiMain_ChVars import ChVars
from gui.guiMain.frames import guiMain_TabbedSideFrame as side_mod
from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
from gui.gui_classes.ansi_model import TagBudget

E = '\x1b'


def window(ch_index=1):
    ch = {1: ChVars(), 2: ChVars()}
    side = mock.Mock()
    win = SimpleNamespace(channel_index=ch_index, qso_frame=mock.Mock(), tabbed_sideFrame=side, tabbed_sideFrame2=None,
                          get_ch_var=lambda ch_index=0: ch[ch_index or win.channel_index])
    return win, ch, side


class TestSetPeerAnsi(unittest.TestCase):
    def call(self, win, ref, **kw):
        with mock.patch.object(gm, 'conn_ref', return_value=ref):
            return gm.PoPT_GUI_Main.set_peer_ansi(win, **kw)

    def test_on_and_boxes_follow(self):
        win, ch, side = window()
        self.assertTrue(self.call(win, {'uid': 'u1', 'gen': 3}, ch_id=1, uid='u1', gen=3))
        self.assertEqual((ch[1].ansi_opt, ch[1].ansi_uid), (True, 'u1'))
        side.show_channel_checks.assert_called_once_with()
        win.qso_frame.reset_ansi.assert_called_once_with(1)

    def test_other_channel_no_boxes(self):
        win, ch, side = window(ch_index=1)
        self.assertTrue(self.call(win, {'uid': 'u2'}, ch_id=2, uid='u2', gen=1))
        self.assertTrue(ch[2].ansi_opt)
        self.assertFalse(ch[1].ansi_opt)
        side.show_channel_checks.assert_not_called()

    def test_other_connection_refused(self):
        win, ch, _side = window()
        self.assertFalse(self.call(win, {'uid': 'u9', 'gen': 3}, ch_id=1, uid='u1', gen=3))
        self.assertFalse(self.call(win, {'uid': 'u1', 'gen': 4}, ch_id=1, uid='u1', gen=3))
        self.assertFalse(ch[1].ansi_opt)

    def test_snapshot_without_the_connection_yet(self):
        win, ch, _side = window()
        self.assertTrue(self.call(win, {}, ch_id=1, uid='u1', gen=1))
        self.assertTrue(ch[1].ansi_opt)

    def test_once_per_connection_off_by_hand_stays_off(self):
        win, ch, _side = window()
        self.call(win, {'uid': 'u1'}, ch_id=1, uid='u1', gen=1)
        ch[1].ansi_opt = False                                       # the sysop switched it off
        self.assertFalse(self.call(win, {'uid': 'u1'}, ch_id=1, uid='u1', gen=1))
        self.assertFalse(ch[1].ansi_opt)

    def test_nothing_without_channel_or_uid(self):
        win, ch, _side = window()
        for kw in ({'ch_id': 0, 'uid': 'u1'}, {'ch_id': None, 'uid': 'u1'}, {'ch_id': 1, 'uid': ''},
                   {'ch_id': 'x', 'uid': 'u1'}, {'ch_id': 1, 'uid': 'u1', 'gen': 'x'}):
            self.assertFalse(self.call(win, {'uid': 'u1', 'gen': 2}, **kw))
        self.assertFalse(ch[1].ansi_opt)

    def test_collector_reaches_it(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        if not hasattr(TkUiCollector, '_ev_peer_ansi'):
            self.skipTest("the core's event peer_ansi is not on this branch yet (feat/core-r82-ansi-flag)")
        col = TkUiCollector.__new__(TkUiCollector)
        col._gui = mock.Mock()
        col._ev_peer_ansi({'ch_id': 2, 'uid': 'u2', 'gen': 5})
        col._gui.set_peer_ansi.assert_called_once_with(ch_id=2, uid='u2', gen=5)


class TestByHand(unittest.TestCase):
    def test_switch_binds_to_the_connection_shown(self):
        win, ch, _side = window()
        side = SimpleNamespace(_root_class=win, _ansi_var=mock.Mock(get=lambda: True))
        with mock.patch.object(side_mod, 'conn_ref', return_value={'uid': 'u7', 'gen': 1}):
            side_mod.SideTabbedFrame._chk_ansi(side)
        self.assertEqual((ch[1].ansi_opt, ch[1].ansi_uid), (True, 'u7'))


class TestNewConnectionStartsOff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as e:
            raise unittest.SkipTest(f'no display: {e}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.ch = {1: ChVars()}
        self.ch[1].output_win, self.ch[1].new_tags, self.ch[1].output_win_tags = '', [], {}
        self.side = mock.Mock()
        self.gui = SimpleNamespace(channel_index=1, text_size=11, tabbed_sideFrame=self.side,
                                   get_ch_var=lambda ch_index=0: self.ch[1])
        f = QsoFrame.__new__(QsoFrame)
        f._gui_root = self.gui
        f._qso_txt = tk.Text(self.root)
        self.addCleanup(f._qso_txt.destroy)
        f._scroller = mock.Mock(at_end=lambda: True)
        f._all_tag_calls = ['MD2ABC']
        f._ansi_dec, f._ansi_tags, f._ansi_fonts = {}, set(), {}
        f._ansi_budget = TagBudget(live=f._live_ansi_tags)
        f._qso_txt.tag_config('RX-MD2ABC', foreground='#d0d0d0', background='#101010')   # as set_tags builds it
        self.f = f

    def rx(self, uid, text):
        conn = SimpleNamespace(user_db_ent=None, my_call_str='MD2ABC', my_call='MD2ABC', ch_index=1,
                               to_call_str='MD3XYZ', uid=uid)
        self.f._update_qso_rx(conn, text.encode())

    def test_same_connection_keeps_new_one_off(self):
        self.ch[1].ansi_opt, self.ch[1].ansi_uid = True, 'u1'
        self.rx('u1', f'{E}[31mred\n')
        self.assertTrue(self.ch[1].ansi_opt)
        self.assertNotIn('\x1b', self.f._qso_txt.get('1.0', 'end-1c'))
        self.rx('u2', f'{E}[32mgreen\n')
        self.assertEqual((self.ch[1].ansi_opt, self.ch[1].ansi_uid), (False, ''))
        self.assertIn('[32mgreen', self.f._qso_txt.get('1.0', 'end-1c'))      # off: as before G8
        self.side.show_channel_checks.assert_called_once_with()

    def test_switch_without_connection_stays(self):
        self.ch[1].ansi_opt = True                                     # by hand before any connection
        self.rx('u1', f'{E}[31mred\n')
        self.assertTrue(self.ch[1].ansi_opt)


if __name__ == '__main__':
    unittest.main()
