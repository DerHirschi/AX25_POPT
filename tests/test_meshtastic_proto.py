""" Own Meshtastic client API code (MS1): protobuf wire format, stream frames, ToRadio/FromRadio subset.
The expected bytes are built by hand from the field numbers (see the module docstring), not by the encoder. """
import random
import unittest

from ax25.ax25_ports.mesh import meshtastic_proto as mt
from ax25.ax25_ports.mesh import protowire as pw
from ax25.ax25_ports.mesh.link import normalize_packet

MP = bytes.fromhex(
    '0dcdab0000'                        # 1 from fixed32 0x0000abcd
    '15ffffffff'                        # 2 to fixed32 broadcast
    '2209' '088002' '1204f5114142'       # 4 decoded: portnum 256, payload f5 11 'AB'
    '3504030201'                        # 6 id 0x01020304
    '450000d040'                        # 8 rx_snr 6.5
    '4802'                              # 9 hop_limit 2
    '60a6ffffffffffffffff01'            # 12 rx_rssi -90
    '7803')                             # 15 hop_start 3
FROM_PACKET = bytes.fromhex('0807' '122e') + MP


class TestWire(unittest.TestCase):
    def test_varint(self):
        for value, raw in ((0, '00'), (1, '01'), (127, '7f'), (128, '8001'), (300, 'ac02'),
                           (0xFFFFFFFF, 'ffffffff0f'), (-1, 'ffffffffffffffffff01')):
            self.assertEqual(pw.varint(value).hex(), raw)
            got, pos = pw.read_varint(bytes.fromhex(raw), 0)
            self.assertEqual((pw.as_int32(got) if value < 0 else got, pos), (value, len(raw) // 2))

    def test_malformed_raises_proto_error(self):
        for raw in ('80', '0a05414243', '0d0102', 'ffffffffffffffffffff01', '0b', '00', '09010203'):
            with self.assertRaises(pw.ProtoError, msg=raw):
                list(pw.fields(bytes.fromhex(raw)))

    def test_unknown_fields_skipped(self):
        raw = bytes.fromhex('08011102030405060708091a0141' '2d01020304' '1003')
        self.assertEqual([(f, w) for f, w, _v in pw.fields(raw)], [(1, 0), (2, 1), (3, 2), (5, 5), (2, 0)])

    def test_random_bytes_never_crash(self):
        rnd = random.Random(4711)
        for _ in range(3000):
            data = bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 60)))
            try:
                mt.parse_from_radio(data)
            except pw.ProtoError:
                pass


class TestFrames(unittest.TestCase):
    def test_frame(self):
        self.assertEqual(mt.frame(b'\x18\x01').hex(), '94c300021801')
        self.assertEqual(mt.frame(b'x' * 300)[:4].hex(), '94c3012c')
        with self.assertRaises(mt.FrameError):
            mt.frame(b'x' * 513)

    def test_deframer_split_debug_and_resync(self):
        deframer = mt.Deframer()
        stream = b'boot log\r\n' + mt.frame(b'\x38\x2a') + b'\x94x' + b'\x94\xc3\xff\xff' + mt.frame(FROM_PACKET)
        out = []
        for byte in stream:                      # worst case: one byte per read
            out += deframer.feed(bytes((byte,)))
        self.assertEqual(out, [b'\x38\x2a', FROM_PACKET])
        self.assertIn(b'boot log', deframer.take_debug())
        self.assertEqual(deframer.take_debug(), b'')
        self.assertEqual(deframer.stats['resync'], 1)

    def test_debug_output_bounded(self):
        deframer = mt.Deframer()
        deframer.feed(b'a' * (mt.DEBUG_MAX * 3))
        self.assertEqual(len(deframer.take_debug()), mt.DEBUG_MAX)


class TestToRadio(unittest.TestCase):
    def test_simple_messages(self):
        self.assertEqual(mt.to_want_config(0x1234).hex(), '18b424')
        self.assertEqual(mt.to_heartbeat().hex(), '3a00')
        self.assertEqual(mt.to_heartbeat(5).hex(), '3a020805')
        self.assertEqual(mt.to_disconnect().hex(), '2001')

    def test_packet(self):
        raw = mt.to_packet(b'AB', 256, '!0000abcd', 0, 3, False, 0x01020304)
        self.assertEqual(raw.hex(), '0a15' '15cdab0000' '2207' '088002' '12024142' '3504030201' '4803')
        raw = mt.to_packet(b'', 1, '^all', 2, 0, True, 1)
        self.assertEqual(raw.hex(), '0a14' '15ffffffff' '1802' '2204' '0801' '1200' '3501000000' '5001')

    def test_limits(self):
        mt.to_packet(b'x' * mt.DATA_PAYLOAD_LEN, 256, '^all', 0, 3, False, 1)
        with self.assertRaises(mt.FrameError):
            mt.to_packet(b'x' * (mt.DATA_PAYLOAD_LEN + 1), 256, '^all', 0, 3, False, 1)
        for bad in ('MD1ABC', '!123', '', None):
            with self.assertRaises(ValueError):
                mt.to_packet(b'x', 256, bad, 0, 3, False, 1)


class TestFromRadio(unittest.TestCase):
    def test_packet(self):
        kind, packet = mt.parse_from_radio(FROM_PACKET)
        self.assertEqual(kind, 'packet')
        self.assertEqual(packet, {'from': 0xabcd, 'fromId': '!0000abcd', 'to': 0xFFFFFFFF, 'toId': '^all',
                                  'decoded': {'portnum': 256, 'payload': b'\xf5\x11AB'}, 'id': 0x01020304,
                                  'rxSnr': 6.5, 'hopLimit': 2, 'rxRssi': -90, 'hopStart': 3, 'channel': 0})
        pkt = normalize_packet(packet)              # same path as the library's packets (MS2)
        self.assertEqual((pkt.from_id, pkt.broadcast, pkt.hops, pkt.portnum), ('!0000abcd', True, 1, 256))

    def test_encrypted_packet_has_no_decoded(self):
        raw = bytes.fromhex('0d01000000' '1502000000' '2a03010203')
        kind, packet = mt.parse_from_radio(bytes.fromhex('120f') + raw)
        self.assertEqual(kind, 'packet')
        self.assertTrue(packet['encrypted'])
        self.assertNotIn('decoded', packet)
        self.assertIsNone(normalize_packet(packet))

    def test_my_info_node_info_complete_queue_rebooted(self):
        self.assertEqual(mt.parse_from_radio(bytes.fromhex('1a0408cdd702')), ('my_info', {'my_node_num': 0xabcd}))
        user = bytes.fromhex('0a09') + b'!0000abcd' + bytes.fromhex('1206') + b'MD1ABC' + bytes.fromhex('1a02') + b'M1'
        node = bytes.fromhex('08cdd702' '1217') + user + bytes.fromhex('1a020801')       # 3 position: skipped
        kind, info = mt.parse_from_radio(bytes.fromhex('2221') + node)
        self.assertEqual((kind, info), ('node_info', dict(num=0xabcd, id='!0000abcd', long_name='MD1ABC',
                                                          short_name='M1')))
        self.assertEqual(mt.parse_from_radio(bytes.fromhex('382a')), ('config_complete_id', 42))
        self.assertEqual(mt.parse_from_radio(bytes.fromhex('4001')), ('rebooted', True))
        self.assertEqual(mt.parse_from_radio(bytes.fromhex('5a060800100f1810')),
                         ('queue_status', dict(res=0, free=15, maxlen=16, mesh_packet_id=0)))
        self.assertEqual(mt.parse_from_radio(bytes.fromhex('2a020801')), ('other', ''))      # 5 config: not used

    def test_roundtrip_own_packet(self):
        raw = mt.to_packet('Grüße'.encode(), 1, '!0000abcd', 1, 3, True, 99)
        (field, _wt, inner), = list(pw.fields(raw))
        packet = mt.parse_mesh_packet(inner)
        self.assertEqual((field, packet['toId'], packet['channel'], packet['decoded']['payload'].decode(),
                          packet['wantAck'], packet['id']), (1, '!0000abcd', 1, 'Grüße', True, 99))


if __name__ == '__main__':
    unittest.main()
