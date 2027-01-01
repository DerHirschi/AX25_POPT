"""
R83-1 B5 (KOORDINATION>CORE-346): remote GUI - the connect button was one state behind. The button reads the
snapshot 'channels'; in the remote GUI the new value comes without waiting (ui_access, GCV-27) and
PoPT_GUI_Main.snapshot_came drew the channel buttons only: after a connect the button still said 'Connect', after
the end 'Disconnect', until the next connection event. Now a new 'channels' draws the connect button too.
Real snapshot_came + conn_btn_update_task, tasker run at once; calls MD<n>xxx.
"""
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from gui.guiMain.guiMain import PoPT_GUI_Main


class _Btn:
    def __init__(self):
        self.cfg = dict(bg='green', text='Connect')

    def cget(self, key):
        return self.cfg[key]

    def configure(self, **kw):
        kw.pop('command', None)
        self.cfg.update(kw)


class TestRemoteConnectButton(unittest.TestCase):
    def setUp(self):
        self.rows = {}
        p = mock.patch('gui.guiMain.guiMain.channel_snap', lambda owner, ch: self.rows.get(ch))
        p.start()
        self.addCleanup(p.stop)
        self.btn = _Btn()
        tasker = NS(add_tasker_q=lambda fnc: fnc())
        self.win = NS(channel_index=1, _conn_btn=self.btn, _GuiTasker=tasker, disco_conn=None,
                      toplevel_manager=NS(open_new_conn_win=None), chBtn_frame=NS(ch_btn_status_update=lambda: None),
                      ch_status_update=lambda: None)
        self.win.conn_btn_update = lambda: PoPT_GUI_Main.conn_btn_update(self.win)
        self.win.conn_btn_update_task = lambda: PoPT_GUI_Main.conn_btn_update_task(self.win)

    def came(self, name='channels'):
        PoPT_GUI_Main.snapshot_came(self.win, name)

    def test_connect_then_end(self):
        self.rows[1] = {'to_call': 'MD5ABC', 'my_call': 'MD2AAA'}     # the new snapshot: channel 1 connected
        self.came()
        self.assertEqual((self.btn.cget('bg'), self.btn.cget('text')), ('red', 'Disconnect'))
        self.rows.clear()                                               # the link ended
        self.came()
        self.assertEqual((self.btn.cget('bg'), self.btn.cget('text')), ('green', 'Connect'))

    def test_other_snapshots_leave_the_button(self):
        self.rows[1] = {'to_call': 'MD5ABC'}
        self.came('mh_recent')
        self.assertEqual(self.btn.cget('bg'), 'green')


if __name__ == '__main__':
    unittest.main()
