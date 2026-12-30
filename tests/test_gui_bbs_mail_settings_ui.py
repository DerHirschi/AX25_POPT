import cli  # noqa: F401  (import order: avoids circular imports)
"""BBS settings, tab "Mail-Server" (KOORDINATION>BBS-134, GUI-340 items 3-6) and, since R70 (N179), tab "Mail-Zugang":
the user list is a Treeview with the columns call / access / password and a scroll bar, a picked row fills the call
field, the technical fields have a
tooltip in every language, the warning and the answer line wrap at the width of their frame."""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock
from tests.display_ok import display_ok

OWNER = SimpleNamespace(get_bbs_link=lambda: None, get_root_pms_cfg=lambda: {})
ROWS = [{'call': f'MD{n}ABC', 'access': n % 2 == 0, 'pw': n % 3 == 0} for n in range(1, 13)]
TIP_FIELDS = ('bind', 'port', 'tls_cert', 'tls_key', 'allow_plain', 'dele_trash', 'dele_read', 'max_conn',
              'max_conn_ip', 'max_msgs', 'max_size', 'idle_auth', 'idle_trans')
# the NNTP section (KOORDINATION>BBS-141): bind and allow_plain share the POP3 texts
NNTP_TIP_FIELDS = ('bind', 'nntp_port', 'nntp_group_prefix', 'nntp_group_case', 'allow_plain', 'tls_cert', 'tls_key', 'hide_rubrics',
                   'nntp_max_conn', 'nntp_max_conn_ip', 'nntp_max_conn_call', 'nntp_max_over', 'nntp_idle_auth',
                   'nntp_idle_trans', 'nntp_max_size', 'nntp_render_budget', 'nntp_allow_post',     # R79 A9: + 2
                   'nntp_rubric_alias', 'nntp_subject_rubric')                    # PRIO 163: theme switches
# the SMTP section (R70): allow_plain shares the POP3 text
SMTP_TIP_FIELDS = ('smtp_on', 'smtp_bind', 'smtp_port', 'smtp_tls_cert', 'smtp_tls_key', 'smtp_day_pn', 'smtp_day_bl',
                   'smtp_max_rcpt', 'smtp_max_size', 'smtp_max_conn', 'smtp_max_conn_ip', 'smtp_idle_auth',
                   'smtp_idle_trans', 'allow_plain')                                   # R79 A9: + 4


class _TkCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def page(self, lang=0):
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings import BBSMailSrvSettings
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
            page = BBSMailSrvSettings(self.root, OWNER)
        self.addCleanup(page.destroy)
        return page

    def access_page(self, lang=0):
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_MailAccess_Settings import BBSMailAccessSettings
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
            page = BBSMailAccessSettings(self.root, OWNER)
        self.addCleanup(page.destroy)
        return page


class TestMailTabUi(_TkCase):
    def test_user_list_has_columns(self):
        page = self.access_page()
        self.assertIsInstance(page._list, ttk.Treeview)
        self.assertEqual(page._list['columns'], ('call', 'access', 'pw'))
        self.assertEqual([str(x) for x in page.tk.splitlist(page._list.cget('show'))], ['headings'])  # no tree col
        self.assertEqual([page._list.heading(c, 'text') for c in page._list['columns']],
                         ['Rufzeichen', 'Zugang', 'Passwort gesetzt'])
        page._users_answer(('ok', ROWS))
        rows = [page._list.item(i, 'values') for i in page._list.get_children()]
        self.assertEqual(len(rows), 12)
        self.assertEqual(tuple(rows[1]), ('MD2ABC', 'ja', 'nein'))
        self.assertEqual(tuple(rows[2]), ('MD3ABC', 'nein', 'ja'))
        page._users_answer(('ok', ROWS[:2]))        # a new answer replaces the rows
        self.assertEqual(len(page._list.get_children()), 2)

    def test_pick_fills_call(self):
        page = self.access_page()
        page._users_answer(('ok', ROWS))
        page._list.selection_set(page._list.get_children()[4])
        page._pick_user()
        self.assertEqual(page._call_var.get(), 'MD5ABC')

    def test_list_scrolls(self):
        page = self.access_page()
        bars = [w for w in page._list.master.winfo_children() if isinstance(w, ttk.Scrollbar)]
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].winfo_manager(), 'pack')               # shown, not only made
        self.assertEqual(str(bars[0].cget('orient')), 'vertical')
        self.assertIn('yview', str(bars[0].cget('command')))
        # the list moves the bar: its yscrollcommand is the bar's set
        page.tk.call(*page.tk.splitlist(page._list.cget('yscrollcommand')), 0.25, 0.75)
        self.assertEqual(tuple(round(x, 2) for x in bars[0].get()), (0.25, 0.75))

    def test_technical_fields_have_tips(self):
        from cfg.string_tab_bbs import STR_TABLE_BBS
        for lang in (0, 1):
            page = self.page(lang)
            page.open_more_limits()         # GUI-2-105: the connection limits are in the dialog 'More limits ...'
            self.addCleanup(page.close_more_limits)
            texts = {tip[0]._text for tip in page._tips if tip[0] is not None}
            self.assertEqual(len(page._tips), len(TIP_FIELDS) + len(NNTP_TIP_FIELDS) + len(SMTP_TIP_FIELDS))
            for key in TIP_FIELDS + NNTP_TIP_FIELDS + SMTP_TIP_FIELDS:
                self.assertIn(STR_TABLE_BBS['mailsrv_tip_' + key][lang], texts, key)

    def test_messages_follow_width(self):
        page = self.page()
        page.pack(fill=tk.BOTH, expand=True)
        hint = [w for w in self.access_page().winfo_children() if isinstance(w, ttk.Label)][0]
        for label in (page._plain_lbl, hint):
            frame = label.master
            frame.event_generate('<Configure>', width=700, height=100)
            wide = int(str(label.cget('wraplength')))
            frame.event_generate('<Configure>', width=300, height=100)
            narrow = int(str(label.cget('wraplength')))
            self.assertGreater(wide, narrow)
            self.assertLess(narrow, 300)


class TestNntpSection(_TkCase):
    """ the NNTP section of the tab (KOORDINATION>BBS-141): fill, form, checks, one apply per changed server """

    def test_fill_and_form(self):
        page = self.page()
        page._cfg_answer(('ok', {'pop3': {'port': 10094}, 'nntp': {'on': True, 'port': 10095,
                                                                    'hide_rubrics': ['ALLE', 'SYSOP']}}))
        self.assertEqual(page._nvars['hide_rubrics'].get(), 'ALLE SYSOP')
        self.assertFalse(page.has_changes())
        page._nvars['hide_rubrics'].set('dx, alle')
        page._nvars['max_conn_call'].set('2')
        form = page.nntp_form()
        self.assertEqual((form['hide_rubrics'], form['max_conn_call'], form['port']), (['ALLE', 'DX'], 2, 10095))
        self.assertTrue(page.has_changes())

    def test_group_case_field(self):
        """ R68: afu / AFU next to the prefix, a choice only; the form gives group_case """
        page = self.page()
        page._cfg_answer(('ok', {'pop3': {'port': 10094}, 'nntp': {'port': 10095, 'group_case': 'upper'}}))
        self.assertEqual(page._case_var.get(), 'AFU')
        self.assertEqual(str(page._case_box.cget('state')), 'readonly')
        self.assertFalse(page.has_changes())
        page._case_var.set('afu')
        self.assertEqual(page.nntp_form()['group_case'], 'lower')
        self.assertTrue(page.has_changes())

    def test_save_sends_only_the_changed_server(self):
        page = self.page()
        page._link = mock.Mock()
        page._cfg_answer(('ok', {'pop3': {'port': 10094}, 'nntp': {'port': 10095}}))
        page._nvars['on'].set(True)
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings.when_done') as done:
            page.save_config()
            self.assertEqual(page._link.request.call_args_list, [])     # BBS-hunt R65: only after the apply
            page.save_own(lambda ok, text='': None)
        self.assertEqual(page.errors, [])
        self.assertEqual([list(c.kwargs['cfg']) for c in page._link.request.call_args_list], [['nntp']])
        self.assertEqual(done.call_count, 1)

    def test_check_port_clash(self):
        page = self.page()
        page._link = mock.Mock()
        page._cfg_answer(('ok', {'pop3': {'port': 10094}, 'nntp': {'port': 10095}}))
        page._nvars['port'].set('10094')
        page.save_config()
        self.assertEqual(page.errors, [('nntp:port', 'mailsrv_err_port_used', '')])
        self.assertIn('NNTP', page.error_lines()[0])
        page._link.request.assert_not_called()

    def test_state_both(self):
        page = self.page()
        page._state_answer(('ok', {'pop3': {'running': True, 'bind': '127.0.0.1', 'port': 10094, 'clients': 1},
                                   'nntp': {'running': False, 'problem': 'no_port'}}))
        text = page._state.cget('text')
        self.assertIn('POP3: ', text)
        self.assertIn('NNTP: ', text)
        self.assertIn(page._getTabStr('mailsrv_prob_no_port'), text)


if __name__ == '__main__':
    unittest.main()
