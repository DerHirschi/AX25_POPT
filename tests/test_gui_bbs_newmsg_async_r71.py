"""PRIO 98 (R71, KOORDINATION): the compose window BBS_newMSG opens without waiting in the Tk thread - bbs.compose_cfg,
addressbook.list, userdb.prmail_all and bbs.footer_preview go over query_async (the 200-ms smoke counted them as
synchronous waits). The last bbs.compose_cfg is kept on the main window as start value of the next window; an
answer after closing calls nothing. Calls MD<n>xxx only. Needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import test_gui_bbs_newmsg_gui210_r70 as _g210
from tests.display_ok import display_ok

OPEN_QUERIES = ('bbs.compose_cfg', 'addressbook.list', 'userdb.prmail_all', 'bbs.footer_preview')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestOpenWithoutWaiting(_g210._Win):        # own stations MD1BBS, MD1HST, MD3ABC

    def setUp(self):
        super().setUp()
        self.world.core.get_userDB = lambda: SimpleNamespace(get_all_PRmail=lambda: ['MD4ABC@MD4BBS'],
                                                             get_PRmail=lambda _c: '')
        from gui.guiMain import ui_access
        self.sync = []
        query0 = ui_access.core_query

        def core_query(owner, name, **args):
            self.sync.append(name)
            return query0(owner, name, **args)
        patch = mock.patch('gui.guiMain.ui_access.core_query', core_query)
        patch.start()
        self.addCleanup(patch.stop)

    def open_now(self):
        from gui.bbs_gui.guiBBS_newMSG import BBS_newMSG
        win = BBS_newMSG(self.parent, {})
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win.update()
        return win

    def test_no_sync_query_at_opening(self):
        win = self.open_now()
        self.assertFalse(win.compose_ready())                   # not there yet: the window is already open
        self.pump(win, lambda: win.compose_ready() and 'MD4ABC@MD4BBS' in win._chiefs)
        self.assertEqual([n for n in self.sync if n in OPEN_QUERIES], [])
        self.assertIn('MD4ABC@MD4BBS', win._chiefs)
        self.assertEqual(win._pms_cfg.get('user'), 'MD1BBS')
        menu = win._home_menu['menu']
        self.assertEqual([menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)],
                         ['AUTO', 'MD3BBS.#NI.DEU.EU'])
        self.assertEqual(win._home_bbs_var.get(), 'AUTO')

    def test_next_window_starts_with_the_kept_answer(self):
        win = self.open_now()
        self.pump(win, win.compose_ready)
        win.destroy()
        second = self.open_now()
        self.assertFalse(second.compose_ready())
        self.assertEqual(second._pms_cfg.get('user'), 'MD1BBS')    # at once, from the main window

    def test_sender_picked_by_the_user_is_kept(self):
        from gui.bbs_gui.guiBBS_newMSG import KEPT_CFG_ATTR
        setattr(self.parent, KEPT_CFG_ATTR, {'user': 'MD3ABC'})   # an old start value: the answer reorders
        win = self.open_now()
        before = list(win._sender_opts)
        pick = [c for c in before if c != win._from_call_var.get() and c != 'MD3ABC'][0]
        win._from_call_var.set(pick)
        self.pump(win, win.compose_ready)
        self.assertNotEqual(win._sender_opts, before)              # the menu was made again
        self.assertEqual(win._from_call_var.get(), pick)

    def test_answer_after_closing_calls_nothing(self):
        from gui.bbs_gui.guiBBS_newMSG import KEPT_CFG_ATTR
        win = self.open_now()
        win.destroy()
        for _ in range(30):
            self.world.pump()
            self.col.drain()
            self.root.update()
        self.assertFalse(win.compose_ready())
        self.assertFalse(hasattr(self.parent, KEPT_CFG_ATTR))     # the late answer was dropped


if __name__ == '__main__':
    unittest.main()
