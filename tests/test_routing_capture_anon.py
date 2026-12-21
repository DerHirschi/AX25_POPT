"""NET/ROM L3 against frames of a real TNN node (anonymised AXIP capture, findings B5-B8).

The frames come from tests/routing_capture/axip_anon_l3.json: a small extract of the anonymised capture
(calls replaced with MD.../A... of the same length, no user data). PoPT plays the observed node MD001Q.
B5: INP routes with hops 10 and a small transport time are taken as reported (no hop guess of our own).
B6: hops 30 with transport time 60000 is a withdrawal, never a route.
B7: a destination learned from a neighbour is never reported back to it as reachable (split horizon).
B8: L3 TTL as seen in the capture: forwarded with TTL - 1; TTL 1 and own frames that come back die here."""
import json
import os
import unittest

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.netrom_l3 import CHANGES
from core.routing.constants import HORIZON
from tests.l3_replay import Replay, rif, rip

_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, 'routing_capture', 'axip_anon_l3.json'), encoding='utf-8') as _f:
    CAPTURE = json.load(_f)
FRAMES = {f['index']: (f['src'], bytes.fromhex(f['l3'])) for f in CAPTURE['frames']}
NODE = CAPTURE['node']


def replay(*peers):
    rp = Replay(node=NODE, alias='A001Q', peers=[(call, 'I') for call in peers])
    rp.sent = []
    rp.e.l3._send_i = lambda peer, payload: rp.sent.append((peer.call, bytes(payload))) or True
    return rp


def feed(rp, index):
    src, payload = FRAMES[index]
    return rp.feed(src, payload, kind='i')


def reported_to(rp, call):
    """{dest: (transport time, hops)} of the RIF frames PoPT sent to `call`"""
    out = {}
    for to, payload in rp.sent:
        if to == call and codec.is_rif(payload):
            for item in codec.decode_RIF(payload):
                data = item['rif_data']
                out[data['call']] = (data['transport_time'], data['hop_count'])
    return out


class TestB5HopsTen(unittest.TestCase):
    def test_hops_ten_small_time_taken_as_reported(self):
        rp = replay('MD002F')
        res = feed(rp, 51)
        for dest in ('MD005P', 'MD005P-6', 'MD001W-6'):
            row = res.by_dest(dest)
            self.assertEqual(row['hops'], 10, row)
            self.assertLessEqual(row['reported'], 60)
            self.assertIn(row['result'], ('accepted', 'limited'), row)
            quality, lt = row['route']
            self.assertEqual(lt, 11)                       # one hop more, like TNN
            self.assertGreaterEqual(quality, row['reported'])
            self.assertLess(quality, HORIZON)

    def test_hop_limit_edges(self):
        """hops 29 still a route (lt 30 = l3_max_lt), hops 30 is beyond the limit"""
        rp = replay('MD002F')
        res = rp.feed('MD002F', rif(rip('MD005P', 29, 50), rip('MD001W-6', 30, 50)), kind='i')
        self.assertEqual(res.by_dest('MD005P')['route'][1], 30)
        self.assertEqual(res.by_dest('MD001W-6')['result'], 'dropped')


class TestB6Withdrawal(unittest.TestCase):
    def test_hops_30_time_60000_removes_the_route(self):
        rp = replay('MD0012')
        peer = rp.peer('MD0012')
        feed(rp, 721)
        feed(rp, 728)
        for dest in ('MD003K-8', 'MD001G'):
            self.assertTrue(peer.routes[dest].quality, dest)
        res = feed(rp, 735)
        for dest in ('MD003K-8', 'MD001G'):
            row = res.by_dest(dest)
            self.assertEqual((row['hops'], row['reported']), (30, 60000))
            self.assertEqual(row['result'], 'dropped', row)
            entry = peer.routes.get(dest)
            self.assertTrue(entry is None or not entry.quality, dest)
            self.assertEqual(rp.e.db.find_best(dest)[1], None)


class TestB7SplitHorizon(unittest.TestCase):
    def test_not_reported_back_to_the_neighbour_it_came_from(self):
        rp = replay('MD0012', 'MD002F')
        feed(rp, 721)
        feed(rp, 728)
        for peer in rp.e.db.peers:
            rp.e.l3.inform_peer(peer, CHANGES)        # INP: new destinations go out as changes
        back = reported_to(rp, 'MD0012')
        other = reported_to(rp, 'MD002F')
        for dest in ('MD003K-8', 'MD001G'):
            self.assertEqual(rp.e.db.find_best(dest)[1].call, 'MD0012')
            self.assertIn(dest, other)                              # the other neighbour hears it
            self.assertLess(other[dest][0], HORIZON)
            self.assertTrue(dest not in back or back[dest][0] >= HORIZON, back.get(dest))


class TestB8Ttl(unittest.TestCase):
    def setUp(self):
        self.rp = replay('MD001B', 'MD002F', 'MD0051')
        db = self.rp.e.db
        for call in ('MD001B', 'MD002F', 'MD0051'):
            peer = self.rp.peer(call)
            db.add_route(peer, call, 10)
            db.update_lt(peer, call, 1)
        db.add_route(self.rp.peer('MD001B'), 'MD04N', 300)
        db.update_lt(self.rp.peer('MD001B'), 'MD04N', 3)

    def test_ttl_33_forwarded_with_32(self):
        src, payload = FRAMES[1]
        self.assertEqual(payload[14], 33)
        self.rp.feed(src, payload, kind='i')
        out = [(to, p) for to, p in self.rp.sent if p[:14] == payload[:14]]
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], 'MD002F')
        self.assertEqual(out[0][1][14], 32)

    def test_ttl_1_dies_here(self):
        src, payload = FRAMES[1]
        self.rp.feed(src, codec.set_ttl(payload, 1), kind='i')
        self.assertFalse([p for _to, p in self.rp.sent if p[:14] == payload[:14]])

    def test_own_frame_coming_back_is_dropped(self):
        src, payload = FRAMES[5]
        head = codec.parse_l3(payload)
        self.assertEqual(head['origin'], NODE)
        for ttl in (1, 33):
            self.rp.feed(src, codec.set_ttl(payload, ttl), kind='i')
        self.assertFalse([p for _to, p in self.rp.sent if p[:14] == payload[:14]])
        self.assertIsNone(self.rp.e.db.nodes.get(NODE))         # no route to ourselves learned


if __name__ == '__main__':
    unittest.main()
