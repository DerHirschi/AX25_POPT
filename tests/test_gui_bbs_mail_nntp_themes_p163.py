import cli  # noqa: F401  (import order: avoids circular imports)
"""PRIO 163 (BBS>GUI-2-32): the two NNTP switches of the bulletin themes on BBS settings > Mail-Server - old group
names readable (rubric_alias) and '[RUBRIC] ' before the subject (subject_rubric). On from the factory
(cfg/mail_srv_cfg.py): a config without them shows them on; off is kept off; the form and the save carry them; each
has its tooltip."""
import unittest
from unittest import mock

from test_gui_bbs_mail_settings_ui import _TkCase

from cfg.string_tab_bbs import STR_TABLE_BBS
from gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings import NNTP_THEME_FLAGS

CFG = {'pop3': {'port': 10094}, 'nntp': {'port': 10095}, 'smtp': {'port': 10096}}


class TestNntpThemeSwitches(_TkCase):
    def test_on_without_key(self):
        page = self.page()
        page._cfg_answer(('ok', CFG))
        for key in NNTP_THEME_FLAGS:
            self.assertTrue(page._nvars[key].get(), key)
            self.assertIs(page.nntp_form()[key], True)
        self.assertFalse(page.has_changes())

    def test_off_kept_and_saved(self):
        page = self.page()
        page._link = mock.Mock()
        cfg = dict(CFG, nntp={'port': 10095, 'rubric_alias': False, 'subject_rubric': True})
        page._cfg_answer(('ok', cfg))
        self.assertFalse(page._nvars['rubric_alias'].get())
        self.assertTrue(page._nvars['subject_rubric'].get())
        page._nvars['subject_rubric'].set(False)
        self.assertTrue(page.has_changes())
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings.when_done'):
            page.save_config()
            page.save_own(lambda ok, text='': None)
        [call] = page._link.request.call_args_list
        nntp = call.kwargs['cfg']['nntp']
        self.assertEqual((nntp['rubric_alias'], nntp['subject_rubric']), (False, False))

    def test_texts_and_tips(self):
        for key in NNTP_THEME_FLAGS:
            for name in ('mailsrv_nntp_' + key, 'mailsrv_tip_nntp_' + key):
                self.assertIn(name, STR_TABLE_BBS)
                self.assertEqual(len(STR_TABLE_BBS[name]), 11, name)


if __name__ == '__main__':
    unittest.main()
