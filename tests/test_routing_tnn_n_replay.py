"""
NET/ROM link types N+, N and N- against TNN 1.79: replay of the S1 capture of 23.12.2026 (PoPT test instance and a
TNN test node over AXIP, the link type changed on both sides: N+ 29 min, N 7 min, N- 49 min).
Fixture: tests/data/l3_replay/tnn_n_s1.json (TNN's frames byte for byte, invented MD7xxx calls and aliases).

N+ (BROAD over L3, the CB0SAW replacement needs it):
- TNN's BROAD is an L3 frame to L3RTT with TTL 2, an empty L4 header with opcode INFO and 'BROAD', then 21 byte
  NODES entries; PoPT's codec reads all of them and builds the same layout.
- AUTOQUAL 10: PoPT stored TNN's qualities 254/253/252/250 as 20/30/40/60 (qual2rtt); TNN's local route has 254.
- TNN sends the full BROAD every 600 s, and a change at once on its 10 s grid (here a 3 lower quality via one
  neighbour, put back 10 s later).
N: neither side connects - TNN waited 7 min like PoPT does (L4NOBAKE, a type-open neighbour connects us).
N- (UI NODES, TheNet style):
- TNN's NODES carry the poll bit (UI 0x13); PoPT answers its first one at once (0x03, own alias, no entries).
- TNN broadcasts every 30 min (1800 s), PoPT's THENETMOD default too; OBC_BRO 60 min covers one lost broadcast.
- Both sides give the neighbour itself quality 251 and send it back to it; the receiver drops it (own call /
  best neighbour is itself).
"""
import json
import os
import unittest

from ax25.ax25_netrom import codec
from ax25.ax25_netrom.codec import OP_INFO
from core.routing.constants import AUTOQUAL, DEFAULT_PARAMS, L4NOBAKE, NETROM, OBC_BRO, qual2rtt, rtt2qual

FIXTURE = os.path.join(os.path.dirname(__file__), 'data', 'l3_replay', 'tnn_n_s1.json')
with open(FIXTURE, encoding='utf-8') as _file:
    DATA = json.load(_file)
BROAD = DATA['n_plus']['broad']
NMINUS = DATA['n_minus']['frames']
TNN, POPT = 'MD7TNN', 'MD7POP'


def broad_entries(item):
    l3 = codec.parse_l3(bytes.fromhex(item['l3']))
    transport = l3['transport']
    return l3, transport, codec.decode_nodes_entries(transport[10:])


class TestFixture(unittest.TestCase):
    def test_anonymised(self):
        with open(FIXTURE, encoding='utf-8') as file:
            text = file.read()
        for word in ('TEST0', 'MD5NRT', 'NRTST', '192.168', 'mdd2dd', 'md2222'):
            self.assertNotIn(word, text)
        for call in ('TEST0', 'MD5NR', 'MDD2D', 'MD222'):
            self.assertNotIn(bytes(ord(c) << 1 for c in call).hex(), text)
        self.assertEqual((len(BROAD), len(NMINUS)), (5, 5))


class TestNPlus(unittest.TestCase):
    def test_broad_layout(self):
        for item in BROAD:
            l3, transport, entries = broad_entries(item)
            self.assertEqual((l3['origin'], l3['destination'], l3['ttl']), (TNN, 'L3RTT', 2))
            self.assertEqual(transport[:5], bytes([0, 0, 0, 0, OP_INFO]))
            self.assertEqual(transport[5:10], b'BROAD')
            self.assertEqual(len(transport[10:]) % 21, 0)
            self.assertEqual(len(entries), len(transport[10:]) // 21)    # PoPT reads every entry
            self.assertEqual(codec.encode_broad_header(TNN), bytes.fromhex(item['l3'])[:15 + 10])
            for e in entries:
                raw = codec.encode_nodes_entry(e['dest_call'], e['dest_id'], e['best_neighbor_call'], e['qual'])
                self.assertIn(raw, transport)                           # PoPT builds TNN's entry byte for byte

    def test_autoqual_10(self):
        self.assertEqual(AUTOQUAL, 10)
        _l3, _t, entries = broad_entries(BROAD[0])
        got = {e['dest_call']: qual2rtt(e['qual']) for e in entries}
        self.assertEqual(got, DATA['n_plus']['popt_rtt'])
        # TNN's own local route (L link) is quality 254 = 10 in PoPT's time scale (LOCAL_ROUTEFIX 10)
        self.assertEqual(rtt2qual(10), 254)

    def test_full_broad_every_600_s_change_at_once(self):
        regular = [b['t'] for b in BROAD[:3]]
        self.assertEqual([round(b - a) for a, b in zip(regular, regular[1:])], [590, 600])     # first: link start
        change, back = BROAD[3], BROAD[4]
        self.assertEqual(round(back['t'] - change['t']), 10)
        full = {e['dest_call']: e['qual'] for e in broad_entries(BROAD[2])[2]}
        lower = {e['dest_call']: e['qual'] for e in broad_entries(change)[2]}
        self.assertTrue(lower and all(full[c] - q == 3 for c, q in lower.items()), (full, lower))
        restored = {e['dest_call']: e['qual'] for e in broad_entries(back)[2]}
        self.assertTrue(all(full[c] == q for c, q in restored.items()))


class TestN(unittest.TestCase):
    def test_nobody_connects(self):
        from core.routing.link_manager import LinkManager
        self.assertEqual(DATA['n']['frames'], 0)
        self.assertTrue(L4NOBAKE)
        peer = type('P', (), dict(enabled=True, internal=False, soll_typ=NETROM, auto=False, on_demand=False))()
        self.assertFalse(LinkManager.needs_l2_link(object.__new__(LinkManager), peer))


class TestNMinus(unittest.TestCase):
    def test_tnn_polls_popt_answers_at_once(self):
        first, answer = NMINUS[0], NMINUS[1]
        self.assertEqual((first['sender'], first['ctl']), ('tnn', 0x13))
        self.assertEqual((answer['sender'], answer['ctl']), ('popt', 0x03))
        self.assertLess(answer['t'] - first['t'], 1.0)
        self.assertEqual(bytes.fromhex(answer['info']), codec.encode_nodes_header('POPALI'))
        self.assertTrue(all(f['ctl'] == 0x13 for f in NMINUS if f['sender'] == 'tnn'))

    def test_30_min_cycle_and_obc(self):
        tnn = [f['t'] for f in NMINUS if f['sender'] == 'tnn' and len(f['info']) > 14]
        polls = [f['t'] for f in NMINUS if f['sender'] == 'tnn']
        self.assertEqual(round(tnn[-1] - polls[0]), 1800)
        self.assertEqual(DEFAULT_PARAMS['broadcast'], 30)
        self.assertGreaterEqual(OBC_BRO, 2 * 30)

    def test_neighbour_quality_and_echo(self):
        popt = codec.decode_nodes_broadcast(bytes.fromhex(NMINUS[3]['info']), POPT)
        tnn = codec.decode_nodes_broadcast(bytes.fromhex(NMINUS[4]['info']), TNN)
        self.assertEqual(popt['node_nb_list'][TNN]['qual'], 251)
        self.assertEqual(tnn['node_nb_list'][POPT]['qual'], 251)
        self.assertEqual(tnn['node_nb_list'][POPT]['best_neighbor_call'], POPT)    # echo: receiver drops it
        self.assertEqual(tnn['node_id'], 'TNNALI')


if __name__ == '__main__':
    unittest.main()
