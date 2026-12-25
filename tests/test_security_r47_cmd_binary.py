""" R47 (KOORDINATION decision on NETROM-104 point 3): binary data that reached a CLI is no probing. An unknown
'command' that is not printable ASCII becomes cmd_binary (recorded only, no rule, the word not stored); readable
unknown commands stay cmd_unknown (rule cmd_probe), denied ones stay cmd_denied. """
import unittest
from unittest import mock

import core.security as security
from cfg.string_tab_security import STR_TABLE_SECURITY
from core.security.cli_view import KIND_LABEL
from core.security.rules import EVENT_KINDS, RULE_DEFS
from core.security.stats import KIND_GROUP

IP = '192.0.2.44'


class Recorder:
    def __init__(self):
        self.calls = []

    def report(self, service, ip, kind, port_id=-1, **detail):
        self.calls.append((service, ip, kind, port_id, detail))


class TestCmdBinary(unittest.TestCase):
    def feed(self, cmd, res='unknown'):
        rec = Recorder()
        with mock.patch.object(security, '_instance', rec):
            security.on_cli_command({'res': res, 'cmd': cmd, 'ip': IP, 'port': 2, 'peer': 'MD1ABC',
                                     'cli_type': 'NODE'})
        self.assertEqual(len(rec.calls), 1)
        return rec.calls[0]

    def test_binary_word_is_cmd_binary(self):
        for word in ('\x00\x01E\x00', 'E\x7f', 'ÿþý', '\x1b[0m', 'AB\x02'):
            with self.subTest(word=repr(word)):
                _svc, _ip, kind, _port, detail = self.feed(word)
                self.assertEqual(kind, 'cmd_binary')
                self.assertEqual(detail['cmd'], '')             # the raw bytes are never stored

    def test_readable_unknown_stays_a_probe(self):
        for word in ('SHELL', 'ROOT', 'C', '//XYZ', 'L?'):
            with self.subTest(word=word):
                _svc, ip, kind, port, detail = self.feed(word)
                self.assertEqual((kind, ip, port, detail['cmd']), ('cmd_unknown', IP, 2, word))

    def test_denied_unchanged(self):
        self.assertEqual(self.feed('\x01SYS', res='denied')[2], 'cmd_denied')

    def test_empty_word_is_no_probe(self):
        self.assertEqual(self.feed('')[2], 'cmd_binary')

    def test_kind_registered_and_never_in_a_rule(self):
        self.assertIn('cmd_binary', EVENT_KINDS)
        for name, rule in RULE_DEFS.items():
            self.assertNotIn('cmd_binary', rule.get('events', ()), name)
        self.assertIn('cmd_unknown', RULE_DEFS['cmd_probe']['events'])
        self.assertEqual(KIND_GROUP.get('cmd_binary'), 'garbage')
        self.assertTrue(KIND_LABEL.get('cmd_binary'))
        texts = STR_TABLE_SECURITY['sec_kind_cmd_binary']
        self.assertEqual(len(texts), len(STR_TABLE_SECURITY['sec_kind_fwd_refused']))
        self.assertTrue(all(isinstance(t, str) and t.strip() for t in texts))


if __name__ == '__main__':
    unittest.main()
