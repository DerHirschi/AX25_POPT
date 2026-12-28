import cli  # noqa: F401  (import order: avoids circular imports)
"""Gap audit R78 A9: every limit of the mail servers is set in the tab "Mail-Server" (no new tab, no scroll bar -
test_gui_bbs_mail_settings_fit): NNTP max_size (kB) and render_budget (MB), SMTP max_conn, max_conn_ip, idle_auth,
idle_trans. Filled from the config, back as bytes / seconds, a tooltip each, the bounds of cfg/mail_srv_cfg."""
import unittest

from cfg.mail_srv_cfg import NNTP_NUMBERS, SMTP_NUMBERS, check_nntp, check_smtp
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import guiBBS_Mail_Settings as ms
from test_gui_bbs_mail_settings_ui import _TkCase

MB = 1024 * 1024
CFG = {'pop3': {'port': 10094},
       'nntp': {'port': 10095, 'max_size': 512 * 1024, 'render_budget': 8 * MB},
       'smtp': {'port': 10096, 'max_conn': 6, 'max_conn_ip': 1, 'idle_auth': 30, 'idle_trans': 900}}


class Limits(_TkCase):
    def test_all_numbers_in_the_tab(self):
        self.assertEqual(set(ms.NNTP_NUM_FIELDS), set(NNTP_NUMBERS))
        self.assertEqual(set(ms.SMTP_NUM_FIELDS), set(SMTP_NUMBERS))

    def test_fill_and_form_nntp(self):
        page = self.page()
        page._cfg_answer(('ok', CFG))
        v = page._nvars
        self.assertEqual((v['max_size'].get(), v['render_budget'].get()), ('512', '8'))
        self.assertFalse(page.has_changes())
        v['render_budget'].set('64')
        v['max_size'].set('128')
        form = page.nntp_form()
        self.assertEqual((form['render_budget'], form['max_size']), (64 * MB, 128 * 1024))
        self.assertEqual(check_nntp(form), [])
        self.assertTrue(page.has_changes())

    def test_fill_and_form_smtp(self):
        page = self.page()
        page._cfg_answer(('ok', CFG))
        v = page._svars
        self.assertEqual([v[k].get() for k in ('max_conn', 'max_conn_ip', 'idle_auth', 'idle_trans')],
                         ['6', '1', '30', '900'])
        v['idle_trans'].set('120')
        form = page.smtp_form()
        self.assertEqual((form['max_conn'], form['idle_trans']), (6, 120))
        self.assertEqual(check_smtp(form), [])

    def test_out_of_bounds_named(self):
        page = self.page()
        page._cfg_answer(('ok', CFG))
        page._nvars['render_budget'].set('1')                   # below 4 MB
        page._svars['max_conn'].set('x')
        self.assertTrue(check_nntp(page.nntp_form()))
        self.assertTrue(check_smtp(page.smtp_form()))

    def test_spinbox_bounds_in_the_unit(self):
        self.assertEqual(ms.to_form('render_budget', NNTP_NUMBERS['render_budget'][1]), '4')
        self.assertEqual(ms.to_form('render_budget', NNTP_NUMBERS['render_budget'][2]), '256')
        self.assertEqual(ms.from_form('idle_auth', '45'), 45)
        self.assertEqual(ms.from_form('max_size', 'abc'), 'abc')

    def test_tip_and_label_in_de_en(self):
        for lang in (0, 1):
            tab = get_strTab
            for key in ('nntp_max_size', 'nntp_render_budget', 'smtp_max_conn', 'smtp_max_conn_ip', 'smtp_idle_auth',
                        'smtp_idle_trans'):
                self.assertNotEqual(tab('mailsrv_tip_' + key, lang), 'mailsrv_tip_' + key)
            self.assertNotEqual(tab('mailsrv_nntp_render_budget', lang), 'mailsrv_nntp_render_budget')


if __name__ == '__main__':
    unittest.main()
