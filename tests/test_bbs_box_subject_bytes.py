"""TESTBBS>BBS-57 U1: a subject typed at the BOX went out mangled. It was decoded in the user's charset (cp437) and
sent as latin-1 with '?': UTF-8 and latin-1 titles were lost, cp437 ones rewritten to latin-1. Now the BOX stores
the typed bytes like a received subject (subject_from_bytes) and the forward sends exactly them."""
import cli  # noqa: F401  (import order)
import unittest

from bbs.bbs_charset import display_text, subject_to_bytes
from tests import test_bbs_b0_cli as b0          # module import: its TestCases are not collected twice

PROBE = 'Grüße äöüß ÄÖÜ'
RAW = {'utf-8': (PROBE + ' €').encode('utf-8'), 'cp437': PROBE.encode('cp437'), 'latin-1': PROBE.encode('latin-1')}


def typed_subject(raw: bytes, user_charset='cp437'):
    c, _ = b0._box()
    c._encoding = (user_charset, 'ignore')
    c._out_msg.update(dict(message_type='B', receiver='WW'))
    c._send_msg_state = 0
    c._input = b''
    c._raw_input = raw + b'\r'
    c._s8()
    return c._out_msg['subject']


class BoxSubject(unittest.TestCase):
    def test_bytes_go_out_unchanged(self):
        for name, raw in RAW.items():
            for user_cs in ('cp437', 'utf-8', 'latin-1'):
                with self.subTest(name=name, user=user_cs):
                    self.assertEqual(subject_to_bytes(typed_subject(raw, user_cs)), raw)

    def test_shown_right(self):
        self.assertEqual(display_text(typed_subject(RAW['utf-8'])), PROBE + ' €')
        self.assertEqual(display_text(typed_subject(RAW['latin-1'])), PROBE)
        self.assertEqual(display_text(typed_subject(RAW['cp437'])), PROBE)

    def test_cut_at_79_bytes(self):
        self.assertEqual(len(subject_to_bytes(typed_subject(b'x' * 100))), 79)


if __name__ == '__main__':
    unittest.main()
