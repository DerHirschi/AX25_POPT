""" FBB test 2026-12-19: FBB's LZHUF ring buffer is 2048 bytes, fnc.lzhuf uses 4096.

FBB decodes a match position modulo 2048. A decoder with N=2048 (FBB_LZHUF.decode) behaves like FBB.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import random
import unittest

from bbs.bbs_fnc import FBB_LZHUF, encode_fa_header
from fnc.lzhuf import LZHUF_Comp


def _prose(n_words=6000):
    rnd = random.Random(1)
    words = [bytes(rnd.choice(b'abcdefghijklmnopqrstuvwxyz ') for _ in range(rnd.randint(2, 9)))
             for _ in range(300)]
    return b' '.join(rnd.choice(words) for _ in range(n_words))


T7 = (''.join(f'Zeile {i:03d} von 420 - lange PN. abcdefghijklmnopqrstuvwxyz0123\r' for i in range(1, 421))
      + 'Ende.\r').encode()


class TestFbbWindow(unittest.TestCase):

    def test_old_encoder_breaks_at_fbb(self):
        # documents the bug: 4096 window output read like FBB reads it
        data = _prose()
        self.assertNotEqual(data, bytes(FBB_LZHUF().decode(bytes(LZHUF_Comp().encode(data)))))

    def test_fbb_window_round_trip_like_fbb(self):
        for data in (_prose(), T7, bytes(random.Random(2).getrandbits(8) for _ in range(12000)), b'Hallo\r', b''):
            enc = bytes(FBB_LZHUF().encode(data))
            self.assertEqual(data, bytes(FBB_LZHUF().decode(enc)))

    def test_old_popt_decoder_reads_new_output(self):
        data = _prose()
        self.assertEqual(data, bytes(LZHUF_Comp().decode(bytes(FBB_LZHUF().encode(data)))))

    def test_fa_mail_uses_fbb_window(self):
        data = _prose()
        bin_mail = bytes(encode_fa_header(mail_content=data, title='T'))
        # header: SOH len title NUL offset NUL, then STX blocks, EOT checksum
        hlen = bin_mail[1]
        pos, comp = 2 + hlen, bytearray()
        while bin_mail[pos] == 0x02:
            n = bin_mail[pos + 1] or 256
            comp += bin_mail[pos + 2:pos + 2 + n]
            pos += 2 + n
        self.assertEqual(0x04, bin_mail[pos])
        self.assertEqual(data, bytes(FBB_LZHUF().decode(bytes(comp))))


if __name__ == '__main__':
    unittest.main()
