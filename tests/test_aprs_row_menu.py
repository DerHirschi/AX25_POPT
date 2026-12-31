"""
PRIO 67 stage 2 (DEV-GUI/berichte/PRIO67_STUFE2_LISTEN.md): row menus of the APRS tables. 'Show on the map',
'Message to …' (opens the new message window with the recipient, never sends) and 'Open in user DB'.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui


class _DB:
    @staticmethod
    def get_location(call):
        return (50.0, 8.0, 'JO40') if call == 'MD1AAA' else (0, 0, '')


def _client(ais=None, db=_DB()):
    """ Fern-GUI S2 order 5: the position comes from the query aprs.userdb_position (tests/aprs_ui_client.py) """
    core = aprs_core(ais)
    core.get_userDB = lambda: db
    return AprsUiClient(core)


def _gui(opened, mon=None, msg=None, db=_DB()):
    mgr = SimpleNamespace(aprs_mon_win=mon, aprs_pn_msg_win=msg, user_db=[])
    mgr.open_window = opened.append
    mgr.open_user_db_win = lambda ent_key='': mgr.user_db.append(ent_key)
    return aprs_gui(_client(db=db), toplevel_manager=mgr)


class TestActions(unittest.TestCase):
    def test_clean_call(self):
        from gui.aprs.aprs_row_actions import clean_call
        self.assertEqual(clean_call('MD9OWN:MD1AAA-7'), 'MD1AAA-7')
        self.assertEqual(clean_call('md2dig*'), 'MD2DIG')
        self.assertEqual(clean_call(None), '')

    def test_show_on_map_and_position(self):
        from gui.aprs.aprs_row_actions import has_position, show_on_map
        shown, opened = [], []
        mon = SimpleNamespace(_show_call_on_map=lambda c: shown.append(c) or True, lift=lambda: None)
        gui = _gui(opened, mon=mon)
        self.assertTrue(has_position(gui, 'MD1AAA'))
        self.assertFalse(has_position(gui, 'MD1BBB'))
        self.assertFalse(has_position(_gui([], db=None), 'MD1AAA'))
        self.assertTrue(show_on_map(gui, 'MD1AAA*'))
        self.assertEqual((opened, shown), (['aprs_mon'], ['MD1AAA']))
        self.assertFalse(show_on_map(gui, ''))

    def test_message_to_only_opens(self):
        from gui.aprs.aprs_row_actions import message_to
        asked, opened = [], []
        msg = SimpleNamespace(new_message_to=lambda c: asked.append(c) or True)
        self.assertTrue(message_to(_gui(opened, msg=msg), 'MD9OWN:MD1AAA'))
        self.assertEqual((opened, asked), (['aprs_msg'], ['MD1AAA']))
        self.assertFalse(message_to(_gui([], msg=SimpleNamespace()), 'MD1AAA'))

    def test_entries(self):
        from gui.aprs.aprs_row_actions import call_entries
        from gui.gui_classes.row_menu_model import resolve
        opened = []
        gui = _gui(opened, msg=SimpleNamespace(new_message_to=lambda c: True))
        with mock.patch('gui.UserDB.userdb_known.known', return_value=True):        # P149: MD1BBB has an entry
            lines = resolve(call_entries(gui, 'peer'), {'peer': 'MD1BBB'}, lambda k: k, [['MD1BBB']])
        self.assertEqual([(l[1], l[2]) for l in lines],
                         [('aprs_rm_show_map', False), ('aprs_rm_message_to', True), ('rm_open_userdb', True)])
        lines[2][3][0](lines[2][3][1])
        self.assertEqual(gui.toplevel_manager.user_db, ['MD1BBB'])
        empty = resolve(call_entries(gui, 'peer'), {'peer': ''}, lambda k: k, [['']])
        self.assertFalse(any(l[2] for l in empty))


class TestMessageWindowMenus(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        from tests.test_aprs_msg_window import FakeAIS
        self.ais = FakeAIS()
        self.opened = []
        self.mgr = SimpleNamespace(aprs_pn_msg_win=None, aprs_mon_win=None)
        self.mgr.open_window = self.opened.append
        self.win_root = aprs_gui(_client(self.ais), main_win=self.root, style=None, style_name='default',
                                 toplevel_manager=self.mgr)
        p = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_msg_win.POPT_CFG.get_stat_CFG_keys',
                       return_value=['MD9OWN', 'MD9DIG'])
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()

    def test_three_tables_message_to_never_sends(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_msg_win import APRSMessageWindow, _tr
        from gui.gui_classes.guiCL_row_menu import menu_of
        win = APRSMessageWindow(self.win_root)
        self.root.update()
        want = [_tr('aprs_rm_show_map'), _tr('aprs_rm_message_to'), _tr('rm_open_userdb')]
        for tree in (win._conv_tree, win._bln_tree, win._out_tree):
            iids = tree.get_children()
            self.assertTrue(iids)
            lines = menu_of(tree).lines(iids[0])
            self.assertEqual([l[1] for l in lines[:3]], want)
            self.assertEqual([l[0] for l in lines[3:]], ['sep', 'copy', 'copy'])      # base entries follow
        conv = win._conv_tree
        lines = menu_of(conv).lines(conv.get_children()[0])
        self.assertTrue(lines[0][2])                                   # MD1AAA has a position: map entry active
        lines[1][3][0](lines[1][3][1])                                 # 'Message to …'
        self.assertEqual(self.opened, ['aprs_msg'])
        self.assertIsNotNone(win.new_msg_win)
        self.assertEqual(win.new_msg_win._to_call_var.get(), 'MD1AAA')
        self.assertEqual(self.ais.sent, [])                            # opened, nothing sent
        bln = win._bln_tree
        self.assertFalse(menu_of(bln).lines(bln.get_children()[0])[0][2])   # no position known: grey


if __name__ == '__main__':
    unittest.main()
