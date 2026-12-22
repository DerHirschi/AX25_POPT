"""
Tests for the CLI command DAMA (cli/cli_commands/cli_cmd_dama.py, PRIO 46 without GUI, R40): SYS login only,
read only, the same model as the window (ax25/ax25_ports/dama_diag.py), lines <= 79, no GUI import.
"""
import subprocess
import sys
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  (import order: circular imports in PoPT)
from cfg.string_tab_dama import STR_TABLE_DAMA
from cli.cli_commands.cli_cmd_dama import CliCmdDama
from cli.cli_const import CLI_SYSOP_ONLY_CMDS
from tests.test_gui_dama_model import Clock, master_snapshot, slave_snapshot


class _CliMain:
    def __init__(self, sysop=True, lang=1):
        self._sysop = sysop
        self.lang = lang
        self.parameter = []
        self.right_asked = []

    def sysop_right(self, right='', login_too=False):
        self.right_asked.append(right)
        return self._sysop


class Port:
    def __init__(self, name, slave=None, master=None, broken=False):
        self.portname, self._s, self._m, self._b = name, slave, master, broken

    def dama_snapshot(self):
        if self._b:
            raise RuntimeError('port thread busy')
        return self._s

    def dama_master_snapshot(self):
        return self._m


class _MH:
    def __init__(self, masters):
        self.MH_db = {port_id: {call: {'m': True} for call in calls} for port_id, calls in masters.items()}

    @staticmethod
    def proto_flags(ent):
        return {'dama_master': ent.get('m', False)}


class _Handler:
    def __init__(self, ports, masters=None):
        self.port_manager = SimpleNamespace(ax25_ports=ports)
        self._mh = _MH(masters or {})

    @property
    def get_MH(self):           # a property like core/popt_core.py: a call get_MH() raised there (empty list)
        return self._mh


def _cmd(ports, masters=None, sysop=True, lang=1):
    cmd = CliCmdDama.__new__(CliCmdDama)
    cmd._cliMain = _CliMain(sysop, lang)
    cmd._popt_handler = _Handler(ports, masters)
    cmd._get_encoding = lambda: ('UTF-8', 'UTF-8')
    cmd._getTabStr_CLI = lambda key: STR_TABLE_DAMA[key][cmd._cliMain.lang] if key in STR_TABLE_DAMA else f'?{key}?'
    return cmd


def _run(cmd, *words):
    cmd._cliMain.parameter = [w.encode() for w in words]
    return cmd.cmd_dama()


class TestCliDama(unittest.TestCase):
    def setUp(self):
        clock = Clock()
        self.ports = {0: Port('VHF', slave=slave_snapshot(clock)), 1: Port('HF'),
                      2: Port('NODE', master=master_snapshot(clock)), 3: Port('X', broken=True)}
        self.cmd = _cmd(self.ports, {1: ['MD9DIG']})

    def _lines_ok(self, out):
        self.assertTrue(out.startswith('\r') and out.endswith('\r'), repr(out[:20]))
        for ln in out.split('\r'):
            self.assertLessEqual(len(ln), 79, ln)
            self.assertTrue(ln.isprintable(), repr(ln))
        self.assertNotIn('?dd_', out)

    def test_registry_entry_sysop_only(self):
        (entry,) = CliCmdDama.CLI_CMDS
        self.assertEqual((entry.name, entry.handler), ('DAMA', 'cmd_dama'))
        self.assertFalse(entry.in_default_list('NODE'))
        self.assertEqual(CLI_SYSOP_ONLY_CMDS['DAMA'], '')      # SYS login, no right opens it
        self.assertTrue(callable(getattr(CliCmdDama, entry.handler)))

    def test_sys_login_required_for_all(self):
        cmd = _cmd(self.ports, sysop=False)
        for words in ((), ('0',), ('0', 'E'), ('x',)):
            self.assertIn('Sysop login (SYS) required', _run(cmd, *words))
        self.assertEqual(set(cmd._cliMain.right_asked), {''})

    def test_port_list(self):
        out = _run(self.cmd)
        self._lines_ok(out)
        self.assertIn('0 VHF: Slave: master MD9DIG active', out)
        self.assertIn('1 HF: Master heard (MD9DIG), slave off', out)
        self.assertIn('2 NODE: Master: 2 users', out)
        self.assertNotIn(' X:', out)                    # broken port: off, nothing heard

    def test_no_dama_port(self):
        out = _run(_cmd({0: Port('VHF')}))
        self.assertIn(STR_TABLE_DAMA['dd_no_ports'][1], out)
        self.assertIn(STR_TABLE_DAMA['dd_no_ports'][0], _run(_cmd({0: Port('VHF')}, lang=0)))

    def test_slave_port(self):
        out = _run(self.cmd, '0')
        self._lines_ok(out)
        self.assertIn('-- Slave --', out)
        self.assertIn('Active master', out)
        self.assertIn('MD9DIG', out)
        self.assertIn('MD8OTH', out)
        self.assertIn('never polled or answered us', out)   # MD8OTH: heard, never answered us
        self.assertIn('-- Master --', out)
        self.assertIn('Off on this port.', out)

    def test_master_port(self):
        out = _run(self.cmd, '2')
        self._lines_ok(out)
        self.assertIn('MD2BBB', out)
        self.assertIn('MD3CCC-1', out)
        self.assertIn('Poll load', out)

    def test_events(self):
        out = _run(self.cmd, '2', 'e')
        self._lines_ok(out)
        self.assertIn('Events, port 2', out)
        self.assertGreater(len(out.split('\r')), 4)

    def test_german(self):
        out = _run(_cmd(self.ports, lang=0), '0')
        self._lines_ok(out)
        self.assertIn('Aktiver Master', out)

    def test_unknown_port_and_usage(self):
        self.assertIn('Port 1: Off on this port.', _run(_cmd(self.ports), '1'))   # no MH master: not listed
        self.assertIn('Port 7:', _run(self.cmd, '7'))
        for words in (('x',), ('0', 'X'), ('0', 'E', '1')):
            self.assertIn('DAMA [<port> [E]]', _run(self.cmd, *words))

    def test_control_characters_from_the_air_are_cleaned(self):
        clock = Clock()
        slave = slave_snapshot(clock)
        slave['heard'][0]['reason'] = 'bad\x1b[31mtext\x07'
        out = _run(_cmd({0: Port('VHF', slave=slave)}), '0')
        self._lines_ok(out)

    def test_no_gui_import(self):
        """ the node CLI runs without a GUI: neither the command nor the model may import tkinter/matplotlib """
        code = ('import sys, cli, cli.cli_commands.cli_cmd_dama, ax25.ax25_ports.dama_diag; '
                'print(sorted(m for m in sys.modules if m.split(".")[0] in ("tkinter", "matplotlib", "gui")))')
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertEqual(res.stdout.strip().splitlines()[-1], '[]')


if __name__ == '__main__':
    unittest.main()
