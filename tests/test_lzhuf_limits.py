"""
fnc/lzhuf.py with foreign data (TESTWACHE LZHUF bomb, 2026-12-22): the 4-byte length head is only a claim.
Limit per call, refusal when the input ends early, no allocation by the claim, time backstop; all callers
pass their limit (PRP frame, PRP monitor, PRP admin v2, BBS forward active and passive).
"""
import random
import time
import tracemalloc
import unittest
from unittest import mock

from fnc import lzhuf
from fnc.lzhuf import LZHUF_Comp, LzhufError

_rnd = random.Random(2212)
TEXT = b''.join(b'Zeile %04d MD1ABC de MD2XYZ\r' % i for i in range(200))      # packs well
RAND = bytes(_rnd.getrandbits(8) for _ in range(3000))


_PACKED = {}


def packed(data):
    if data not in _PACKED:
        _PACKED[data] = bytes(LZHUF_Comp().encode(data))
    return _PACKED[data]


class TestDecodeLimits(unittest.TestCase):
    def test_round_trip_unchanged(self):
        for data in (b'', b'a', b'Hallo\r', TEXT, RAND, b'x' * 9000):
            self.assertEqual(bytes(LZHUF_Comp().decode(packed(data))), data)

    def test_fbb_window_round_trip(self):
        from bbs.bbs_fnc import FBB_LZHUF
        self.assertEqual(bytes(FBB_LZHUF().decode(bytes(FBB_LZHUF().encode(TEXT)))), TEXT)

    def test_lying_length_refused_at_once(self):
        for claim in (1 << 18, 1 << 20, (1 << 32) - 1):
            began = time.monotonic()
            with self.assertRaises(LzhufError):
                LZHUF_Comp().decode(claim.to_bytes(4, 'little') + b'\xaa' * 4, max_out=1 << 32)
            self.assertLess(time.monotonic() - began, 0.5, claim)

    def test_cut_stream_refused(self):
        data = packed(TEXT)
        for cut in (5, len(data) // 2, len(data) - 8):
            with self.assertRaises(LzhufError):
                LZHUF_Comp().decode(data[:cut])

    def test_length_above_limit(self):
        with self.assertRaises(LzhufError):
            LZHUF_Comp().decode(packed(TEXT), max_out=len(TEXT) - 1)
        self.assertEqual(bytes(LZHUF_Comp().decode(packed(TEXT), max_out=len(TEXT))), TEXT)
        with self.assertRaises(LzhufError):                     # default limit
            LZHUF_Comp().decode((lzhuf.DEFAULT_MAX_OUT + 1).to_bytes(4, 'little') + packed(b'abc')[4:])

    def test_no_allocation_by_the_claim(self):
        tracemalloc.start()
        try:
            with self.assertRaises(LzhufError):
                LZHUF_Comp().decode((50 * 1024 * 1024).to_bytes(4, 'little') + b'\x00' * 16, max_out=1 << 30)
            _cur, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 2 * 1024 * 1024)

    def test_time_backstop(self):
        clock = iter(range(0, 10 ** 6, 100))           # every clock check: 100 s later
        with mock.patch.object(lzhuf, '_TIME_STEP', 16), \
                mock.patch.object(lzhuf.time, 'monotonic', lambda: next(clock)):
            with self.assertRaises(LzhufError):
                LZHUF_Comp().decode(packed(TEXT), max_s=50)

    def test_never_more_than_announced(self):
        data = bytearray(packed(TEXT))
        data[:4] = (len(TEXT) - 3).to_bytes(4, 'little')         # a match runs past the shorter claim
        out = LZHUF_Comp().decode(bytes(data))
        self.assertEqual(len(out), len(TEXT) - 3)

    def test_too_short_head(self):
        with self.assertRaises(LzhufError):
            LZHUF_Comp().decode(b'\x01\x00')
        self.assertEqual(LZHUF_Comp().decode(b''), bytearray())

    def test_error_is_value_error(self):
        self.assertTrue(issubclass(LzhufError, ValueError))     # callers catching ValueError keep working


class TestCallers(unittest.TestCase):
    """ each caller passes its own limit and survives a bomb """
    BOMB = (1 << 20).to_bytes(4, 'little') + b'\xaa' * 8

    def test_passive_forward_drops_the_mail(self):
        from bbs import bbs_passive_fwd as pf
        with mock.patch.object(pf, 'decode_fa_header', lambda raw: {'offset': 0, 'compressed_data': self.BOMB,
                                                                    'title': b't'}):
            self.assertIsNone(pf.decode_passive_bin(b'x', crc16=False))

    def test_active_forward_refuses_the_mail(self):
        from bbs import bbs_fnc
        with mock.patch.object(bbs_fnc, 'decode_fa_header', lambda raw: {'compressed_data': self.BOMB}):
            self.assertEqual(bbs_fnc.decode_bin_mail(b'x'), {})

    def test_admin_v2_body(self):
        from prp.prp_admin import prpAdmin_v2 as v2
        with self.assertRaises(ValueError):
            v2.decode_body(v2.ST_OK, True, self.BOMB)

    def test_limits_passed(self):
        seen = []
        real = LZHUF_Comp.decode

        def spy(self_, data, max_out=lzhuf.DEFAULT_MAX_OUT, max_s=lzhuf.DEFAULT_MAX_S):
            seen.append(max_out)
            return real(self_, data, max_out, max_s)
        from bbs import bbs_passive_fwd as pf
        from bbs import bbs_fnc
        with mock.patch.object(LZHUF_Comp, 'decode', spy):
            with mock.patch.object(pf, 'decode_fa_header', lambda raw: {'compressed_data': packed(b'hi there')}):
                pf.decode_passive_bin(b'x', crc16=False)
            with mock.patch.object(bbs_fnc, 'decode_fa_header', lambda raw: {'compressed_data': packed(b'hi')}):
                bbs_fnc.decode_bin_mail(b'x')
        self.assertEqual(seen, [lzhuf.MAX_OUT_MAIL, lzhuf.MAX_OUT_MAIL])


if __name__ == '__main__':
    unittest.main()
