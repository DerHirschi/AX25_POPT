"""BBS-hunt R65 (KOORDINATION, side find of find 1): the tab Mail-Server sends bbs.mailsrv_apply only after the
window's own check and bbs.cfg_apply went through (BBSMailSrvSettings.save_own via BBSSettingsMain._save_own), never
in save_config. A tab error or a refused apply sends nothing; OK closes the window only when mailsrv_apply answered;
a refused or failed one is said and the window stays open. Calls MD<n>xxx only, ports 10093+n."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from bbs_settings_link import open_settings_main
from gui.bbs_gui.bbs_settings.bbs_link import Request
from test_bbs_settings_bs2 import _TabBase, _cfg


class FakeMailLink:
    """ bbs.mailsrv_* as the core answers them; answers[name] = (ok, error, result); hold keeps them open """
    def __init__(self):
        self.asked, self.held, self.hold = [], [], False
        self.answers = {'bbs.mailsrv_apply': (True, '', {'ok': True, 'errors': []}),
                        'bbs.mailsrv_cfg': (True, '', {'pop3': {'port': 10094}, 'nntp': {'port': 10095}}),
                        'bbs.mailsrv_state': (True, '', {}), 'bbs.mailsrv_users': (True, '', [])}

    def request(self, name, **args):
        self.asked.append((name, args))
        req = Request()
        if self.hold:
            self.held.append((name, req))
        else:
            req.finish(*self.answers.get(name, (False, 'unknown', None)))
        return req

    query_then = request

    def release(self):
        self.hold, held, self.held = False, self.held, []
        for name, req in held:
            req.finish(*self.answers.get(name, (False, 'unknown', None)))

    def applies(self):
        return [a['cfg'] for n, a in self.asked if n == 'bbs.mailsrv_apply']


class TestMailSrvSavedAfterApply(_TabBase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        old = POPT_CFG.get_BBS_cfg()
        self.addCleanup(POPT_CFG.set_BBS_cfg, old)
        POPT_CFG.set_BBS_cfg(_cfg())
        save = mock.patch.object(POPT_CFG, 'request_save', create=True)
        save.start()
        self.addCleanup(save.stop)
        self.bbs = mock.Mock()
        self.bbs.apply_cfg.return_value = (True, [], False)
        self.bbs.get_bid.return_value = 7
        self.notes = []
        self.manager = SimpleNamespace(settings_win=None)
        root_win = SimpleNamespace(main_win=self.root, style=ttk.Style(self.root), style_name='default',
                                   toplevel_manager=self.manager, sysMsg_to_monitor=self.notes.append)
        self.win = open_settings_main(BBSSettingsMain, root_win, self.bbs)
        self.addCleanup(lambda: self.win.winfo_exists() and self.win.destroy())
        self.pump(lambda: False, 0.2)
        self.tab = self.win._tab_list['mail_srv_settings']
        self.link = self.tab._link = FakeMailLink()
        self.tab.reload()
        self.pump(lambda: self.tab._loaded)
        self.assertFalse(self.tab.has_changes())
        self.tab._nvars['on'].set(True)                     # a change of the NNTP server
        self.assertTrue(self.tab.has_changes())

    def pump(self, until, timeout=3.0):
        end = time.time() + timeout
        while time.time() < end and not until():
            self.root.update()
            time.sleep(0.01)

    def test_ok_sends_after_the_apply_and_closes(self):
        self.bbs.apply_cfg.side_effect = lambda _cfg: (self.assertEqual(self.link.applies(), []), (True, [], False))[1]
        self.win._ok_btn()
        self.pump(lambda: not self.win.winfo_exists())
        self.bbs.apply_cfg.assert_called_once()
        self.assertEqual([list(c) for c in self.link.applies()], [['nntp']])
        self.assertFalse(self.win.winfo_exists())

    def test_error_in_another_tab_sends_nothing(self):
        tab = self.win._tab_list['fwd_port_settings']
        with mock.patch.object(tab, 'save_config', side_effect=lambda: setattr(
                tab, 'errors', [('send_limit', 'bbs_err_number', '')])), \
                mock.patch.object(tab, 'error_lines', create=True, return_value=['send_limit']):
            self.win._ok_btn()
        self.pump(lambda: False, 0.2)
        self.bbs.apply_cfg.assert_not_called()
        self.assertEqual(self.link.applies(), [])
        self.assertTrue(self.win.winfo_exists())

    def test_refused_window_apply_sends_nothing(self):
        self.bbs.apply_cfg.return_value = (False, [('regio', 'bbs_err_regio', '')], False)
        self.win._ok_btn()
        self.pump(lambda: not self.win._busy)
        self.assertEqual(self.link.applies(), [])
        self.assertTrue(self.win.winfo_exists())

    def test_own_check_error_sends_nothing(self):
        self.tab._nvars['port'].set('10094')                # the port of POP3
        self.win._ok_btn()
        self.pump(lambda: not self.win._busy)
        self.bbs.apply_cfg.assert_not_called()
        self.assertEqual(self.link.applies(), [])
        self.assertTrue(self.win.winfo_exists())

    def test_ok_waits_for_mailsrv_apply(self):
        self.link.hold = True
        self.win._ok_btn()
        self.pump(lambda: self.link.applies())
        self.assertEqual(len(self.link.held), 1)
        self.pump(lambda: False, 0.2)
        self.assertTrue(self.win.winfo_exists())            # not answered: OK waits
        self.link.release()
        self.pump(lambda: not self.win.winfo_exists())
        self.assertFalse(self.win.winfo_exists())

    def test_refused_mailsrv_apply_is_said_window_stays(self):
        self.link.answers['bbs.mailsrv_apply'] = (True, '', {'ok': False,
                                                              'errors': [['port', 'mailsrv_err_port_used']]})
        self.win._ok_btn()
        self.pump(lambda: not self.win._busy)
        self.assertTrue(self.win.winfo_exists())
        self.assertIn('NNTP', self.win._msg_label.cget('text'))
        self.assertTrue(any('NNTP' in str(n) for n in self.notes))
        self.assertTrue(self.tab.has_changes())             # the sysop can correct and try again

    def test_failed_mailsrv_apply_is_said_window_stays(self):
        self.link.answers['bbs.mailsrv_apply'] = (False, 'BBS is off', None)
        self.win._ok_btn()
        self.pump(lambda: not self.win._busy)
        self.assertTrue(self.win.winfo_exists())
        self.assertIn('BBS is off', self.win._msg_label.cget('text'))


if __name__ == '__main__':
    unittest.main()
