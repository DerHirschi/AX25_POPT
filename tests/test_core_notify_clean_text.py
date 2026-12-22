"""Notify bug hunt N3 (KOORDINATION>PLAN-HEADLESS-19): text from the air or the network (e.g. a sysop bell text,
any byte a remote station sends, decoded with the user's encoding) reaches every target without control
characters, BiDi overrides or lone surrogates. Fake targets, no network. Example values only: MD<n>xxx."""
import json
import unittest

from core.notify import bbs_mail
from core.notify.hub import clean_text
from test_core_notify import _cfg, _HubCase, setUpModule, tearDownModule  # noqa: F401  (host key)

RAW = 'MD2ABC: hi\x1b[2J\x07\x00 there\r\nline 2\rline 3\tend ‮evil‬ \udc80x äöü \U0001f4fb'


class TestCleanText(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(clean_text(RAW),
                         'MD2ABC: hi[2J there\nline 2\nline 3 end evil �x äöü \U0001f4fb')

    def test_json_and_utf8(self):
        out = clean_text(RAW)
        out.encode('utf-8')                                     # a lone surrogate would raise here
        json.dumps(out, ensure_ascii=False).encode('utf-8')    # Telegram: the JSON body is valid UTF-8

    def test_odd_values(self):
        self.assertEqual(clean_text(None), '')
        self.assertEqual(clean_text(5), '5')
        self.assertEqual(clean_text('\x85\x9b'), '')            # C1 controls (NEL, CSI)


class TestHub(_HubCase):
    def test_bell_text_is_clean_for_every_target(self):
        hub = self.make(_cfg(details=True))
        hub.publish('sysop_bell', 'Sysop bell\x1b', detail=RAW, key='1')
        hub.process()
        self.assertEqual(self.texts(), ['Sysop bell\n' + clean_text(RAW)])

    def test_pr_mail_body(self):
        subject, body = bbs_mail.build_mail('Sysop bell\n' + clean_text(RAW))
        self.assertNotIn('\x1b', subject + body)
        self.assertNotIn('\x07', body)


if __name__ == '__main__':
    unittest.main()
