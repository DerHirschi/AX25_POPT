"""Defence against broken routing reports (e.g. a TNN built as 32-bit code for 64 bit), fed in as raw L3
payloads with tests/l3_replay.py: accepted, dropped with a reason, or limited."""
import unittest

from tests.l3_replay import Replay, nodes_ui, rif, rip


class TestInpReports(unittest.TestCase):
    def setUp(self):
        self.rp = Replay(peers=[('MD2NBR', 'I')])

    def one(self, data):
        return self.rp.feed('MD2NBR', rif(data), 'i').rows[0]

    def test_good(self):
        row = self.one(rip('MD4AAA', 2, 300, 'GOOD'))
        self.assertEqual((row['result'], row['route'], row['node_alias']), ('accepted', (300, 3), 'GOOD'))

    def test_transport_time_overflow(self):
        for value in (60000, 65535):
            row = self.one(rip('MD4BBB', 2, 0, raw_ttime=value))
            self.assertEqual(row['result'], 'dropped')
            self.assertIn('unreachable', row['reason'])

    def test_hops_out_of_range(self):
        row = self.one(rip('MD4DDD', 0, 300, raw_hops=255))
        self.assertEqual(row['result'], 'dropped')
        self.assertIn('l3_max_lt', row['reason'])
        self.assertEqual(self.one(rip('MD4DD2', 0, 300, raw_hops=29))['route'], (300, 30))  # = l3_max_lt

    def test_alias_with_control_characters(self):
        row = self.one(rip('MD4EEE', 2, 300, raw_alias=b'A\x01B\x7fC\xff'))
        self.assertEqual(row['node_alias'], 'ABC')                  # control chars and DEL left out
        row = self.one(rip('MD4EE2', 2, 300, raw_alias=b'ABCDEFGHIJ'))
        self.assertEqual(row['node_alias'], 'ABCDEF')               # cut to 6

    def test_own_call(self):
        row = self.one(rip('MD1NOD', 1, 100, 'ME'))
        self.assertEqual((row['result'], row['reason']), ('dropped', 'own call'))
        self.assertNotIn('MD1NOD', self.rp.e.db.nodes)

    def test_neighbour_reports_itself(self):
        row = self.one(rip('MD2NBR', 5, 900, 'NBR'))
        self.assertEqual((row['result'], row['route']), ('limited', (1, 1)))

    def test_invalid_call(self):
        res = self.rp.feed('MD2NBR', rif(b'\x00' * 7 + bytes([2, 0, 100, 0])), 'i')
        self.assertTrue(all(r['result'] == 'dropped' for r in res.rows))
        self.assertEqual(self.rp.e.db.nodes, {})

    def test_option_length_error(self):
        bad = rip('MD4GGG', 2, 300)[:-1] + bytes([40, 0]) + b'AB'      # option longer than the frame
        row = self.one(bad)
        self.assertEqual(row['node_alias'], '')                    # route kept, nothing from the options


class TestNodesReports(unittest.TestCase):
    def setUp(self):
        self.rp = Replay(peers=[('MD3NRM', 'N')])

    def rows(self, *entries):
        return {r['dest']: r for r in self.rp.feed('MD3NRM', nodes_ui('NRM', *entries), 'ui').rows}

    def test_cases(self):
        rows = self.rows(('MD5AAA', 'GOOD', 'MD9XXX', 200), ('MD5BBB', b'A\x01B\x02C ', 'MD9XXX', 200),
                         ('MD5CCC', 'LOW', 'MD9XXX', 10), ('MD1NOD', 'ME', 'MD9XXX', 200),
                         ('MD5DDD', 'POIS', 'MD1NOD', 200), ('MD5EEE', 'ZERO', 'MD9XXX', 0),
                         ('MD5FFF', '#HID', 'MD9XXX', 200))
        self.assertEqual(rows['MD5AAA']['result'], 'accepted')
        self.assertEqual(rows['MD5BBB']['node_alias'], '')          # alias with control chars not taken
        self.assertEqual(rows['MD5BBB']['route'][0] > 0, True)
        self.assertEqual(rows['MD5CCC']['reason'], 'quality below min_quality')
        self.assertEqual(rows['MD1NOD']['reason'], 'own call')
        self.assertEqual(rows['MD5DDD']['reason'], 'poison reverse (best neighbour is us)')
        self.assertEqual(rows['MD5EEE']['result'], 'dropped')
        self.assertEqual(rows['MD5FFF']['reason'], 'hidden alias')

    def test_quality_byte_limit(self):
        """quality is one byte on the air: > 255 cannot be sent; 255 is the best, nothing overflows"""
        rows = self.rows(('MD5AAA', 'TOP', 'MD9XXX', 255))
        self.assertEqual(rows['MD5AAA']['result'], 'accepted')

    def test_table(self):
        self.rows(('MD5AAA', 'GOOD', 'MD9XXX', 200))
        self.assertIn('MD5AAA', self.rp.table())


class TestL3rttMaxtime(unittest.TestCase):
    """$M of an INP neighbour's L3RTT frame out of range: no limit instead of a negative one"""
    def _maxtime(self, text):
        from ax25.ax25_netrom import codec
        rp = Replay(peers=[('MD2NBR', 'I')])
        peer = rp.peer('MD2NBR')
        info = b'L3RTT: 123 50 50 1 NBR LEVEL3_V2.1 PoPT $N ' + text + b'\r'
        frame = codec.build_l3('MD2NBR', codec.L3RTT_CALL, 3, codec.l4_header(0, 0, 0, 0, codec.OP_INFO) + info)
        with rp.e.db.lock:
            rp.e.l3.rx_frame(peer, frame)
        return peer.maxtime

    def test_range(self):
        self.assertEqual(self._maxtime(b'$M300'), 300)
        self.assertEqual(self._maxtime(b'$M-1'), 0)
        self.assertEqual(self._maxtime(b'$M0'), 0)
        self.assertEqual(self._maxtime(b'$M4294967295'), 0)


if __name__ == '__main__':
    unittest.main()
