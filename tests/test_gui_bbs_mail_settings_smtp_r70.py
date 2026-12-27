import cli  # noqa: F401  (import order: avoids circular imports)
"""BBS settings, tab "Mail-Server", SMTP section and the NNTP posting switch, tab "Mail-Zugang" (R70, PRIO 102,
KOORDINATION BBS-167 item 3, N179): fill and form (max_size
in kB), one apply per changed server, port clash with POP3 / NNTP, the error line names SMTP, the state line, the
plain warning, a tooltip on every field (the on-air note), in the window without a sub-tab."""
import unittest
from unittest import mock

from test_gui_bbs_mail_settings_ui import SMTP_TIP_FIELDS, _TkCase

CFG = {'pop3': {'port': 10094}, 'nntp': {'port': 10095}, 'smtp': {'port': 10096, 'day_bl': 0}}


class TestSmtpSection(_TkCase):
    def test_fill_and_form(self):
        page = self.page()
        page._cfg_answer(('ok', CFG))
        v = page._svars
        self.assertEqual((v['port'].get(), v['day_pn'].get(), v['day_bl'].get(), v['max_size'].get()),
                         ('10096', '100', '0', '2048'))
        self.assertFalse(page.has_changes())
        v['max_size'].set('64')
        v['max_rcpt'].set('3')
        form = page.smtp_form()
        self.assertEqual((form['max_size'], form['max_rcpt'], form['day_bl']), (64 * 1024, 3, 0))
        self.assertTrue(page.has_changes())

    def test_save_sends_only_smtp(self):
        page = self.page()
        page._link = mock.Mock()
        page._cfg_answer(('ok', CFG))
        page._svars['on'].set(True)
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings.when_done'):
            page.save_config()
            page.save_own(lambda ok, text='': None)
        self.assertEqual(page.errors, [])
        self.assertEqual([list(c.kwargs['cfg']) for c in page._link.request.call_args_list], [['smtp']])

    def test_port_clash_both_ways(self):
        page = self.page()
        page._cfg_answer(('ok', CFG))
        page._svars['port'].set('10095')
        page.save_config()
        self.assertEqual(page.errors, [('smtp:port', 'mailsrv_err_port_used', '')])
        self.assertTrue(page.error_lines()[0].startswith('SMTP '))
        page._svars['port'].set('10096')
        page._vars['port'].set('10096')
        page.save_config()
        self.assertEqual(page.errors, [('port', 'mailsrv_err_port_used', '')])     # POP3 sees SMTP too
        page._vars['port'].set('10094')
        page._svars['day_pn'].set('x')
        page.save_config()
        self.assertEqual([e[0] for e in page.errors], ['smtp:day_pn'])
        self.assertIn(page._getTabStr('mailsrv_day_pn'), page.error_lines()[0])

    def test_state_and_plain_note(self):
        page = self.page()
        page._state_answer(('ok', {'pop3': {'running': False, 'problem': 'off'},
                                   'smtp': {'running': True, 'bind': '127.0.0.1', 'port': 10096, 'clients': 2,
                                            'tls': True}}))
        self.assertIn('SMTP: ', page._state.cget('text'))
        self.assertIn('STARTTLS', page._state.cget('text'))
        self.assertEqual(page._plain_lbl.cget('text'), '')
        page._svars['allow_plain'].set(True)
        page._plain_note()
        self.assertEqual(page._plain_lbl.cget('text'), page._getTabStr('mailsrv_warn_plain'))

    def test_tips_and_on_air_note(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        for key in SMTP_TIP_FIELDS:
            de, en = STR_TABLE_BBS['mailsrv_tip_' + key][:2]
            self.assertTrue(de and en and de != en, key)
        self.assertIn('Sendung', STR_TABLE_BBS['mailsrv_tip_smtp_on'][0])          # spec 6: on air under the call
        self.assertIn('on air', STR_TABLE_BBS['mailsrv_tip_smtp_on'][1])


class TestNntpPostSwitch(_TkCase):
    """ R70 (N176): nntp.allow_post has its way in the GUI (gap audit), off from the factory """

    def test_fill_form_and_save(self):
        page = self.page()
        page._link = mock.Mock()
        page._cfg_answer(('ok', CFG))
        self.assertFalse(page._nvars['allow_post'].get())
        self.assertFalse(page.nntp_form()['allow_post'])
        page._nvars['allow_post'].set(True)
        self.assertTrue(page.has_changes())
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings.when_done'):
            page.save_config()
            page.save_own(lambda ok, text='': None)
        [call] = page._link.request.call_args_list
        self.assertIs(call.kwargs['cfg']['nntp']['allow_post'], True)


class TestMailAccessTab(_TkCase):
    """ R70 (N179): the users of POP3, NNTP and SMTP in a tab of their own; the Mail-Server tab has none """

    def test_users_left_the_mail_server_tab(self):
        page = self.page()
        for name in ('_users_answer', '_set_pw', '_list', '_call_var'):
            self.assertFalse(hasattr(page, name), name)

    def test_nothing_to_save_actions_at_once(self):
        page = self.access_page()
        page._link = mock.Mock()
        page.save_config()
        self.assertFalse(page.has_changes())
        self.assertEqual((page.errors, page._link.request.call_args_list), ([], []))
        page._call_var.set('md1xyz')
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_MailAccess_Settings.when_done'):
            page._access(True)
            page._clear_pw()
        self.assertEqual([(c.args[0], c.kwargs) for c in page._link.request.call_args_list],
                         [('bbs.mailsrv_set_access', {'call': 'MD1XYZ', 'on': True}),
                          ('bbs.mailsrv_set_pw', {'call': 'MD1XYZ', 'password': ''})])

    def test_password_forgotten_on_close(self):
        """ SECURITY>BBS-67 KANN 2 """
        page = self.access_page()
        pw1, pw2 = page._pw1, page._pw2
        pw1.set('geheim-beispiel')
        pw2.set('geheim-beispiel')
        page._forget_pw()
        self.assertEqual((pw1.get(), pw2.get()), ('', ''))
        pw1.set('geheim-beispiel')
        page.destroy()
        self.assertEqual(pw1.get(), '')

    def test_in_the_window(self):
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        names = list(BBSSettingsMain.TITLE_KEY)
        self.assertIn('mail_access_settings', names)
        self.assertEqual(STR('mailacc_tab'), ('Mail-Zugang', 'Mail access'))


def STR(key):
    from cfg.string_tab_bbs import STR_TABLE_BBS
    return tuple(STR_TABLE_BBS[key][:2])


if __name__ == '__main__':
    unittest.main()
