"""GCV-45 siblings (KOORDINATION>GUI-336, Testwache 471): a save that did not save gives no praise ('Praise: You did
well!!', lob_gen) and says it - in the BBS settings, the APRS settings and the User-DB window. Before:
- APRS: the praise came at the click of Save / OK, whatever aprs.settings_save answered (refused, not sent);
- BBS: the praise came after bbs.cfg_apply, before the own areas (mail server ...) answered - a refused
  bbs.mailsrv_apply was said and praised; input typed on a window without the core's values (GUI-323) was
  dropped with a monitor line only, no dialog;
- User-DB: the fields refused (dialog of R71 #6) and then still praised (OK) / 'saved' (Save), the file save's
  answer was not looked at.
Calls MD<n>xxx only, ports 10093+n."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

PRAISE = 'PRAISE-GCV45'


# ---------------------------------------------------------------- APRS
class TestAprsSaveNoPraise(unittest.TestCase):
    def setUp(self):
        from aprs_ui_client import AprsUiClient, aprs_core
        from test_aprs_s2_settings import Station, cfg_patch, new_store
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        from cfg.cfg_mirror import CfgMirror
        self.store = new_store()
        p = cfg_patch(self.store)
        p.start()
        self.addCleanup(p.stop)
        for target in ('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Digi.messagebox.showwarning',
                       'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_IGate.messagebox.showwarning',
                       'gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Store.messagebox.showwarning'):
            w = mock.patch(target)
            w.start()
            self.addCleanup(w.stop)
        lob = mock.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main.lob_gen', return_value=PRAISE)
        lob.start()
        self.addCleanup(lob.stop)
        warn = mock.patch('tkinter.messagebox.showwarning')     # the module's own name on the base: none
        self.warn = warn.start()
        self.addCleanup(warn.stop)
        self.station = Station(self.store)
        self.client = AprsUiClient(aprs_core(self.station, calls={1: ['MD9OWN']}))
        self.notes = []
        self.main = mock.MagicMock(main_win=self.root, style=ttk.Style(self.root), style_name='default')
        self.main.main_win = self.root
        self.main.ui_client = self.client
        self.main.cfg_mirror = CfgMirror(client=self.client)
        self.main.ui_collector = SimpleNamespace(job_waiters={})
        self.main.toplevel_manager = SimpleNamespace(settings_win=None)
        self.main.sysMsg_to_monitor = self.notes.append

    def window(self):
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import APRSSettingsMain
        win = APRSSettingsMain(self.main)
        win.update_idletasks()
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        win._tab_list['aprs_digi_settings']._digi_active_var.set(True)     # one change: a command goes
        return win

    def praised(self):
        return self.notes.count(PRAISE)

    def held(self):
        """ aprs.settings_save sent, its job_done kept here (the test answers it) """
        done = []

        def call(_win, name, cb, **_args):
            done.append(cb)
            return 7, ''
        return done, mock.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main.aprs_ui.call_then_try',
                                side_effect=call)

    def test_saved_praises_once_after_the_answer(self):
        win = self.window()
        done, p = self.held()
        with p:
            self.assertIsNone(win._save_btn())                 # sent, the answer is outstanding
        self.assertEqual(self.praised(), 0)                     # no praise at the click
        done[0](True, '')
        self.assertEqual(self.praised(), 1)
        self.warn.assert_not_called()

    def test_refused_answer_no_praise_dialog_window_stays(self):
        win = self.window()
        done, p = self.held()
        with p:
            win._save_btn()
        done[0](False, 'refused: role viewer')
        self.assertEqual(self.praised(), 0)
        self.warn.assert_called_once()
        self.assertIn('refused: role viewer', self.warn.call_args[0][1])
        self.assertIs(self.warn.call_args[1]['parent'], win)
        self.assertTrue(win.winfo_exists())

    def test_not_sent_no_praise_dialog_save_false(self):
        win = self.window()
        with mock.patch('gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main.aprs_ui.call_then_try',
                        return_value=(0, 'no connection to the core')):
            self.assertIs(win._save_btn(), False)
            self.assertIs(win._ok_btn(), False)                 # OK: nothing went - the window stays open
        self.assertEqual(self.praised(), 0)
        self.assertEqual(self.warn.call_count, 2)
        self.assertTrue(win.winfo_exists())

    def test_ok_closes_refusal_said_over_the_main_window(self):
        """ N162: OK closes at once; the refusal that comes after is a dialog over the main window, no praise """
        win = self.window()
        done, p = self.held()
        with p:
            self.assertIs(win._ok_btn(), True)
        self.assertFalse(win.winfo_exists())
        done[0](False, 'Refused')
        self.assertEqual(self.praised(), 0)
        self.warn.assert_called_once()
        self.assertIs(self.warn.call_args[1]['parent'], self.root)
        self.assertTrue(any('Refused' in str(n) for n in self.notes))

    def test_nothing_changed_is_no_refusal(self):
        """ GCV-8: nothing changed - nothing sent, nothing to refuse: saved (praise once), no dialog """
        from test_aprs_s2_settings import TestSettingsWindow
        TestSettingsWindow.full_store(self)                 # a whole stored config (no factory fill-ins)
        from gui.aprs.guiAPRS_Settings.guiAPRS_Settings_Main import APRSSettingsMain
        win = APRSSettingsMain(self.main)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        self.assertIs(win._save_btn(), True)
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.praised(), 1)
        self.warn.assert_not_called()


# ---------------------------------------------------------------- BBS
class TestBbsSaveNoPraise(unittest.TestCase):
    def setUp(self):
        from test_bbs_settings_bs2 import _TabBase, _cfg
        from test_bbs_settings_mailsrv_save_r65 import FakeMailLink
        from bbs_settings_link import open_settings_main
        _TabBase.setUp(self)
        self.addCleanup(lambda: _TabBase.tearDown(self) if hasattr(_TabBase, 'tearDown') else None)
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(_cfg())
        for p in (mock.patch.object(POPT_CFG, 'request_save', create=True),
                  mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.lob_gen', return_value=PRAISE)):
            p.start()
            self.addCleanup(p.stop)
        warn = mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Settings_Main.messagebox.showwarning')
        self.warn = warn.start()
        self.addCleanup(warn.stop)
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_bid.return_value = 7
        self.notes = []
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=self.notes.append)
        self.win = open_settings_main(BBSSettingsMain, root_win, self.bbs)
        self.addCleanup(lambda: self.win.winfo_exists() and self.win.destroy())
        self.pump(lambda: False, 0.2)
        self.tab = self.win._tab_list['mail_srv_settings']
        self.link = self.tab._link = FakeMailLink()
        self.tab.reload()
        self.pump(lambda: self.tab._loaded)
        self.tab._nvars['on'].set(True)                     # a change of the NNTP server (an own area)

    def pump(self, until, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end and not until():
            self.root.update()
            time.sleep(0.01)

    def test_all_saved_praises_once(self):
        self.win._save_btn()
        self.pump(lambda: not self.win._busy)
        self.assertEqual(self.notes.count(PRAISE), 1)

    def test_refused_own_area_no_praise(self):
        """ bbs.cfg_apply went, bbs.mailsrv_apply refused: said in the window, no praise (before: both) """
        self.link.answers['bbs.mailsrv_apply'] = (True, '', {'ok': False,
                                                              'errors': [['port', 'mailsrv_err_port_used']]})
        self.win._ok_btn()
        self.pump(lambda: not self.win._busy)
        self.assertTrue(self.win.winfo_exists())
        self.assertIn('NNTP', self.win._msg_label.cget('text'))
        self.assertEqual(self.notes.count(PRAISE), 0)

    def test_failed_own_area_no_praise(self):
        self.link.answers['bbs.mailsrv_apply'] = (False, 'BBS is off', None)
        self.win._save_btn()
        self.pump(lambda: not self.win._busy)
        self.assertEqual(self.notes.count(PRAISE), 0)

    def test_refused_apply_no_praise(self):
        self.bbs.apply_cfg.return_value = (False, [('regio', 'bbs_err_regio', '')], False)
        self.win._save_btn()
        self.pump(lambda: not self.win._busy)
        self.assertEqual(self.notes.count(PRAISE), 0)
        self.assertEqual(self.link.applies(), [])

    def test_unread_with_input_dialog_nothing_sent(self):
        """ GUI-323 window (core values not read) with input: nothing sent, a dialog says the input is lost """
        self.win._unread = ['bbs_main']
        self.assertIs(self.win._run_save(), False)
        self.warn.assert_called_once()
        self.assertIn('PMS/BBS', self.warn.call_args[0][1])
        self.assertIs(self.warn.call_args[1]['parent'], self.win)
        self.bbs.apply_cfg.assert_not_called()
        self.assertEqual(self.notes.count(PRAISE), 0)

    def test_unread_without_input_no_dialog(self):
        self.win._unread = ['bbs_main']
        with mock.patch.object(self.win, 'has_changes', return_value=False):
            self.assertIs(self.win._run_save(), False)
        self.warn.assert_not_called()                       # nothing typed, nothing lost: the lines suffice


# ---------------------------------------------------------------- User-DB
class TestUserDbSaveNoPraise(unittest.TestCase):
    """ logic only, as tests/test_gui_userdb_ok_saves.py """

    def window(self, fields=(True, ''), file=(True, ''), file_job=7):
        from gui.UserDB import guiUserDB
        from test_gui_userdb_ok_saves import _Tab
        win = guiUserDB.UserDB.__new__(guiUserDB.UserDB)
        win.current_ent = SimpleNamespace(call_str='MD2XYZ', blocked=False, AXIP=('192.0.2.7', 10093))
        win._rights_tab = _Tab(win, 'blocked')
        win._prp_tab = _Tab(win)
        win._user_db = mock.MagicMock()

        def call(name, done=None, **_k):
            if not file_job:
                return 0                    # refused at once: done is not called
            if done:
                done(*file)
            return file_job
        win._user_db.call.side_effect = call
        win._user_db.save_blocked.return_value = False
        self.notes = []
        win._root_win = mock.MagicMock()
        win._root_win.sysMsg_to_monitor.side_effect = self.notes.append
        win._save_vars = mock.MagicMock(side_effect=lambda done=None: done(*fields) if done else None)
        win.destroy_win = mock.MagicMock()
        win._quit = False
        for name in ('_update_map', '_draw_connection', '_reload_entry'):
            setattr(win, name, mock.MagicMock())
        win._getTabStr = lambda key: {'userdb_save_hint': 'SAVED {}'}.get(key, key + ' {} {}')
        p = mock.patch('gui.UserDB.guiUserDB.lob_gen', return_value=PRAISE)
        p.start()
        self.addCleanup(p.stop)
        w = mock.patch('gui.UserDB.guiUserDB.WarningMsg')
        self.warn = w.start()
        self.addCleanup(w.stop)
        return win

    def test_ok_all_saved_praises(self):
        win = self.window()
        win._ok_btn_cmd()
        self.assertEqual(self.notes, [PRAISE])
        self.warn.assert_not_called()

    def test_ok_fields_refused_no_praise(self):
        win = self.window(fields=(False, 'refused'))
        win._ok_btn_cmd()
        self.assertNotIn(PRAISE, self.notes)

    def test_ok_file_refused_no_praise_dialog(self):
        win = self.window(file=(False, 'Refused: role operator'))
        win._ok_btn_cmd()
        self.assertNotIn(PRAISE, self.notes)
        self.warn.assert_called_once()
        self.assertIn('Refused: role operator', self.warn.call_args[0][1])

    def test_ok_file_not_sent_no_praise_dialog(self):
        win = self.window(file_job=0)
        win._ok_btn_cmd()
        self.assertNotIn(PRAISE, self.notes)
        self.warn.assert_called_once()

    def test_save_fields_refused_no_saved_line(self):
        win = self.window(fields=(False, 'refused'))
        win._save_btn_cmd()
        self.assertFalse([n for n in self.notes if str(n).startswith('SAVED')])

    def test_save_file_refused_no_saved_line(self):
        win = self.window(file=(False, 'Refused'))
        win._save_btn_cmd()
        self.assertFalse([n for n in self.notes if str(n).startswith('SAVED')])
        self.warn.assert_called_once()

    def test_save_all_saved_says_saved(self):
        win = self.window()
        win._save_btn_cmd()
        self.assertEqual(self.notes, ['SAVED MD2XYZ'])


if __name__ == '__main__':
    unittest.main()
