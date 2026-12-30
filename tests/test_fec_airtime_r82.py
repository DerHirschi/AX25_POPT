"""
R82 (KOORDINATION>DIREWOLF-57): core/ext_process/fec_airtime.py - the extra air time of Dire Wolf's FX.25 transmit
(table of the FX.25 tags), the FEC transmit of a port (gen, own conf, extra arguments), no correction where it is
not known (FX25TX 1, IL2P, other values, a frame too long for FX.25). Pure, no Dire Wolf; the measurement against
a real one is tests/test_fec_airtime_direwolf_r82.py. Calls MD<n>xxx.
"""
import unittest

import cli  # noqa: F401  (import order)
from core.ext_process import fec_airtime as fa

RR = 15          # address 14 + control, no digi


class TestTable(unittest.TestCase):
    def test_block_by_length(self):
        self.assertEqual(fa.data_bytes(RR), 20)
        self.assertEqual([fa.fx25_block(RR, c) for c in (16, 32, 64)], [48, 64, 128])
        self.assertEqual([fa.fx25_block(144, c) for c in (16, 32, 64)], [255, 255, 255])   # PacLen 128
        self.assertEqual([fa.fx25_block(176, c) for c in (16, 32, 64)], [255, 255, 255])   # PacLen 160
        self.assertEqual([fa.fx25_block(183, c) for c in (16, 32, 64)], [255, 255, 255])   # 160 + one digi: fits
        self.assertEqual([fa.fx25_block(188, c) for c in (16, 32, 64)], [255, 255, None])  # ... not even unstuffed
        # PacLen 200: 32 fits only unstuffed - taken as FX.25 (ws2, Dire Wolf 1.6, -X 32: sent in the 223 block)
        self.assertEqual([fa.fx25_block(216, c) for c in (16, 32, 64)], [255, 255, None])
        self.assertIsNone(fa.fx25_block(220, 32))
        self.assertIsNone(fa.fx25_block(272, 16))                                          # PacLen 256
        self.assertIsNone(fa.fx25_block(RR, 8))

    def test_extra_seconds_1200(self):
        """ the table of DIREWOLF>KOORDINATION-129 (1200 Bd): fec on air - plain """
        def total(n, check):
            return round((n + 4) * 1.03 * 8 / 1200 + fa.extra_s(n, 1200, ('fx25', check)), 2)
        self.assertEqual([total(RR, c) for c in (16, 32, 64)], [0.37, 0.48, 0.91])
        self.assertEqual([total(80, c) for c in (16, 32, 64)], [1.01, 1.12, 1.33])
        self.assertEqual([total(144, c) for c in (16, 32, 64)], [1.75, 1.75, 1.75])
        self.assertEqual(round(fa.factor(RR, 1200, fa.FX25_64), 1), 6.9)

    def test_scales_with_baud(self):
        self.assertAlmostEqual(fa.extra_s(80, 9600, fa.FX25_16), fa.extra_s(80, 1200, fa.FX25_16) / 8)

    def test_no_correction(self):
        for fec in (None, fa.OFF, fa.UNKNOWN, ('fx25', 1), ('il2p', 1), ('fx25',), 'fx25', 16):
            with self.subTest(fec=fec):
                self.assertEqual(fa.extra_s(80, 1200, fec), 0.0)
                self.assertEqual(fa.factor(80, 1200, fec), 1.0)
        self.assertEqual(fa.extra_s(272, 1200, fa.FX25_16), 0.0, 'too long: sent plain')
        self.assertEqual(fa.extra_s(80, 'x', fa.FX25_16), fa.extra_s(80, 1200, fa.FX25_16))
        self.assertGreater(fa.extra_s(80, 0, fa.FX25_16), 0.0)


class TestMode(unittest.TestCase):
    def test_mode(self):
        cases = [({'fx25tx': 16, 'il2ptx': -1, 'source': 'gen'}, fa.FX25_16),
                 ({'fx25tx': 64, 'il2ptx': -1, 'source': 'conf'}, fa.FX25_64),
                 ({'fx25tx': 0, 'il2ptx': -1, 'source': 'gen'}, fa.OFF),
                 ({'fx25tx': None, 'il2ptx': None, 'source': 'gen'}, fa.OFF),
                 ({'fx25tx': 1, 'il2ptx': -1, 'source': 'conf'}, fa.UNKNOWN),
                 ({'fx25tx': 111, 'il2ptx': -1, 'source': 'conf'}, fa.UNKNOWN),
                 ({'fx25tx': 0, 'il2ptx': 0, 'source': 'conf'}, fa.UNKNOWN),
                 ({'fx25tx': 16, 'il2ptx': 1, 'source': 'conf'}, fa.UNKNOWN),
                 ({'fx25tx': True, 'il2ptx': -1, 'source': 'gen'}, fa.UNKNOWN),
                 ({'fx25tx': 16, 'il2ptx': -1, 'source': None}, None),
                 (None, None)]
        for own, want in cases:
            with self.subTest(own=own):
                self.assertEqual(fa.mode(own), want)


class TestPortFec(unittest.TestCase):
    PORT = {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 1}

    def test_gen(self):
        ext = [dict(name='dw1', conf_mode='popt', gen={'fx25tx': 32, 'il2ptx': -1})]
        self.assertEqual(fa.port_fec(self.PORT, ext, lambda p: None), fa.FX25_32)

    def test_own_conf_per_channel_and_args(self):
        conf = 'CHANNEL 0\nFX25TX 64\nCHANNEL 1\nFX25TX 16\n'
        read = []

        def reader(path):
            read.append(path)
            return conf
        ext = [dict(name='dw1', conf_mode='own', conf='/x/dw.conf')]
        self.assertEqual(fa.port_fec(self.PORT, ext, reader), fa.FX25_16)
        self.assertEqual(read, ['/x/dw.conf'])
        ext[0]['extra_args'] = ['-X', '1']
        self.assertEqual(fa.port_fec(self.PORT, ext, reader), fa.UNKNOWN, '-X wins over the conf')

    def test_unknown_instance_unreadable_conf(self):
        self.assertIsNone(fa.port_fec(self.PORT, [], lambda p: ''))
        self.assertIsNone(fa.port_fec({'parm_ext_instance': ''}, [dict(name='')], lambda p: ''))
        self.assertIsNone(fa.port_fec(self.PORT, [dict(name='dw1', conf='/x')], lambda p: None))
        self.assertIsNone(fa.port_fec(None, None, lambda p: None))


if __name__ == '__main__':
    unittest.main()
