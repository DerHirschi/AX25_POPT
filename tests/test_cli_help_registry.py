import cli  # noqa: F401
import unittest

from cli.cli_help.registry import CliCmd, resolve_cmd, default_help_key, ACCESS_SYSOP
from cli_fake import make_cli, resolve


class _Mod:
    def cmd_a(self):
        return 'A'

    def cmd_b(self):
        return 'B'


class TestHelpKey(unittest.TestCase):
    def test_special_names(self):
        for name, key in (('C!', 'c_excl'), ('L<', 'l_from'), ('L>', 'l_to'), ('L@', 'l_at'), ('?', 'shelp'),
                          ('CONNECT', 'connect'), ('L3MHEARD', 'l3mheard')):
            self.assertEqual(default_help_key(name), key)

    def test_explicit_key(self):
        self.assertEqual(CliCmd('CH', 2, 'x', help_key='mcast_ch').key, 'mcast_ch')
        self.assertEqual(CliCmd('C!', 2, 'x').key, 'c_excl')


class TestResolve(unittest.TestCase):
    TAB = {'CONNECT': 1, 'CONV': 3, 'CH': 2, 'CHIST': 3, 'MH': 0, 'MONITOR': 2}

    def r(self, text):
        return resolve_cmd(text, list(self.TAB), self.TAB.get)

    def test_priority_short_form_wins(self):
        self.assertEqual(self.r('C'), ['CONNECT'])
        self.assertEqual(self.r('CH'), ['CH'])
        self.assertEqual(self.r('CHI'), ['CHIST'])
        self.assertEqual(self.r('CON'), ['CONV'])

    def test_short_form_starting_the_input_wins(self):
        """ TNN check 2026-12-22: PO = PORT, CO = CONNECT, DE = DEST, RO = ROUTES """
        tab = {'PORT': 1, 'POPT': 4, 'POKER': 3, 'DEBUG': 3, 'DEST': 1, 'ROUTES': 1, 'ROUTING': 5,
               'LINKS': 1, 'LINFO': 2}

        def r(text):
            return resolve_cmd(text, list(tab), tab.get)
        self.assertEqual(r('PO'), ['PORT'])
        self.assertEqual(r('POK'), ['POKER'])
        self.assertEqual(r('POP'), ['POPT'])
        self.assertEqual(r('DE'), ['DEST'])
        self.assertEqual(r('DEB'), ['DEBUG'])
        self.assertEqual(r('ROU'), ['ROUTES'])
        self.assertEqual(r('ROUTI'), ['ROUTING'])
        self.assertEqual(r('LIN'), ['LINKS', 'LINFO'])         # both short forms start LIN: still ambiguous
        self.assertEqual(self.r('CO'), ['CONNECT'])

    def test_hidden_only_from_priority_length(self):
        # CONVERS (TNN host link, hidden) must not make CO/CON/CONV ambiguous or change them
        tab = dict(self.TAB, CONVERS=5)
        hid = {'CONVERS'}.__contains__

        def r(text):
            return resolve_cmd(text, list(tab), tab.get, hid)
        self.assertEqual(r('CO'), ['CONNECT'])                  # C starts CO (TNN); CONVERS never counts
        self.assertEqual(r('CON'), ['CONV'])
        self.assertEqual(r('CONV'), ['CONV'])
        self.assertEqual(r('CONVE'), ['CONVERS'])
        self.assertEqual(r('CONVERS'), ['CONVERS'])
        self.assertEqual(r('CONVERSX'), [])
        self.assertEqual(resolve_cmd('CONVE', ['CONVERS'], lambda c: 0, hid), [])    # 0 = whole name

    def test_prefix_and_ambiguous(self):
        self.assertEqual(self.r('M'), ['MH', 'MONITOR'])         # MH has no short form: still ambiguous
        self.assertEqual(self.r('MO'), ['MONITOR'])
        self.assertEqual(self.r('X'), [])
        self.assertEqual(self.r('CONNECTX'), [])

    def test_find_cmd_uses_same_rules(self):
        node, _ = make_cli('NODE', sysop=True)
        for text, cmd in (('C', 'CONNECT'), ('N', 'NODES'), ('T', 'TALK'), ('TN', 'TNLOG'), ('PAT', 'PATH')):
            self.assertEqual(resolve(node, text), cmd)
        self.assertEqual(resolve(node, 'CO'), 'CONNECT')
        self.assertEqual(resolve(node, 'PO'), 'PORT')
        self.assertIn('LINFO LINKS', resolve(node, 'LIN'))


class TestRegister(unittest.TestCase):
    def test_register_fills_table_and_meta(self):
        c, _ = make_cli('SYSOP')
        mod = _Mod()
        a = CliCmd('ZZA', 2, 'cmd_a', short='A command', str_vars=True, access=ACCESS_SYSOP)
        c._register(mod, (a,))
        self.assertEqual(c.command_set['ZZA'][0], 2)
        self.assertEqual(c.command_set['ZZA'][1](), 'A')
        self.assertEqual(c.command_set['ZZA'][2], 'A command')
        self.assertTrue(c.command_set['ZZA'][3])
        self.assertIs(c.cmd_meta['ZZA'], a)

    def test_register_replaces_in_place(self):
        c, _ = make_cli('SYSOP')
        order = list(c.command_set)
        c._register(_Mod(), (CliCmd('QUIT', 1, 'cmd_b', short='Quit'),))
        self.assertEqual(list(c.command_set), order)
        self.assertEqual(c.command_set['QUIT'][1](), 'B')

    def test_short_from_string_table(self):
        c, _ = make_cli('SYSOP')                    # language EN
        c._register(_Mod(), (CliCmd('ZZB', 0, 'cmd_b', short='fallback', short_key='help'),))
        self.assertEqual(c.command_set['ZZB'][2], 'Help')


if __name__ == '__main__':
    unittest.main()
