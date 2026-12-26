import cli  # noqa: F401  (import order)
"""
R69 (user decision 26.12.): the BPQ32 forms of the node command C (WEITER_CONNECT.md 2.4).
- A last word exactly 'S' (BPQ stay flag) is taken and dropped, never read as a digi. The way back to this node
  on the target's DISC is how PoPT works anyway (link_disco, '*** Reconnected to').
- A first word of 1-2 digits is the port, when that port exists: 'C 1 <call> [digis] [S]' is the PoPT form
  'C <call> [digis] 1'. A port that is not there: the clear 'invalid port' answer, nothing is connected.
- Only exactly 'S': 'S1' stays a digi, a CB call without digit stays a call / digi.
Counter-check: before R69 'C MD3DIG S' was 'bad digi S' and 'C 1 MD3DIG' 'bad call'. Calls made up (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from test_cli_dup_digi import TestConnectDuplicateDigi
from test_routing_cli import make_node_cli, tnn_like_engine


class TestBpqForms(TestConnectDuplicateDigi):
    def ok(self, *words):
        out, nc = self.connect(*words)
        nc.assert_called_once()
        kw = nc.call_args.kwargs
        return kw['dest_call'], kw['via_calls'], kw['port_id'], out

    def test_plain_unchanged(self):
        self.assertEqual(self.ok('MD3DIG')[:3], ('MD3DIG', [], -1))
        self.assertEqual(self.ok('MD3DIG', '2')[:3], ('MD3DIG', [], 2))
        self.assertEqual(self.ok('MD3DIG', 'MD5DIG', '2')[:3], ('MD3DIG', ['MD5DIG'], 2))

    def test_stay_flag(self):
        self.assertEqual(self.ok('MD3DIG', 'S')[:3], ('MD3DIG', [], -1))
        self.assertEqual(self.ok('md3dig', 's')[:3], ('MD3DIG', [], -1))
        self.assertEqual(self.ok('MD3DIG', 'MD5DIG', '2', 'S')[:3], ('MD3DIG', ['MD5DIG'], 2))

    def test_port_first(self):
        self.assertEqual(self.ok('2', 'MD3DIG')[:3], ('MD3DIG', [], 2))
        self.assertEqual(self.ok('2', 'MD3DIG', 'S')[:3], ('MD3DIG', [], 2))
        self.assertEqual(self.ok('0', 'MD3DIG', 'MD5DIG', 'S')[:3], ('MD3DIG', ['MD5DIG'], 0))
        self.assertEqual(self.ok('02', 'MD3DIG', 'VIA', 'MD5DIG', 'S')[:3], ('MD3DIG', ['MD5DIG'], 2))

    def test_unknown_port_first(self):
        out, nc = self.connect('9', 'MD3DIG', 'S')
        nc.assert_not_called()
        self.assertIn('Invalid port', out)
        self.assertNotIn('Busy', out)

    def test_only_exactly_s(self):
        """ 'S1' is a digi; a CB call without digit stays the call and takes the flag """
        self.assertEqual(self.ok('MD3DIG', 'S1')[:3], ('MD3DIG', ['S1'], -1))
        self.assertEqual(self.ok('MD3DIG', 'SS')[:3], ('MD3DIG', ['SS'], -1))
        self.assertEqual(self.ok('CBNODE', 'S')[:3], ('CBNODE', [], -1))
        self.assertEqual(self.ok('CBNODE', 'CBDIGI', 'S')[:3], ('CBNODE', ['CBDIGI'], -1))
        out, nc = self.connect('S')                    # 'C S': a destination S, never the flag
        nc.assert_not_called()

    def test_numeric_cb_call_first(self):
        """ CB calls of digits ('12' is a call): no such port -> the destination as before; a port at the end
            keeps the PoPT form; '123' is never a port """
        self.assertEqual(self.ok('12', 'MD3DIG')[:3], ('12', ['MD3DIG'], -1))
        self.assertEqual(self.ok('12', 'MD3DIG', '0')[:3], ('12', ['MD3DIG'], 0))
        out, nc = self.connect('2', 'MD3DIG', '0')     # a port at the end: '2' is the destination, no call
        nc.assert_not_called()
        self.assertEqual(self.ok('123', 'MD3DIG', 'S')[:3], ('123', ['MD3DIG'], -1))

    def test_only_one_flag_and_one_port(self):
        """ 'S S': the second S is a digi word again (refused as a bad digi) """
        out, nc = self.connect('MD3DIG', 'S', 'S')
        nc.assert_not_called()
        self.assertIn('S', out)


class TestNodeCliWays(unittest.TestCase):
    """ the node CLI reads the parameters for its own ways (local station, NET/ROM L4) before the base C """
    def test_routed_connect_with_stay_flag(self):
        eng = tnn_like_engine()
        session = SimpleNamespace(to_call_str='MDD2DD', dest_alias='mdd2dd', port_id=0)
        eng.cli_l4_connect = MagicMock(return_value=(session, ''))
        cli = make_node_cli(engine=eng)
        cli.set_parameter([b'mdd2dd', b'S'])
        self.assertIn('Interlink setup (', cli._cmd_connect())
        eng.cli_l4_connect.assert_called_once()

    def test_port_first_is_never_routed(self):
        eng = tnn_like_engine()
        eng.cli_l4_connect = MagicMock()
        cli = make_node_cli(engine=eng)
        cli._port_handler = MagicMock()
        cli._port_handler.get_all_ports.return_value = {0: object()}
        cli.set_parameter([b'0', b'MDD2DD', b'S'])
        cli._bpq_connect_form()
        self.assertEqual(cli._parameter, [b'MDD2DD', b'0'])
        self.assertEqual(cli._routing_cmds.connect_routed(cli._parameter), '')
        eng.cli_l4_connect.assert_not_called()
        self.assertIsNone(cli._bpq_connect_form())      # once per line: no second change
        self.assertEqual(cli._parameter, [b'MDD2DD', b'0'])


del TestConnectDuplicateDigi

if __name__ == '__main__':
    unittest.main()
