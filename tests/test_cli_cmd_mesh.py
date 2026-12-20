""" CLI command MESH (sysop mesh chat): rights fail closed, port list, history, send, 79 columns, no ANSI. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from cli.cli_commands.cli_cmd_mesh import CliCmdMesh
from test_mesh_chat_model import CALL, FakePort, Handler, PHONE


def make(words, allowed=True, ports=None, log=None):
    log = log if log is not None else MeshChatLog()
    ports = ports if ports is not None else {3: FakePort(3, log=log)}
    cli_main = SimpleNamespace(
        cli_name='NODE', connection=SimpleNamespace(my_call_str='MD1MSH', to_call_str='MD2SYS'),
        popt_handler=Handler(ports), userDB=None, userDB_ent=None, cli_encoding=('UTF-8', ''), cli_lang=0,
        parameter=[w.encode() for w in words], stat_identifier=None, raw_input=b'')
    if allowed is not None:
        cli_main._mesh_console_ok = (lambda: allowed) if not isinstance(allowed, Exception) else mock.Mock(
            side_effect=allowed)
    module = CliCmdMesh(cli_main)
    return module, ports, log


class TestCliMesh(unittest.TestCase):
    def run_cmd(self, words, **kw):
        module, ports, log = make(words, **kw)
        with mock.patch('ax25.ax25_ports.mesh.chat_model.get_chat_log', return_value=log):
            return module.cmd_mesh(), ports, log

    def test_rights_fail_closed(self):
        for allowed in (False, None, RuntimeError('x'), 1):
            out, _p, _l = self.run_cmd([], allowed=allowed)
            self.assertIn('required', out, allowed)

    def test_port_list(self):
        out, _p, _l = self.run_cmd([])
        self.assertIn('3 Mesh3', out)
        self.assertIn('connected', out)
        out, _p, _l = self.run_cmd([], ports={})
        self.assertIn('No mesh port', out)
        out, _p, _l = self.run_cmd(['9'])
        self.assertIn('Unknown mesh port', out)

    def test_history_wrapped_and_clean(self):
        log = MeshChatLog()
        port = FakePort(3, log=log)
        for n in range(25):
            log.add(3, 'rx', PHONE, CALL, f'z{n}', False)
        log.add(3, 'rx', PHONE, CALL, '\x1b[31mrot\x07 ' + 'lang ' * 40, True)
        out, _p, _l = self.run_cmd(['3'], ports={3: port}, log=log)
        lines = out.split('\r')
        self.assertTrue(all(len(line) <= 79 for line in lines), max(lines, key=len))
        self.assertNotIn('\x1b', out)
        self.assertNotIn('\x07', out)
        self.assertIn('last 20', out)
        self.assertNotIn(' z5 ', out + ' ')
        self.assertIn(f'{CALL} : z24', out)
        self.assertIn(f'{CALL} * ', out)

    def test_send_channel_and_direct(self):
        out, ports, log = self.run_cmd(['3', 'S', 'Moin', 'aus', 'PoPT'])
        self.assertIn('sent', out)
        self.assertEqual(ports[3].sent[-1], (b'Moin aus PoPT', '^all'))
        out, ports, _l = self.run_cmd(['3', 'd', CALL.lower(), 'Hallo'])
        self.assertEqual(ports[3].sent[-1], (b'Hallo', PHONE))
        out, _p, _l = self.run_cmd(['3', 'D', 'MD9NIX', 'Hallo'])
        self.assertIn('not in the node table', out)
        out, _p, _l = self.run_cmd(['3', 'X'])
        self.assertIn('MESH [port', out)

    def test_send_offline_and_bridge_off(self):
        port = FakePort(3)
        port.link.is_connected = False
        out, _p, _l = self.run_cmd(['3', 'S', 'x'], ports={3: port})
        self.assertIn('not connected', out)
        out, _p, _l = self.run_cmd(['4', 'S', 'x'], ports={4: FakePort(4, bridge=False)})
        self.assertIn('text bridge off', out)

    def test_declaration(self):
        (cmd,) = CliCmdMesh.CLI_CMDS
        self.assertEqual((cmd.name, cmd.handler, cmd.access, cmd.log_args, cmd.deny), ('MESH', 'cmd_mesh', 'sys',
                                                                                       'none', ('*',)))


if __name__ == '__main__':
    unittest.main()
