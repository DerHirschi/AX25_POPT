"""CLI command aliases and local stations (user decision N18, KOORDINATION>CLI-22)."""
import cli  # noqa: F401
import unittest
from unittest.mock import MagicMock, patch

from cli import cli_alias
from cli_fake import make_cli

STATIONS = [dict(call='MD2BOX', alias='BBS', cli='BOX', hidden=False, enabled=True),
            dict(call='MD2SAW', alias='SAW', cli='MCAST', hidden=True, enabled=True),
            dict(call='MD2OFF', alias='OFF', cli='NODE', hidden=False, enabled=False),
            dict(call='MD2NOC', alias='', cli='NO-CLI', hidden=False, enabled=True)]

UNKNOWN = 'not know|Invalid command'      # the node answers like TNN (TNN B C10)


class FakeEngine:
    """ Stands in for DEV-NetRom's engine.local_connect / local_stations (feature/netrom 53fbc874). """
    def __init__(self, result=None):
        self.calls = []
        self.result = result

    def local_stations(self):
        return list(STATIONS)

    def local_connect(self, conn, dest):
        self.calls.append(dest)
        st = next((st for st in STATIONS if dest in (st['call'], st['alias'])), None)
        if st is None:
            return None, ''
        if not st['enabled']:
            return None, f"*** Failure with {st['alias']}:{st['call']}"
        return self.result if self.result is not None else (object(), '')


def run(c, line):
    """ One input line through the real command finder (no prefix CLIs). """
    words = line.split(' ')
    c._cmd = words[0].upper().encode()
    c.set_parameter([w.encode() for w in words[1:]])
    return c._find_cmd()


class TestAliasModule(unittest.TestCase):
    def test_normalize(self):
        cfg = cli_alias.normalize_alias_cfg({
            'node': {'bbs': ' C   MD2BOX ', 'BAD WORD': 'MH', 'X': '', 'LOOP': 'loop 1', 'N': 'MH\rQUIT'},
            'BOX': 'no dict', '1x': {'A': 'MH'}})
        self.assertEqual(cfg, {'NODE': {'BBS': 'C MD2BOX'}})
        self.assertEqual(cli_alias.normalize_alias_cfg(None), {})
        self.assertEqual(cli_alias.norm_expansion('x' * 80), '')
        self.assertEqual(cli_alias.norm_expansion('//SYS'), '')

    def test_check_alias(self):
        commands = {'MH': 0, 'MONITOR': 3, 'NODES': 1, 'CONNECT': 1}
        self.assertEqual(cli_alias.check_alias('MH', commands), 'MH')
        # N99: only a full command name wins; an abbreviation is replaced by the alias (with warning)
        self.assertEqual(cli_alias.check_alias('mh', commands), 'MH')
        self.assertEqual(cli_alias.check_alias('NOD', commands), '')
        self.assertEqual(cli_alias.check_alias('BBS', commands), '')
        self.assertEqual(cli_alias.abbreviated_by('m', commands), ['MH', 'MONITOR'])
        self.assertEqual(cli_alias.abbreviated_by('NOD', commands), ['NODES'])
        self.assertEqual(cli_alias.abbreviated_by('MH', commands), [])
        self.assertEqual(cli_alias.abbreviated_by('BBS', commands), [])

    def test_set_del(self):
        cfg = cli_alias.set_alias({}, 'NODE', 'bbs', 'c md2box')
        self.assertEqual(cfg, {'NODE': {'BBS': 'c md2box'}})
        self.assertRaises(ValueError, cli_alias.set_alias, cfg, 'NODE', 'BBS', '')
        self.assertRaises(ValueError, cli_alias.set_alias, cfg, 'NODE', 'BBS', 'BBS x')
        self.assertEqual(cli_alias.del_alias(cfg, 'NODE', 'BBS'), {})
        self.assertEqual(cli_alias.del_alias(cfg, 'BOX', 'BBS'), cfg)


class TestAliasCli(unittest.TestCase):
    def cli(self, typ='NODE', **kw):
        c, sent = make_cli(typ, **kw)
        c._port_handler = MagicMock()
        c._port_handler.get_routing_engine.return_value = self.link
        return c, sent

    def setUp(self):
        self.cfg = {'NODE': {'BBS': 'C MD2BOX', 'M': 'MH', 'HI': 'ECHO hello'}}
        self.link = FakeEngine()
        self.patches = [patch('cfg.popt_config.POPT_CFG.get_cli_alias_cfg', create=True,
                              side_effect=lambda: self.cfg),
                        patch('cfg.popt_config.POPT_CFG.set_cli_alias_cfg', create=True,
                              side_effect=self._set),
                        patch('cfg.popt_config.POPT_CFG.request_save', create=True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _set(self, cfg):
        self.cfg = cfg

    def test_change_requests_save(self):
        from cfg.popt_config import POPT_CFG
        c, _ = self.cli('NODE', sysop=True)
        run(c, 'ALIAS + XY MH')
        self.assertIn('XY', self.cfg['NODE'])
        POPT_CFG.request_save.assert_called_once_with()
        run(c, 'ALIAS - XY')
        self.assertEqual(POPT_CFG.request_save.call_count, 2)

    def test_tnn_syntax_without_plus_minus(self):
        """ Audit T11, handbook 1.79mh05: ALIAS <name> <command> sets, ALIAS <name> removes (sysop) """
        c, _ = self.cli('NODE', sysop=True)
        self.assertIn('FUNKRUF = C MD2BOX', run(c, 'ALIAS funkruf C MD2BOX'))
        self.assertEqual(self.cfg['NODE']['FUNKRUF'], 'C MD2BOX')
        self.assertIn('removed', run(c, 'ALIAS funkruf'))
        self.assertNotIn('FUNKRUF', self.cfg['NODE'])
        self.assertIn('no alias', run(c, 'ALIAS funkruf'))            # TNN: complaint, nothing else
        self.assertIn('command MH wins', run(c, 'ALIAS MH ECHO x'))
        self.assertEqual(self.cfg['NODE']['M'], 'MH')

    def test_tnn_syntax_user(self):
        c, _ = self.cli('NODE')
        self.assertIn('SYS', run(c, 'ALIAS XY MH').upper())             # setting stays sysop only
        self.assertNotIn('XY', self.cfg['NODE'])
        self.assertEqual(run(c, 'ALIAS BBS'), run(c, 'ALIAS'))            # one word: the list, nothing removed
        self.assertIn('BBS', self.cfg['NODE'])

    def test_alias_runs_expansion_with_extra_words(self):
        c, _ = self.cli('NODE')
        out = run(c, 'HI there')
        self.assertEqual(out, 'hello there\r')

    def _mh_stub(self, c):
        c._my_heard_cmds.cmd_mh = MagicMock(return_value='MHLIST')
        c._command_set['MH'] = (c._command_set['MH'][0], c._my_heard_cmds.cmd_mh) + tuple(c._command_set['MH'][2:])

    def test_exact_alias_wins_over_abbreviation(self):
        """ N99 (user: 'ja aber nicht case sensitiv'): alias M -> the alias, any case; MH stays MH """
        self.cfg = {'NODE': {'M': 'ECHO mailbox', 'MAIL': 'ECHO mail'}}
        c, _ = self.cli('NODE')
        self._mh_stub(c)
        for word in ('M', 'm'):
            self.assertEqual(run(c, word), 'mailbox\r', word)
        for word in ('MAIL', 'mail', 'Mail'):
            self.assertEqual(run(c, word), 'mail\r', word)
        for word in ('MH', 'mh', 'Mh'):
            self.assertEqual(run(c, word), 'MHLIST', word)

    def test_hidden_command_beats_alias(self):
        """ KOORDINATION>CLI-69 B4: CONVE/CONVER are CONVERS (hidden, from CONVE on), never an alias """
        commands = {'CONV': 4, 'CONVERS': 5, 'MH': 0}
        for word in ('CONVE', 'conver', 'CONVERS'):
            self.assertEqual(cli_alias.check_alias(word, commands, ['CONVERS']), 'CONVERS', word)
        self.assertEqual(cli_alias.check_alias('CONVX', commands, ['CONVERS']), '')
        self.assertEqual(cli_alias.check_alias('M', commands, ['CONVERS']), '')     # N99 unchanged
        self.cfg = {'NODE': {'CONVE': 'ECHO alias'}}
        c, _ = self.cli('NODE')
        self.assertIn('CONVERS', c.hidden_cmds())
        self.assertFalse(c._alias_word_wins('CONVE'))
        self.assertNotEqual(run(c, 'CONVE'), 'alias\r')

    def test_without_alias_m_is_unchanged(self):
        self.cfg = {'NODE': {'MAIL': 'ECHO mail'}}
        c, _ = self.cli('NODE')
        self._mh_stub(c)
        self.assertIn('MH MONITOR', run(c, 'M'))
        self.assertIn('MH MONITOR', run(c, 'm'))
        self.assertEqual(run(c, 'MH'), 'MHLIST')
        self.cfg = {}
        self.assertIn('MH MONITOR', run(c, 'M'))

    def test_full_command_name_never_an_alias(self):
        self.cfg = {'NODE': {'MH': 'ECHO never'}}           # e.g. written by hand into the config
        c, _ = self.cli('NODE')
        self._mh_stub(c)
        self.assertEqual(run(c, 'mh'), 'MHLIST')

    def test_sysop_gets_a_warning(self):
        self.cfg = {}
        c, _ = self.cli('NODE', sysop=True)
        out = run(c, 'ALIAS + m C MD2BOX')
        self.assertIn('M = C MD2BOX', out)
        self.assertIn('Warning: M no longer abbreviates', out)
        self.assertIn('MH', out)
        self.assertIn('MONITOR', out)
        self.assertIn('command MH wins', run(c, 'ALIAS + mh ECHO x'))
        self.assertNotIn('MH', self.cfg['NODE'])
        self.assertNotIn('Warning', run(c, 'ALIAS + BBS C MD2BOX'))
        c2, _ = self.cli('NODE')
        self.assertIn('SYS', run(c2, 'ALIAS + Q ECHO x').upper())       # only the sysop
        self.assertNotIn('Q', self.cfg['NODE'])

    def test_alias_to_local_station(self):
        c, _ = self.cli()
        c.change_cli_state = MagicMock()
        out = run(c, 'BBS')
        self.assertEqual(out, '')
        self.assertEqual(self.link.calls, ['MD2BOX'])
        c.change_cli_state.assert_called_once_with(4)      # like cli_l4_connect

    def test_user_example_bbs_not_shadowed(self):
        """ KOORDINATION>CLI-23: the user's example 'BBS' in the NODE CLI is hit by no command
            and no abbreviation, with every right of the NODE CLI. """
        c, _ = self.cli(sysop=True)
        commands = {name: entry[0] for name, entry in c._command_set.items()}
        self.assertEqual(cli_alias.check_alias('BBS', commands), '')
        from cli.cli_help.registry import resolve_cmd
        self.assertEqual(resolve_cmd('BBS', list(c._command_set), lambda n: c._command_set[n][0]), [])
        self.assertIn('BBS = C MD2BOX', run(c, 'ALIAS + BBS C MD2BOX'))

    def test_local_station_by_alias_without_config(self):
        self.cfg = {}
        c, _ = self.cli('NODE')
        self.assertEqual(run(c, 'SAW'), '')               # hidden: still reachable
        self.assertEqual(run(c, 'md2box'), '')
        self.assertEqual(self.link.calls, ['SAW', 'MD2BOX'])

    def test_c_to_local_station_and_c_excl(self):
        c, _ = self.cli('NODE')
        self.assertEqual(run(c, 'C BBS'), '')
        self.assertEqual(self.link.calls, ['BBS'])
        c._cmd_connect_exclusive = MagicMock(return_value='AX25')
        c._command_set['C!'] = (c._command_set['C!'][0], c._cmd_connect_exclusive) + tuple(c._command_set['C!'][2:])
        self.assertEqual(run(c, 'C! MD2BOX'), 'AX25')
        self.assertEqual(self.link.calls, ['BBS'])

    def test_refused_local_connect(self):
        c, _ = self.cli()
        self.assertIn('*** Failure with OFF:MD2OFF', run(c, 'OFF'))
        self.link.result = (None, '*** Failure with BBS:MD2BOX')
        self.assertIn('*** Failure with BBS:MD2BOX', run(c, 'C BBS'))

    def test_unknown_word_stays_unknown(self):
        c, _ = self.cli('NODE')
        self.assertRegex(run(c, 'XYZZY'), UNKNOWN)
        self.assertEqual(self.link.calls, ['XYZZY'])     # the core says: no local station

    def test_local_needs_connect_right(self):
        c, _ = self.cli('NODE', allowed=['QUIT', 'BYE', 'HELP'])
        self.assertRegex(run(c, 'SAW'), UNKNOWN)
        self.assertEqual(self.link.calls, [])

    def test_alias_has_users_rights(self):
        c, _ = self.cli('NODE', allowed=['QUIT', 'BYE', 'HELP'])
        self.assertRegex(run(c, 'HI'), UNKNOWN)           # ECHO not allowed

    def test_no_alias_chain(self):
        self.cfg = {'NODE': {'A1': 'A2', 'A2': 'ECHO x'}}
        c, _ = self.cli('NODE')
        self.assertRegex(run(c, 'A1'), UNKNOWN)

    def test_sysop_prefix(self):
        c, _ = self.cli('SYSOP')
        c._input = b'//SAW\r'
        c._last_line = b''
        self.assertTrue(c._is_prefix())
        self.assertEqual(c._find_cmd(), '')
        self.assertEqual(self.link.calls, ['SAW'])

    def test_alias_list(self):
        c, _ = self.cli('NODE')
        out = run(c, 'ALIAS')
        self.assertIn('BBS        C MD2BOX', out)
        self.assertIn('BBS:MD2BOX(BOX)', out)
        self.assertNotIn('MD2SAW', out)                 # hidden for users
        self.assertNotIn('MD2OFF', out)                 # switched off
        self.assertNotIn('MD2NOC', out)                 # no CLI: not reachable
        c, _ = self.cli(sysop=True)
        out_sysop = run(c, 'ALIAS')
        self.assertIn('SAW:MD2SAW(MCAST)*', out_sysop)
        self.assertIn('OFF:MD2OFF(NODE)-', out_sysop)
        for line in out.split('\r'):
            self.assertLessEqual(len(line), 79)

    def test_alias_change_needs_sysop(self):
        c, _ = self.cli('NODE')
        self.assertIn('Sysop login', run(c, 'ALIAS + X1 MH'))
        self.assertNotIn('X1', self.cfg['NODE'])

    def test_alias_change_as_sysop(self):
        c, _ = self.cli('NODE', sysop=True)
        self.assertIn('X1 = MH 1', run(c, 'ALIAS + x1 MH 1'))
        self.assertEqual(self.cfg['NODE']['X1'], 'MH 1')
        self.assertIn('command MH wins', run(c, 'ALIAS + MH LMH'))
        self.assertIn('X1 removed', run(c, 'ALIAS - X1'))
        self.assertNotIn('X1', self.cfg['NODE'])
        self.assertIn('no alias', run(c, 'ALIAS - X1'))


class TestBoxAliasOnly(unittest.TestCase):
    """ User decision N18/7 (KOORDINATION>CLI-25): no C/C! in the BBS; the only way to another
        own station is an alias the sysop set up. Factory default: no way out. """
    def setUp(self):
        self.cfg = {}
        self.link = FakeEngine()
        self.patches = [patch('cfg.popt_config.POPT_CFG.get_cli_alias_cfg', create=True,
                              side_effect=lambda: self.cfg)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def box(self, **kw):
        c, _ = make_cli('BOX', **kw)
        c._port_handler = MagicMock()
        c._port_handler.get_routing_engine.return_value = self.link
        c.change_cli_state = MagicMock()
        return c

    def test_factory_default_closed(self):
        c = self.box()
        self.assertNotIn('CONNECT', c.get_allowed_cmds())
        self.assertNotIn('C!', c.get_allowed_cmds())
        for word in ('BBS', 'MD2BOX', 'SAW'):
            self.assertRegex(run(c, word), UNKNOWN)
        self.assertEqual(self.link.calls, [])

    def test_sysop_alias_is_the_way_out(self):
        self.cfg = {'BOX': {'NODE': 'C MD2BOX', 'FAR': 'C MD1ABC', 'EX': 'C! MD2BOX', 'LS': 'CSTAT'}}
        c = self.box()
        self.assertEqual(run(c, 'NODE'), '')                       # no CONNECT right needed
        self.assertEqual(self.link.calls, ['MD2BOX'])
        c.change_cli_state.assert_called_once_with(4)
        self.assertIn('Only local stations', run(c, 'FAR'))        # never AX.25 from the BBS
        self.assertIn('Only local stations', run(c, 'EX'))
        self.assertEqual(self.link.calls, ['MD2BOX', 'MD1ABC'])
        c._statistics_cmds.cmd_cstat = MagicMock(return_value='CSTATOUT')
        entry = c._command_set['CSTAT']
        c._command_set['CSTAT'] = (entry[0], c._statistics_cmds.cmd_cstat) + tuple(entry[2:])
        self.assertEqual(run(c, 'LS'), 'CSTATOUT')                 # other aliases: normal commands

    def test_no_c_in_bbs_even_with_the_right(self):
        c = self.box(allowed=['QUIT', 'BYE', 'CONNECT', 'C!'])
        for line in ('C MD2BOX', 'C BBS', 'C! MD2BOX', 'C MD1ABC 1'):
            self.assertIn('Only local stations', run(c, line), line)
        self.assertEqual(self.link.calls, [])

    def test_alias_list_in_bbs(self):
        self.cfg = {'BOX': {'NODE': 'C MD2BOX'}}
        out = run(self.box(), 'ALIAS')
        self.assertIn('NODE       C MD2BOX', out)
        self.assertNotIn('Local', out)                             # no station by name in the BBS
        self.assertIn('Local', run(self.box(sysop=True), 'ALIAS'))

    def test_node_alias_to_local_without_connect_right(self):
        self.cfg = {'NODE': {'BBS': 'C MD2BOX'}}
        c, _ = make_cli('NODE', allowed=['QUIT', 'BYE', 'HELP'])
        c._port_handler = MagicMock()
        c._port_handler.get_routing_engine.return_value = self.link
        c.change_cli_state = MagicMock()
        self.assertEqual(run(c, 'BBS'), '')                        # released by the sysop
        self.assertRegex(run(c, 'SAW'), UNKNOWN)                   # no auto target without CONNECT
        self.assertEqual(self.link.calls, ['MD2BOX'])


class TestWithoutLocalLink(unittest.TestCase):
    def test_nothing_changes(self):
        """ Engine without local_connect (ai-dev before 53fbc874) or no engine: C and unknown
            words behave as before. """
        for engine in (None, object()):
            c, _ = make_cli('NODE')
            c._port_handler = MagicMock()
            c._port_handler.get_routing_engine.return_value = engine
            c.set_parameter([b'BBS'])
            self.assertIsNone(c._connect_local())
            self.assertRegex(run(c, 'BBS'), UNKNOWN)


if __name__ == '__main__':
    unittest.main()
