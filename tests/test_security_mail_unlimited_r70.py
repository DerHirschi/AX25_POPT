"""
Setup hint mail_unlimited (SECURITY>BBS-65 SOLL 6, R70): the SMTP server without a day limit for bulletins
(day_bl 0) gets a security hint. The check is DEV-BBS's (bbs/mail_server/manager.py), it shows the hint only when
core/security/setup_check.MAIL_HINTS knows it; the text is in cfg/string_tab_security.py (11 languages).
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs.mail_server.manager import MailServers
from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security import setup_check


def _sec(service='smtp'):
    return SimpleNamespace(service=service, whitelist_on=lambda: True, rule_mode=lambda rule: 'ban')


def _checks(cfg, service='smtp'):
    return [h['check'] for h in MailServers._server_hints(cfg, _sec(service), service.upper())]


ON = {'on': True, 'bind': '127.0.0.1', 'port': 10096}


class TestMailUnlimited(unittest.TestCase):
    def test_known_to_the_security_system(self):
        self.assertIn('mail_unlimited', setup_check.MAIL_HINTS)

    def test_day_bl_0_gives_the_hint(self):
        self.assertEqual(_checks(dict(ON, day_bl=0)), ['mail_unlimited'])
        hint = MailServers._server_hints(dict(ON, day_bl=0), _sec(), 'SMTP')[0]
        self.assertEqual((hint['obj'], hint['args'], hint['severity']), ('smtp', {'service': 'smtp'}, 'warn'))

    def test_a_day_limit_gives_none(self):
        for day_bl in (1, 500, 100000):
            self.assertEqual(_checks(dict(ON, day_bl=day_bl)), [], day_bl)

    def test_only_smtp_and_only_when_on(self):
        self.assertEqual(_checks(dict(ON, day_bl=0), service='pop3'), [])
        self.assertEqual(_checks(dict(ON, on=False, day_bl=0)), [])

    def test_counter_check_unknown_key_no_hint(self):
        """ without the key in MAIL_HINTS the manager stays silent (its _hint_known) - the key is what turns it on """
        without = tuple(k for k in setup_check.MAIL_HINTS if k != 'mail_unlimited')
        with mock.patch.object(setup_check, 'MAIL_HINTS', without):
            self.assertEqual(_checks(dict(ON, day_bl=0)), [])

    def test_text_in_all_languages(self):
        texts = STR_TABLE_SECURITY['sec_hint_mail_unlimited']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertIn('smtp', text.format(service='smtp'))
            self.assertIn('day_bl 0', text)


if __name__ == '__main__':
    unittest.main()
