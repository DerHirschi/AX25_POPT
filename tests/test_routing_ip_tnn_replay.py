"""
Replay of the S1 capture (22.12.2026): IP over NET/ROM between a PoPT test instance and TNN 1.79 test nodes, captured
on the test network (AXIP), anonymised (calls MD7xxx, addresses RFC 5737, checksums recomputed):
tests/data/ip_replay/ip_tnn_s1.json. Spec: netrom_popt_deviations.md 3.6.

What the capture shows and the tests hold PoPT to:
- IP over NET/ROM: L4 header 0C 0C 00 00 00, ping with TOS 0x10 (low delay), own datagrams leave with TTL 31.
- PoPT's ping request is byte for byte what went on the wire; TNN's echo reply is taken as a ping response.
- TNN pings PoPT: PoPT answers like TNN (36 bytes, TOS 0x10, TTL 31, data echoed).
- PoPT fragments a 628-byte datagram for NET/ROM exactly as captured (236/236/196, offsets 0/216/432).
- TNN does not reassemble: for fragments to its own address only offset 0 gets ICMP 3/2 (protocol unreachable),
  the others are dropped silently. PoPT reassembles (IP-RX2) - the same fragments sent to PoPT get one echo reply.
"""
import json
import os
import unittest
from unittest.mock import patch

from core.routing.ip import ip_codec as c
from core.routing.ip.ip_tables import NETROM
try:
    from test_routing_sim import RoutingSimBase                     # unittest discover -s tests
    from test_routing_ip import set_ip
except ImportError:
    from tests.test_routing_sim import RoutingSimBase
    from tests.test_routing_ip import set_ip

IP = c.ip2int
FIXTURE = os.path.join(os.path.dirname(__file__), 'data', 'ip_replay', 'ip_tnn_s1.json')
POPT, TNA, TNB = '192.0.2.51', '192.0.2.21', '192.0.2.31'


def load():
    with open(FIXTURE, encoding='utf-8') as file:
        data = json.load(file)
    frames = []
    for entry in data['frames']:
        raw = bytes.fromhex(entry['ip'])
        header, payload = c.parse_ip(raw)
        frames.append(dict(entry, raw=raw, header=header, payload=payload))
    return frames


FRAMES = load()


def pick(src, dst, **kw):
    out = []
    for f in FRAMES:
        h = f['header']
        if c.int2ip(h.src) == src and c.int2ip(h.dst) == dst and all(getattr(h, k) == v for k, v in kw.items()):
            out.append(f)
    return out


class TestFixture(unittest.TestCase):
    def test_anonymised(self):
        with open(FIXTURE, encoding='utf-8') as file:
            text = file.read()
        self.assertNotIn('0a5b', text)                                   # 10.91.x.x
        self.assertEqual({f['l3_src'] for f in FRAMES} | {f['l3_dst'] for f in FRAMES}, {'MD7POP', 'MD7TNA', 'MD7TNB'})
        for f in FRAMES:
            for addr in (f['header'].src, f['header'].dst):
                self.assertTrue(c.int2ip(addr).startswith('192.0.2.'))

    def test_l4_header_as_popt_sends_it(self):
        self.assertEqual({f['l4'] for f in FRAMES}, {c.NR_IP_HEADER.hex()})
        self.assertEqual(c.NR_IP_HEADER.hex(), '0c0c000000')

    def test_tnn_ping_format(self):
        """TNN's own echo request and its replies: 36 bytes, TOS 0x10, TTL 31"""
        for f in pick(TNA, POPT) + pick(TNB, POPT):
            if f['header'].protocol == c.ICMP_PTCL and c.parse_icmp(f['payload'])['type'] in (0, 8):
                self.assertEqual((f['header'].length, f['header'].tos, f['header'].ttl), (36, c.LOW_DELAY, 31))


class ReplayBase(RoutingSimBase):
    def setUp(self):
        super().setUp()
        set_ip(self.a, POPT, 32)
        self.sent = []
        self.a.ip.netrom.send = lambda gateway, datagram: self.sent.append((gateway, bytes(datagram))) or True
        with self.a.db.lock:
            for addr in (TNA, TNB):
                self.a.ip.routes.add(IP(addr), 32, IP(addr), NETROM)

    def rx(self, raw, origin='MD7TNA'):
        with self.a.db.lock:
            self.a.ip.netrom.rx(origin, bytes(15) + c.NR_IP_HEADER + bytes(raw))


class TestPing(ReplayBase):
    def test_request_byte_for_byte_and_tnn_reply_taken(self):
        request, reply = pick(POPT, TNA, ident=1)[0], pick(TNA, POPT, ident=0)[0]
        tic = int.from_bytes(request['payload'][8:12], 'big')
        with self.a.db.lock, patch.object(self.a, 'tic10', return_value=tic):
            self.a.ip.router._ident = 0
            self.a.ip.ping._token = 0
            token = self.a.ip.ping.ping(IP(TNA), requester='MD7POP')
        self.assertEqual(token, 1)
        self.assertEqual(self.sent, [(IP(TNA), request['raw'])])
        self.rx(reply['raw'])
        with self.a.db.lock:
            texts = [r['text'] for r in self.a.ip.ping.results(0)]
        self.assertTrue(any(t.startswith(f'Ping response from {TNA}') for t in texts), texts)

    def test_tnn_pings_popt(self):
        request = [f for f in pick(TNA, POPT) if c.parse_icmp(f['payload'])['type'] == c.ICMP_ECHO][0]
        captured = [f for f in pick(POPT, TNA) if c.parse_icmp(f['payload'])['type'] == c.ICMP_ECHO_REPLY][0]
        self.rx(request['raw'])
        self.assertEqual(len(self.sent), 1)
        header, payload = c.parse_ip(self.sent[0][1])
        self.assertEqual((header.length, header.tos, header.ttl, header.dst), (36, c.LOW_DELAY, 31, IP(TNA)))
        self.assertEqual(payload, captured['payload'])                     # same ICMP message as on the wire


class TestFragments(ReplayBase):
    def test_popt_fragments_as_captured(self):
        parts = sorted(pick(POPT, TNB, ident=13), key=lambda f: f['header'].offset)
        self.assertEqual([(f['header'].offset, f['header'].length) for f in parts], [(0, 236), (216, 236), (432, 196)])
        payload = b''.join(f['payload'] for f in parts)
        first = parts[0]['header']
        header = c.IpHeader(tos=first.tos, ident=13, ttl=first.ttl, protocol=c.ICMP_PTCL, src=IP(POPT), dst=IP(TNB))
        self.assertEqual(c.fragment(header, payload, c.NETROM_MTU), [f['raw'] for f in parts])

    def test_tnn_answers_only_fragment_0(self):
        """capture: lone fragments 3-6 s apart; ICMP 3/2 only for those with offset 0 (ids 13, 79, 80)"""
        errors = [f for f in pick(TNB, POPT) if c.parse_icmp(f['payload'])['type'] == c.ICMP_DEST_UNREACH]
        self.assertEqual([c.parse_icmp(f['payload'])['code'] for f in errors], [c.ICMP_PROT_UNREACH] * 3)
        quoted = [c.parse_ip(f['payload'][8:36] + bytes(208))[0] for f in errors]
        self.assertEqual([(q.ident, q.offset, q.mf) for q in quoted], [(13, 0, True), (79, 0, True), (80, 0, True)])
        for ident in (77, 78):                                             # middle / last alone: no ICMP
            self.assertNotIn(ident, [q.ident for q in quoted])

    def test_popt_takes_tnn_icmp_error_quietly(self):
        error = [f for f in pick(TNB, POPT) if c.parse_icmp(f['payload'])['type'] == c.ICMP_DEST_UNREACH][0]
        self.rx(error['raw'], origin='MD7TNB')
        self.assertEqual(self.sent, [])                                    # no ICMP about an ICMP error
        self.assertEqual(self.a.ip.mib['ipInDelivers'], 1)
        self.assertEqual(self.a.ip.mib['ipInUnknownProtos'], 0)

    def mirrored(self, ident):
        """the captured fragments of ident, as if TNN had sent them to PoPT"""
        out = []
        for f in pick(POPT, TNB, ident=ident):
            h = f['header']
            h2 = c.IpHeader(tos=h.tos, ident=h.ident, df=h.df, mf=h.mf, offset=h.offset, ttl=h.ttl,
                            protocol=h.protocol, src=IP(TNB), dst=IP(POPT), options=h.options)
            out.append(c.build_ip(h2, f['payload']))
        return out

    def test_popt_reassembles_where_tnn_does_not(self):
        for raw in self.mirrored(80):
            self.rx(raw, origin='MD7TNB')
        replies = [c.parse_ip(d) for _gw, d in self.sent]
        self.assertGreater(len(replies), 1)                                # the 628-byte reply goes in fragments
        self.assertEqual(self.a.ip.mib['ipReasmOKs'], 1)
        self.assertEqual(self.a.ip.mib['ipInUnknownProtos'], 0)
        whole = b''.join(p for _h, p in sorted(replies, key=lambda hp: hp[0].offset))
        self.assertEqual(c.parse_icmp(whole)['type'], c.ICMP_ECHO_REPLY)

    def test_lone_fragments_no_protocol_unreachable(self):
        for ident in (77, 78, 79):
            for raw in self.mirrored(ident):
                self.rx(raw, origin='MD7TNB')
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.a.ip.reasm.buffers), 3)


if __name__ == '__main__':
    unittest.main()
