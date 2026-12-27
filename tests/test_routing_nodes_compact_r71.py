"""
R71 PRIO 95 (KOORDINATION, user 2026-12-26): NODES and DEST at the node prompt save bytes on the air, like MH, LMH,
AXIP and the DX list since R66 (test_cli_mh_compact_r66): columns as wide as this output needs, aligned, no blank
at a line end, at most 79 characters. Byte limits for 20 nodes as a ratchet (TNN raster before: see OLD_BYTES).
Invented calls MD<n>xxx.
"""
import re
import unittest

from core.routing import cli_view
from core.routing.constants import INP, DEFAULT_PARAMS
from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer

OLD_BYTES = {'N': 400, 'N*': 556, 'D': 37, 'D*': 539}      # the TNN raster of R70 for the same 20 nodes
LIMITS = {'N': 345, 'N*': 485, 'D': 40, 'D*': 370}


def engine():
    eng = RoutingEngine(popt_handler=None)
    eng.enabled = True
    eng.node_call, eng.alias = 'MD1NOD', 'NOD1'
    eng.params = dict(DEFAULT_PARAMS)
    eng.db.max_nodes = 200
    peer = Peer(dict(call='MD2NBR', alias='NBR2', port_id=3, typ=INP))
    eng.db.set_peers([peer])
    peer._apply_type(INP)
    peer.conn = object()
    peer.link_state = 'up'
    peer.quality = 2
    peer.my_quality = peer.his_quality = 20
    for i in range(20):
        call = f'MD{i % 9 + 1}{"ABCDEFGHIJKLMNOPQRST"[i]}{"X" * (i % 3)}' + ('-%d' % (i % 16) if i % 3 else '')
        node = eng.db.add_route(peer, call, 10 + i * 37 % 200)
        node.alias = ('A' + 'BCDEF'[: i % 6]) if i % 5 else ''
        eng.db.update_lt(peer, call, 1)
    return eng


def outputs():
    eng = engine()
    return {'N': cli_view.show_nodes(eng, '')[0], 'N*': cli_view.show_nodes(eng, '*')[0],
            'D': cli_view.show_nodes(eng, '', dest=True)[0], 'D*': cli_view.show_nodes(eng, '*', dest=True)[0]}


def lines(text):
    return [line for line in text.split('\r') if line]


class TestCompactNodes(unittest.TestCase):
    def setUp(self):
        self.out = outputs()

    def test_no_blank_at_a_line_end_and_79(self):
        for name, text in self.out.items():
            for line in lines(text):
                self.assertFalse(line.endswith(' '), f'{name}: {line!r}')
                self.assertLessEqual(len(line), 79, f'{name}: {line!r}')

    def test_byte_ratchet(self):
        for name, text in self.out.items():
            self.assertLessEqual(len(text.encode()), LIMITS[name], name)

    def test_every_node_once(self):
        for name in ('N', 'N*', 'D*'):
            text = self.out[name]
            self.assertEqual(len(re.findall(r'MD\d[A-T]', text.split('\r', 1)[1].upper())), 20, (name, text))

    def test_columns_aligned(self):
        """ the calls of one column start at the same place (alias right, call left aligned); D *: the SSID range
        after the base call at the same place """
        for name, pattern in (('N', r'MD\d[A-T]'), ('N*', r'MD\d[A-T]'), ('D*', r' \d+-\d+')):
            columns = {}
            for line in lines(self.out[name])[1:]:
                for k, m in enumerate(re.finditer(pattern, line)):
                    columns.setdefault(k, set()).add(m.start())
            self.assertGreater(len(columns), 1, name)
            self.assertEqual([len(v) for v in columns.values()], [1] * len(columns), (name, columns))

    def test_quality_and_port(self):
        for line in lines(self.out['N*'])[1:]:
            self.assertRegex(line, r' \d+/3( |$)', line)
        for line in lines(self.out['D*'])[1:]:          # no FlexNet way in this picture: '-/-'
            self.assertRegex(line, r' -/-( |$)', line)


if __name__ == '__main__':
    unittest.main()
