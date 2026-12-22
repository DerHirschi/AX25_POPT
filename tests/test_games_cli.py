import cli  # noqa: F401
import random
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli.cli_frontends.cliNODE import NodeCLI
from cli.cli_frontends.cliSYSOP import UserCLI
from cli.cli_commands.cli_cmd_game import CliCmdGame
from games.game_manager import GameManager


def make_cli(call, cls=NodeCLI, allowed=('QUIT', 'POKER', 'MH', 'HELP'), lang=0):
    conn = MagicMock()
    conn.get_stat_cfg = {'stat_parm_Call': 'MD1NODE'}
    conn.my_call_str = 'MD1NODE'
    conn.to_call_str = call
    conn.user_db_ent = SimpleNamespace(Encoding='UTF-8', software_str='', CText='', Language=lang,
                                       cli_sidestop=0, sys_pw='', sys_pw_parm=[], TYP='', Name='x')
    conn.is_link = False
    sent = []
    conn.send_data.side_effect = lambda d, use_prp=False: sent.append(bytes(d))
    c = cls(conn)
    c.rights_manager = MagicMock()
    c.rights_manager.get_allowed_cli_commands.return_value = list(allowed)
    c.cli_exec(b'\r')                     # C-Text state -> command state
    sent.clear()
    return c, sent


def text(sent):
    t = b''.join(sent).decode()
    sent.clear()
    return t


class TestGameCli(unittest.TestCase):
    def setUp(self):
        self.gm = GameManager(rng_factory=lambda: random.Random(5))
        p = patch('cli.cli_commands.cli_cmd_game.GAME_MANAGER', self.gm)
        p.start()
        self.addCleanup(p.stop)

    def test_rights_game_follows_poker(self):
        c, _ = make_cli('DL1ABC')
        self.assertIn('GAME', c.get_allowed_cmds())
        c, _ = make_cli('DL1ABC', allowed=('QUIT', 'MH'))
        self.assertNotIn('GAME', c.get_allowed_cmds())

    def test_lobby_and_ai_game(self):
        c, sent = make_cli('DL1ABC')
        c.cli_exec(b'GAME L\r')                   # list only (GAME = lobby, PRIO 79)
        t = text(sent)
        self.assertIn('Spiele: POKER CHESS', t)
        self.assertTrue(t.endswith('>'))                 # normal prompt
        c.cli_exec(b'GAME C4 AI\r')
        self.assertEqual(c.state_index, CliCmdGame.STATE_ID)
        self.assertIn('Du bist am Zug.', text(sent))
        c.cli_exec(b'4\r')
        t = text(sent)
        self.assertIn('DL1ABC: 4', t)
        self.assertIn('BOT1: ', t)
        self.assertNotIn('MD1NODE (', t)                 # no CLI prompt in game mode

    def test_cli_command_inside_game(self):
        c, sent = make_cli('DL1ABC')
        c.cli_exec(b'GAME MM\r')
        text(sent)
        c.cli_exec(b'//HELP\r')
        self.assertTrue(text(sent))
        self.assertEqual(c.state_index, CliCmdGame.STATE_ID)
        c.cli_exec(b'1234\r')
        self.assertIn('1. 1234:', text(sent))

    def test_exit_back_to_cli(self):
        c, sent = make_cli('DL1ABC')
        c.cli_exec(b'POKER\r')
        self.assertIn('Deine Karten:', text(sent))
        c.cli_exec(b'EXIT\r')
        self.assertEqual(c.state_index, 1)
        self.assertIn('MD1NODE (', text(sent))
        self.assertEqual(self.gm.tables, {})

    def test_two_players_and_disconnect_resume(self):
        a, sa = make_cli('DL1AAA')
        b, sb = make_cli('DL2BBB', lang=1)
        a.cli_exec(b'GAME CHESS\r')
        self.assertIn('Tisch 1', text(sa))
        b.cli_exec(b'GAME J 1\r')
        self.assertIn('You play', text(sb))
        a.cli_exec(b'e4\r')
        self.assertIn('DL1AAA: e4', text(sb))
        # link of B breaks (AX25Conn.conn_cleanup -> cli_conn_cleanup)
        b.cli_conn_cleanup()
        self.assertIn('Verbindung weg', text(sa))
        b2, sb2 = make_cli('DL2BBB', lang=1)
        b2.cli_exec(b'GAME\r')
        t = text(sb2)
        self.assertIn('Back at table 1', t)
        self.assertEqual(b2.state_index, CliCmdGame.STATE_ID)
        b2.cli_exec(b'e5\r')
        self.assertIn('DL2BBB: e5', text(sa))

    def test_sysop_cli_prefix(self):
        c, sent = make_cli('DL1ABC', cls=UserCLI)
        c.cli_exec(b'//GAME TTT AI\r')
        self.assertEqual(c.state_index, CliCmdGame.STATE_ID)
        text(sent)
        c.cli_exec(b'5\r')                               # plain text goes to the game
        self.assertIn('DL1ABC: 5', text(sent))

    def test_quit_inside_game_keeps_seat(self):
        a, sa = make_cli('DL1AAA')
        b, sb = make_cli('DL2BBB')
        a.cli_exec(b'GAME C4\r')
        b.cli_exec(b'GAME J 1\r')
        text(sa)
        b.cli_exec(b'//QUIT\r')
        self.assertIn('Verbindung weg', text(sa))
        self.assertEqual(self.gm.tables[1].state, 'run')


if __name__ == '__main__':
    unittest.main()
