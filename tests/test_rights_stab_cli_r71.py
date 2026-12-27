import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R71 #13 (N107 b): CLI STAB - the stability report for sysops of neighbour nodes, read only.

Rights: the own sysop (SYS) and a level with STAB (the option "everybody") through the normal rights; on top
rights_manager.stab_reader: a routing neighbour (on every way alike), or the user DB sysop (Sysop_Call) of a
neighbour's entry. Never a telnet guest, a call taken over by an alias, or a blocked station. The report
(core/routing/stab_report.py): at most 20 lines, node calls only - no ports, addresses or users.
Calls invented (MD<n>xxx), addresses RFC 5737; nothing is written to data/.
"""
import re
import time
import unittest
from unittest import mock

from cli.cli_const import CLI_DEF_CMD_NODE, CLI_DEF_CMD_SYSOP, STAB_CMD
from cli_fake import allowed_full, make_cli
from core.routing import stab_report
from UserDB import rights_manager as rm

from test_rights_net_admin_r68 import _client, _FakeDB

NBR = ['MD2NBR', 'MD3NBR-7']


class TestStabReader(unittest.TestCase):

    def setUp(self):
        self.glb = {'default_level': 'basic', 'block_list': []}
        nbr = _client('MD2NBR')
        nbr.Sysop_Call = 'MD4SYS'
        self.db = _FakeDB({'MD2NBR': nbr, 'MD4SYS': _client('MD4SYS'), 'MD5BAD': _client('MD5BAD', blocked=True)})

    def reader(self, call, neighbours=NBR):
        return rm.stab_reader(call, neighbours, self.db, self.glb)

    def test_neighbour(self):
        self.assertEqual(self.reader('MD2NBR'), 'neighbour')
        self.assertEqual(self.reader('MD2NBR-3'), 'neighbour')          # another SSID of the node
        self.assertEqual(self.reader('md3nbr'), 'neighbour')            # neighbour listed with an SSID

    def test_the_way_does_not_count(self):
        """N107 b names the sysops of neighbour nodes, not a way: no way argument at all (test_node_conn_matrix)"""
        import inspect
        self.assertNotIn('l4', inspect.signature(rm.stab_reader).parameters)

    def test_node_sysop_from_the_user_db(self):
        self.assertEqual(self.reader('MD4SYS'), 'node_sysop')
        self.assertEqual(self.reader('MD4SYS-9'), 'node_sysop')

    def test_others_get_nothing(self):
        self.assertEqual(self.reader('MD9USR'), '')
        self.assertEqual(self.reader('MD4SYS', neighbours=['MD3NBR']), '')   # sysop of no neighbour
        self.assertEqual(self.reader('MD2NBR', neighbours=[]), '')

    def test_blocked(self):
        self.assertEqual(self.reader('MD5BAD', neighbours=['MD5BAD']), '')
        self.glb['block_list'] = ['MD2NBR']
        self.assertEqual(self.reader('MD2NBR'), '')

    def test_error_is_no(self):
        broken = mock.Mock()
        broken.get_entry.side_effect = RuntimeError('broken')
        self.assertEqual(rm.stab_reader('MD4SYS', NBR, broken, self.glb), '')


class TestStabReport(unittest.TestCase):

    SNAP = {'mode': 'observe', 'held': 0, 'demoted': 1, 'nbr': {
        'MD2NBR|3': {'tnn64': 2, 'p3': 1, 'p4': 0, 'p5': 0, 'out_refused': 0, 'flood': 0, 'hold_unreach': 0,
                     'hold_s': 0, 'demoted': True},
        'MD2NBR|7': {'tnn64': 1, 'p3': 0, 'p4': 0, 'p5': 0, 'out_refused': 4, 'flood': 0, 'hold_unreach': 0,
                     'hold_s': 0, 'demoted': False},
        'MD3NBR|1': {'tnn64': 0, 'p3': 0, 'p4': 0, 'p5': 0, 'out_refused': 0, 'flood': 2, 'hold_unreach': 0,
                     'hold_s': 0, 'demoted': False},
    }}
    FLAPS = [('MD6DST', 9, 'MD2NBR'), ('MD7DST-2', 3, 'MD3NBR')] + [(f'MD8D{i:02d}', 1, 'MD2NBR')
                                                                      for i in range(30)]

    def rep(self, *words, snap=None):
        return stab_report.report('NOD:MD1NOD', list(words), self.FLAPS, self.SNAP if snap is None else snap,
                                  {'MD6DST': 'DST6'}.get)

    def lines(self, text):
        return text.rstrip('\r').split('\r')

    def test_default_has_both_parts_and_fits(self):
        text = self.rep()
        lines = self.lines(text)
        self.assertLessEqual(len(lines), stab_report.LINES_MAX)
        self.assertIn('DST6:MD6DST', text)
        self.assertIn('mode observe', lines[0])
        nbr = [line for line in lines if line.startswith('MD2NBR ')]
        self.assertEqual(len(nbr), 1, 'the ports of one neighbour are summed into one row')
        self.assertIn('demoted', nbr[0])
        self.assertIn('out_refused 4', nbr[0])
        for line in lines:
            self.assertLessEqual(len(line), 79)

    def test_privacy_no_ports_no_addresses(self):
        for words in ((), ('D',), ('N',), ('MD2NBR',)):
            text = self.rep(*words)
            self.assertNotRegex(text, r'\|\d', 'a port of the snapshot key')
            self.assertNotRegex(text, r'\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b')
            self.assertNotIn('port', text.lower())

    def test_parts(self):
        self.assertNotIn('Neighbour', self.rep('D'))
        self.assertNotIn('Destination', self.rep('N'))
        self.assertLessEqual(len(self.lines(self.rep('D'))), stab_report.LINES_MAX)
        one = self.rep('MD2NBR')
        self.assertIn('Neighbour MD2NBR: suspect 4, demoted', one)
        self.assertIn('Destination', self.rep('md6dst'))
        self.assertIn('no flaps', self.rep('MD9XXX'))
        self.assertEqual(self.rep('?'), stab_report.SYNTAX)

    def test_off_and_empty(self):
        text = stab_report.report('MD1NOD', [], [], {}, None)
        self.assertIn('mode off', text)
        self.assertIn('No unstable destinations', text)
        self.assertIn('No suspect neighbours', text)


class _Peer:
    def __init__(self, call):
        self.call = call


def _engine():
    eng = mock.MagicMock()
    eng.enabled = True
    eng.node_call = 'MD1NOD'
    eng.alias = 'NOD'
    eng.db.peers = [_Peer(c) for c in NBR]
    eng.db.find_node.return_value = None
    eng.flap_report.return_value = ([('MD6DST', 2, 'MD2NBR')], 0)
    eng.stability.snapshot.return_value = {}
    return eng


class TestStabInTheCli(unittest.TestCase):
    """the command list of a NODE CLI: STAB on top only for a reader (cliMain._stab_reader)"""

    def cli(self, call='MD2NBR', uid='NR-12', allowed=None, sysop=False):
        c, sent = make_cli('NODE', allowed=allowed, call=call, sysop=sysop)
        c._connection.uid = uid
        c._connection.call_unproven = False
        c._connection.fixed_rights_level = ''
        c._port_handler.get_routing_engine.return_value = _engine()
        return c, sent

    def test_not_in_a_default_list(self):
        self.assertNotIn(STAB_CMD, CLI_DEF_CMD_NODE)
        self.assertNotIn(STAB_CMD, CLI_DEF_CMD_SYSOP)

    def test_neighbour_gets_it(self):
        c, _ = self.cli()
        with mock.patch.object(rm, 'stab_reader', return_value='neighbour') as reader:
            self.assertIn(STAB_CMD, c.get_allowed_cmds())
        args = reader.call_args[0]
        self.assertEqual(args[0], 'MD2NBR')
        self.assertEqual(sorted(args[1]), sorted(NBR))

    def test_plain_user_not(self):
        c, _ = self.cli(call='MD9USR', uid='AX-1')
        with mock.patch.object(rm, 'stab_reader', return_value=''):
            self.assertNotIn(STAB_CMD, c.get_allowed_cmds())

    def test_unproven_call_never(self):
        for attr, value in (('call_unproven', True), ('fixed_rights_level', 'telnet_guest')):
            with self.subTest(attr=attr):
                c, _ = self.cli()
                setattr(c._connection, attr, value)
                with mock.patch.object(rm, 'stab_reader', return_value='neighbour') as reader:
                    self.assertNotIn(STAB_CMD, c.get_allowed_cmds())
                reader.assert_not_called()

    def test_routing_off_never(self):
        c, _ = self.cli()
        c._port_handler.get_routing_engine.return_value = None
        with mock.patch.object(rm, 'stab_reader', return_value='neighbour'):
            self.assertNotIn(STAB_CMD, c.get_allowed_cmds())

    def test_a_level_with_stab_gives_it_to_everybody(self):
        c, _ = self.cli(call='MD9USR', uid='AX-1', allowed=allowed_full('NODE') + [STAB_CMD])
        with mock.patch.object(rm, 'stab_reader', return_value=''):
            self.assertIn(STAB_CMD, c.get_allowed_cmds())

    def test_command_answers_and_rate(self):
        c, _ = self.cli()
        routing = next(m for m in c._command_set.values() if getattr(m[1], '__name__', '') == 'cmd_stab')
        self.assertIsNotNone(routing)
        c._parameter = []
        first = routing[1]()
        self.assertIn('MD6DST', first)
        self.assertIn('at most once in 10 s', routing[1]())
        mod = routing[1].__self__
        mod._stab_last = time.monotonic() - stab_report.RATE_S - 1
        self.assertIn('MD6DST', routing[1]())
        self.assertNotRegex(first, re.escape('|'))


if __name__ == '__main__':
    unittest.main()
