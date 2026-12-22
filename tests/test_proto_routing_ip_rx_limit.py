"""
IP over AX.25, longest IP datagram from one UI frame (c948cdc0, ip.limits.rx_max_info, default 256 like TNN: the
TNN manual, chapter ARP, says TNN takes only 256 bytes of info for FlexNet compatibility). Testwache view beside
DEV-NetRom's tests/test_routing_ip_rx_limit.py:
1. The real port path: a UI frame (encoded, decoded as the port does) -> on_ip_ui -> engine queue -> _handle.
   256 octets are taken, 257 dropped and counted (no answer); a digipeated frame the same; ARP still answered; a frame for
   another call is not looked at (no count).
2. Two PoPT with the factory limit on one AX.25 port: what A routes to B must fit B's limit. Before 70cedc3b a
   datagram over 256 octets went as one UI frame, B (and a TNN) dropped it (IP-RX1, fixed: fragments to
   ip.limits.ax25_mtu 256, DF gives ICMP 'fragmentation needed'). The fragments: offsets in 8-octet steps without
   gap or overlap, MF on all but the last, the same ident; 256 octets one frame, 257 two; forwarded with DF the
   sender gets 'fragmentation needed' with the next-hop MTU 256.
3. B is the destination of the fragments. expectedFailure IP-RX2: PoPT does not reassemble; a fragment for the own
   address goes to 'unknown protocol' - B answers ICMP 'protocol unreachable' to each fragment (RFC 1122 3.2.2: no
   ICMP error for a fragment other than the first) and the ping of 600 octets gets no echo reply.
Calls MD<n>xxx / the sim nodes, addresses 10.91.x.x, invented.
"""
import unittest

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from core.routing.ip import ip_codec as c
from core.routing.ip.ip_config import DEFAULT_LIMITS

try:
    from test_routing_sim import RoutingSimBase                     # unittest discover -s tests
    from test_routing_ip import set_ip
except ImportError:
    from tests.test_routing_sim import RoutingSimBase
    from tests.test_routing_ip import set_ip

IP = c.ip2int


def _echo(size, src='10.91.1.7', dst='10.91.1.1'):
    """ ICMP echo request of exactly size octets """
    header = c.IpHeader(ident=1, ttl=32, protocol=c.ICMP_PTCL, src=IP(src), dst=IP(dst))
    frame = c.build_ip(header, c.build_echo(c.ICMP_ECHO, 7, 1, b'x' * (size - c.IPLEN - 8)))
    assert len(frame) == size
    return frame


def _ui_conf(to_call, payload, pid=0xCC, via=()):
    """ the frame_conf the port hands on: encoded and decoded again """
    f = AX25Frame(dict(uid='', from_call_str='MD1XYZ', to_call_str=to_call, via_calls=list(via),
                       axip_add=('', 0), digi_call=''))
    f.ctl_byte.UIcByte()
    f.pid_byte.pac_types[pid]()
    f.payload = bytes(payload)
    f.encode_ax25frame()
    raw = bytearray(f.data_bytes)
    for k in range(len(via)):               # digipeated: H bit set in every via
        raw[14 + 7 * k + 6] |= 0x80
    back = AX25Frame()
    back.decode_ax25frame(bytes(raw))
    return back.get_frame_conf()


class _Base(RoutingSimBase):
    def setUp(self):
        super().setUp()
        set_ip(self.a, '10.91.1.1', 24)
        set_ip(self.b, '10.91.1.2', 24)
        self.sent_a, self.sent_b = [], []
        self.a.ip.ax25._send_ui = lambda port, dest, digis, data, pid: self.sent_a.append((port, dest, pid, data)) or True
        self.b.ip.ax25._send_ui = lambda port, dest, digis, data, pid: self.sent_b.append((port, dest, pid, data)) or True

    def port_rx(self, eng, conf, pid=0xCC):
        """ as the port thread: on_ip_ui, then the engine thread works its queue """
        eng.on_ip_ui(2, pid, conf)
        while not eng._q.empty():
            event = eng._q.get_nowait()
            with eng.db.lock:
                eng._handle(event)

    @staticmethod
    def counts(eng):
        return eng.ip.counters.get('ax25_rx', 0), eng.ip.counters.get('ax25_rx_too_long', 0)


class TestPortPath(_Base):
    def test_256_taken_257_dropped(self):
        self.port_rx(self.a, _ui_conf(self.a.node_call, _echo(256)))
        self.assertEqual(self.counts(self.a), (1, 0))
        self.sent_a.clear()
        self.port_rx(self.a, _ui_conf(self.a.node_call, _echo(257)))
        self.assertEqual(self.counts(self.a), (1, 1))
        self.assertEqual(self.sent_a, [], 'answer to a dropped datagram')

    def test_digipeated_the_same(self):
        self.port_rx(self.a, _ui_conf(self.a.node_call, _echo(257), via=('MD9DIG',)))
        self.port_rx(self.a, _ui_conf(self.a.node_call, _echo(200), via=('MD9DIG',)))
        self.assertEqual(self.counts(self.a), (1, 1))

    def test_other_call_not_counted(self):
        self.port_rx(self.a, _ui_conf('MD5OTH', _echo(400)))
        self.assertEqual(self.counts(self.a), (0, 0))

    def test_arp_not_limited(self):
        packet = c.build_arp(c.ARP_REQUEST, 'MD1XYZ', IP('10.91.1.7'), '', IP('10.91.1.1'))
        self.port_rx(self.a, _ui_conf('QST', packet, pid=0xCD), pid=0xCD)
        self.assertEqual(self.counts(self.a)[1], 0)
        self.assertTrue(any(s[2] == c.PID_ARP for s in self.sent_a), 'ARP request not answered')


class TestPoptToPopt(_Base):
    """ A routes to B over AX.25 port 2 (ARP known); B has the factory limit """

    def setUp(self):
        super().setUp()
        with self.a.db.lock:
            self.a.ip.arp.add(IP('10.91.1.2'), 2, self.b.node_call)
            self.a.ip.routes.add(IP('10.91.1.2'), 32, 0, 2)

    def a_sends(self, size):
        with self.a.db.lock:
            self.a.ip.router.send(self.a.ip.my_ip, IP('10.91.1.2'), c.ICMP_PTCL,
                                  c.build_echo(c.ICMP_ECHO, 9, 1, b'y' * (size - c.IPLEN - 8)))
        frames = [s[3] for s in self.sent_a if s[2] == c.PID_IP]
        self.sent_a.clear()
        for data in frames:
            self.port_rx(self.b, _ui_conf(self.b.node_call, data))
        return frames

    def test_small_datagram_arrives(self):
        frames = self.a_sends(200)
        self.assertEqual(len(frames), 1)
        self.assertEqual(self.counts(self.b), (1, 0))

    def test_large_datagram_fits_the_peer_limit(self):
        frames = self.a_sends(600)
        self.assertTrue(frames, 'nothing sent')
        self.assertLessEqual(max(len(f) for f in frames), DEFAULT_LIMITS['rx_max_info'],
                             'UI frame longer than the factory limit of the peer')
        self.assertEqual(self.counts(self.b)[1], 0, 'B dropped what A sent')


def _parts(frames):
    return [c.parse_ip(f) for f in frames]


class TestFragments(TestPoptToPopt):
    """ the fragments A sends to B (70cedc3b) """

    def test_offsets_mf_ident(self):
        frames = self.a_sends(1000)
        parts = _parts(frames)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(f) <= 256 for f in frames))
        pos = 0
        for k, (h, payload) in enumerate(parts):
            self.assertEqual(h.offset, pos, f'fragment {k}: gap or overlap')
            self.assertEqual(h.offset % 8, 0)
            self.assertEqual(h.mf, k < len(parts) - 1)
            self.assertEqual(h.ident, parts[0][0].ident)
            pos += len(payload)
        self.assertEqual(pos, 1000 - c.IPLEN)

    def test_mtu_edge(self):
        self.assertEqual(len(self.a_sends(256)), 1)
        self.assertEqual(len(self.a_sends(257)), 2)

    def test_forwarded_with_df_gives_frag_needed(self):
        """ a datagram from 10.91.1.7 (heard on port 3) for B, DF set, 600 octets: A tells the sender """
        with self.a.db.lock:
            self.a.ip.cfg['limits']['rx_max_info'] = 0          # the sender's side takes long frames
            self.a.ip.arp.add(IP('10.91.1.7'), 3, 'MD1XYZ')
            self.a.ip.routes.add(IP('10.91.1.7'), 32, 0, 3)
        header = c.IpHeader(ident=5, ttl=32, df=True, protocol=c.ICMP_PTCL, src=IP('10.91.1.7'), dst=IP('10.91.1.2'))
        dgram = c.build_ip(header, c.build_echo(c.ICMP_ECHO, 7, 1, b'z' * (600 - c.IPLEN - 8)))
        self.port_rx(self.a, _ui_conf(self.a.node_call, dgram))
        to_b = [s for s in self.sent_a if s[0] == 2 and s[2] == c.PID_IP]
        back = [c.parse_ip(s[3]) for s in self.sent_a if s[0] == 3 and s[2] == c.PID_IP]
        self.assertEqual(to_b, [], 'DF datagram sent on anyway')
        self.assertEqual(len(back), 1, self.sent_a)
        h, payload = back[0]
        icmp = c.parse_icmp(payload)
        self.assertEqual((h.dst, icmp['type'], icmp['code']), (IP('10.91.1.7'), c.ICMP_DEST_UNREACH, c.ICMP_FRAG_NEEDED))
        self.assertEqual((icmp['rest'][2] << 8) | icmp['rest'][3], 256, 'next-hop MTU')


class TestReassemblyAtThePeer(TestPoptToPopt):
    """ B is the destination of A's fragments (ping 600 octets) """

    def setUp(self):
        super().setUp()
        with self.b.db.lock:
            self.b.ip.arp.add(IP('10.91.1.1'), 2, self.a.node_call)
            self.b.ip.routes.add(IP('10.91.1.1'), 32, 0, 2)

    def b_answers(self):
        return [c.parse_ip(s[3]) for s in self.sent_b if s[2] == c.PID_IP]

    @unittest.expectedFailure       # IP-RX2 (Testwache 22.12.): no reassembly, ping over 256 octets unanswered
    def test_ping_600_answered(self):
        self.a_sends(600)
        self.assertEqual(self.b.ip.counters.get('ipInDelivers', 0), 1)
        replies = []
        for h, payload in self.b_answers():
            if not h.is_fragment:
                replies.append(c.parse_icmp(payload)['type'])
        self.assertTrue(replies or any(h.is_fragment for h, _p in self.b_answers()), 'no echo reply')

    @unittest.expectedFailure       # IP-RX2: ICMP 'protocol unreachable' to every fragment
    def test_no_icmp_error_for_later_fragments(self):
        """ RFC 1122 3.2.2: an ICMP error message is not sent for a datagram fragment other than the first """
        frames = self.a_sends(600)
        self.assertGreater(len(frames), 1)
        errors = []
        for h, payload in self.b_answers():
            if h.is_fragment:
                continue
            icmp = c.parse_icmp(payload)
            if icmp['type'] == c.ICMP_DEST_UNREACH:
                errors.append(icmp['code'])
        self.assertLessEqual(len(errors), 1, f'{len(errors)} ICMP errors for {len(frames)} fragments: {errors}')
        self.assertNotIn(c.ICMP_PROT_UNREACH, errors, 'ICMP is no unknown protocol')


if __name__ == '__main__':
    unittest.main()
