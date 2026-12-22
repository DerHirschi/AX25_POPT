"""DEV-Meshtastic M2: envelope codec, size limits, UTF-8 splitting."""
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.mesh.codec import (
    encode_ax25, classify, ax25_digi_count, max_info_len, split_utf8, MeshCodecError,
    KIND_POPT, KIND_TEXT, KIND_FOREIGN, KIND_POPT_UNKNOWN, TYPE_AX25, MAGIC, HEADER_LEN, MESHTASTIC_MAX_PAYLOAD,
)


def ui_frame(info: bytes, digis=(), frm='MD1ABC', to='BEACON') -> bytes:
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(digis)))
    frame.ctl_byte.UIcByte()
    frame.pid_byte.text()
    frame.payload = info
    frame.encode_ax25frame()
    return bytes(frame.data_bytes)


DIGIS8 = ['MD1DA', 'MD2DB', 'MD3DC', 'MD4DD', 'MD5DE', 'MD6DF', 'MD7DG', 'MD8DH']


class TestEnvelope(unittest.TestCase):
    def test_roundtrip(self):
        raw = ui_frame(b'Hallo Mesh')
        payload = encode_ax25(raw)
        self.assertEqual(payload[:HEADER_LEN], bytes((MAGIC, 0x11)))
        self.assertEqual(classify(payload), (KIND_POPT, TYPE_AX25, raw))
        frame = AX25Frame()
        frame.decode_ax25frame(classify(payload)[2])
        self.assertEqual(frame.payload, b'Hallo Mesh')

    def test_phone_chat_is_text(self):
        for text in ('hallo', 'Grüße 73 ✓', 'õ starts like magic in latin-1'):
            self.assertEqual(classify(text.encode('utf-8'))[0], KIND_TEXT)

    def test_foreign_and_garbage(self):
        self.assertEqual(classify(b'\xff\xfe\x00binary')[0], KIND_FOREIGN)
        self.assertEqual(classify(b'')[0], KIND_FOREIGN)
        self.assertEqual(classify(bytes((MAGIC, 0x11)) + b'short')[0], KIND_FOREIGN)
        self.assertEqual(classify(bytes((MAGIC,)))[0], KIND_FOREIGN)

    def test_newer_version_or_type_ignored(self):
        raw = ui_frame(b'x')
        self.assertEqual(classify(bytes((MAGIC, 0x21)) + raw)[0], KIND_POPT_UNKNOWN)
        self.assertEqual(classify(bytes((MAGIC, 0x12)) + raw)[0], KIND_POPT_UNKNOWN)

    def test_size_limits(self):
        info_max = max_info_len(0)
        raw = ui_frame(b'a' * info_max)
        self.assertEqual(len(encode_ax25(raw)), MESHTASTIC_MAX_PAYLOAD)
        with self.assertRaises(MeshCodecError):
            encode_ax25(ui_frame(b'a' * (info_max + 1)))
        with self.assertRaises(MeshCodecError):
            encode_ax25(b'\x00' * 10)

    def test_eight_digis(self):
        info_max = max_info_len(8)
        self.assertEqual(info_max, MESHTASTIC_MAX_PAYLOAD - 2 - 70 - 2)
        raw = ui_frame(b'b' * info_max, digis=DIGIS8)
        self.assertEqual(ax25_digi_count(raw), 8)
        self.assertEqual(len(encode_ax25(raw)), MESHTASTIC_MAX_PAYLOAD)
        with self.assertRaises(MeshCodecError):
            encode_ax25(ui_frame(b'b' * (info_max + 1), digis=DIGIS8))

    def test_digi_count(self):
        self.assertEqual(ax25_digi_count(ui_frame(b'x')), 0)
        self.assertEqual(ax25_digi_count(ui_frame(b'x', digis=['MD1DA', 'MD2DB'])), 2)
        self.assertEqual(ax25_digi_count(b'\x00' * 5), -1)
        self.assertEqual(ax25_digi_count(b'\x01' + b'\x00' * 20), -1)

    def test_max_info_len_clamped(self):
        self.assertEqual(max_info_len(-1), max_info_len(0))
        self.assertEqual(max_info_len(20), max_info_len(8))
        self.assertEqual(max_info_len(0, max_payload=10), 0)


class TestSplitUtf8(unittest.TestCase):
    def test_short(self):
        self.assertEqual(split_utf8('hallo', 200), [b'hallo'])
        self.assertEqual(split_utf8('', 200), [])

    def test_never_splits_characters(self):
        text = 'ä' * 150 + '€' * 50
        chunks = split_utf8(text, 200)
        self.assertTrue(all(len(c) <= 200 for c in chunks))
        self.assertEqual(''.join(c.decode('utf-8') for c in chunks), text)

    def test_prefers_space(self):
        chunks = split_utf8('aaaa bbbb cccc', 10)
        self.assertEqual(chunks, [b'aaaa bbbb', b'cccc'])

    def test_long_word(self):
        chunks = split_utf8('x' * 25, 10)
        self.assertEqual(chunks, [b'x' * 10, b'x' * 10, b'x' * 5])

    def test_minimum(self):
        with self.assertRaises(ValueError):
            split_utf8('abc', 3)

    def test_split_prefers_line_end(self):
        chunks = split_utf8('erste Zeile hier\nzweite Zeile', 24)
        self.assertEqual(chunks, [b'erste Zeile hier', b'zweite Zeile'])


if __name__ == '__main__':
    unittest.main()
