"""R68 Testwache find B (KOORDINATION, privacy): hide_rubrics in lower case from the config file, an import or
cfg.set was dropped silently by normalize_nntp_cfg - the rubric it should hide was readable over NNTP. Now in
capitals, unusable entries logged; the newsfeed compares in capitals even if a raw value reaches it."""
import logging
import unittest

from cfg.mail_srv_cfg import HIDE_MAX, check_nntp, getNew_nntp_cfg, normalize_mail_srv_cfg, normalize_nntp_cfg
from test_bbs_nntp_feed import World


class HideCase(unittest.TestCase):
    def test_lower_kept_in_capitals(self):
        cfg = normalize_nntp_cfg({'hide_rubrics': ['amsat', ' Sysop ', 'DX', 'dx']})
        self.assertEqual(cfg['hide_rubrics'], ['AMSAT', 'DX', 'SYSOP'])
        whole = normalize_mail_srv_cfg({'nntp': {'hide_rubrics': ['alle']}})
        self.assertEqual(whole['nntp']['hide_rubrics'], ['ALLE'])                # file / import / cfg.set

    def test_unusable_logged_not_silent(self):
        with self.assertLogs('', logging.WARNING) as logs:
            cfg = normalize_nntp_cfg({'hide_rubrics': ['zu-lang-123', 7, 'OK1']})
        self.assertEqual(cfg['hide_rubrics'], ['OK1'])
        self.assertIn('hide_rubrics', '\n'.join(logs.output))
        self.assertIn("'zu-lang-12", '\n'.join(logs.output))

    def test_too_many_logged(self):
        with self.assertLogs('', logging.WARNING):
            cfg = normalize_nntp_cfg({'hide_rubrics': [f'R{n:03d}' for n in range(HIDE_MAX + 3)]})
        self.assertEqual(len(cfg['hide_rubrics']), HIDE_MAX)

    def test_gui_form_still_strict(self):
        """ the form of the GUI (capitals) and bbs.mailsrv_apply: a lower entry is a visible error, never dropped """
        base = getNew_nntp_cfg()
        self.assertEqual(check_nntp(dict(base, hide_rubrics=['ALLE'])), [])
        self.assertEqual(check_nntp(dict(base, hide_rubrics=['alle'])), [['hide_rubrics', 'mailsrv_err_rubrics']])


class FeedCase(unittest.TestCase):
    def test_raw_lower_value_still_hides(self):
        w = World({'hide_rubrics': ['alle']})          # a raw value that never went through normalize
        self.assertNotIn('ALLE', [g[0] for g in w.feed.groups()])
        for name in ('bbs.ALLE', 'bbs.alle', 'ALLE', 'alle'):
            self.assertIsNone(w.feed.group(name), name)
        self.assertIsNotNone(w.feed.group('bbs.AMSAT'))


if __name__ == '__main__':
    unittest.main()
