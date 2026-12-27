"""R74 (RE-DOLLAR rest, DEV-Testwache RE_MATCH_DOLLAR_R72): the patterns of cfg/converse_cfg.py end in \\Z, not $ -
'$' also matches before a closing '\\n', a value with a newline at the end passed the check. Each pattern takes its
good value and refuses the same with '\\n'; the public checks that do not strip refuse it too. Calls MD<n>xxx."""
import re
import unittest

from cfg import converse_cfg as cc


class TestConverseCfgPatterns(unittest.TestCase):
    def test_patterns_refuse_a_trailing_newline(self):
        for pat, good in ((cc._CALL_RE, 'MD2ABC-7'), (cc._LINK_NAME_RE, 'md2bbb.link'), (cc._HOSTNAME_RE, 'md1nod'),
                          (cc._DNS_RE, 'host.example.org')):
            with self.subTest(pattern=pat.pattern):
                self.assertTrue(pat.match(good))
                self.assertIsNone(pat.match(good + '\n'))

    def test_dns_length_lookahead_counts_without_a_newline(self):
        name = ('a' * 60 + '.') * 4 + 'a' * 12          # 256 characters: too long
        self.assertIsNone(cc._DNS_RE.match(name))
        self.assertTrue(cc._DNS_RE.match(name[:253].rstrip('.')))

    def test_guard_ban_values(self):
        self.assertIsNotNone(cc._guard_ban({'kind': 'call', 'value': 'MD2ABC'}))
        self.assertIsNotNone(cc._guard_ban({'kind': 'host', 'value': 'md2bbb'}))

    def test_no_dollar_left_in_the_file(self):
        with open(cc.__file__, encoding='utf-8') as fh:
            src = fh.read()
        self.assertEqual(re.findall(r"re\.(?:compile|match|search)\(r?'[^']*\$'", src), [])


if __name__ == '__main__':
    unittest.main()
