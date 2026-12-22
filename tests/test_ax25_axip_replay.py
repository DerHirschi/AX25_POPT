"""
AXIP replay (KOORDINATION R39 (3)): raw AXIP datagrams through the real receive checks (tests/axip_replay.py),
no port, no GUI. Here made-up frames (calls MD<n>xxx); anonymized live frames come as case files in
tests/data/axip_replay/*.txt (format: tests/axip_replay.load_cases) and are run by TestCaseFiles.
"""
import glob
import os
import unittest

from axip_replay import anonymize, decode_and_classify, load_cases, with_crc, REASONS
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Port_AXIP import AXIP_RX_SIZE, axip_unwrap

CASE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'axip_replay')


def _ui(src='MD1AAA', dst='MD2BBB', via=None, text=b'replay'):
    frame = AX25Frame(dict(from_call_str=src, to_call_str=dst, via_calls=list(via or [])))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.payload = text
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


def _sabm(src='MD1AAA', dst='MD2BBB'):
    frame = AX25Frame(dict(from_call_str=src, to_call_str=dst))
    frame.ctl_byte.SABMcByte()
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


class TestClassify(unittest.TestCase):
    def test_ui_accepted(self):
        v = decode_and_classify(with_crc(_ui(via=['MD3CCC'])))
        self.assertTrue(v.accepted, v)
        s = v.summary()
        self.assertEqual((s['from_call'], s['to_call'], s['via'], s['ctl']), ('MD1AAA', 'MD2BBB', ['MD3CCC'], 'UI'))
        self.assertEqual(s['info_len'], 6)

    def test_sabm_accepted(self):
        v = decode_and_classify(with_crc(_sabm()))
        self.assertTrue(v.accepted, v)
        self.assertEqual(v.summary()['ctl'], 'SABM')

    def test_crc_error(self):
        data = bytearray(with_crc(_ui()))
        data[-1] ^= 0x01
        self.assertEqual(decode_and_classify(bytes(data)).reason, 'crc_error')

    def test_short_and_empty(self):
        for data in (b'', b'\x00', b'\x00\x00'):
            self.assertEqual(decode_and_classify(data).reason, 'short')

    def test_oversize(self):
        self.assertEqual(decode_and_classify(b'\x00' * AXIP_RX_SIZE).reason, 'oversize')

    def test_decode_error_with_valid_crc(self):
        """ a correct CRC over something that is no AX.25 frame: the decoder's reason """
        v = decode_and_classify(with_crc(b'\x01\x02\x03'))
        self.assertEqual(v.reason, 'decode_error')
        self.assertTrue(v.detail)

    def test_never_raises_on_noise(self):
        import random
        rnd = random.Random(7)
        for _ in range(500):
            data = with_crc(bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 60))))
            v = decode_and_classify(data)
            self.assertIn(v.reason, ('',) + REASONS)

    def test_same_check_as_the_port(self):
        """ the helper and AXIP._rx_datagram share axip_unwrap: one place for size/CRC """
        frame = _ui()
        self.assertEqual(axip_unwrap(with_crc(frame)), (frame, ''))


class TestAnonymize(unittest.TestCase):
    def test_calls_mapped_crc_valid_info_scrubbed(self):
        real = with_crc(_ui('MD9REA-3', 'MD8DST', via=['MD7VIA-1'], text=b'secret text'))
        out = anonymize(real, {'MD9REA-3': 'MD1AAA-3', 'MD8DST': 'MD2BBB', 'MD7VIA-1': 'MD3CCC-1'})
        v = decode_and_classify(out)
        self.assertTrue(v.accepted, v)
        self.assertEqual((v.summary()['from_call'], v.summary()['via']), ('MD1AAA-3', ['MD3CCC-1']))
        self.assertNotIn(b'secret', out)
        self.assertEqual(len(out), len(real))

    def test_broken_crc_stays_broken(self):
        data = bytearray(with_crc(_ui('MD9REA', 'MD8DST')))
        data[-2] ^= 0xFF
        out = anonymize(bytes(data), {'MD9REA': 'MD1AAA', 'MD8DST': 'MD2BBB'})
        self.assertEqual(decode_and_classify(out).reason, 'crc_error')

    def test_unknown_call_refused(self):
        with self.assertRaises(ValueError):
            anonymize(with_crc(_ui('MD9REA', 'MD8DST')), {'MD9REA': 'MD1AAA'})

    def test_classification_kept(self):
        for frame in (_ui('MD9REA', 'MD8DST'), _sabm('MD9REA', 'MD8DST')):
            before = decode_and_classify(with_crc(frame))
            after = decode_and_classify(anonymize(with_crc(frame), {'MD9REA': 'MD1AAA', 'MD8DST': 'MD2BBB'}))
            self.assertEqual((before.reason, before.summary()['ctl']), (after.reason, after.summary()['ctl']))


class TestCaseFiles(unittest.TestCase):
    """ anonymized live frames: every case file under tests/data/axip_replay/ (none yet: skipped) """

    def test_case_files(self):
        files = sorted(glob.glob(os.path.join(CASE_DIR, '*.txt')))
        if not files:
            self.skipTest('no case files yet (tests/data/axip_replay/*.txt)')
        for path in files:
            for n, (data, expect, comment) in enumerate(load_cases(path), 1):
                with self.subTest(file=os.path.basename(path), case=n, comment=comment):
                    self.assertEqual(decode_and_classify(data).reason, expect)


if __name__ == '__main__':
    unittest.main()
