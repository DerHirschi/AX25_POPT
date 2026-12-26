"""
Audit R42 Z13-Z15 (KOORDINATION>CORE-35): console options of PoPT.py.
Z13 an extra option without its tool (--clear, --role, --for, --yes, --port, --dry-run, --sections, --replace,
    --with-secrets, --password-stdin, --web-port, --dw-*) -> rc 2 with a hint, never a normal start.
Z14 more than one console tool -> rc 2 'only one console tool per call'; --dry-run with a tool without a trial run
    (--bbs-partner, --web, --set-level, --extproc, ...) -> rc 2 instead of writing.
Z15 --help: --name also for --add-station, --dry-run names its tools, --set-level lists the factory levels,
    the exit codes are in the epilog.
Example values only (MD<n>xxx, port 10093+n).
"""
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
import PoPT
from tests.test_core_console_access import MAIN, _run


def _refused(argv):
    err = io.StringIO()
    with mock.patch('sys.stderr', err):
        try:
            PoPT.parse_args(argv)
        except SystemExit as ex:
            return ex.code, err.getvalue()
    return None, err.getvalue()


class TestExtraOptionsAlone(unittest.TestCase):
    """ Z13 """
    CASES = (
        (['--clear'], '--clear only goes with --set-password'),
        (['--role', 'admin'], '--role only goes with --set-password'),
        (['--for', 'web'], '--for only goes with --set-password'),
        (['--yes'], '--yes only goes with --set-password or --extproc'),
        (['--port', '0'], '--port only goes with --add-station'),
        (['--dry-run'], '--dry-run only goes with --import-cfg or --add-station or --node or --node-link or '
                        '--telnet-mode or --block or --remote-lock or --converse-host or --converse-link or '
                        '--converse-listen or --set-cfg'),
        (['--get-cfg', 'mh_cfg', '--dry-run'], '--dry-run: --get-cfg has no trial run'),
        (['--sections', 'ports'], '--sections only goes with --export-cfg or --import-cfg'),
        (['--replace'], '--replace only goes with --import-cfg'),
        (['--with-secrets'], '--with-secrets only goes with --export-cfg'),
        (['--password-stdin'], '--password-stdin only goes with --set-password or --notify-telegram'),
        (['--web-port', '10093'], '--web-port only goes with --web'),
        (['--dw-ptt', 'none'], '--dw-ptt only goes with --extproc'),
        # with the wrong tool
        (['--set-level', 'MD2XYZ', 'admin', '--yes'], '--yes only goes with'),
        (['--export-cfg', 'x.json', '--replace'], '--replace only goes with --import-cfg'),
        (['--import-cfg', 'x.json', '--with-secrets'], '--with-secrets only goes with --export-cfg'),
        (['--add-port', 'AXIP,127.0.0.1,10093', '--port', '0'], '--port only goes with --add-station'),
        # CORE>RECHTE-1: a removal names its target, never the default --for prp
        (['--set-password', 'MD2XYZ', '--clear'], '--clear needs --for web|prp|sys|telnet'),
        (['--set-password', 'MD2XYZ', '--clear', '--yes'], '--clear needs --for web|prp|sys|telnet'),
        # R43 L-R2: the lists only with --set-rights
        (['--no-login', 'QUIT'], '--no-login only goes with --set-rights'),
        (['--set-level', 'MD2XYZ', 'basic', '--with-login', 'SEC'], '--with-login only goes with --set-rights'),
    )

    def test_refused_with_hint(self):
        for argv, hint in self.CASES:
            with self.subTest(argv=argv):
                code, err = _refused(argv)
                self.assertEqual(code, 2)
                self.assertIn(hint, err)

    def test_with_their_tool_accepted(self):
        for argv in (['--set-password', 'MD2XYZ', '--for', 'web', '--role', 'admin', '--password-stdin'],
                     ['--set-password', 'MD2XYZ', '--for', 'web', '--clear', '--yes'],
                     ['--add-station', 'MD2NOD', '--cli', 'NODE', '--port', '0', '--dry-run'],
                     ['--import-cfg', 'x.json', '--sections', 'ports', '--replace', '--dry-run'],
                     ['--export-cfg', 'x.json', '--sections', 'ports', '--with-secrets'],
                     ['--web', 'sys', 'on', '--web-port', '10093'],
                     ['--extproc', '0', '--dw-ptt', 'none', '--yes'],
                     ['--notify-telegram', '1001', '--password-stdin'],
                     ['--setup', '--call', 'MD1ABC', '--add-port', 'AXIP,127.0.0.1,10093'],
                     ['--nogui', '--heartbeat', '5'], []):
            with self.subTest(argv=argv):
                args = PoPT.parse_args(argv)
                self.assertIsNotNone(args)

    def test_for_default_stays_prp(self):
        self.assertEqual(PoPT.parse_args(['--set-password', 'MD2XYZ']).pw_for, 'prp')
        self.assertEqual(PoPT.parse_args(['--set-password', 'MD2XYZ', '--for', 'telnet']).pw_for, 'telnet')
        self.assertEqual(PoPT.parse_args([]).pw_for, 'prp')


class TestOneToolPerCall(unittest.TestCase):
    """ Z14 """
    def test_two_tools_refused(self):
        for argv in (['--set-level', 'MD2XYZ', 'admin', '--web', 'sys', 'on'],
                     ['--export-cfg', 'x.json', '--import-cfg', 'y.json'],
                     ['--add-port', '', '--bbs-partner', 'MD2BBS,0'],
                     ['--status-report', '--notify', 'on'],
                     ['--set-cfg', 'mh_cfg.parm_mh_max_entries', '5000', '--get-cfg', 'mh_cfg']):
            with self.subTest(argv=argv):
                code, err = _refused(argv)
                self.assertEqual(code, 2)
                self.assertIn('only one console tool per call', err)

    def test_notify_options_are_one_tool(self):
        args = PoPT.parse_args(['--notify-telegram', '1001', '--notify', 'on', '--notify-test'])
        self.assertTrue(PoPT.has_console_tool(args))

    def test_dry_run_without_trial_run_refused(self):
        for argv, tool in ((['--set-level', 'MD2XYZ', 'admin'], '--set-level'),
                           (['--web', 'sys', 'on'], '--web'),
                           (['--bbs-partner', 'MD2BBS,0'], '--bbs-partner'),
                           (['--extproc', '0'], '--extproc'),
                           (['--set-password', 'MD2XYZ'], '--set-password'),
                           (['--add-port', 'AXIP,127.0.0.1,10093'], '--add-port')):
            with self.subTest(tool=tool):
                code, err = _refused(argv + ['--dry-run'])
                self.assertEqual(code, 2)
                self.assertIn(f'--dry-run: {tool} has no trial run', err)


class TestHelp(unittest.TestCase):
    """ Z15 """
    def setUp(self):
        out = io.StringIO()
        # wide help: argparse breaks long lines also at hyphens ('--rights- block'), which depends on the terminal
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit), \
                mock.patch.dict(os.environ, {'COLUMNS': '1000'}):
            PoPT.parse_args(['--help'])
        self.text = ' '.join(out.getvalue().split())

    def test_texts(self):
        self.assertIn('--add-station: name of the new station', self.text)
        self.assertIn('with a console tool (e.g. --add-port) it only sets up', self.text)
        self.assertIn('--import-cfg, --add-station, --node, --node-link, --telnet-mode, --block, --remote-lock, '
                      '--converse-*, --set-cfg, --set-rights, --default-level, --rights-block: only show what '
                      'would change', self.text)
        self.assertIn('--set-cfg PATH VALUE', self.text)
        self.assertIn('--get-cfg PATH', self.text)
        self.assertIn('factory levels:', self.text)
        self.assertIn('admin', self.text.split('factory levels:')[1][:200])
        for line in ('exit codes:', '0 done', '1 --status-report', '2 error', '3 the core could not start',
                     '4 restart requested'):
            self.assertIn(line, self.text)


class TestEndToEnd(unittest.TestCase):
    """ the real start: refused before anything runs, no PoPT start, no lock """
    def test_alone_and_two_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            for argv, hint in ((['--clear'], '--clear only goes with'),
                               (['--set-level', 'MD2XYZ', 'admin', '--dry-run'], 'has no trial run'),
                               (['--set-level', 'MD2XYZ', 'admin', '--web', 'sys', 'on'], 'only one console tool')):
                with self.subTest(argv=argv):
                    res = _run(MAIN, tmp, ['--nogui'] + argv, timeout=60)
                    self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
                    self.assertIn(hint, res.stderr)
                    self.assertNotIn('core started', res.stdout + res.stderr)
                    self.assertFalse(os.path.exists(os.path.join(tmp, 'data', 'UserDB.json')))


if __name__ == '__main__':
    unittest.main()
