"""
R73 RE-DOLLAR, DEV-Web's own: cfg/notify_cfg TOKEN_RE, gui/settings/web_model _HOSTNAME (also its length look-ahead)
and _HOST_PORT end in \\Z. valid_token took a bot token with a trailing '\\n' (it goes into the Telegram URL).
"""
import unittest

from re_dollar_helper import check_patterns

TOKEN = '123456:' + 'A' * 35

CASES = (
    ('cfg.notify_cfg', 'TOKEN_RE', TOKEN),
    ('gui.settings.web_model', '_HOSTNAME', 'bbs.example'),
    ('gui.settings.web_model', '_HOST_PORT', 'bbs.example:8080'),
)


class Patterns(unittest.TestCase):
    def test_trailing_newline(self):
        check_patterns(self, CASES)

    def test_length_lookahead(self):
        from gui.settings import web_model
        self.assertTrue(web_model._HOSTNAME.match('a' * 63 + '.' + 'b' * 63))
        self.assertIsNone(web_model._HOSTNAME.match(('a' * 63 + '.') * 4 + 'b' * 10))     # > 253


class Behaviour(unittest.TestCase):
    def test_token(self):
        from cfg import notify_cfg
        self.assertTrue(notify_cfg.valid_token(TOKEN))
        self.assertFalse(notify_cfg.valid_token(TOKEN + '\n'))


if __name__ == '__main__':
    unittest.main()
