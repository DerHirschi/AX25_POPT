"""
R42 bug hunt (pair test PacLen 160 x MaxFrame 3): every multi-part admin answer part must fit into one L2 send
window after PRP escaping (0x8D/0x8F doubled). Before, the part size left room only for the header: ~94 % of
the parts were 1-10 bytes too long, each part cost an extra small I frame and its own RR round trip.
"""
import random
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prpAdmin_handler import ADMIN_WIRE_OVERHEAD, escape_reserve
from prp.prp_admin.prpAdmin_v2 import encode_response, ST_OK, PART_MIN
from prp.prp_const import PRP_OPT_PRP_ADMIN
from prp.prp_remote import PRPremote


def _prp(paclen, maxframe):
    conn = MagicMock()
    conn.get_PacLen = paclen
    conn.get_MaxPac = maxframe
    cfg = {'uid': 'MD1PSA:MD2PSB', 'remote_uid': 'MD2PSB:MD1PSA', 'to_call_str': 'MD2PSB',
           'own_call_str': 'MD1PSA', 'conn_typ': 'ax25_l3'}
    p = PRPremote(conn, cfg, MagicMock())
    p._connection = conn
    return p


def _rand(seed, size):
    rnd = random.Random(seed)
    return bytes(rnd.getrandbits(8) for _ in range(size))


class TestAdminPartFitsWindow(unittest.TestCase):

    def _wire_sizes(self, p, body):
        part_size = p.prp_admin._part_size()
        frames = []
        for part in encode_response(ST_OK, body, part_size):
            frame = p.prp_protocol.encode_frame(PRP_OPT_PRP_ADMIN, False, bytes([0x80 | 12, 7]) + part, True, True)
            frames.append(len(frame))
        return part_size, frames

    def test_parts_fit_one_window_after_escaping(self):
        for paclen, maxframe in ((160, 3), (256, 2), (128, 7), (236, 7), (80, 1)):
            p = _prp(paclen, maxframe)
            window = paclen * maxframe
            frames = []
            for seed in range(3):
                part_size, sizes = self._wire_sizes(p, _rand(seed, 5000))     # binary: like LZHUF output
                frames += sizes[:-1]                                           # the last part is short
            over = sum(1 for n in frames if n > window)
            if window - ADMIN_WIRE_OVERHEAD - escape_reserve(window) >= PART_MIN:
                self.assertLessEqual(over, len(frames) // 100, f'{paclen}x{maxframe}: {over}/{len(frames)} too long')
            self.assertEqual(part_size, max(PART_MIN, window - ADMIN_WIRE_OVERHEAD - escape_reserve(window)))

    def test_reserve_small_against_the_window(self):
        # the reserve must not eat the window: at most ~5 % for the usual sizes
        for window in (480, 512, 896, 1652):
            self.assertLessEqual(escape_reserve(window), window * 0.05)
            self.assertGreaterEqual(escape_reserve(window), 8)

    def test_pair_test_case_160x3(self):
        """ the case seen on the relay: before 656 of 700 parts were too long, now at most one in about 100 """
        p = _prp(160, 3)
        frames = []
        for seed in range(8):
            frames += self._wire_sizes(p, _rand(seed, 6000))[1][:-1]
        self.assertLessEqual(sum(1 for n in frames if n > 480), 1, frames)


if __name__ == '__main__':
    unittest.main()
