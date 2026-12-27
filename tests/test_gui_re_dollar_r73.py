"""
R73 RE-DOLLAR (DEV-Testwache RE_MATCH_DOLLAR_R72.md, gui/ and converse/): '$' at the end of a pattern used with
re.match / re.search also matches before a closing '\\n' - a value with a newline at the end passed the check.
The patterns end in \\Z now. Each one: the good value still passes, the same value with '\\n' does not.
"""
import importlib
import unittest

# (module, name of the compiled pattern, a good value)
PATTERNS = (
    ('gui.guiMain.mon_filter_model', '_PID_RE', '0xf0'),
    ('gui.guiMain.mon_filter_model', '_PATTERN_RE', 'MD1A*-1'),
    ('gui.guiMain.mon_color_model', '_COLOR_RE', '#a0b0c0'),
    ('gui.remote_connect.connect_model', '_FP', 'ab' * 32),
    ('gui.ft.ft_pacsat_view', '_HOURS', '8-20'),
    ('gui.settings.station_text_model', '_HHMM_RE', '07:30'),
    ('gui.settings.web_model', '_HOSTNAME', 'box.example.org'),
    ('gui.settings.web_model', '_HOST_PORT', 'box.example.org:8080'),
    ('gui.settings.general_model', '_LOCATOR', 'JO40HD'),
    ('gui.settings.general_model', '_COLOR', '#fff'),
    ('gui.settings.general_model', '_COLOR', 'dark blue'),
    ('gui.settings.cfg_transfer.model', '_CODE', 'cfg_import_too_big'),
    ('converse.converse_ui_port', '_CALL_RE', 'MD1ABC-7'),
    ('converse.hostproto', '_HOST_RE', 'md1nod.example'),
)


class TestNoNewlineAtTheEnd(unittest.TestCase):
    def test_good_passes_newline_not(self):
        for module, name, good in PATTERNS:
            pattern = getattr(importlib.import_module(module), name)
            with self.subTest(module=module, name=name):
                self.assertIsNotNone(pattern.match(good))
                self.assertIsNone(pattern.match(good + '\n'))

    def test_trailing_blanks_allowed_on_purpose(self):
        """ these two end in \\s*\\Z: blanks (a newline too) after the line are part of the format """
        from gui.msgcenter.compose_model import _QUOTE_HEAD
        from gui.routing.share_model import _ANOMALIES
        self.assertIsNotNone(_ANOMALIES.match('2 anomalies (loop, gap) \n'))
        self.assertIsNotNone(_QUOTE_HEAD.match('MD1ABC wrote: \n'))
        self.assertIsNone(_ANOMALIES.match('2 anomalies (loop, gap) x'))

    def test_web_hostname_lookahead(self):
        from gui.settings.web_model import _HOSTNAME
        self.assertIsNone(_HOSTNAME.match('a' * 253 + '\n'))

    def test_converse_sender_number(self):
        """ hostcmds: a sender word that is a number ('+5', '-3') is not a call; '5\\n' is no number any more """
        import re
        import converse.hostcmds as hc
        src = open(hc.__file__, encoding='utf-8').read()
        self.assertIn(r"re.match(r'^[+-]?\d+\Z', w)", src)
        self.assertIsNotNone(re.match(r'^[+-]?\d+\Z', '-3'))
        self.assertIsNone(re.match(r'^[+-]?\d+\Z', '3\n'))


if __name__ == '__main__':
    unittest.main()
