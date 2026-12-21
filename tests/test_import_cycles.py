import cli  # noqa: F401  (test suite convention; these checks run in subprocesses anyway)
# Import order: modules must be importable on their own, in a fresh interpreter.
#
# Before, ``import cfg.popt_config`` (and every module importing it first) failed
# with a circular import, because ``cfg.default_config`` imported ``cli.cli_const``
# while ``POPT_CFG`` was being built and ``cli/__init__`` loaded all frontends
# (cliMain -> UserDB.rights_manager -> cfg.popt_config).  Each check runs in a
# subprocess with a temporary working directory, because building ``POPT_CFG``
# creates ``data/`` in the current directory.
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MODULES = (
    'cfg.popt_config',
    'UserDB.UserDBmain',
    'UserDB.rights_manager',
    'cli.cli_const',
    'cli.cli_main.cliMain',
    'cli.cli_commands.cli_cmd_statistics',
)


class TestImportCycles(unittest.TestCase):

    def _run(self, code: str):
        env = dict(os.environ,
                   PYTHONPATH=REPO,
                   PYTHONDONTWRITEBYTECODE='1',
                   POPT_LOG_LEVEL='CRITICAL')
        with tempfile.TemporaryDirectory() as tmp:
            return subprocess.run([sys.executable, '-c', code],
                                  cwd=tmp, env=env, capture_output=True,
                                  text=True, timeout=120)

    def test_modules_import_alone(self):
        for module in MODULES:
            with self.subTest(module=module):
                res = self._run('import ' + module)
                self.assertEqual(res.returncode, 0, res.stderr[-2000:])

    def test_cli_package_names_unchanged(self):
        res = self._run(
            'from cli import CLI_OPT, NoneCLI, NodeCLI, UserCLI, MCastCLI, BoxCLI, ConverseStationCLI; '
            'from cfg.constant import CLI_TYP_PIPE; '
            'assert CLI_OPT[CLI_TYP_PIPE] is NoneCLI; '
            'assert set(CLI_OPT.values()) == {NoneCLI, NodeCLI, UserCLI, MCastCLI, BoxCLI, ConverseStationCLI}; '
            'assert len(CLI_OPT) == 7')     # + station type CONV (PRIO 55)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
