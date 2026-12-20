"""
Golden test: binary forward compression must match FBB byte for byte.

The expected SHA-256 values were produced once with a reference encoder
built from FBB 7.0.15 lzhuf.c (N=2048, F=60, THRESHOLD=2; same 4-byte
little-endian length header as PoPT). No FBB code is part of this repo,
only these hashes. Input data is generated here (LCG), it is no real mail.

Covers: PoPT output == FBB output (so every FBB-compatible box, which
decodes with a 2048-byte window, reads it), PoPT reads it back, and the
unchanged 4096 decoder of an old PoPT reads it too.
"""
import hashlib
import unittest

from bbs.bbs_fnc import FBB_LZHUF
from fnc.lzhuf import LZHUF_Comp


def _lcg_bytes(seed, n):
    x = seed
    out = bytearray()
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0x7fffffff
        out.append((x >> 16) & 0xff)
    return bytes(out)


_WORDS = (b'packet radio forward mailbox digipeater relay antenna beacon node '
          b'frequency test propagation bulletin private message').split()


def _prose(seed, n_words):
    lines, line = [], []
    for b in _lcg_bytes(seed, n_words):
        line.append(_WORDS[b % len(_WORDS)])
        if len(line) == 11:
            lines.append(b' '.join(line))
            line = []
    lines.append(b' '.join(line))
    return b'\r\n'.join(lines) + b'\r\n'


# name: (data, length of FBB output, sha256 of FBB output)
_CASES = {
    'prose':  (lambda: _prose(7, 2400), 3360,
               'a5d81b2c041baa9cd6f77bc049591fccdf11462a1a7e20f7ed21103e7e81f1c3'),
    'binary': (lambda: _lcg_bytes(11, 9000), 9120,
               'ad0f4f99b45c63803b2c38828cc04b3da07dfc53ff119bb15c38a978d0202a39'),
}


class TestFbbReferenceOutput(unittest.TestCase):

    def test_input_is_longer_than_fbb_window(self):
        for name, (make, _len, _sha) in _CASES.items():
            with self.subTest(name):
                self.assertGreater(len(make()), 2 * 2048)

    def test_encoder_matches_fbb_reference(self):
        for name, (make, ref_len, ref_sha) in _CASES.items():
            with self.subTest(name):
                out = bytes(FBB_LZHUF().encode(make()))
                self.assertEqual(len(out), ref_len)
                self.assertEqual(hashlib.sha256(out).hexdigest(), ref_sha)

    def test_fbb_output_decodes_with_popt_decoder(self):
        # LZHUF_Comp (4096) is the decoder of old and new PoPT alike
        for name, (make, _len, _sha) in _CASES.items():
            with self.subTest(name):
                data = make()
                out = bytes(FBB_LZHUF().encode(data))
                self.assertEqual(bytes(LZHUF_Comp().decode(out)), data)

    def test_mail_from_old_popt_still_decodes(self):
        # an old PoPT compresses with 4096; the fixed PoPT must still read it
        for name, (make, _len, _sha) in _CASES.items():
            with self.subTest(name):
                data = make()
                old = bytes(LZHUF_Comp().encode(data))
                self.assertEqual(bytes(LZHUF_Comp().decode(old)), data)


if __name__ == '__main__':
    unittest.main()
