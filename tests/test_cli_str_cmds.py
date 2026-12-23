import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Control lines in the input (cli/cli_main/cliMain_StrCmds.py): '#REQUESTNAME:<abc>#' is answered with
'#NAM#', '#QTH#', '#LOC#' lines. Invented station data only (MD-callsigns, made-up locator).
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cli.cli_main.cliMain_StrCmds import CliStrCommands
from cli_fake import make_cli

LOC = 'JO00AA12'


class TestRequestName(unittest.TestCase):
    def _answer(self, request: bytes, ident=None):
        cli_obj, _sent = make_cli('NODE')
        cli_obj._connection.get_stat_cfg = {'stat_parm_Name': 'Otto'}
        cli_obj.stat_identifier = ident
        cli_obj._user_db_ent.QTH = 'Testort'
        cli_obj._user_db_ent.LOC = 'JO11BB'
        str_cmds = CliStrCommands(cli_obj)
        with patch('cli.cli_main.cliMain_StrCmds.POPT_CFG') as cfg:
            cfg.get_guiCFG_qth.return_value = 'Musterstadt'
            cfg.get_guiCFG_locator.return_value = LOC
            return str_cmds.exec_str_cmd(b'#REQUESTNAME:' + request)

    def test_name_qth_loc(self):
        out = self._answer(b'+++#')
        self.assertIn('#NAM# Otto', out)
        self.assertIn('#QTH# Musterstadt', out)
        self.assertIn('#LOC# JO00AA\r', out)              # unknown software: 6 characters

    def test_locator_always_marked(self):
        # a known station that is not PoPT got the bare locator without '#LOC#' (fixed)
        other = SimpleNamespace(software='TNN')
        self.assertEqual(self._answer(b'--+#', other), '\r#LOC# JO00AA\r')
        popt = SimpleNamespace(software='PoPT')
        self.assertEqual(self._answer(b'--+#', popt), '\r#LOC# ' + LOC + '\r')

    def test_unknown_combination_ignored(self):
        self.assertEqual(self._answer(b'---#'), '')
        self.assertEqual(self._answer(b'xyz#'), '')



class TestSetLinesNeedTheRight(unittest.TestCase):
    """ R43 C2 (rights hunt R42, DEV-Rechte): #NAM#/#QTH#/#LOC# only with NAME/QTH/LOC in get_allowed_cmds() """
    def _run(self, line: bytes, allowed=None):
        cli_obj, _sent = make_cli('NODE', allowed=allowed)
        calls = []
        for name in ('cmd_set_name', 'cmd_set_qth', 'cmd_set_loc'):
            setattr(cli_obj.user_db_cmds, name, (lambda n: lambda: calls.append(n) or 'set')(name))
        out = CliStrCommands(cli_obj).exec_str_cmd(line)
        return out, calls

    def test_with_the_right_it_sets(self):
        for line, fnc in ((b'#NAM# Otto\r', 'cmd_set_name'), (b'#QTH# Testort\r', 'cmd_set_qth'),
                          (b'#LOC# JO11BB\r', 'cmd_set_loc')):
            with self.subTest(line=line):
                self.assertEqual(self._run(line), ('set', [fnc]))

    def test_without_the_right_nothing_is_stored(self):
        minimal = ['QUIT', 'BYE', 'HELP', '?', 'TIME', 'STAT']
        for line in (b'#NAM# Otto\r', b'#QTH# Testort\r', b'#LOC# JO11BB\r'):
            with self.subTest(line=line):
                self.assertEqual(self._run(line, allowed=minimal), ('', []))
        # only the matching right counts: NAME does not open QTH
        self.assertEqual(self._run(b'#QTH# Testort\r', allowed=minimal + ['NAME']), ('', []))

    def test_a_failing_check_refuses(self):
        cli_obj, _sent = make_cli('NODE')
        cli_obj.get_allowed_cmds = lambda: 1 / 0
        cli_obj.user_db_cmds.cmd_set_name = lambda: self.fail('stored despite a failing check')
        with self.assertLogs(level='WARNING'):
            self.assertEqual(CliStrCommands(cli_obj).exec_str_cmd(b'#NAM# Otto\r'), '')


if __name__ == '__main__':
    unittest.main()
