"""
R67 (KOORDINATION, TESTBBS>KOORDINATION-133 (b) F1, interop capture): a SABM with a one-character sender over the
managed digi. The user DB takes no entry for such a call; AX25Conn.__init__ -> NoneCLI -> DefaultCLI read
user_db_ent.Language of None: ERROR 'NewDigiConn failed: AttributeError', the SABM was not passed on. CORE-114 says
such a sender is repeated, also a SABM. Now the CLI takes the default language for the session.
Real code on D (tests/node_e2e_sim.py: port, AX25Conn, CLI, user DB, ConnectionManager). Invented calls.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import node_e2e_sim
from cfg.popt_config import POPT_CFG
from cli import NoneCLI
from node_e2e_sim import NodeSim
from UserDB.UserDBmain import USER_DB

ONE = 'A'


class TestOneCharSenderManagedDigi(unittest.TestCase):
    def test_user_db_takes_no_entry(self):
        """ the cause: no entry for a one-character call (if it ever gets one, the test below proves less) """
        with mock.patch.object(USER_DB, 'db', {}):
            self.assertIsNone(USER_DB.get_entry(ONE))

    def test_sabm_passes_no_error(self):
        with mock.patch.object(node_e2e_sim, 'CALL_A', ONE), NodeSim(mode='l3') as sim:
            self.assertTrue(sim.run_until(lambda: sim.a_up() and sim.c_up(), max_s=60),
                            f'not linked through; D logged: {sim.errors.lines}')
            self.assertEqual(sim.digi_entries(), 1)
            sim.a.tx_raw += b'hello C\r'
            self.assertTrue(sim.run_until(lambda: b'hello C' in bytes(sim.c.rx_data), max_s=120))
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=300))
            self.assertEqual(sim.errors.lines, [])


class TestOneCharSenderNodeConnect(unittest.TestCase):
    """ the other way to the CLI: the one-character station connects the node itself and types commands """

    def test_node_cli_answers_no_error(self):
        with mock.patch.object(node_e2e_sim, 'CALL_A', ONE), NodeSim(mode='node') as sim:
            self.assertTrue(sim.run_until(sim.a_up, max_s=60), f'no link; D logged: {sim.errors.lines}')
            sim.run_for(5)
            for cmd in (b'N Tester\r', b'LANG 2\r', b'OP 10\r', b'?\r'):
                sim.a.tx_raw += cmd
                sim.run_for(10)
            self.assertTrue(bytes(sim.a.rx_data), 'the node CLI answered nothing')
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=300))
            self.assertEqual(sim.errors.lines, [])


class TestCliWithoutEntry(unittest.TestCase):
    """ the CLI on a connection without a user DB entry: default language, settings for the session only """

    def cli(self):
        conn = mock.MagicMock()
        conn.user_db_ent = None
        conn.to_call_str = ONE
        conn.my_call_str = 'MD2DIG'
        with mock.patch.object(NoneCLI, 'load_station_text', return_value=''), \
                mock.patch.object(NoneCLI, '_ctext_suppressed', return_value=False), \
                mock.patch.object(NoneCLI, 'call_unproven', return_value=False):
            return NoneCLI(conn)

    def test_default_language_and_session_settings(self):
        try:
            cli = self.cli()
        except AttributeError as ex:
            self.fail(f'CLI without a user DB entry: {ex!r}')
        self.assertEqual(cli.cli_lang, int(POPT_CFG.get_guiCFG_language()))
        with mock.patch.object(NoneCLI, 'call_unproven', return_value=False):
            cli.set_cli_lang(2)
            cli.set_cli_sidestop(7)
        self.assertEqual((cli.cli_lang, cli.cli_sidestop), (2, 7))


if __name__ == '__main__':
    unittest.main()
