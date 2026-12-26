""" R65 (DEV-UserDB, KOORDINATION): Tools menu 'User-DB-Sync: Partner …' opens the UserDB sync window on its
partner list (open_sync_window(root_win) without a call). Admin only, as every admin entry: greyed (not hidden)
when the menu opens with another role, and the action itself opens nothing without admin (counter check). """
import cli  # noqa: F401  (import order)
import tkinter as tk
import unittest
from unittest import mock

from cfg.string_tab_qsomenu import STR_TABLE_QSOMENU
from fnc.str_fnc import get_strTab
from gui.guiMain import menubar_model as mb
from test_gui_restart_menu import _Client


class TestUdsPartnersMenu(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def utils(self, role):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = lambda k: get_strTab(k, 0)
        u._toplevelMng = mock.MagicMock()
        u._root_cl = mock.MagicMock(view_mode=None)
        client = _Client(mock.Mock(can_restart=True))
        client.role = role
        u._root_cl.ui_client = client
        u._guiChannels = mock.MagicMock()
        u.init_menubar()
        return u

    def entry(self, u):
        heads = [h for h, _i in mb.MENUBAR]
        menu = self.root.nametowidget(u.menubar.entrycget(heads.index('mb_files_tools'), 'menu'))
        labels = [menu.entrycget(i, 'label') if menu.type(i) != 'separator' else ''
                  for i in range(menu.index('end') + 1)]
        return menu, labels.index('User-DB-Sync: Partner …')

    def test_in_tools_admin_only(self):
        self.assertEqual(dict((a, h) for h, _l, a, _k in mb.entries())['uds_partners'], 'mb_files_tools')
        self.assertIn('uds_partners', mb.ADMIN_ONLY)
        self.assertEqual(len(STR_TABLE_QSOMENU['mb_uds_partners']), 11)
        self.assertTrue(all(t.strip() for t in STR_TABLE_QSOMENU['mb_uds_partners']))

    def test_admin_opens_partner_list(self):
        u = self.utils('admin')
        menu, index = self.entry(u)
        menu.tk.call(menu.cget('postcommand'))                 # the menu opens
        self.assertEqual(menu.entrycget(index, 'state'), 'normal')
        with mock.patch('gui.UserDB.guiUserDBsync.open_sync_window') as opened:
            menu.invoke(index)
        opened.assert_called_once_with(u._root_cl)              # no call: the partner list

    def test_counter_check_not_admin(self):
        for role in ('operator', 'viewer', ''):
            u = self.utils('admin')
            u._root_cl.ui_client.role = role
            menu, index = self.entry(u)
            menu.tk.call(menu.cget('postcommand'))
            self.assertEqual(menu.entrycget(index, 'state'), 'disabled', role)       # greyed, still there
            with mock.patch('gui.UserDB.guiUserDBsync.open_sync_window') as opened:
                u._menu_actions()['uds_partners']()                                  # even when called
            opened.assert_not_called()


if __name__ == '__main__':
    unittest.main()
