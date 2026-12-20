"""
Tests for the CLI command EXTPROC (cli/cli_commands/cli_cmd_extproc.py, DEV-Direwolf S5):
sysop only, start/stop/restart by name, never a path, never blocking.
"""
import unittest

from cli.cli_commands.cli_cmd_extproc import CliCmdExtProc
from core.ext_process import remote as rm
from core.ext_process.remote import ExtProcessRemote
from tests.ext_process_mgr_fake import FakeExtManager, run_inline


class _CliMain:
    def __init__(self, sysop=True):
        self.is_sysop_login = sysop
        self.is_sysop_auth = True       # routing right alone is not enough (L13)
        self.parameter = []


class _Handler:
    def __init__(self, mgr):
        self._mgr = mgr

    def get_ext_process(self):
        return self._mgr


def _cmd(mgr, sysop=True):
    cmd = CliCmdExtProc.__new__(CliCmdExtProc)
    cmd._cliMain = _CliMain(sysop)
    cmd._popt_handler = _Handler(mgr)
    cmd._get_encoding = lambda: ('UTF-8', 'UTF-8')
    return cmd


def _run(cmd, *words):
    cmd._cliMain.parameter = [w.encode() for w in words]
    return cmd.cmd_extproc()


class TestCliExtProc(unittest.TestCase):
    def setUp(self):
        self.mgr = FakeExtManager({'dw1': 'running', 'dw2': 'stopped'})
        # the CLI uses the shared facade: make its actions run inline
        rm._REMOTES[self.mgr] = ExtProcessRemote(self.mgr, spawn=run_inline)
        self.addCleanup(rm._REMOTES.pop, self.mgr, None)
        self.cmd = _cmd(self.mgr)

    def test_registry_entry(self):
        (entry,) = CliCmdExtProc.CLI_CMDS
        self.assertEqual(entry.name, 'EXTPROC')
        self.assertEqual(entry.handler, 'cmd_extproc')
        self.assertEqual(entry.log_args, 'none')
        self.assertFalse(entry.in_default_list('NODE'))
        self.assertTrue(callable(getattr(CliCmdExtProc, entry.handler)))

    def test_sysop_login_required_for_all(self):
        cmd = _cmd(self.mgr, sysop=False)
        for words in ((), ('dw1',), ('STOP', 'dw1'), ('START', 'dw2')):
            self.assertIn('Sysop login (SYS) required', _run(cmd, *words))
        self.assertEqual(self.mgr.calls, [])

    def test_list(self):
        out = _run(self.cmd)
        self.assertTrue(out.startswith('\r'))
        self.assertIn('dw1', out)
        self.assertIn('dw2', out)
        self.assertIn('running', out)
        for ln in out.split('\r'):
            self.assertLessEqual(len(ln), 79)

    def test_one(self):
        out = _run(self.cmd, 'DW1')
        self.assertIn('dw1', out)
        self.assertNotIn('dw2', out)
        self.assertIn('Unknown program', _run(self.cmd, 'nope'))

    def test_actions(self):
        self.assertIn('Stopping dw1 ...', _run(self.cmd, 'stop', 'dw1'))
        self.assertIn('Starting dw2 ...', _run(self.cmd, 'START', 'DW2'))
        self.assertIn('Restarting dw1 ...', _run(self.cmd, 'Restart', 'dw1'))
        self.assertEqual(self.mgr.calls, [('stop', 'dw1'), ('start', 'dw2'), ('restart', 'dw1')])
        self.assertIn('running', _run(self.cmd, 'dw2'))

    def test_bad_input_no_call(self):
        self.assertIn('Unknown program', _run(self.cmd, 'STOP', '/usr/bin/direwolf'))
        self.assertIn('EXTPROC STOP <name>', _run(self.cmd, 'STOP'))
        self.assertIn('EXTPROC STOP <name>', _run(self.cmd, 'STOP', 'dw1', 'dw2'))
        self.assertIn('EXTPROC [START|STOP|RESTART] <name>', _run(self.cmd, 'SET', 'dw1'))
        self.assertEqual(self.mgr.calls, [])

    def test_busy(self):
        rem = rm._REMOTES[self.mgr]
        rem._busy.add('dw1')
        self.assertIn('still running', _run(self.cmd, 'STOP', 'dw1'))
        self.assertEqual(self.mgr.calls, [])

    def test_no_manager(self):
        self.assertIn('No external programs', _run(_cmd(None)))

    def test_no_paths_in_output(self):
        self.mgr.set_state('dw2', 'failed')
        self.mgr.set_text('dw2', last_error="[Errno 2] No such file or directory: '/opt/dw/direwolf'")
        out = _run(self.cmd)
        self.assertIn('error: [Errno 2]', out)
        self.assertNotIn('/opt', out)


if __name__ == '__main__':
    unittest.main()
