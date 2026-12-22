"""F-R2 (TESTBBS>BBS-12): a text line '/EX...' (any case) or a ^Z ends the mail at an FBB/OpenBCM/BPQ partner
in the text forward; we send it with a blank before '/EX' and without ^Z. Binary is unchanged. Calls invented."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import re
import unittest
from unittest import mock

from bbs.bbs_fnc import guard_text_eom

TEXT = b'Zeile 1\r/EXTRA beginnt mit /EX\r/ex klein am Zeilenanfang\rmitten /EX bleibt\r/Ex\rEnde\x1a hier\r'


def _fbb_lines_until_end(text: bytes):
    """ FBB (mbl_impo.c / fwd text receive): every line starting with /EX (any case) or holding ^Z ends. """
    out = []
    for line in re.split(rb'\r\n|\r|\n', text):
        if line[:3].upper() == b'/EX' or b'\x1a' in line:
            break
        out.append(line)
    return out


class TestGuard(unittest.TestCase):
    def test_no_line_ends_the_mail_at_fbb(self):
        guarded = guard_text_eom(TEXT)
        self.assertEqual(len(_fbb_lines_until_end(guarded)), len(re.split(rb'\r', TEXT)))
        self.assertIn(b'\r /EXTRA beginnt mit /EX\r /ex klein', guarded)
        self.assertIn(b'mitten /EX bleibt', guarded)                    # inside a line: unchanged
        self.assertNotIn(b'\x1a', guarded)

    def test_first_line_and_eols(self):
        self.assertEqual(guard_text_eom(b'/ex\r\n/EX\n/EX'), b' /ex\r\n /EX\n /EX')
        self.assertEqual(guard_text_eom(b''), b'')
        self.assertEqual(guard_text_eom(b'normal\r'), b'normal\r')


class TestSendPath(unittest.TestCase):
    """ bbs_main builds the text mail for the FWD queue with the guard; binary keeps the original text. """
    def _build(self, bin_mode):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'T '
        bbs._pms_cfg = {'bin_mode': bin_mode}
        bbs._fwd_cfg = {'MD2BBS': {'dest_call': 'MD2BBS'}}
        bbs._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_q': {}}}
        task = ('F1', '7_MD4BBS', '7', 'MD8TES', 'MD4BBS', 'MD4BBS', 'MD3USR', 'MD2BBS', 'MD2BBS', 'MD2BBS',
                '79', 'Test', 'P', 'F', '0', '')
        bbs._db = mock.MagicMock()
        bbs._db.pms_get_active_fwd_q.return_value = [task]
        bbs._db.bbs_get_outMsg_by_BID.return_value = [('7_MD4BBS', 'Test', b'Test\rR:261221/0200z @:MD4BBS\r',
                                                       b'Zeile 1\r/EXTRA x\rZeile 3\r')]
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        bbs._build_new_fwd_Q_task()
        return bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q']['7_MD4BBS']

    def test_text_forward_guarded(self):
        q = self._build(False)
        self.assertIn(b'\r /EXTRA x\r', q['text_msg'])
        self.assertEqual(q['comp_msg'], q['text_msg'])
        self.assertIn(b'Zeile 3', _fbb_lines_until_end(q['text_msg']))       # FBB reads up to the end
        self.assertTrue(q['text_msg'].endswith(b'\x1a\r'))                     # our own end mark stays

    def test_binary_unchanged(self):
        with mock.patch('bbs.bbs_main.encode_fa_header', return_value=b'BIN') as enc:
            q = self._build(True)
        self.assertTrue(q['bin_mode'])
        self.assertEqual(q['comp_msg'], b'BIN')
        # compressed: text as written (no guard), every line CR LF (TESTBBS #8)
        self.assertIn(b'\r\n/EXTRA x\r\n', enc.call_args.kwargs['mail_content'])


if __name__ == '__main__':
    unittest.main()
