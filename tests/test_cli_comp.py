""" CLI command COMP (cli/cli_commands/cli_cmd_comp.py) on a ConnComp; no PoPT start """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace

from ax25.ax25_comp.conn_comp import ConnComp
from cli.cli_commands.cli_cmd_comp import CliCmdComp


class FakeCli:
    cli_name = 'NODE'
    cli_encoding = ('UTF-8', 'ignore')
    cli_lang = 1

    def __init__(self, conn):
        self.connection = conn
        self.popt_handler = None
        self.userDB = None
        self.userDB_ent = None
        self.parameter = []


def make(comp=True, family='sp', clock=None):
    conn = SimpleNamespace(my_call_str='MD2RX', to_call_str='MD1TX',
                           comp=ConnComp(family_default=family, clock=clock) if comp else None)
    cli_main = FakeCli(conn)
    return CliCmdComp(cli_main), cli_main, conn


def run(mod, cli_main, *args):
    cli_main.parameter = [a.encode() for a in args]
    return mod.cmd_comp()


class TestComp(unittest.TestCase):

    def test_state_off(self):
        mod, cli_main, _ = make()
        self.assertEqual(run(mod, cli_main), '\rCOMP: off\r')

    def test_on_sp_without_offer(self):
        """ whoever types COMP ON has COMP: SP switches on without an offer in the SID """
        mod, cli_main, conn = make()
        self.assertEqual(run(mod, cli_main, 'on'), '\rCOMP: on (SP), 0 % saved\r')
        self.assertTrue(conn.comp.tx_waiting())
        self.assertEqual(bytes(conn.comp.payload(128, lambda n: bytearray())), b'//COMP 1\r')
        self.assertEqual(run(mod, cli_main, 'OFF'), '\rCOMP: off\r')

    def test_on_top_waits(self):
        now = [0.0]
        mod, cli_main, conn = make(clock=lambda: now[0])
        self.assertEqual(run(mod, cli_main, 'ON', 'TOP'), '\rCOMP: waiting for the answer of the peer (TOP)\r')
        self.assertTrue(conn.comp.holding())
        self.assertEqual(run(mod, cli_main, 'OFF'), '\rCOMP: off\r')     # OFF gives the waiting switch up
        self.assertFalse(conn.comp.holding())

    def test_default_family(self):
        mod, cli_main, _ = make(family='top')
        self.assertIn('(TOP)', run(mod, cli_main, 'ON'))

    def test_usage(self):
        mod, cli_main, _ = make()
        for args in (('X',), ('ON', 'LZW'), ('ON', 'SP', 'x'), ('OFF', 'now')):
            self.assertEqual(run(mod, cli_main, *args), '\rCOMP [ON [SP|TOP] | OFF]\r', args)

    def test_no_comp(self):
        mod, cli_main, _ = make(comp=False)
        self.assertEqual(run(mod, cli_main), '\rCOMP is not available on this connection\r')

    def test_german(self):
        mod, cli_main, _ = make()
        cli_main.cli_lang = 0
        self.assertEqual(run(mod, cli_main), '\rCOMP: aus\r')

    def test_command_entry(self):
        cmd = CliCmdComp.CLI_CMDS[0]
        self.assertEqual((cmd.name, cmd.min_len, cmd.handler), ('COMP', 4, 'cmd_comp'))
        self.assertTrue(cmd.in_default_list('NODE') and cmd.in_default_list('USER') and cmd.in_default_list('BOX'))
        self.assertFalse(cmd.in_default_list('MCAST') or cmd.in_default_list('CONV'))


if __name__ == '__main__':
    unittest.main()
