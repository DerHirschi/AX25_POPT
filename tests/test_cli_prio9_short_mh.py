import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 9 (DEV-Converse report, decision DEV-Koordination), CLI part:
E10 short forms like TNN: T = TALK, S = STAT (S P|E|L|I -> PSTAT CSTAT BWSTAT IPSTAT through the right check);
E12 MH filter: MH [port] [n] [call*] [+].
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

from cli_fake import make_cli, resolve
from cli.cli_commands.cli_cmd_myHeard import mh_filter_args, mh_match


class TestShortForms(unittest.TestCase):
    def test_t_is_talk_for_everybody(self):
        for sysop in (False, True):
            c, _ = make_cli('NODE', sysop=sysop)
            self.assertEqual(resolve(c, 'T'), 'TALK', sysop)
        c, _ = make_cli('NODE', sysop=True)
        self.assertEqual(resolve(c, 'TN'), 'TNLOG')
        self.assertEqual(resolve(c, 'TI'), 'TIME')

    def test_s_is_stat_in_the_node(self):
        for sysop in (False, True):
            c, _ = make_cli('NODE', sysop=sysop)
            self.assertEqual(resolve(c, 'S'), 'STAT', sysop)
        c, _ = make_cli('NODE', sysop=True)
        self.assertEqual(resolve(c, 'SY'), 'SYS')
        self.assertEqual(resolve(c, 'SE'), 'SEC')
        self.assertEqual(resolve(c, 'SC'), 'SCHED')

    def test_box_keeps_s(self):
        c, _ = make_cli('BOX')
        self.assertEqual(resolve(c, 'S'), 'S')

    def run_stat(self, c, args):
        c.set_parameter([a.encode() for a in args.split()])
        return c._tnn_cmds.cmd_stat()

    def test_letters_run_their_command_with_the_rest(self):
        c, _ = make_cli('NODE')
        seen = {}
        for name in ('PSTAT', 'CSTAT', 'BWSTAT', 'IPSTAT'):
            entry = list(c._command_set[name])
            entry[1] = (lambda n: (lambda: (seen.__setitem__(n, [p.decode() for p in c.parameter]), f'<{n}>')[1]))(name)
            c._command_set[name] = tuple(entry)
        self.assertEqual(self.run_stat(c, 'P'), '<PSTAT>')
        self.assertEqual(self.run_stat(c, 'e'), '<CSTAT>')
        self.assertEqual(self.run_stat(c, 'L'), '<BWSTAT>')
        self.assertEqual(self.run_stat(c, 'I *'), '<IPSTAT>')
        self.assertEqual(seen['IPSTAT'], ['*'])
        self.assertEqual(seen['PSTAT'], [])

    def test_no_letter_or_unknown_letter(self):
        c, _ = make_cli('NODE')
        for args in ('', 'X', 'H'):
            self.assertIn('S P = PSTAT', self.run_stat(c, args), args)

    def test_target_not_allowed_answers_like_unknown(self):
        c, _ = make_cli('NODE', allowed=['STAT', 'HELP'])
        called = []
        entry = list(c._command_set['PSTAT'])
        entry[1] = lambda: called.append(1) or 'x'
        c._command_set['PSTAT'] = tuple(entry)
        self.assertEqual(self.run_stat(c, 'P'), c._unknown_cmd_text())
        self.assertEqual(called, [])


def _entry(call, port):
    return SimpleNamespace(own_call=call, port_id=port, last_seen=datetime.now(), route=[], pac_n=1)


class TestMhFilter(unittest.TestCase):
    def run_cmd(self, fnc, args=''):
        c, _sent = make_cli('NODE')
        mod = c._my_heard_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.get_all_port_ids.return_value = [0, 1, 2]
        mod._mh = MagicMock()
        mod._mh.get_sort_mh_entry.return_value = {k: _entry(k, p) for k, p in (
            ('MD2AAA', 0), ('MD2BBB-1', 1), ('MD3CCC', 1), ('MD2AAA-7', 2))}
        mod._user_db = MagicMock()
        mod._user_db.get_entry.return_value = SimpleNamespace(LOC='JO40AA', Distance=12.6, TYP='')
        c.set_parameter([a.encode() for a in args.split()])
        return getattr(mod, fnc)()

    def test_prefix(self):
        out = self.run_cmd('cmd_mh', 'MD2*')
        for call in ('MD2AAA', 'MD2BBB-1', 'MD2AAA-7'):
            self.assertIn(call, out)
        self.assertNotIn('MD3CCC', out)

    def test_exact_with_ssid(self):
        out = self.run_cmd('cmd_mh', 'md2aaa')
        self.assertRegex(out, r'MD2AAA(\s|$)')         # R66: no blank at the end of a line any more
        self.assertNotIn('MD2AAA-7', out)
        self.assertIn('MD2AAA-7', self.run_cmd('cmd_mh', 'MD2AAA-7'))

    def test_numbers_keep_their_rule(self):
        out = self.run_cmd('cmd_mh', '1 MD2*')          # port 1 and the filter, any order
        self.assertIn('MD2BBB-1', out)
        self.assertNotIn('MD3CCC', out)
        self.assertNotRegex(out, r'MD2AAA(\s|$)')
        self.assertEqual(self.run_cmd('cmd_mh', 'MD2* 1'), out)
        out = self.run_cmd('cmd_mh', '1')                # as before
        self.assertIn('MD3CCC', out)
        self.assertNotIn('MD2AAA', out)

    def test_plus_is_the_long_list(self):
        out = self.run_cmd('cmd_mh', 'MD3* +')
        self.assertIn('MD3CCC', out)
        self.assertIn('JO40AA', out)                     # long form
        self.assertNotIn('MD2', out)
        self.assertEqual(self.run_cmd('cmd_mhl', 'MD3*'), out)

    def test_invalid_words(self):
        for args in ('MD2**', 'MD/2', '+ +', 'MD2AAAAAAAA*', '1 2 3', '²'):
            self.assertIn('MH [port] [n] [call*] [+]', self.run_cmd('cmd_mh', args), args)

    def test_no_hit(self):
        self.assertIn(' # ', self.run_cmd('cmd_mh', 'MD9*'))

    def test_helpers(self):
        self.assertEqual(mh_filter_args([b'5', b'md2*', b'+']), (['5'], 'MD2*', True))
        self.assertIsNone(mh_filter_args([b'1', b'2', b'3']))          # at most port and count
        self.assertTrue(mh_match('MD2AAA', 'MD2AAA-0'))
        self.assertFalse(mh_match('MD2AAA', 'MD2AAA-1'))
        self.assertTrue(mh_match('', 'X'))


if __name__ == '__main__':
    unittest.main()
