"""
IP reassembly for the own address (IP-RX2, Testwache 22.12.; RFC 791 3.2, RFC 1122 3.2.2; spec
netrom_popt_deviations.md 3.6). Fragments never go to the protocol switch on their own; ping over 256 bytes is
answered; timeout with ICMP time exceeded (code 1) only if fragment 0 was there; limits.
Calls MD<n>xxx, addresses 10.91.x.x, invented.
"""
import unittest

from core.routing.config import normalize_routing_cfg, getNew_routing_cfg
from core.routing.ip import ip_codec as c
from core.routing.ip import ip_reasm
try:
    from test_routing_ip_ax25_frag import FragBase                  # unittest discover -s tests
except ImportError:
    from tests.test_routing_ip_ax25_frag import FragBase

IP = c.ip2int


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ReasmBase(FragBase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.a.ip.reasm.clock = self.clock

    def fragments(self, size, mtu=256, ident=41, protocol=c.ICMP_PTCL, src='10.91.7.7'):
        header = c.IpHeader(ident=ident, ttl=32, protocol=protocol, src=IP(src), dst=self.a.ip.my_ip)
        if protocol == c.ICMP_PTCL:
            payload = c.build_echo(c.ICMP_ECHO, 0x4242, 3, (bytes(range(256)) * (size // 256 + 1))[:size - 28])
        else:
            payload = b'u' * (size - 20)
        return c.fragment(header, payload, mtu), payload

    def rx(self, frames):
        with self.a.db.lock:
            for f in frames:
                self.a.ip.rx_ax25(3, c.PID_IP, f, 'MD7SRC', single_frame=True)

    def answers(self):
        return [c.parse_ip(f) for f in self.frames(3)]

    def icmp_types(self):
        """(type, code) of every non-fragment answer plus the reassembled answer of fragmented ones"""
        out, frags = [], []
        for h, p in self.answers():
            (frags if h.is_fragment else out).append((h, p))
        if frags:
            frags.sort(key=lambda hp: hp[0].offset)
            out.append((frags[0][0], b''.join(p for _h, p in frags)))
        return [(c.parse_icmp(p)['type'], c.parse_icmp(p)['code']) for _h, p in out]


class TestReassembly(ReasmBase):
    def test_ping_600_answered_once(self):
        frames, _payload = self.fragments(600)
        self.assertEqual(len(frames), 3)
        self.rx(frames)
        self.assertEqual(self.icmp_types(), [(c.ICMP_ECHO_REPLY, 0)])
        self.assertEqual(self.a.ip.mib['ipReasmOKs'], 1)
        self.assertEqual(self.a.ip.mib['ipReasmReqds'], 3)
        self.assertEqual(self.a.ip.mib['ipInDelivers'], 1)
        self.assertEqual(self.a.ip.mib['ipInUnknownProtos'], 0)
        self.assertLessEqual(max(len(f) for f in self.frames(3)), 256)   # the reply is fragmented too
        self.assertEqual(self.a.ip.reasm.buffers, {})

    def test_reply_carries_the_whole_data(self):
        frames, payload = self.fragments(600)
        self.rx(frames)
        reply = self.icmp_payload()
        self.assertEqual(c.parse_icmp(reply)['type'], c.ICMP_ECHO_REPLY)
        self.assertEqual(reply[4:], payload[4:])                       # id, seq and all 572 data bytes back

    def icmp_payload(self):
        frags = sorted(self.answers(), key=lambda hp: hp[0].offset)
        return b''.join(p for _h, p in frags)

    def test_any_order_and_duplicates(self):
        frames, _payload = self.fragments(900)
        self.rx([frames[2], frames[0], frames[2], frames[3], frames[1]])
        self.assertEqual(self.icmp_types(), [(c.ICMP_ECHO_REPLY, 0)])
        self.assertEqual(self.a.ip.mib['ipReasmOKs'], 1)

    def test_two_datagrams_interleaved(self):
        f1, _p = self.fragments(600, ident=1)
        f2, _p = self.fragments(600, ident=2)
        self.rx([f1[0], f2[0], f1[1], f2[1], f2[2], f1[2]])
        self.assertEqual(self.a.ip.mib['ipReasmOKs'], 2)

    def test_unknown_protocol_once_not_per_fragment(self):
        frames, _payload = self.fragments(600, protocol=17)
        self.rx(frames)
        self.assertEqual(self.icmp_types(), [(c.ICMP_DEST_UNREACH, c.ICMP_PROT_UNREACH)])
        self.assertEqual(self.a.ip.mib['ipInUnknownProtos'], 1)

    def test_missing_part_no_answer(self):
        frames, _payload = self.fragments(600)
        self.rx(frames[:2])
        self.assertEqual(self.answers(), [])
        self.assertEqual(len(self.a.ip.reasm.buffers), 1)


class TestTimeout(ReasmBase):
    def test_default_30_and_mib(self):
        self.assertEqual(self.a.ip.limit('reasm_timeout'), 30)
        self.assertEqual(self.a.ip.mib['ipReasmTimeout'], 30)

    def test_timeout_with_fragment_0_icmp_time_exceeded(self):
        frames, _payload = self.fragments(600)
        self.rx(frames[:2])
        self.clock.now += 30
        with self.a.db.lock:
            self.a.ip.second_tick()
        self.assertEqual(self.icmp_types(), [(c.ICMP_TIME_EXCEED, 1)])
        self.assertEqual(self.a.ip.mib['ipReasmFails'], 1)
        self.assertEqual(self.a.ip.reasm.buffers, {})

    def test_second_tick_without_traffic(self):
        """expires within a second of the time, not only on the next fragment or minute"""
        with self.a.db.lock:
            self.a.ip.cfg['limits']['reasm_timeout'] = 5
        frames, _payload = self.fragments(600)
        self.rx(frames[:1])
        self.clock.now += 4
        with self.a.db.lock:
            self.a.ip.second_tick()
        self.assertEqual(len(self.a.ip.reasm.buffers), 1)
        self.clock.now += 1
        with self.a.db.lock:
            self.a.ip.second_tick()
        self.assertEqual(self.a.ip.reasm.buffers, {})
        self.assertEqual(self.icmp_types(), [(c.ICMP_TIME_EXCEED, 1)])

    def test_engine_second_tick_expires(self):
        frames, _payload = self.fragments(600)
        self.rx(frames[:1])
        self.clock.now += 30
        with self.a.db.lock:
            self.a._second_tick(1)
        self.assertEqual(self.a.ip.reasm.buffers, {})

    def test_timeout_without_fragment_0_silent(self):
        frames, _payload = self.fragments(600)
        self.rx(frames[1:])
        self.clock.now += 31
        self.rx([])
        with self.a.db.lock:
            self.a.ip.reasm.expire()
        self.assertEqual(self.answers(), [])
        self.assertEqual(self.a.ip.mib['ipReasmFails'], 1)

    def test_late_rest_after_timeout_not_joined(self):
        frames, _payload = self.fragments(600)
        self.rx(frames[1:])
        self.clock.now += 40
        self.rx(frames[:1])                                       # expires the old buffer, opens a new one
        self.assertEqual(self.a.ip.mib['ipReasmOKs'], 0)
        self.assertEqual(len(self.a.ip.reasm.buffers), 1)

    def test_settable(self):
        with self.a.db.lock:
            self.a.ip.cfg['limits']['reasm_timeout'] = 5
        frames, _payload = self.fragments(600)
        self.rx(frames[:1])
        self.clock.now += 5
        with self.a.db.lock:
            self.a.ip.reasm.expire()
        self.assertEqual(self.a.ip.reasm.buffers, {})


class TestLimits(ReasmBase):
    def test_too_large_dropped(self):
        header = c.IpHeader(ident=9, mf=True, offset=65528 - 8, ttl=32, protocol=c.ICMP_PTCL, src=IP('10.91.7.7'),
                            dst=self.a.ip.my_ip)
        self.rx([c.build_ip(header, b'x' * 16)])
        self.assertEqual(self.a.ip.mib['ipReasmFails'], 1)
        self.assertEqual(self.a.ip.reasm.buffers, {})

    def test_memory_cap(self):
        old = ip_reasm.REASM_MEMORY
        ip_reasm.REASM_MEMORY = 1000
        try:
            for ident in range(6):
                frames, _payload = self.fragments(600, ident=ident)
                self.rx(frames[:2])                                # 2 x 236 bytes stay
            self.assertLessEqual(self.a.ip.reasm.memory(), 1000)
            self.assertGreater(self.a.ip.mib['ipReasmFails'], 0)
        finally:
            ip_reasm.REASM_MEMORY = old

    def test_buffer_count_cap(self):
        for ident in range(ip_reasm.REASM_MAX_BUFFERS + 3):
            frames, _payload = self.fragments(600, ident=ident)
            self.rx(frames[:1])
        buffers = self.a.ip.reasm.buffers
        self.assertEqual(len(buffers), ip_reasm.REASM_MAX_BUFFERS)
        self.assertEqual(self.a.ip.mib['ipReasmFails'], 3)
        self.assertEqual(sorted(k[3] for k in buffers)[:2], [3, 4])           # the oldest gave way
        self.assertEqual(self.answers(), [])                                 # without ICMP
        self.clock.now += 1
        frames, _payload = self.fragments(600, ident=900)                    # a new sender still gets through
        self.rx(frames)
        self.assertEqual(self.a.ip.mib['ipReasmOKs'], 1)

    def test_piece_beyond_the_end_drops_the_buffer(self):
        frames, _payload = self.fragments(600)
        self.rx(frames[2:])                                                  # last piece: end known
        header, payload = c.parse_ip(frames[1])
        header.offset = 576                                                  # MF piece reaching past 580
        self.rx([c.build_ip(header, payload)])
        self.assertEqual(self.a.ip.reasm.buffers, {})
        self.assertEqual(self.a.ip.mib['ipReasmFails'], 1)

    def test_forwarded_fragments_not_reassembled(self):
        """only the own address: fragments passing through go on as they are"""
        header = c.IpHeader(ident=5, ttl=32, protocol=c.ICMP_PTCL, src=IP('10.91.7.7'), dst=IP('10.91.1.2'))
        frames = c.fragment(header, c.build_echo(c.ICMP_ECHO, 1, 1, b'f' * 500), 256)
        self.rx(frames)
        self.assertEqual(len(self.frames(2)), len(frames))
        self.assertEqual(self.a.ip.mib['ipReasmReqds'], 0)


class TestConfig(unittest.TestCase):
    def test_old_config_gets_default(self):
        routing = getNew_routing_cfg()
        routing['ip'] = dict(my_ip='10.91.1.1', limits=dict(rx_max_info=300))
        self.assertEqual(normalize_routing_cfg(routing)['ip']['limits']['reasm_timeout'], 30)

    def test_texts(self):
        from cfg.string_tab_routing import STR_TABLE_ROUTING
        from core.routing.param_doc import DOC, default, value_range
        self.assertEqual(len([t for t in STR_TABLE_ROUTING['rt_lim_reasm_timeout'] if t.strip()]), 11)
        self.assertEqual((default('ip.limits.reasm_timeout'), value_range('ip.limits.reasm_timeout')), (30, (5, 255)))
        self.assertIn('ip.limits.reasm_timeout', DOC)


if __name__ == '__main__':
    unittest.main()
