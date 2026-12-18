"""
Codec tests. Vectors are real frames captured from TheNetNode 1.79 (TEST01/TEST02)
in data/logs/netrom_traffic2612xx.log.
"""
import unittest

from ax25.ax25_netrom import codec

RIF_TEST01 = bytes.fromhex('ffa88aa6a86062600100010700544553543100')
RIF_TEST02 = bytes.fromhex('ffa88aa6a86064e002001e08005432202020200701c0a801a91800')
CONREQ_TEST01 = bytes.fromhex('a88aa6a86062609a8862a88aa6611e00040000010a9a8870a88aa660'
                              'a88aa6a8606260a88aa6a860626000')
INFO_TEST01 = bytes.fromhex('a88aa6a86062609a8862a88aa6611e00010100050d')
L3RTT_TEXT = b'L3RTT:   21656700          0          0 1040165614661112 TEST1  LEVEL3_V2.1 TNN179 $N\r'


class TestCalls(unittest.TestCase):
    def test_roundtrip(self):
        for call in ('TEST01', 'MD1TES', 'DL1ABC-15', 'AB1C-7'):
            raw = codec.encode_ax25call(call)
            self.assertEqual(codec.decode_ax25call(raw)[0], call)

    def test_eoa(self):
        self.assertEqual(codec.encode_ax25call('L3RTT', eoa=True)[6], 0x61)
        self.assertEqual(codec.encode_ax25call('TEST01')[6], 0x60)


class TestRealFrames(unittest.TestCase):
    def test_rif_test01(self):
        rips = codec.decode_RIF(RIF_TEST01)
        self.assertEqual(len(rips), 1)
        rip = rips[0]['rif_data']
        self.assertEqual((rip['call'], rip['hop_count'], rip['transport_time'], rip['alias']),
                         ('TEST01', 1, 1, 'TEST1'))

    def test_rif_test02_ip(self):
        rip = codec.decode_RIF(RIF_TEST02)[0]['rif_data']
        self.assertEqual(rip['call'], 'TEST02')
        self.assertEqual(rip['hop_count'], 2)
        self.assertEqual(rip['transport_time'], 30)
        self.assertEqual(rip['alias'].strip(), 'T2')
        self.assertEqual(rip['ip'], '192.168.1.169/24')

    def test_rif_encode_like_tnn(self):
        self.assertEqual(codec.encode_RIF([dict(call='TEST01', hop_count=1, transport_time=1, alias='TEST1')]),
                         RIF_TEST01)

    def test_conreq_tnn(self):
        dec = codec.decode_l3(CONREQ_TEST01)
        self.assertEqual(dec['call_from'], 'TEST01')
        self.assertEqual(dec['call_to'], 'MD1TES')
        self.assertEqual(dec['time_to_live'], 30)
        self.assertEqual(dec['dec_opt']['Opcode-Value'], codec.OP_CONNECT_REQUEST)
        self.assertEqual(dec['window_size'], 10)
        self.assertEqual(dec['user_call'], 'MD8TES')
        self.assertEqual(dec['origin_node'], 'TEST01')
        self.assertEqual(dec['uplink_node'], 'TEST01')
        # our encoder produces the identical frame
        frame = codec.encode_connect_request('TEST01', 'MD1TES', 30, 0, 4, 10, 'MD8TES', 'TEST01', uplink='TEST01')
        self.assertEqual(frame, CONREQ_TEST01)

    def test_info(self):
        dec = codec.decode_l3(INFO_TEST01)
        self.assertEqual(dec['information'], b'\r')
        self.assertEqual((dec['cir_index'], dec['cir_ID'], dec['tx_seq'], dec['rx_seq']), (0, 1, 1, 0))
        frame = codec.encode_info('TEST01', 'MD1TES', 30, 0, 1, 1, 0, b'\r')
        self.assertEqual(frame, INFO_TEST01)

    def test_l3rtt_text(self):
        res = codec.parse_l3rtt_text(L3RTT_TEXT)
        self.assertEqual(res['tic10'], 21656700)
        self.assertEqual(res['ident'], 1040165614661112)
        self.assertEqual(res['alias'], 'TEST1')
        self.assertEqual(res['version'], 'LEVEL3_V2.1')
        self.assertEqual(res['soft'], 'TNN179')
        self.assertTrue(res['inp'])

    def test_l3rtt_encode(self):
        frame = codec.encode_l3rtt('MD1TES', 21656700, 0, 0, 1040165614661112, 'POPTNO', 'POPT127')
        self.assertEqual(len(frame), 256)
        self.assertEqual(frame[13], 0x61)               # EOA on L3RTT
        self.assertEqual(frame[14], 2)                  # TTL 2
        self.assertEqual(frame[15:20], b'\x00\x00\x00\x00\x05')
        text = frame[20:].rstrip(b' ')
        self.assertTrue(text.endswith(b' $N\r'))
        res = codec.parse_l3rtt_text(text)
        self.assertEqual((res['tic10'], res['ident'], res['alias']), (21656700, 1040165614661112, 'POPTNO'))
        # same field layout as TNN
        self.assertTrue(text.startswith(L3RTT_TEXT[:6 + 33] + b' 1040165614661112 POPTNO LEVEL3_V2.1 POPT127'))

class TestNodes(unittest.TestCase):
    def test_nodes_roundtrip(self):
        entries = [dict(dest_call='TEST02', dest_alias='TEST2', best_neighbor_call='TEST01', quality=200),
                   dict(dest_call='MD2222', dest_alias='', best_neighbor_call='TEST01', quality=150)]
        payload = codec.encode_nodes_broadcast('POPTNO', entries)
        dec = codec.decode_nodes_broadcast(payload, 'MD1TES')
        self.assertEqual(dec['node_id'], 'POPTNO')
        self.assertEqual(dec['node_nb_list']['TEST02']['qual'], 200)
        self.assertEqual(dec['node_nb_list']['MD2222']['best_neighbor_call'], 'TEST01')

    def test_broad_header(self):
        head = codec.encode_broad_header('MD1TES')
        self.assertEqual(head[7:14], codec.encode_ax25call('L3RTT', eoa=True))
        self.assertTrue(head.endswith(b'\x00\x00\x00\x00\x05BROAD'))

    def test_split_info(self):
        parts = codec.split_info(b'x' * 500)
        self.assertEqual([len(p) for p, _ in parts], [236, 236, 28])
        self.assertEqual([m for _, m in parts], [True, True, False])


if __name__ == '__main__':
    unittest.main()
