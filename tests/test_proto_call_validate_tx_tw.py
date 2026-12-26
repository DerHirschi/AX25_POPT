"""
CORE-114 part 2 (KOORDINATION, CORE>KOORDINATION-319): Call.validate when sending. Rule from KOORDINATION:
  - encoding: call length 1-6, SSID 0-15 as a whole number, else AX25EncodingERROR and no frame;
  - receiving: an empty call and a 1-character call stay allowed (monitor).
Independent tests of DEV-Testwache: 7 characters, SSID 16 / 99 / -1 refused (no C/H bit overflow, no shifted
frame); CQ, A, MD1ABC-15 and a CB-style call without a digit go out; a digi path with one bad entry refused;
receiving unchanged. skipUnless built (Call.validate with a 'sending' parameter, as proposed by DEV-Core).
Calls made up (MD<n>xxx, CB-style 'ABCDEF').
"""
import inspect
import unittest

from ax25.ax25Error import AX25DecodingERROR, AX25EncodingERROR
from ax25.ax25_l2.ax25dec_enc import AX25Frame, Call

BUILT = 'sending' in inspect.signature(Call.validate).parameters
WHY = 'CORE-114 Call.validate(sending=...) not built yet'


def ui(src='MD1AAA', dst='MD2BBB', vias=()):
    f = AX25Frame(dict(from_call_str=src, to_call_str=dst, via_calls=list(vias)))
    f.ctl_byte.UIcByte()
    f.pid_byte.text()
    f.ctl_byte.cmd = True
    f.payload = b'x'
    return f


def encoded(**kw):
    f = ui(**kw)
    f.encode_ax25frame()
    return bytes(f.data_bytes)


def set_raw(f, which, call, ssid):
    """ a call the string parser would never give (7 characters, SSID out of range): set the fields directly """
    c = getattr(f, which)
    c.call_str, c.call, c.ssid = '', call, ssid


@unittest.skipUnless(BUILT, WHY)
class Refused(unittest.TestCase):
    def refused(self, f):
        f.data_bytes = bytearray()
        with self.assertRaises(AX25EncodingERROR):
            f.encode_ax25frame()

    def test_seven_characters(self):
        for which in ('to_call', 'from_call'):
            with self.subTest(which):
                f = ui()
                set_raw(f, which, 'MD1ABCD', 0)
                self.refused(f)

    def test_ssid_out_of_range(self):
        for ssid in (16, 99, -1):
            for which in ('to_call', 'from_call'):
                with self.subTest(ssid=ssid, which=which):
                    f = ui()
                    set_raw(f, which, 'MD1ABC', ssid)
                    self.refused(f)

    def test_ssid_not_a_whole_number(self):
        for ssid in ('5', 5.0, None):
            with self.subTest(ssid=ssid):
                f = ui()
                set_raw(f, 'to_call', 'MD1ABC', ssid)
                try:
                    f.encode_ax25frame()
                except AX25EncodingERROR:
                    continue
                except Exception as ex:      # noqa: BLE001
                    self.fail(f'SSID {ssid!r}: {type(ex).__name__} instead of AX25EncodingERROR')
                self.fail(f'SSID {ssid!r} went out')

    def test_call_strings_out_of_range(self):
        for src, dst in (('MD1ABC-16', 'MD2BBB'), ('MD1AAA', 'MD2BBB-99'), ('MD1ABCD', 'MD2BBB')):
            with self.subTest(src=src, dst=dst):
                try:
                    f = ui(src, dst)
                except Exception:            # noqa: BLE001  refused already when parsed: fine too
                    continue
                self.refused(f)

    def test_digi_path_with_one_bad_entry(self):
        for bad in ('MD5DIGI', 'MD5DIG-16'):
            with self.subTest(bad=bad):
                try:
                    f = ui(vias=['MD3DIG', bad, 'MD4DIG'])
                except Exception:            # noqa: BLE001
                    continue
                self.refused(f)

    def test_digi_set_raw_bad(self):
        f = ui(vias=['MD3DIG', 'MD4DIG'])
        f.via_calls[1].call_str, f.via_calls[1].call, f.via_calls[1].ssid = '', 'MD4DIG', 99
        self.refused(f)


@unittest.skipUnless(BUILT, WHY)
class GoOut(unittest.TestCase):
    def test_short_and_cb_and_ssid15(self):
        for dst in ('CQ', 'A', 'MD1ABC-15', 'ABCDEF', 'ID'):
            with self.subTest(dst=dst):
                raw = encoded(dst=dst)
                g = AX25Frame()
                g.decode_ax25frame(raw)
                self.assertEqual(g.to_call.call_str, dst)

    def test_ssid15_bits_exact(self):
        raw = encoded(dst='MD1ABC-15')
        self.assertEqual((raw[6] >> 1) & 0x0F, 15)
        self.assertEqual(len(raw), 7 + 7 + 1 + 1 + 1)

    def test_digi_path_ok(self):
        raw = encoded(vias=['MD3DIG', 'MD4DIG-15'])
        g = AX25Frame()
        g.decode_ax25frame(raw)
        self.assertEqual([c.call_str for c in g.via_calls], ['MD3DIG', 'MD4DIG-15'])


class Receive(unittest.TestCase):
    """ runs before and after the build: receiving stays as it is """

    def frame_with_dest(self, six: bytes):
        raw = bytearray(encoded())
        raw[0:6] = bytes(b << 1 for b in six.ljust(6, b' '))
        return bytes(raw)

    def test_empty_and_one_character_dest_decoded(self):
        for six, want in ((b'', ''), (b'A', 'A')):
            with self.subTest(want=want):
                g = AX25Frame()
                g.decode_ax25frame(self.frame_with_dest(six))
                self.assertEqual(g.to_call.call, want)

    def test_bad_character_still_refused(self):
        with self.assertRaises(AX25DecodingERROR):
            AX25Frame().decode_ax25frame(self.frame_with_dest(b'MD1A?C'))


if __name__ == '__main__':
    unittest.main()
