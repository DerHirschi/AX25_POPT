import unittest

from ax25.ax25_netrom.codec import (
    NetRomDecodingERROR,
    build_info_fragments,
    decode_l3,
    decode_nodes_broadcast,
    encode_connect_ack,
    encode_connect_request,
    encode_info,
    encode_nodes_broadcast,
)


class NetRomCodecTests(unittest.TestCase):
    def test_connect_request_roundtrip(self):
        frame = encode_connect_request('TEST01', 'TEST02', 2, 1, 2, 4, 'TEST01', 'TEST01')
        dec = decode_l3(frame)
        self.assertEqual(dec['dec_opt']['Opcode-Value'], 1)
        self.assertEqual(dec['cir_index'], 1)
        self.assertEqual(dec['cir_ID'], 2)
        self.assertEqual(dec['window_size'], 4)
        self.assertEqual(dec['user_callsign'], 'TEST01@TEST01')

    def test_connect_ack_roundtrip(self):
        frame = encode_connect_ack('TEST02', 'TEST01', 2, 1, 2, 3, 4, 4)
        dec = decode_l3(frame)
        self.assertEqual(dec['dec_opt']['Opcode-Value'], 2)
        self.assertEqual(dec['your_cir_index'], 1)
        self.assertEqual(dec['my_cir_index'], 3)
        self.assertEqual(dec['window_size'], 4)

    def test_info_fragment_roundtrip(self):
        frames = build_info_fragments('AA', 'BB', 2, 1, 2, 0, 0, b'x' * 300)
        self.assertEqual(len(frames), 2)
        d1 = decode_l3(frames[0], defragment=False)
        d2 = decode_l3(frames[1], defragment=False)
        self.assertTrue(d1['dec_opt']['More-Follows'])
        self.assertFalse(d2['dec_opt']['More-Follows'])
        self.assertEqual(len(d1['information']), 236)
        self.assertEqual(len(d2['information']), 64)

    def test_nodes_roundtrip(self):
        payload = encode_nodes_broadcast('NODES', [dict(
            dest_call='TEST02',
            dest_alias='T2',
            best_neighbor_call='TEST01',
            quality=200,
        )])
        dec = decode_nodes_broadcast(payload, 'TEST01')
        self.assertEqual(dec['node_call'], 'TEST01')
        self.assertIn('TEST02', dec['node_nb_list'])
        self.assertEqual(dec['node_nb_list']['TEST02']['qual'], 200)

    def test_invalid_calls_rejected(self):
        frame = bytearray(encode_info('AA', 'BB', 2, 1, 2, 0, 0, b'x'))
        frame[7:14] = b'\xff' * 7
        with self.assertRaises(NetRomDecodingERROR):
            decode_l3(bytes(frame))

    def test_unknown_opcode_rejected(self):
        frame = bytearray(encode_info('AA', 'BB', 2, 1, 2, 0, 0, b'x'))
        frame[19] = 0x08
        with self.assertRaises(NetRomDecodingERROR):
            decode_l3(bytes(frame))


if __name__ == '__main__':
    unittest.main()
