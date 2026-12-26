"""KOORDINATION>GUI-210 (live report, new PR mail window):
(a) closing the compose window after its message center was closed raised TclError in on_bbsTab_select and the
    window stayed open - it always goes now, the center is told only while it is there;
(b) 'From' came preset with the box station of this station - an own station with a signature of its own comes
    first, else the last sender, BBS / box calls never by themselves;
(c) the signature is no longer put into the text: it is shown grey before the mail footer, added when sending,
    drafts and templates go without it; the cursor stands at the top of an empty text.
Calls MD<n>xxx only. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import cfg.pms_compose_cfg as pc
import test_gui_bbs_newmsg_sender as _snd
import test_gui_msgcenter_compose as _cw
from gui.msgcenter import signature_model as sm

SIGS = {'sigs': [{'name': 'Funk', 'text': '73 de MD1HST\nOP Hans'}, {'name': 'Kurz', 'text': '73'}],
        'default': {'*': {'PN': 'Kurz', 'BL': ''}, 'MD3ABC': {'PN': 'Funk', 'BL': ''}}}


def text_of(struc) -> str:
    """ the text of a mail as DEV-BBS' new_msg / update_msg got it """
    msg = struc.get('msg', b'')
    return msg.decode('utf-8') if isinstance(msg, bytes) else str(msg)


class _SigCfg(_snd._Cfg):
    def __init__(self, stations, gui, sigs):
        super().__init__(stations, gui)
        self.sigs = sigs

    def get_CFG_by_key(self, key):
        if key == pc.SIG_KEY:
            return self.sigs
        return self._real.get_CFG_by_key(key)


class _Win(unittest.TestCase):
    STATIONS = (('MD1BBS', 'USER'), ('MD1HST', 'USER'), ('MD3ABC', 'USER'), ('MD1BBS', 'BOX'))
    open = _cw.TestComposeWindow.open
    pump = _cw.TestComposeWindow.pump
    SIGS = SIGS

    def setUp(self):
        _cw.TestComposeWindow.setUp(self)
        from cfg.cfg_mirror import CfgMirror
        self.cfg = _SigCfg(self.STATIONS, {}, self.SIGS)
        self.parent.cfg_mirror = CfgMirror(cfg=self.cfg, cache=False)


class TestClose(_Win):
    def test_closes_after_the_center_went(self):
        center = tk.Toplevel(self.root)
        center.on_bbsTab_select = mock.Mock(side_effect=tk.TclError('invalid command name ".!treeview"'))
        center.main_win, center.style_name, center.text_size = self.root, 'default', 10
        center.style = self.parent.style
        center.ui_client, center.ui_collector = self.parent.ui_client, self.parent.ui_collector
        center.toplevel_manager = self.parent.toplevel_manager
        center.cfg_mirror = self.parent.cfg_mirror
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        win = BBS_newMSG(center, {})
        win.update()
        with self.assertLogs('PoPT', 'WARNING'):
            win._close()                                            # the center raises: the window still goes
        self.assertFalse(win.winfo_exists())
        self.assertIsNone(self.parent.toplevel_manager.newPMS_MSG_win)
        win = BBS_newMSG(center, {})
        win.update()
        center.on_bbsTab_select.reset_mock()
        center.destroy()
        win._close()                                                # the center is gone: not asked at all
        center.on_bbsTab_select.assert_not_called()
        self.assertIsNone(self.parent.toplevel_manager.newPMS_MSG_win)

    def test_center_refresh_skipped_while_closing(self):
        from gui.msgcenter.center_win import MessageCenter
        center = SimpleNamespace(_closing=True, winfo_exists=lambda: 1, _refresh_tree=mock.Mock(),
                                 _load_list=mock.Mock())
        MessageCenter.on_bbsTab_select(center)
        center._refresh_tree.assert_not_called()
        center._closing = False
        MessageCenter.on_bbsTab_select(center)
        center._refresh_tree.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
