"""R74 (user wish, KOORDINATION): UDB LIST [pattern] [page] - the calls of the user DB, sorted, 6 columns, 60 a
page. Only with SYS login: never a guest, no_login or with_login without SYS (the calls are data of third parties).
Texts in all 11 languages, help page in all 11. Invented calls only.
"""
import cli  # noqa: F401  (import order)
import os
import unittest
from types import SimpleNamespace

from cli import cli_udb_list
from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
from cfg.string_tab import STR_TABLE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYS = ('cli_udb_search_limit', 'cli_udb_list_sysop', 'cli_udb_list_syntax', 'cli_udb_list_none', 'cli_udb_list_head', 'cli_udb_list_more')
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
CALLS = ['MD%dA%02d' % (n % 9 + 1, n) for n in range(130)] + ['ALL', 'MD2BBB-15']


def tr(key):
    return STR_TABLE[key][1]


class _Udb:
    def __init__(self, calls):
        self.db = {c: SimpleNamespace(call_str=c) for c in calls}


def _cmd(words, sysop, calls=CALLS, lang=1):
    conn = SimpleNamespace(my_call_str='MD1BBS', to_call_str='MD5ABC')
    cli_main = SimpleNamespace(cli_name='NODE', connection=conn, popt_handler=None, userDB=_Udb(calls),
                               userDB_ent=None, cli_lang=lang, cli_encoding=('utf-8',), is_sysop_login=sysop,
                               parameter=[w.encode() for w in words], stat_identifier=None)
    return CliCmdUserDB(cli_main).cmd_udb()


class Pure(unittest.TestCase):
    def test_parse(self):
        p = cli_udb_list.parse_args
        self.assertEqual(p([]), ('', 1))
        self.assertEqual(p(['md*']), ('MD*', 1))
        self.assertEqual(p(['3']), ('', 3))
        self.assertEqual(p(['MD?A*', '2']), ('MD?A*', 2))
        for bad in (['0'], ['MD*', 'x'], ['a', 'b', 'c'], ['MD;DROP'], ['M' * 13], ['MD*\n'.strip() + '\\'],
                    ['MD*', '1\n0']):
            self.assertIsNone(p(bad), bad)

    def test_match_sorted_without_all(self):
        got = cli_udb_list.matching(CALLS, '')
        self.assertEqual(got, sorted(got))
        self.assertNotIn('ALL', got)
        self.assertEqual(len(got), 131)
        self.assertEqual(cli_udb_list.matching(CALLS, 'MD2'), [c for c in got if c.startswith('MD2')])
        self.assertEqual(cli_udb_list.matching(CALLS, 'MD?A00'), ['MD1A00'])
        self.assertEqual(cli_udb_list.matching(['md1abc'], 'MD1*'), ['MD1ABC'])

    def test_pages_and_columns(self):
        calls = cli_udb_list.matching(CALLS, '')
        lines, pages = cli_udb_list.page_lines(calls, 1)
        self.assertEqual(pages, 3)
        self.assertEqual(len(lines), 10)
        self.assertTrue(all(len(ln) <= 79 for ln in lines))
        self.assertEqual(sum(len(ln.split()) for ln in lines), 60)
        last, _ = cli_udb_list.page_lines(calls, 3)
        self.assertEqual(sum(len(ln.split()) for ln in last), 11)
        self.assertEqual(cli_udb_list.page_lines(calls, 9)[0], [])

    def test_answer_more_and_none(self):
        out = cli_udb_list.udb_list(CALLS, ['MD*'], tr)
        self.assertIn('131 calls, page 1/3', out)
        self.assertIn('more: UDB LIST MD* 2', out)
        self.assertNotIn('more:', cli_udb_list.udb_list(CALLS, ['MD*', '3'], tr))
        self.assertIn('no entry', cli_udb_list.udb_list(CALLS, ['XX*'], tr))
        self.assertIn('Syntax', cli_udb_list.udb_list(CALLS, ['a', 'b', 'c'], tr))
        self.assertIn('more: UDB LIST 2', cli_udb_list.udb_list(CALLS, [], tr))


class Command(unittest.TestCase):
    def test_sysop_gets_the_list(self):
        out = _cmd(['LIST'], True)
        self.assertIn('MD1A00', out)
        self.assertIn('page 1/3', out)
        self.assertIn('MD2BBB-15', _cmd(['list', 'md2*'], True))

    def test_no_sysop_no_list(self):
        for sysop in (False, None, 0):
            out = _cmd(['LIST'], sysop)
            self.assertIn('sysop only', out)
            self.assertNotIn('MD1A00', out)
            self.assertNotIn('131', out)
            self.assertNotIn('MD', _cmd(['LIST', 'MD*'], sysop))

    def test_page_past_the_end_is_the_last(self):
        """ E12.75: one page and UDB LIST 2 said 'page 2/1' without a call """
        out = cli_udb_list.udb_list(CALLS, ['MD2*', '2'], tr)
        self.assertIn('page 1/1', out)
        self.assertIn('MD2BBB-15', out)
        out = cli_udb_list.udb_list(CALLS, ['99'], tr)
        self.assertIn('page 3/3', out)
        self.assertNotIn('more:', out)

    def test_no_sysop_answers_as_an_unknown_command(self):
        """ E12.75 (R1): the CLI's answer to an unknown command, not 'sysop only' """
        conn = SimpleNamespace(my_call_str='MD1BBS', to_call_str='MD5ABC')
        for sysop in (False, True):
            main = SimpleNamespace(cli_name='NODE', connection=conn, popt_handler=None, userDB=_Udb(CALLS),
                                   userDB_ent=None, cli_lang=1, cli_encoding=('utf-8',), is_sysop_login=sysop,
                                   parameter=[b'LIST'], stat_identifier=None,
                                   _unknown_cmd_text=lambda: '\r # UNKNOWN-TEXT\r')
            out = CliCmdUserDB(main).cmd_udb()
            if sysop:
                self.assertIn('MD1A00', out)
            else:
                self.assertEqual(out, '\r # UNKNOWN-TEXT\r')

    def test_sysop_check_error_is_no(self):
        class Bad:
            @property
            def is_sysop_login(self):
                raise RuntimeError('x')
        conn = SimpleNamespace(my_call_str='MD1BBS', to_call_str='MD5ABC')
        main = Bad()
        for k, v in dict(cli_name='NODE', connection=conn, popt_handler=None, userDB=_Udb(CALLS), userDB_ent=None,
                         cli_lang=1, cli_encoding=('utf-8',), parameter=[b'LIST'], stat_identifier=None).items():
            setattr(main, k, v)
        self.assertIn('sysop only', CliCmdUserDB(main).cmd_udb())

    def test_lines_fit_and_language(self):
        out = _cmd(['LIST'], True, lang=0)
        self.assertIn('Seite 1/3', out)
        self.assertTrue(all(len(ln) <= 79 for ln in out.split('\r')))


class N206(unittest.TestCase):
    """ N206 = b: the search stays open without login, but hides entries with UDB PRIVAT ON and stops after 10 a
        connection; the single query hides them too; SYS sees everything, without a limit """

    def setUp(self):
        from cfg_tmpdir import TmpDataDirMixin
        self._mix = TmpDataDirMixin()
        self._mix.setUp()
        self.addCleanup(self._mix.tearDown)
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        for c in ('MD1AAA', 'MD1BBB', 'MD1CCC'):
            self.db.get_entry(c, add_new=True).Name = 'Erika'
        self.db.get_entry('MD1BBB', add_new=False).udb_private = True

    def mod(self, sysop):
        conn = SimpleNamespace(my_call_str='MD1BOX', to_call_str='MD5ABC')
        main = SimpleNamespace(cli_name='NODE', connection=conn, popt_handler=None, userDB=self.db, userDB_ent=None,
                               cli_lang=1, cli_encoding=('utf-8',), is_sysop_login=sysop, parameter=[],
                               stat_identifier=None)
        return main, CliCmdUserDB(main)

    def run_cmd(self, main, mod, *words):
        main.parameter = [w.encode() for w in words]
        return mod.cmd_udb()

    def test_search_hides_private(self):
        main, mod = self.mod(False)
        out = self.run_cmd(main, mod, 'MD1*')
        self.assertIn('MD1AAA', out)
        self.assertNotIn('MD1BBB', out)
        self.assertIn('2 calls', out)
        main, mod = self.mod(True)
        self.assertIn('MD1BBB', self.run_cmd(main, mod, 'MD1*'))

    def test_private_ssid_entry_by_its_base(self):
        self.db.get_entry('MD1BBB-7', add_new=True, with_ssid=True).Name = 'Erika'
        self.assertIn('MD1BBB-7', self.db.db)
        main, mod = self.mod(False)
        self.assertNotIn('MD1BBB', self.run_cmd(main, mod, 'MD1*'))

    def test_single_query_hides_private(self):
        main, mod = self.mod(False)
        self.assertIn('MD1AAA', self.run_cmd(main, mod, 'MD1AAA'))
        out = self.run_cmd(main, mod, 'MD1BBB')
        self.assertNotIn('MD1BBB', out)
        self.assertIn('not in user database', out)
        main, mod = self.mod(True)
        self.assertIn('MD1BBB', self.run_cmd(main, mod, 'MD1BBB'))

    def test_ten_searches_a_connection(self):
        main, mod = self.mod(False)
        for n in range(10):
            self.assertIn('MD1AAA', self.run_cmd(main, mod, 'MD1*'), n)
        out = self.run_cmd(main, mod, 'MD*')
        self.assertIn('at most 10', out)
        self.assertNotIn('MD1AAA', out)
        self.assertIn('MD1AAA', self.run_cmd(main, mod, 'MD1AAA'), 'the single query has no limit')
        main2, mod2 = self.mod(False)
        self.assertIn('MD1AAA', self.run_cmd(main2, mod2, 'MD1*'), 'a new connection counts anew')

    def test_sysop_no_limit(self):
        main, mod = self.mod(True)
        for n in range(15):
            self.assertIn('MD1AAA', self.run_cmd(main, mod, 'MD1*'), n)


class Texts(unittest.TestCase):
    def test_eleven_languages(self):
        for key in KEYS:
            texts = STR_TABLE[key]
            self.assertEqual(len(texts), 11, key)
            self.assertTrue(all(texts), key)
        for i in range(11):
            STR_TABLE['cli_udb_list_head'][i].format(pattern='*', n=1, page=1, pages=1)
            STR_TABLE['cli_udb_list_more'][i].format(cmd='UDB LIST 2')
            STR_TABLE['cli_udb_list_none'][i].format(pattern='*')

    def test_help_pages(self):
        for lang in LANGS:
            path = os.path.join(ROOT, 'data', 'help', lang, 'udb.txt')
            with open(path, encoding='utf-8') as f:
                text = f.read()
            self.assertIn('UDB LIST', text, lang)
            self.assertIn('10', text, lang)
            self.assertIn('@sysop', text, lang)
            self.assertTrue(all(len(ln) <= 79 and '\t' not in ln for ln in text.split('\n')), lang)
            self.assertLess(text.index('@sysop'), text.index('UDB LIST', text.index('@sysop')), lang)


if __name__ == '__main__':
    unittest.main()
