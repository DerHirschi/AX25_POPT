import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Audit T8 (LUECKEN_AUDIT_R42_TEIL5): TNN names longer than the PoPT command - handbook 1.79mh05 (SY)SOP,
(MH)EARD, (AX)IPR. 'SYSOP' (login macros of terminal programs) and 'MHEARD' must reach SYS and MH with the
rights of those commands; more letters than the TNN name stay unknown.
"""
import re
import unittest

from cli.cli_main.cliMain import DefaultCLI, TNN_LONG_NAMES
from tests import test_node_conn_matrix as M


def run(line: str) -> str:
    c = M.make_node_cli('L2', 'unknown')
    M.start(c)
    return re.sub(r'\(\d\d:\d\d(:\d\d)?\)', '', M.run(c, line))


class TestTnnLongNames(unittest.TestCase):
    def test_long_name_is_the_command(self):
        for line, cmd in (('SYSOP', 'SYS'), ('sysop', 'SYS'), ('SYSO', 'SYS'),
                          ('MHEARD', 'MH'), ('MHE', 'MH'), ('mheard', 'MH')):
            with self.subTest(line=line):
                self.assertEqual(run(line), run(cmd))

    def test_more_letters_stay_unknown(self):
        unknown = run('XQZW')
        for line in ('SYSOPX', 'MHEARDS', 'MHEX'):
            with self.subTest(line=line):
                self.assertEqual(run(line), unknown)

    def test_only_an_allowed_command(self):
        self.assertEqual(DefaultCLI._tnn_long_name('SYSOP', ['MH', 'SYS']), ['SYS'])
        self.assertEqual(DefaultCLI._tnn_long_name('SYSOP', ['MH']), [])
        self.assertEqual(DefaultCLI._tnn_long_name('AXIPR', ['AXIP']), ['AXIP'])
        self.assertEqual(DefaultCLI._tnn_long_name('AXIP', ['AXIP']), [])      # the name itself: normal way

    def test_table_names_are_prefixes(self):
        for long_name, cmd in TNN_LONG_NAMES.items():
            self.assertTrue(long_name.startswith(cmd) and len(long_name) > len(cmd), long_name)


if __name__ == '__main__':
    unittest.main()
