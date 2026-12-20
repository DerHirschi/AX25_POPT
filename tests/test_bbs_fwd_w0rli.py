"""W0RLI/MBL forward (KOORDINATION>BBS-39): pure protocol helpers of bbs/bbs_fwd_w0rli.py.
Invented calls and addresses only."""
import unittest

from bbs import bbs_fwd_w0rli as w


class TestMode(unittest.TestCase):
    def test_choose(self):
        self.assertEqual(w.choose_mode(['H', 'M', '$'], {}), 'W0RLI')            # XRouter/BPQ: no F
        self.assertEqual(w.choose_mode(['F', 'H', 'M', '$'], {}), 'FBB')
        self.assertEqual(w.choose_mode(['F', 'H', '$'], {'fwd_mode': 'W0RLI'}), 'W0RLI')
        self.assertIsNone(w.choose_mode(['H', '$'], {'fwd_mode': 'FBB'}))
        self.assertEqual(w.choose_mode(['H', '$'], {'fwd_mode': 'nonsense'}), 'W0RLI')

    def test_sid_features(self):
        self.assertEqual(w.sid_features(['F', 'M', 'H'], {'bin_mode': True}, {'bin_mode': True}),
                         ['B', 'F', 'M', 'H'])
        self.assertEqual(w.sid_features(['F', 'M', 'H'], {'bin_mode': True}, {'bin_mode': False}), ['F', 'M', 'H'])
        self.assertEqual(w.sid_features(['F', 'M', 'H'], {'bin_mode': True},
                                        {'bin_mode': True, 'fwd_mode': 'W0RLI'}), ['M', 'H'])


class TestSendCmd(unittest.TestCase):
    ENTRY = dict(typ='P', to_call='MD3USR', to_bbs='MD2BBS.#XX.NDS.DEU.EU', to_bbs_call='MD2BBS',
                 from_call='MD4ABC', bid='123_MD1BBS')

    def test_build(self):
        self.assertEqual(w.build_send_cmd(self.ENTRY, ['H', 'M', '$']),
                         'SP MD3USR @ MD2BBS.#XX.NDS.DEU.EU < MD4ABC $123_MD1BBS')
        self.assertEqual(w.build_send_cmd(self.ENTRY, ['M', '$']), 'SP MD3USR @ MD2BBS < MD4ABC $123_MD1BBS')
        bull = dict(self.ENTRY, typ='B', to_call='WANT', to_bbs='WW', to_bbs_call='')
        self.assertEqual(w.build_send_cmd(bull, ['H', '$']), 'SB WANT @ WW < MD4ABC $123_MD1BBS')

    def test_parse_round_trip(self):
        msg = w.parse_send_cmd('SP MD3USR @ MD2BBS.#XX.NDS.DEU.EU < MD4ABC $123_MD1BBS')
        self.assertEqual((msg['message_type'], msg['receiver'], msg['recipient_bbs'], msg['sender'],
                          msg['bid_mid'], msg['mid'], msg['sender_bbs'], msg['bin_mode']),
                         ('P', 'MD3USR', 'MD2BBS.#XX.NDS.DEU.EU', 'MD4ABC', '123_MD1BBS', '123', 'MD1BBS', False))

    def test_parse_variants(self):
        msg = w.parse_send_cmd(b'sb want@ww<md4abc $AB12CD34EF56')
        self.assertEqual((msg['message_type'], msg['receiver'], msg['recipient_bbs'], msg['sender'],
                          msg['bid_mid']), ('B', 'WANT', 'WW', 'MD4ABC', 'AB12CD34EF56'))
        msg = w.parse_send_cmd('S MD3USR', partner_call='MD2BBS')       # no type, no FROM, no BID
        self.assertEqual((msg['message_type'], msg['sender'], msg['bid_mid']), ('P', 'MD2BBS', ''))
        self.assertEqual(w.parse_send_cmd('ST 12345 @ NTSXX < MD4ABC')['message_type'], 'T')
        for bad in ('SID', 'SP', 'SP @ MD2BBS', 'SB X $1234567890123', 'SP X @ $1', 'F>', '>', ''):
            self.assertIsNone(w.parse_send_cmd(bad, 'MD2BBS'), bad)

    def test_responses(self):
        for line, code in (('OK', '+'), ('OK #32190', '+'), ('O', '+'), ('NO duplicate bid', '-'), ('N', '-'),
                           ('REJ', 'R'), ('REJECT bad route', 'R'), ('LATER', '='), ('HOLD', 'H'),
                           ('ERROR', 'E'), (b'ok\r', '+')):
            self.assertEqual(w.parse_response(line), code, line)
        for line in ('', '>', 'MD2BBS>', 'F>', 'Xyz'):
            self.assertIsNone(w.parse_response(line), line)

    def test_answers(self):
        self.assertEqual(w.answer('+', []), b'OK\r')
        self.assertEqual(w.answer('H', []), b'OK\r')
        self.assertEqual(w.answer('-', ['R']), b'NO\r')
        self.assertEqual(w.answer('R', []), b'NO\r')
        self.assertEqual(w.answer('R', ['R']), b'REJ\r')
        self.assertEqual(w.answer('=', ['R']), b'LATER\r')

    def test_prompt(self):
        self.assertTrue(w.is_prompt('MD2BBS de MD2XR>'))
        self.assertTrue(w.is_prompt(b'>'))
        self.assertTrue(w.is_prompt('F>'))
        self.assertTrue(w.is_rev_fwd(' f> '))
        self.assertFalse(w.is_prompt('OK'))
        self.assertFalse(w.is_rev_fwd('>'))


if __name__ == '__main__':
    unittest.main()
