"""
TESTWACHE>BBS-3: address fields (sender, receiver, BBS) of a partner's forward proposal (FBB FA/FB, W0RLI
SEND_CMD) are printable ASCII without space, at most 40; else the proposal is refused (FBB: '-'/'R', W0RLI: NO).
The L/LL lists show old stored rows with '?' instead of control bytes. Calls invented (MD<n>xxx).
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs import bbs_fnc
from bbs import bbs_fwd_w0rli as w0rli
from bbs.bbs_charset import prop_addr_ok, display_addr, PROP_ADDR_MAX
from bbs.bbs_fwd_connection import _OTHER_SEND_RE
from test_bbs_guest_send import _box

BAD_FBB = ('FB P MD1ABC MD2BBS MD3USR\x1b[2J 18243-MD2BBS 502',
           'FA P MD1\x1b]0;x\x07 MD2BBS MD3USR 18243-MD2BBS 502',
           'FB P MD1ABC MD2\x00BBS MD3USR 18243-MD2BBS 502',
           'FB B MD1ABC WW TEST\x1a 18243-MD2BBS 502',
           'FB P MD1ABC MD2BBS.#AB.DEU.EU\xe4 MD3USR 18243-MD2BBS 502',
           'FB P MD1ABC MD2BBS ' + 'X' * (PROP_ADDR_MAX + 1) + ' 18243-MD2BBS 502')
BAD_W0RLI = (b'SP MD3USR\x1b[2J @ MD2BBS < MD1ABC $1234_MD1ABC',
             b'SP MD3USR @ MD2BBS < MD1\x1b]0;x\x07 $1234_MD1ABC',
             b'SP MD3USR @ MD2\x00BBS < MD1ABC $1234_MD1ABC',
             b'SP MD3USR\x1a @ MD2BBS < MD1ABC $1234_MD1ABC',
             b'SB TEST @ WW\x7f < MD1ABC $1234_MD1ABC',
             b'SP ' + b'X' * 300 + b' @ MD2BBS < MD1ABC $1234_MD1ABC')


class TestParsers(unittest.TestCase):

    def test_fbb_refused(self):
        with mock.patch.object(bbs_fnc, 'logger'):
            for line in BAD_FBB:
                self.assertIsNone(bbs_fnc.parse_forward_header(line), repr(line[:40]))

    def test_fbb_valid_unchanged(self):
        long_ok = 'MD2BBS.#' + 'A' * (PROP_ADDR_MAX - 8)
        for line, fields in (('FB P MD1ABC MD2BBS.#SAW.SAA.DEU.EU MD3USR 18243-MD2BBS 502',
                              ('MD1ABC', 'MD2BBS.#SAW.SAA.DEU.EU', 'MD3USR')),
                             ('FA B DX0SAW EU MH 61157_DX0SAW 8082 365', ('DX0SAW', 'EU', 'MH')),
                             ('FB P MD1ABC%X ' + long_ok + ' md3usr 1_MD2BBS 5', ('MD1ABC%X', long_ok, 'md3usr'))):
            m = bbs_fnc.parse_forward_header(line)
            self.assertEqual((m['sender'], m['recipient_bbs'], m['receiver']), fields)

    def test_w0rli_refused_and_answered_no(self):
        for line in BAD_W0RLI:
            self.assertIsNone(w0rli.parse_send_cmd(line, 'MD9PAR'), repr(line[:40]))
            # the session answers NO instead of ending (bbs_fwd_connection._w_rx_cmd)
            self.assertTrue(_OTHER_SEND_RE.match(line.decode('latin-1').strip()), repr(line[:40]))

    def test_w0rli_valid_unchanged(self):
        m = w0rli.parse_send_cmd(b'SP MD3USR @ MD2BBS.#AB.DEU.EU < MD1ABC $1234_MD1ABC', 'MD9PAR')
        self.assertEqual((m['receiver'], m['recipient_bbs'], m['sender']), ('MD3USR', 'MD2BBS.#AB.DEU.EU', 'MD1ABC'))
        m = w0rli.parse_send_cmd(b'SB ALL $55_MD9PAR', 'MD9PAR')
        self.assertEqual((m['receiver'], m['recipient_bbs'], m['sender']), ('ALL', '', 'MD9PAR'))

    def test_helpers(self):
        self.assertTrue(prop_addr_ok('MD1ABC'))
        self.assertFalse(prop_addr_ok(''))
        self.assertTrue(prop_addr_ok('', empty=True))
        self.assertFalse(prop_addr_ok('MD1 ABC'))
        self.assertTrue(prop_addr_ok('A' * PROP_ADDR_MAX))
        self.assertFalse(prop_addr_ok('A' * (PROP_ADDR_MAX + 1)))
        self.assertEqual(display_addr('MD3\x1b[2J\x07\xe4'), 'MD3?[2J??')
        self.assertEqual(display_addr(None), '')

    def test_bad_lines_log_throttled(self):
        with mock.patch.object(bbs_fnc, 'logger') as log:
            for _ in range(20):
                bbs_fnc.parse_forward_header(BAD_FBB[0])
                bbs_fnc.parse_forward_header('FB P short')
        self.assertLessEqual(log.log.call_count, 2)        # R67 log levels B1: throttled per cause (here 2)
        self.assertEqual(log.error.call_count, 0)
        self.assertTrue(all(c[0][0] == logging.WARNING for c in log.log.call_args_list))
        for call in log.log.call_args_list:
            self.assertLessEqual(len(call[0][1]), 200)


class TestListOutput(unittest.TestCase):
    """ rows stored before the check: the L/LL list never sends control bytes """

    def test_bid_checked_security_17(self):
        with mock.patch.object(bbs_fnc, 'logger'), mock.patch.object(bbs_fnc, 'BBS_LOG'):
            for bid in ('18243\x1b[2J', '1824\x00MD2', 'A' * 13, '12\x9bX', '12\x7fX', '12\u202eX', '12\u0100'):
                self.assertIsNone(bbs_fnc.parse_forward_header(f'FB P MD1ABC MD2BBS MD3USR {bid} 502'), repr(bid))
            for size in ('5x', '-1', '1' * 10):
                self.assertIsNone(bbs_fnc.parse_forward_header(f'FB P MD1ABC MD2BBS MD3USR 1-MD2BBS {size}'))
            ok = bbs_fnc.parse_forward_header('FB P MD1ABC MD2BBS MD3USR ' + 'A' * 12 + ' 502')
            latin = bbs_fnc.parse_forward_header('FB P MD1ABC MD2BBS MD3USR 61\xd7MD7BOX00W 100')
        self.assertEqual(ok['bid_mid'], 'A' * 12)
        self.assertEqual(latin['bid_mid'], '61\xd7MD7BOX00W')      # travels in the net (B0), FBB takes it
        for line in (b'SP MD3USR @ MD2BBS < MD1ABC $12\x1b[2J', b'SP MD3USR @ MD2BBS < MD1ABC $1\x00_MD1'):
            self.assertIsNone(w0rli.parse_send_cmd(line), repr(line))
        self.assertEqual(w0rli.parse_send_cmd(b'SP MD3USR @ MD2BBS < MD1ABC $1234_MD1ABC')['bid_mid'], '1234_MD1ABC')

    def test_ll_table(self):
        c, _bbs, _sent = _box(guest=False)
        row = (7, '7_MD3\x1b]0;x\x07', 'MD3\x1b[2J', 'MD2\x00BBS.#AB.DEU.EU', 'MD5\x9bABC', '2026-12-22 10:00:00',
               b'Hi', 0, 'F')
        out = c._ll_table([row])
        self.assertNotIn('\x1b', out)
        self.assertFalse(any(ord(ch) < 32 and ch != '\r' for ch in out), repr(out))
        self.assertNotIn('\x9b', out)
        self.assertIn('MD3?[2J', out)


if __name__ == '__main__':
    unittest.main()
