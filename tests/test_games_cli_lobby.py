"""PRIO 79 L5: game lobby in the CLI (state 21), GAME INV/ACC/DEC/OPTIN from the command state,
online invitation through cli.offer_notice, neutral game names."""
import cli  # noqa: F401
import random
import unittest
from unittest.mock import patch

from cli.cli_commands import cli_cmd_game
from cli.cli_commands.cli_cmd_game import CliCmdGame
from games.game_manager import GameManager
from games.registry import find_game
from test_games_cli import make_cli, text

LOBBY = CliCmdGame.LOBBY_STATE_ID
TABLE = CliCmdGame.STATE_ID


class FakeUserDB:
    def __init__(self):
        self.levels = {}
        self.calls = []

    def get_game_invite(self, call):
        return self.levels.get(call.split('-')[0], 'off')

    def set_game_invite(self, call, level, by_owner=False):
        self.calls.append((call, level, by_owner))
        if level != 'off' and not by_owner:
            return False
        self.levels[call.split('-')[0]] = level
        return True


class TestLobbyCli(unittest.TestCase):
    def setUp(self):
        self.gm = GameManager(rng_factory=lambda: random.Random(5))
        p = patch('cli.cli_commands.cli_cmd_game.GAME_MANAGER', self.gm)
        p.start()
        self.addCleanup(p.stop)
        self.udb = FakeUserDB()
        self.pns = []
        lobby = self.gm.lobby
        lobby.opt_in = self.udb.get_game_invite
        lobby.set_opt_in = lambda c, lv: self.udb.set_game_invite(c, lv, by_owner=True)
        lobby.send_pn = lambda c, s, t: self.pns.append((c, s, t)) or True
        lobby._cli_hooks = True                  # keep these, not the hooks of the CLI
        self.real_notify = None

    def cli(self, call, allowed=('QUIT', 'POKER', 'MH', 'HELP')):
        return make_cli(call, allowed=allowed)

    def test_game_enters_lobby_and_exit(self):
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME\r')
        self.assertEqual(c.state_index, LOBBY)
        t = text(sent)
        self.assertIn('Spielelobby', t)
        self.assertFalse(t.endswith('>'))
        c.cli_exec(b'WHO\r')
        self.assertIn('MD1ABC', text(sent))
        c.cli_exec(b'EXIT\r')
        self.assertEqual(c.state_index, 1)
        self.assertTrue(text(sent).endswith('>'))
        self.assertNotIn('MD1ABC', self.gm.lobby.members)

    def test_chat_between_two_clis(self):
        a, sa = self.cli('MD1ABC')
        b, sb = self.cli('MD2XYZ')
        a.cli_exec(b'GAME\r')
        b.cli_exec(b'GAME\r')
        text(sa), text(sb)
        a.cli_exec(b"'hallo\r")
        self.assertIn('<MD1ABC> hallo', text(sb))

    def test_new_table_from_lobby_and_back(self):
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME\r')
        c.cli_exec(b'NEW C4 AI\r')
        self.assertEqual(c.state_index, TABLE)
        self.assertIn('Du bist am Zug.', text(sent))
        self.assertNotIn('MD1ABC', self.gm.lobby.members)
        self.assertIn(('MD1ABC', '*'), self.gm.lobby.present())
        c.cli_exec(b'EXIT\r')
        self.assertEqual(c.state_index, 1)

    def test_cli_command_from_lobby(self):
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME\r')
        text(sent)
        c.cli_exec(b'//GAME RULES C4\r')
        self.assertIn('Vierer-Reihe', text(sent))
        self.assertEqual(c.state_index, LOBBY)

    def test_disconnect_leaves_lobby(self):
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME\r')
        c._game_cmds.cleanup()
        self.assertNotIn('MD1ABC', self.gm.lobby.members)
        self.assertEqual(c.state_index, 1)

    def test_game_with_table_resumes(self):
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME C4 AI\r')
        c._game_cmds.cleanup()
        c2, s2 = self.cli('MD1ABC')
        c2.cli_exec(b'GAME\r')
        self.assertEqual(c2.state_index, TABLE)

    def test_optin_from_command_state(self):
        c, sent = self.cli('MD2XYZ-3')
        c.cli_exec(b'GAME OPTIN PN\r')
        self.assertIn('auch als PN', text(sent))
        self.assertEqual(self.udb.levels['MD2XYZ'], 'pn')
        self.assertEqual(self.udb.calls[-1][2], True)
        self.assertEqual(c.state_index, 1)

    def test_invite_pn_from_command_state(self):
        self.udb.levels['MD2XYZ'] = 'pn'
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME INV MD2XYZ CHESS\r')
        self.assertEqual(c.state_index, 1)
        self.assertIn('als PN', text(sent))
        self.assertEqual(self.pns[0][0], 'MD2XYZ')
        b, sb = self.cli('MD2XYZ')
        b.cli_exec(b'GAME ACC\r')
        self.assertEqual(b.state_index, TABLE)
        self.assertEqual(self.gm.tables[1].reserved, 'MD1ABC')

    def test_invite_off_stays_in_command_state(self):
        c, sent = self.cli('MD1ABC')
        c.cli_exec(b'GAME INV MD2XYZ CHESS\r')
        self.assertEqual(c.state_index, 1)
        self.assertIn('nimmt keine Einladungen an', text(sent))
        self.assertEqual(self.gm.tables, {})

    def test_decline_from_command_state(self):
        a, sa = self.cli('MD1ABC')
        b, sb = self.cli('MD2XYZ')
        b.cli_exec(b'GAME\r')
        a.cli_exec(b'GAME INV MD2XYZ CHESS\r')
        self.assertEqual(a.state_index, TABLE)
        self.assertIn('GAME', b.get_allowed_cmds())
        b.cli_exec(b'//GAME DEC\r')
        self.assertIn('abgelehnt', text(sa))


class TestOnlineNotice(unittest.TestCase):
    """ the hooks of the CLI: offer_notice (DEV-CLI, getattr) and the UserDB access """

    def setUp(self):
        with cli_cmd_game._CLIS_LOCK:
            cli_cmd_game._CLIS.clear()          # no CLIs of earlier tests
        self.gm = GameManager(rng_factory=lambda: random.Random(5))
        p = patch('cli.cli_commands.cli_cmd_game.GAME_MANAGER', self.gm)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def _real_conn(c):
        """ like a real incoming connection: it holds this CLI (cli._notice_target_ok, DEV-CLI) """
        c._connection.cli = c
        c._connection.is_incoming_conn = True
        c._connection.LINK_Connection = None      # not linked through to another station
        return c

    def test_notice_through_offer_notice(self):
        """ the real cli.offer_notice of r38: command state -> sent at once """
        b, sb = make_cli('MD2XYZ')
        self._real_conn(b)
        b._user_db = FakeUserDB()
        b._user_db.levels['MD2XYZ'] = 'online'
        self.gm.lobby._cli_hooks = False
        cli_cmd_game._install_lobby_hooks(self.gm, b)
        a, sa = make_cli('MD1ABC')
        sb.clear()
        a.cli_exec(b'GAME INV MD2XYZ C4\r')
        self.assertEqual(a.state_index, TABLE)
        got = text(sb)
        self.assertIn('Einladung von MD1ABC', got)
        self.assertIn('GAME ACC 1', got)
        b.cli_exec(b'GAME ACC 1\r')
        self.assertEqual(b.state_index, TABLE)
        self.assertEqual(self.gm.tables[1].state, 'run')

    def test_cli_replaced_on_its_connection_gets_nothing(self):
        """ _notice_target_ok false (the connection holds another CLI): no notice, no table """
        b, sb = make_cli('MD2XYZ')
        self._real_conn(b)
        b._connection.cli = object()
        b._user_db = FakeUserDB()
        b._user_db.levels['MD2XYZ'] = 'online'
        self.gm.lobby._cli_hooks = False
        cli_cmd_game._install_lobby_hooks(self.gm, b)
        a, sa = make_cli('MD1ABC')
        sb.clear()
        a.cli_exec(b'GAME INV MD2XYZ C4\r')
        self.assertEqual(a.state_index, 1)
        self.assertIn('nimmt keine', text(sa))
        self.assertEqual(text(sb), '')
        self.assertEqual(self.gm.tables, {})

    def test_outgoing_connection_gets_nothing(self):
        b, sb = make_cli('MD2XYZ')
        self._real_conn(b)
        b._connection.is_incoming_conn = False
        b._user_db = FakeUserDB()
        b._user_db.levels['MD2XYZ'] = 'online'
        self.gm.lobby._cli_hooks = False
        cli_cmd_game._install_lobby_hooks(self.gm, b)
        a, sa = make_cli('MD1ABC')
        a.cli_exec(b'GAME INV MD2XYZ C4\r')
        self.assertEqual(a.state_index, 1)
        self.assertEqual(self.gm.tables, {})

    def test_userdb_without_field_is_off(self):
        b, sb = make_cli('MD2XYZ')
        b._user_db = object()
        self.gm.lobby._cli_hooks = False
        cli_cmd_game._install_lobby_hooks(self.gm, b)
        self.assertEqual(self.gm.lobby.opt_in('MD2XYZ'), 'off')
        self.assertFalse(self.gm.lobby.set_opt_in('MD2XYZ', 'pn'))
        b.cli_exec(b'GAME OPTIN ON\r')
        self.assertIn('nicht moeglich', text(sb))


    def test_not_deliverable_falls_back_to_pn(self):
        """ GAMES>PLAN-AUTOMATION-1 Auflage 1: a CLI that would refuse the line does not count """
        b, sb = make_cli('MD2XYZ')
        got = []
        b.offer_notice = lambda t: got.append(t) or True
        b._notice_target_ok = lambda: False               # e.g. outgoing connection, quitting
        b._user_db = FakeUserDB()
        b._user_db.levels['MD2XYZ'] = 'pn'
        self.gm.lobby._cli_hooks = False
        cli_cmd_game._install_lobby_hooks(self.gm, b)
        pns = []
        self.gm.lobby.send_pn = lambda c, s, t: pns.append(c) or True
        a, sa = make_cli('MD1ABC')
        a.cli_exec(b'GAME INV MD2XYZ C4\r')
        self.assertEqual(got, [])
        self.assertEqual(pns, ['MD2XYZ'])
        self.assertEqual(a.state_index, 1)
        self.assertEqual(self.gm.tables, {})
        self.assertIn('als PN', text(sa))


class TestNeutralNames(unittest.TestCase):
    def test_names_and_aliases(self):
        self.assertEqual(find_game('CODE').title, ('Codeknacker', 'Code Breaker'))
        self.assertIs(find_game('MM'), find_game('CODE'))
        self.assertIs(find_game('MASTERMIND'), find_game('CODE'))
        self.assertEqual(find_game('C4').title[0], 'Vierer-Reihe')
        self.assertIs(find_game('VIER'), find_game('C4'))
        self.assertEqual(find_game('BS').title[0], 'Seeschlacht')
        self.assertIs(find_game('SCHIFFE'), find_game('BS'))


if __name__ == '__main__':
    unittest.main()
