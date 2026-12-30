"""R71 user wish (KOORDINATION): in 'New PR mail' the preview of signature and footer (grey, below the text) took
almost half the height at 1536x810. It folds now: a narrow head line '▸ Signature/footer (preview)' opens and
closes it, folded the text gets the room, factory folded; the state is kept in the GUI config
(gui_main_parm.gui_cfg_mail_sig_open, frozen as the real client's mirror gives it). Sending is unchanged:
signature and footer are added as before.
Counter checks: without signature and footer there is no head line either; a config that cannot be read means
folded, never an error. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from unittest import mock

from core.ui_port.plain import freeze

import test_gui_footer_preview_r64 as _fp
from tests.display_ok import display_ok

REPLY = {'flag': 'E', 'typ': 'P', 'from_call': 'MD1HST', 'to_call': 'MD2ABC', 'to_bbs': 'MD2BBS',
         'subject': 'Runde', 'msg': 'Hallo'}


class Mirror:
    """ the GUI part of the config as the real client's mirror gives it: frozen; set_gui keeps the new area """
    def __init__(self, open_=None):
        self.area = {'gui_lang': 1} if open_ is None else {'gui_lang': 1, 'gui_cfg_mail_sig_open': open_}
        self.sets = []

        from gui.guiMain import ui_access
        self._real = ui_access.mirror_of(None)              # everything else: the real (local) mirror

    def __getattr__(self, name):
        return getattr(self._real, name)

    def get_CFG_by_key(self, key):
        return freeze(self.area) if key == 'gui_main_parm' else self._real.get_CFG_by_key(key)

    def set_gui(self, area, value):
        self.sets.append((area, dict(value)))
        self.area = dict(value)


class Broken(Mirror):
    def get_CFG_by_key(self, key):
        if key == 'gui_main_parm':
            raise OSError('config not readable')
        return super().get_CFG_by_key(key)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFold(_fp.TestComposeWindow):
    for _n in [n for n in dir(_fp.TestComposeWindow) if n.startswith('test_')]:
        locals()[_n] = None                     # the parent's tests run in their own module
    del _n

    def win(self, mirror, core=None):
        p = mock.patch('gui.guiMain.ui_access.mirror_of', return_value=mirror)
        p.start()
        self.addCleanup(p.stop)
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        return self.plain_open(BBS_newMSG, core or _fp.Core())     # not the parent's open: it unfolds

    def plain_open(self, cls, core):
        from gui.guiMain import ui_access
        from gui.msgcenter import footer_preview as fp
        query0 = ui_access.core_query_then

        def core_query_then(owner, name, done, /, **args):
            if name == fp.QUERY:
                return core.ask(name, done, **args)
            return query0(owner, name, done, **args)
        p = mock.patch('gui.guiMain.ui_access.core_query_then', core_query_then)
        p.start()
        self.addCleanup(p.stop)
        win = cls(self.parent, REPLY)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        return win

    def test_factory_folded_text_gets_the_room(self):
        win = self.win(Mirror())
        self.assertTrue(win._preview_box.winfo_ismapped())
        self.assertTrue(win._preview_head.cget('text').startswith('▸ '))
        self.assertFalse(win._footer_lbl.winfo_ismapped())
        self.assertEqual(win._footer_lbl.cget('text'), _fp.SHOWN)        # ready, only not shown
        folded = win._text.winfo_height()
        win._toggle_preview()
        win.update()
        self.assertTrue(win._footer_lbl.winfo_ismapped())
        self.assertTrue(win._preview_head.cget('text').startswith('▾ '))
        self.assertLess(win._text.winfo_height(), folded)                # unfolded: the text gives room

    def test_state_kept_in_the_gui_config(self):
        mirror = Mirror(False)
        win = self.win(mirror)
        win._preview_head.event_generate('<Button-1>')
        win.update()
        self.assertEqual(mirror.sets[-1], ('gui_main_parm', {'gui_lang': 1, 'gui_cfg_mail_sig_open': True}))
        win.destroy()
        win = self.win(mirror)                                           # the next window opens unfolded
        self.assertTrue(win._footer_lbl.winfo_ismapped())

    def test_counter_check_no_preview_no_head_and_bad_config(self):
        win = self.win(Mirror(True), _fp.Core(on=False))
        self.assertFalse(win._preview_box.winfo_ismapped())
        broken = Broken()
        with self.assertLogs('PoPT', 'WARNING'):
            win = self.win(broken)
        self.assertFalse(win._footer_lbl.winfo_ismapped())

    def test_factory_key_exists(self):
        from cfg.default_config import getNew_maniGUI_parm
        self.assertIs(getNew_maniGUI_parm()['gui_cfg_mail_sig_open'], False)


if __name__ == '__main__':
    unittest.main()
