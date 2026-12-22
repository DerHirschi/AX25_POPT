"""
NET/ROM L4 and INP RIF against TNN 1.79: values backed by the S1 capture (22.12.2026, 4 h of a PoPT test instance
on a TNN test node, AXIP) and by the TNN 1.78 handbook. Fixture: tests/data/l3_replay/tnn_l4_s1.json (L3
payloads, calls MD7xxx, aliases ALInnn, IP options 192.0.2.x, user data zeroed).

- CONREQ with the TNN extension (uplink node, NUL): PoPT's encoder builds TNN's frame byte for byte.
- Window 10 in CONREQ/CONACK (handbook: 'in der Regel 10 Frames') = params t_window.
- TTL of own L3 frames 30 = params lifetime.
- TNN acknowledges a lone INFO after about 2 s (L4_ACKDEL), not after the start SRTT (L4_IRTT).
- RIF: TNN's own entry has hop count 1 and transport time 1 (10 ms: handbook 'RxT ... 10 wenn es ein direkter
  Nachbar ist'), sent alone at link start; changes go out on a 10 s grid.
- HORIZON/LEARN: handbook 'Bei einer Laufzeit 600000 ms wurde der Weg über Fastlearn aufgenommen' (RxT 599990).
- L4 timers from the handbook: ACK at half the window, at the latest after 1 x L4SRTT; repeat after 3 x L4SRTT.
"""
import json
import os
import unittest

from ax25.ax25_netrom import codec
from core.routing.constants import DEFAULT_PARAMS, HORIZON, L4_ACKDEL, L4_IRTT, LEARN

FIXTURE = os.path.join(os.path.dirname(__file__), 'data', 'l3_replay', 'tnn_l4_s1.json')
with open(FIXTURE, encoding='utf-8') as _file:
    FRAMES = json.load(_file)['frames']
for _f in FRAMES:
    _f['b'] = bytes.fromhex(_f['l3'])


def call(raw: bytes) -> str:
    base = ''.join(chr(x >> 1) for x in raw[:6]).strip()
    ssid = (raw[6] >> 1) & 0x0F
    return base + (f'-{ssid}' if ssid else '')


def l4(side=None, op=None):
    return [f for f in FRAMES if f['kind'] == 'l4' and (side is None or f['side'] == side)
            and (op is None or f['b'][19] & 0x0F == op)]


def rifs():
    return [f for f in FRAMES if f['kind'] == 'rif']


class TestFixture(unittest.TestCase):
    def test_anonymised(self):
        with open(FIXTURE, encoding='utf-8') as file:
            text = file.read()
        for word in ('TEST0', 'MD5NRT', '192.168', '10.91'):
            self.assertNotIn(word, text)
        names = {call(f['b'][0:7]) for f in l4()} | {call(f['b'][7:14]) for f in l4()}
        self.assertTrue(all(n.startswith('MD7') for n in names), names)
        self.assertFalse(any(any(f['b'][20:]) for f in l4(op=codec.OP_INFO)))      # user data zeroed

    def test_frame_mix(self):
        for op in (codec.OP_CONNECT_REQUEST, codec.OP_CONNECT_ACK, codec.OP_DISCONNECT_REQUEST,
                   codec.OP_DISCONNECT_ACK, codec.OP_INFO, codec.OP_INFO_ACK):
            self.assertTrue(l4('tnn', op), op)
        self.assertGreaterEqual(len(rifs()), 30)


class TestConnect(unittest.TestCase):
    @staticmethod
    def rebuild(b: bytes) -> bytes:
        """CONREQ rebuilt by PoPT's encoder from the fields of a captured one."""
        calls, i = [], 21
        while i + 7 <= len(b) and b[i] != 0:
            calls.append(call(b[i:i + 7]))
            i += 7
        user, node, uplink = calls[0], calls[1], (calls[2] if len(calls) > 2 else '')
        return codec.encode_connect_request(call(b[0:7]), call(b[7:14]), b[14], b[15], b[16], b[20], user,
                                            origin_node=node, uplink=uplink, via=calls[3:])

    def test_tnn_conreq_byte_exact(self):
        tnn = l4('tnn', codec.OP_CONNECT_REQUEST)
        self.assertTrue(tnn)
        for f in tnn:
            self.assertEqual(self.rebuild(f['b']), f['b'])
            self.assertEqual(f['b'][-1], 0)                              # TNN extension: uplink + NUL

    def test_popt_conreq_has_tnn_layout(self):
        for f in l4('popt', codec.OP_CONNECT_REQUEST):
            self.assertEqual(self.rebuild(f['b']), f['b'])

    def test_window_10(self):
        self.assertEqual(DEFAULT_PARAMS['t_window'], 10)
        for f in l4(None, codec.OP_CONNECT_REQUEST) + l4(None, codec.OP_CONNECT_ACK):
            self.assertEqual(f['b'][20], 10)

    def test_conack_layout(self):
        for f in l4('tnn', codec.OP_CONNECT_ACK):
            b = f['b']
            rebuilt = codec.encode_connect_ack(call(b[0:7]), call(b[7:14]), b[14], b[15], b[16], b[17], b[18], b[20])
            self.assertEqual(rebuilt, b)


class TestTtlAndAck(unittest.TestCase):
    def test_lifetime_30(self):
        self.assertEqual(DEFAULT_PARAMS['lifetime'], 30)
        direct = [f for f in l4('tnn') if call(f['b'][0:7]) == 'MD7TNA']             # TNN on this link
        self.assertTrue(direct)
        self.assertTrue(all(f['b'][14] == 30 for f in direct))
        self.assertTrue(all(f['b'][14] == 30 for f in l4('popt')))

    def test_tnn_ack_after_about_2_s(self):
        delays, last_info = [], None
        for f in FRAMES:
            if f['kind'] != 'l4':
                continue
            op = f['b'][19] & 0x0F
            if f['side'] == 'popt' and op == codec.OP_INFO:
                last_info = f['t']
            elif f['side'] == 'tnn' and op == codec.OP_INFO_ACK and last_info is not None:
                delays.append(f['t'] - last_info)
        self.assertGreaterEqual(len(delays), 5)
        self.assertEqual(L4_ACKDEL, 2)
        # 2 s plus the way to the far node and back; far below an ACK after the start SRTT (L4_IRTT, 10 s)
        self.assertTrue(all(L4_ACKDEL <= d <= L4_ACKDEL + 1.5 for d in delays), delays)
        self.assertLess(max(delays), L4_IRTT // 100)


class TestRif(unittest.TestCase):
    @staticmethod
    def own_only(f) -> bool:
        entries = codec.decode_RIF(f['b'])
        return len(entries) == 1 and entries[0]['rif_data']['call'] == 'MD7TNA'

    def test_all_decode(self):
        for f in rifs():
            entries = codec.decode_RIF(f['b'])
            self.assertTrue(entries, f['l3'][:40])
            self.assertEqual(sum(e['bytes_consumed'] for e in entries) + 1, len(f['b']))

    def test_own_entry_direct_10_ms(self):
        own = [codec.decode_RIF(f['b'])[0]['rif_data'] for f in rifs() if self.own_only(f)]
        self.assertGreaterEqual(len(own), 8)
        for rip in own:
            self.assertEqual((rip['hop_count'], rip['transport_time']), (1, 1))

    def test_own_entry_first_then_table(self):
        frames = rifs()
        for a, b in zip(frames, frames[1:]):
            if self.own_only(a) and not self.own_only(b):
                self.assertLess(b['t'] - a['t'], 12)

    def test_changes_on_10_s_grid(self):
        frames = rifs()
        gaps = [b['t'] - a['t'] for a, b in zip(frames, frames[1:]) if not self.own_only(a) and not self.own_only(b)]
        self.assertGreaterEqual(len(gaps), 8)
        for gap in gaps:
            self.assertLess(abs(gap - 10 * round(gap / 10)), 0.3, gaps)


class TestHandbook(unittest.TestCase):
    def test_horizon_and_learn(self):
        self.assertEqual(HORIZON * 10, 600000)         # ms, 'Laufzeit 600000 ms ... Fastlearn'
        self.assertEqual(LEARN * 10, 599990)           # RxT of a fast-learned route

    def test_l4_timer_factors(self):
        self.assertEqual(DEFAULT_PARAMS['l4_acktim'], 1)     # ACK at the latest after 1 x L4SRTT
        self.assertEqual(DEFAULT_PARAMS['l4_retrans'], 3)    # repeat after 3 x L4SRTT


if __name__ == '__main__':
    unittest.main()
