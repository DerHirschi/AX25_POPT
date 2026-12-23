"""
MeshCore companion protocol: framing, commands and parsers (pure, no device).

Frames are built after the byte layouts of planung/MESHTASTIC/ANALYSE_MESHCORE.md (appendix A).
Names are invented examples.
"""
import struct
import unittest

from ax25.ax25_ports.mesh import meshcore_proto as mp


def from_device(body: bytes) -> bytes:
    return b'>' + struct.pack('<H', len(body)) + body


def self_info(name: bytes = b'MD1ABC mesh') -> bytes:
    return bytes((mp.RESP_SELF_INFO, 1, 20, 22)) + bytes(32) + bytes(8) + bytes(4) + bytes(8) + bytes(2) + name


def channel_text_v3(text: bytes, channel=1, snr=-22, path_len=2, ts=1_700_000_000) -> bytes:
    return (bytes((mp.RESP_CHANNEL_MSG_V3, snr & 0xFF, 0, 0, channel, path_len, 0)) + struct.pack('<I', ts)
            + text)


def channel_data(payload: bytes, channel=1, data_type=mp.DATA_TYPE_POPT, snr=12) -> bytes:
    return (bytes((mp.RESP_CHANNEL_DATA, snr & 0xFF, 0, 0, channel, 0xFF)) + struct.pack('<H', data_type)
            + bytes((len(payload),)) + payload)


class TestFraming(unittest.TestCase):
    def test_encode(self):
        self.assertEqual(mp.encode_frame(b'\x16\x03'), b'<\x02\x00\x16\x03')
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.encode_frame(b'')
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.encode_frame(bytes(177))
        self.assertEqual(len(mp.encode_frame(bytes(176))), 179)

    def test_reader_split_and_garbage(self):
        reader = mp.FrameReader()
        stream = b'boot log\r\n' + from_device(b'\x00') + from_device(b'\x83') + from_device(b'\x0a')
        frames = []
        for i in range(len(stream)):            # one byte at a time
            frames += reader.feed(stream[i:i + 1])
        self.assertEqual(frames, [b'\x00', b'\x83', b'\x0a'])
        self.assertEqual(reader.garbage, len(b'boot log\r\n'))

    def test_reader_resyncs_after_bad_length(self):
        reader = mp.FrameReader()
        frames = reader.feed(b'>\xff\xff' + from_device(b'\x01\x02'))
        self.assertEqual(frames, [b'\x01\x02'])
        self.assertEqual(reader.feed(b'>\x00\x00' + from_device(b'\x00')), [b'\x00'])
        self.assertGreater(reader.garbage, 0)

    def test_reader_bounded(self):
        reader = mp.FrameReader()
        for _ in range(100):
            reader.feed(b'x' * 1000)
        self.assertEqual(len(reader._buf), 0)
        reader.feed(b'>\x10\x00abc')            # incomplete frame waits
        self.assertEqual(reader.feed(b'd' * 13), [b'abc' + b'd' * 13])

    def test_is_push(self):
        self.assertTrue(mp.is_push(b'\x83'))
        self.assertTrue(mp.is_push(b'\x88\x01\x02'))
        self.assertFalse(mp.is_push(b'\x00'))
        self.assertFalse(mp.is_push(b''))


class TestCommands(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(mp.cmd_device_query(), b'\x16\x03')
        self.assertEqual(mp.cmd_sync_next(), b'\x0a')
        start = mp.cmd_app_start()
        self.assertEqual(start[:8], b'\x01' + bytes(7))
        self.assertEqual(start[8:], b'PoPT')

    def test_channel_text(self):
        body = mp.cmd_send_channel_text(2, 'Hallo ä', 0x01020304)
        self.assertEqual(body[:7], b'\x03\x00\x02\x04\x03\x02\x01')
        self.assertEqual(body[7:].decode('utf-8'), 'Hallo ä')
        self.assertEqual(len(mp.cmd_send_channel_text(0, 'x' * 169, 0)), mp.MAX_FRAME)
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.cmd_send_channel_text(0, 'x' * 170, 0)

    def test_channel_data(self):
        body = mp.cmd_send_channel_data(1, b'\xf5\x11abc')
        self.assertEqual(body[:5], b'\x3e\x01\xff\x50\xff')
        self.assertEqual(body[5:], b'\xf5\x11abc')
        self.assertEqual(len(mp.encode_frame(mp.cmd_send_channel_data(0, bytes(165)))), 3 + 170)
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.cmd_send_channel_data(0, bytes(166))
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.cmd_send_channel_data(0, b'x', data_type=0)


class TestResponses(unittest.TestCase):
    def test_result_of(self):
        self.assertEqual(mp.result_of(b'\x00'), (True, ''))
        self.assertEqual(mp.result_of(b'\x06\x00\x01\x02\x03\x00\x00\x00\x00'), (True, ''))
        self.assertEqual(mp.result_of(b'\x01\x02'), (False, 'not_found'))
        self.assertEqual(mp.result_of(b'\x01\x03'), (False, 'table_full'))
        self.assertEqual(mp.result_of(b'\x01'), (False, 'error'))
        self.assertEqual(mp.result_of(b'\x0f'), (False, 'disabled'))
        self.assertEqual(mp.result_of(b'\x05'), (False, 'unexpected_0x05'))
        self.assertEqual(mp.result_of(b''), (False, 'empty'))

    def test_device_info(self):
        body = bytes((0x0D, 14, 50, 8)) + bytes(4) + b'2026-01-01'.ljust(12, b'\0') + b'Board'.ljust(40, b'\0') \
            + b'v1.19.0'.ljust(20, b'\0') + b'\x00\x00'
        self.assertEqual(mp.parse_device_info(body), dict(fw_ver=14, max_channels=8, version='v1.19.0'))
        self.assertEqual(mp.parse_device_info(b'\x0d\x03\x10\x01'), dict(fw_ver=3, max_channels=1, version=''))
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.parse_device_info(b'\x0d\x03')

    def test_self_info_keeps_only_the_name(self):
        info = mp.parse_self_info(self_info())
        self.assertEqual(info, dict(name='MD1ABC mesh'))
        self.assertEqual(mp.parse_self_info(self_info(b'')), dict(name=''))
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.parse_self_info(b'\x05' + bytes(20))

    def test_channel_text_v3(self):
        msg = mp.parse_message(channel_text_v3('MD2XYZ: Hallo Welt ä'.encode('utf-8')))
        self.assertEqual(msg['kind'], 'channel_text')
        self.assertEqual((msg['channel'], msg['sender'], msg['text']), (1, 'MD2XYZ', 'Hallo Welt ä'))
        self.assertEqual(msg['snr'], -5.5)
        self.assertEqual(msg['timestamp'], 1_700_000_000)
        self.assertEqual(mp.hops_of(msg['path_len']), 2)

    def test_channel_text_v1_and_no_sender(self):
        body = bytes((mp.RESP_CHANNEL_MSG, 3, 0xFF, 0)) + struct.pack('<I', 5) + b'no prefix here'
        msg = mp.parse_message(body)
        self.assertEqual((msg['channel'], msg['sender'], msg['text'], msg['snr']), (3, '', 'no prefix here', None))
        self.assertEqual(mp.hops_of(msg['path_len']), -1)

    def test_cut_utf8_does_not_raise(self):
        text = 'MD3AAA: ä'.encode('utf-8')[:-1]
        self.assertEqual(mp.parse_message(channel_text_v3(text))['text'], '')

    def test_umlaut_cut_by_the_firmware_is_dropped(self):
        """ Fehlerjagd R42 F2: a text cut inside an umlaut or emoji ends without a replacement character. """
        for full in ('MD2XYZ: Grüße', 'MD2XYZ: Gruß 😀', 'MD2XYZ: €'):
            data = full.encode('utf-8')
            for cut in range(len('MD2XYZ: ') + 1, len(data) + 1):
                text = mp.parse_message(channel_text_v3(data[:cut]))['text']
                self.assertNotIn('\ufffd', text, (full, cut))
                self.assertTrue(full[len('MD2XYZ: '):].startswith(text), (full, cut, text))

    def test_bad_bytes_inside_the_text_stay_visible(self):
        text = mp.parse_message(channel_text_v3(b'MD2XYZ: a\xffb\xc3'))['text']
        self.assertEqual(text, 'a\ufffdb')

    def test_trim_utf8_tail(self):
        self.assertEqual(mp.trim_utf8_tail(b''), b'')
        self.assertEqual(mp.trim_utf8_tail(b'abc'), b'abc')
        self.assertEqual(mp.trim_utf8_tail('aä'.encode()), 'aä'.encode())
        self.assertEqual(mp.trim_utf8_tail('a😀'.encode()[:-1]), b'a')
        self.assertEqual(mp.trim_utf8_tail('a😀'.encode()[:-3]), b'a')
        self.assertEqual(mp.trim_utf8_tail(b'\x80\x80\x80\x80'), b'\x80\x80\x80\x80')

    def test_channel_data(self):
        msg = mp.parse_message(channel_data(b'\xf5\x11payload', channel=2))
        self.assertEqual(msg, dict(kind='channel_data', channel=2, path_len=0xFF, snr=3.0,
                                   data_type=mp.DATA_TYPE_POPT, payload=b'\xf5\x11payload'))
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.parse_message(channel_data(b'abc')[:-1])

    def test_direct_and_unknown(self):
        self.assertEqual(mp.parse_message(b'\x10' + bytes(20)), dict(kind='direct_text'))
        self.assertEqual(mp.parse_message(b'\x07' + bytes(20)), dict(kind='direct_text'))
        self.assertIsNone(mp.parse_message(b'\x0a'))
        self.assertIsNone(mp.parse_message(b''))
        with self.assertRaises(mp.MeshCoreProtoError):
            mp.parse_message(b'\x11\x00\x00')

    def test_split_sender(self):
        self.assertEqual(mp.split_sender('A: b: c'), ('A', 'b: c'))
        self.assertEqual(mp.split_sender(': x'), ('', ': x'))
        self.assertEqual(mp.split_sender('x' * 40 + ': y'), ('', 'x' * 40 + ': y'))

    def test_text_budget(self):
        self.assertEqual(mp.text_budget('MD1ABC'), 160 - 8)
        self.assertEqual(mp.text_budget('x' * 200), 16)


if __name__ == '__main__':
    unittest.main()
