"""
GCV-94 (Blackbox R83 E14.47, KOORDINATION>CORE-300): MESH listed only the running mesh ports; a Meshtastic port of
the settings without its python package (it does not start, so it is not in the port handler) was missing and
'MESH 2' said 'Unknown mesh port'. Handbook: MESH = the mesh ports with their state. Now such a port is listed as
'not started' with the reason, 'MESH <port>' names the reason.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from ax25.ax25_ports.mesh import chat_model
from ax25.ax25_ports.mesh.text_bridge import MeshChatLog
from test_cli_cmd_mesh import make
from test_mesh_chat_model import FakePort

CFGS = {0: {'parm_PortTyp': 'AXIP'},
        2: {'parm_PortTyp': 'MESHTASTIC', 'parm_PortName': 'MT2'},
        3: {'parm_PortTyp': 'MESHCORE', 'parm_PortName': 'MCOR'},
        4: {'parm_PortTyp': 'MESHTASTIC'}}
NO_PKG = (False, "python package 'meshtastic' not installed")


class MeshStopped(unittest.TestCase):
    def run_cmd(self, words, ports=None, lib=NO_PKG, cfgs=CFGS):
        log = MeshChatLog()
        module, _p, _l = make(words, ports=ports if ports is not None else {3: FakePort(3, log=log)}, log=log)
        with mock.patch('ax25.ax25_ports.mesh.chat_model.get_chat_log', return_value=log), \
                mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value=dict(cfgs)), \
                mock.patch('ax25.ax25_ports.mesh.link.library_available', return_value=lib):
            return module.cmd_mesh()

    def test_list_shows_the_stopped_ports_with_reason(self):
        out = self.run_cmd([])
        lines = out.split('\r')
        self.assertTrue(any(line.startswith('    2 MT2') and 'not started' in line for line in lines), out)
        self.assertTrue(any(line.startswith('    4 Meshtastic') and 'not started' in line for line in lines), out)
        self.assertTrue(any(line.startswith('    3 ') and 'connected' in line for line in lines), out)
        self.assertIn("python package 'meshtastic' not installed", out)
        self.assertNotIn('    0 ', out)                            # no mesh type: not listed
        self.assertTrue(all(len(line) <= 79 for line in lines), out)

    def test_mesh_port_names_the_reason(self):
        for words in (['2'], ['2', 'S', 'hallo'], ['2', 'D', 'MD7AAA', 'hallo']):
            out = self.run_cmd(words)
            self.assertIn("Mesh port 2 not started: python package 'meshtastic' not installed", out, words)
            self.assertNotIn('Unknown mesh port', out, words)

    def test_unknown_port_still_unknown(self):
        for words in (['99'], ['0'], ['abc']):
            self.assertIn('Unknown mesh port', self.run_cmd(words), words)

    def test_only_stopped_ports(self):
        """ no running mesh port at all: not 'No mesh port', but the list with the stopped ones """
        out = self.run_cmd([], ports={})
        self.assertNotIn('No mesh port', out)
        self.assertIn('not started', out)
        self.assertIn('No mesh port', self.run_cmd([], ports={}, cfgs={0: {'parm_PortTyp': 'AXIP'}}))

    def test_package_there_but_not_started(self):
        out = self.run_cmd(['2'], lib=(True, ''))
        self.assertIn('Mesh port 2 not started (see the port log)', out)

    def test_running_port_is_not_stopped(self):
        """ counter-check: a running port of the settings is not listed twice """
        rows = chat_model.stopped_mesh_ports(make([], ports={3: FakePort(3)})[0]._popt_handler, CFGS)
        self.assertEqual(sorted(rows), [2, 4])


if __name__ == '__main__':
    unittest.main()
