import cli  # noqa: F401
import os
import shutil
import tempfile
import time
import unittest

from cli.cli_help import help_render as render
from cli.cli_help.help_store import HelpStore, parse_help, lint_help, lang_dir
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP
from cli_fake import make_cli

LANG_DE, LANG_EN, LANG_NL = 0, 1, 2

CONNECT_EN = """# test file
@short Connect to a station
@syntax C <call> [via ...] [port]
@syntax C! <call>
@see C!, CONV
Connects you to another station.
Examples:
  C MD1ABC
@sysop
Sysop only line.
@sub VIA
Digipeaters in the order of the path.
@sysop
Sysop note for VIA.
"""


def lines_ok(test, text):
    for line in text.split('\r'):
        test.assertLessEqual(len(line), 79, line)
        test.assertNotIn('\t', line)
        test.assertNotIn('\n', line)


class HelpDirs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_help_')
        self.shipped = os.path.join(self.tmp, 'help')
        self.override = os.path.join(self.tmp, 'userdata', 'help')
        self.store = HelpStore(self.shipped, self.override)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, base, lang, rel, text):
        path = os.path.join(base, lang, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path


class TestParse(unittest.TestCase):
    def test_marks_and_sections(self):
        p = parse_help(CONNECT_EN)
        self.assertEqual(p.short, 'Connect to a station')
        self.assertEqual(p.syntax, ['C <call> [via ...] [port]', 'C! <call>'])
        self.assertEqual(p.see, ['C!', 'CONV'])
        self.assertEqual(p.main.body, ['Connects you to another station.', 'Examples:', '  C MD1ABC'])
        self.assertEqual(p.main.sysop, ['Sysop only line.'])
        self.assertEqual(p.subs['VIA'].body, ['Digipeaters in the order of the path.'])
        self.assertEqual(p.subs['VIA'].sysop, ['Sysop note for VIA.'])

    def test_crlf_bom(self):
        p = parse_help('﻿@short X\r\nText\r\n')
        self.assertEqual((p.short, p.main.body), ('X', ['Text']))

    def test_lint(self):
        self.assertEqual(lint_help(CONNECT_EN), [])
        # a second @see/@short replaced the first one (PLAN-AUTOMATION>CLI-4, game.txt)
        bad = lint_help('@short A\n@see POKER\n@see CONV\n@short B\n')
        self.assertEqual([p.split(':')[0] for p in bad], ['3', '4'])
        self.assertIn('second @see', bad[0])
        self.assertEqual(lint_help('@see POKER, CONV\n@sub X\ntext\n'), [])
        probs = lint_help('@foo bar\n' + 'x' * 80 + '\n\tTab\n@short\n')
        self.assertEqual(len(probs), 4, probs)

    def test_sysop_only_sub_hidden_for_users(self):
        page = parse_help('@short x\n@syntax FOO\ntext\n@sub A\nfor all\n@sub B\n@sysop\nsysop only\n')
        self.assertEqual(render.visible_subs(page, False), ['A'])
        self.assertEqual(render.visible_subs(page, True), ['A', 'B'])
        self.assertIn('More: HELP FOO A\r', render.detail_page('FOO', 0, 'x', page))
        self.assertIn('HELP FOO A, HELP FOO B', render.detail_page('FOO', 0, 'x', page, is_sysop=True))

    def test_lang_dir(self):
        self.assertEqual((lang_dir(0), lang_dir(1), lang_dir(10), lang_dir(99), lang_dir(None)),
                         ('de', 'en', 'esp', 'en', 'en'))


class TestStore(HelpDirs):
    def test_fallback_order(self):
        self.put(self.shipped, 'en', 'connect.txt', '@short shipped en\n')
        self.assertEqual(self.store.get_page('connect', LANG_DE).short, 'shipped en')
        self.put(self.override, 'en', 'connect.txt', '@short override en\n')
        self.assertEqual(self.store.get_page('connect', LANG_DE).short, 'override en')
        self.put(self.shipped, 'de', 'connect.txt', '@short shipped de\n')
        self.assertEqual(self.store.get_page('connect', LANG_DE).short, 'shipped de')
        self.put(self.override, 'de', 'connect.txt', '@short override de\n')
        self.assertEqual(self.store.get_page('connect', LANG_DE).short, 'override de')
        self.assertEqual(self.store.get_page('connect', LANG_EN).short, 'override en')
        self.assertIsNone(self.store.get_page('nothing', LANG_DE))

    def test_short_only_user_language(self):
        self.put(self.shipped, 'en', 'mh.txt', '@short MH list\n')
        self.assertEqual(self.store.get_short('mh', LANG_NL), '')
        self.assertEqual(self.store.get_short('mh', LANG_EN), 'MH list')

    def test_sysop_change_without_restart(self):
        path = self.put(self.override, 'en', 'mh.txt', '@short old\n')
        self.assertEqual(self.store.get_page('mh').short, 'old')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('@short new\n')
        os.utime(path, (time.time() + 5, time.time() + 5))
        self.assertEqual(self.store.get_page('mh').short, 'new')

    def test_topics(self):
        self.put(self.shipped, 'en', 'topics/rights.txt', 'Rights text\n')
        self.put(self.override, 'de', 'topics/abbrev.txt', 'Kuerzel\n')
        self.assertEqual(self.store.list_topics(LANG_DE), ['ABBREV', 'RIGHTS'])
        self.assertEqual(self.store.get_topic('RIGHTS', LANG_DE).main.body, ['Rights text'])
        self.assertIsNone(self.store.get_topic('../x', LANG_EN))


class TestRender(unittest.TestCase):
    def test_short_form_title(self):
        self.assertEqual(render.title('CONNECT', 1), 'CONNECT (C)')
        self.assertEqual(render.title('MH', 0), 'MH')
        self.assertEqual(render.title('POPT', 4), 'POPT')

    def test_one_line(self):
        self.assertEqual(render.one_line('CONNECT', 1, 'Connect'), '\rCONNECT (C)   Connect\r')

    def test_detail_sysop_and_sub(self):
        page = parse_help(CONNECT_EN)
        user = render.detail_page('CONNECT', 1, 'Connect', page)
        sysop = render.detail_page('CONNECT', 1, 'Connect', page, is_sysop=True)
        self.assertIn('Syntax: C <call>', user)
        self.assertIn('        C! <call>', user)
        self.assertNotIn('Sysop only', user)
        self.assertIn('Sysop only line.', sysop)
        self.assertIn('HELP CONNECT VIA', user)
        self.assertIn('See also: C!, CONV', user)
        sub = render.detail_page('CONNECT', 1, 'Connect', page, sub='VIA')
        self.assertIn('Digipeaters', sub)
        self.assertNotIn('Sysop note', sub)
        for text in (user, sysop, sub):
            lines_ok(self, text)

    def test_detail_without_file(self):
        out = render.detail_page('MH', 0, 'MYHeard List', None, access=ACCESS_SYSOP)
        self.assertEqual(out, '\r=== MH ===\rMYHeard List\rAccess: sysop (SYS login)\r')

    def test_wrapping(self):
        page = parse_help('word ' * 40 + '\n  ' + 'y' * 100 + '\n')
        lines_ok(self, render.detail_page('X', 0, '', page))

    def test_transliterate(self):
        self.assertEqual(render.transliterate('Grüße', 'ascii'), 'Gruesse')
        self.assertEqual(render.transliterate('Grüße', 'UTF-8'), 'Grüße')
        self.assertEqual(render.transliterate('Grüße', 'cp437'), 'Grüße')
        self.assertEqual(render.transliterate('a–b', 'latin-1'), 'a-b')

    def test_help_list_grouped(self):
        out = render.help_list([('MH', 'mh', 'MH list'), ('QUIT', 'general', 'Quit'), ('X', 'mh', '')], '//')
        self.assertIn('-- General --\r //QUIT       = Quit\r-- MH / heard --\r //MH         = MH list\r', out)
        self.assertNotIn(' //X ', out)
        lines_ok(self, out)

    def test_index(self):
        out = render.index_page(['C%d' % i for i in range(9)], ['RIGHTS'])
        self.assertIn('HELP - Index:', out)
        self.assertIn('Topics:\r RIGHTS', out)
        lines_ok(self, out)


class TestCliHelpCommands(HelpDirs):
    def cli(self, typ='NODE', **kw):
        c, sent = make_cli(typ, **kw)
        c._help_cmds._store = self.store
        return c

    def run_cmd(self, c, cmd, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return getattr(c._help_cmds, cmd)()

    def test_detail_by_abbreviation(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        out = self.run_cmd(self.cli(), 'cmd_help', 'c')
        self.assertTrue(out.startswith('\r=== CONNECT (C) ===\rSyntax: C <call>'), out)
        self.assertIn('Access: by user level', out)

    def test_language_and_fallback(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        self.put(self.shipped, 'de', 'connect.txt', '@short Verbinden\nVerbindet dich.\n')
        self.assertIn('Verbindet dich.', self.run_cmd(self.cli(lang=LANG_DE), 'cmd_help', 'CONNECT'))
        self.assertIn('Connects you', self.run_cmd(self.cli(lang=LANG_NL), 'cmd_help', 'CONNECT'))

    def test_not_allowed_and_unknown_same_answer(self):
        self.put(self.shipped, 'en', 'tnlog.txt', '@short Telnet log\n')
        user = self.cli(sysop=False)                           # TNLOG only for sysops
        self.assertEqual(self.run_cmd(user, 'cmd_help', 'TNLOG'), "\rNo HELP available for 'TNLOG'.\r")
        self.assertEqual(self.run_cmd(user, 'cmd_help', 'XYZ'), "\rNo HELP available for 'XYZ'.\r")
        sysop = self.cli(sysop=True)
        self.assertIn('=== TNLOG (TN) ===', self.run_cmd(sysop, 'cmd_help', 'TNLOG'))

    def test_sysop_part(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        self.assertNotIn('Sysop only', self.run_cmd(self.cli(sysop=False), 'cmd_help', 'C'))
        self.assertIn('Sysop only', self.run_cmd(self.cli(sysop=True), 'cmd_help', 'C'))

    def test_sub_topic(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        c = self.cli()
        self.assertIn('Digipeaters', self.run_cmd(c, 'cmd_help', 'C via'))
        self.assertEqual(self.run_cmd(c, 'cmd_help', 'C nope'), "\rNo HELP available for 'CONNECT nope'.\r")

    def test_ambiguous(self):
        out = self.run_cmd(self.cli(), 'cmd_help', 'LIN')
        self.assertIn('LINFO LINKS ?', out)                # CO is CONNECT since the TNN check

    def test_short_help_one_line(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        c = self.cli()
        self.assertEqual(self.run_cmd(c, 'cmd_shelp', 'C'), '\rCONNECT (C)   Connect to a station\r')
        # no file: one-liner of the command table
        self.assertEqual(self.run_cmd(c, 'cmd_shelp', 'MH'), '\rMH            MYHeard List\r')
        self.assertEqual(self.run_cmd(c, 'cmd_shelp', 'XYZ'), "\rNo HELP available for 'XYZ'.\r")

    def test_short_from_meta_string_table(self):
        c = self.cli(lang=LANG_DE)
        c._register(c._help_cmds, (CliCmd('ZZHELP', 0, 'cmd_help', short='x', short_key='help'),))
        c.rights_manager.get_allowed_cli_commands.return_value = ['ZZHELP']
        self.assertEqual(self.run_cmd(c, 'cmd_shelp', 'ZZ'), '\rZZHELP        Hilfe\r')

    def test_index_and_topic(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        self.put(self.shipped, 'en', 'tnlog.txt', '@short Telnet log\n')
        self.put(self.shipped, 'en', 'topics/rights.txt', '@short Rights\nWho may use what.\n')
        out = self.run_cmd(self.cli(sysop=False), 'cmd_help', 'INDEX')
        self.assertIn('CONNECT', out)
        self.assertNotIn('TNLOG', out)
        self.assertIn('RIGHTS', out)
        self.assertIn('Who may use what.', self.run_cmd(self.cli(), 'cmd_help', 'RIGHTS'))

    def test_hidden_not_listed(self):
        c = self.cli()
        c._register(c._help_cmds, (CliCmd('ZZHID', 0, 'cmd_help', short='hidden one', hidden=True),))
        c.rights_manager.get_allowed_cli_commands.return_value = ['ZZHID', 'QUIT']
        self.assertNotIn('ZZHID', self.run_cmd(c, 'cmd_shelp'))
        self.assertNotIn('ZZHID', self.run_cmd(c, 'cmd_help'))

    def test_umlauts_for_ascii_user(self):
        self.put(self.shipped, 'de', 'connect.txt', '@short Verbindung aufbauen\nVerbindet über Digis.\n')
        c = self.cli(lang=LANG_DE)
        c._encoding = ('ascii', 'ignore')
        self.assertIn('Verbindet ueber Digis.', self.run_cmd(c, 'cmd_help', 'C'))

    def test_full_list_line_length(self):
        for typ in ('NODE', 'SYSOP', 'BOX', 'MCAST'):
            lines_ok(self, self.run_cmd(self.cli(typ, sysop=True), 'cmd_help'))



class TestSubHelp(HelpDirs):
    """ DefaultCLI.help_page(): sub help of modules ('SEC ?', 'GAME ?', '//H' in the APRS chat) """
    def cli(self, **kw):
        c, sent = make_cli('NODE', **kw)
        c._help_cmds._store = self.store
        return c

    def test_no_page_empty(self):
        self.assertEqual(self.cli().help_page('CONNECT'), '')
        self.assertEqual(self.cli().help_page('NOSUCHCMD'), '')

    def test_page_and_sub(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        c = self.cli()
        self.assertIn('=== CONNECT (C) ===', c.help_page('connect'))
        self.assertIn('Digipeaters', c.help_page('CONNECT', 'VIA'))
        self.assertEqual(c.help_page('CONNECT', 'NOPE'), '')

    def test_fallback_en_switch(self):
        self.put(self.shipped, 'en', 'connect.txt', CONNECT_EN)
        de = self.cli(lang=LANG_DE)
        self.assertIn('Connects you', de.help_page('CONNECT'))
        self.assertEqual(de.help_page('CONNECT', fallback_en=False), '')
        self.put(self.shipped, 'de', 'connect.txt', '@short Verbinden\nVerbindet dich.\n')
        self.assertIn('Verbindet dich.', de.help_page('CONNECT', fallback_en=False))

    def test_game_question_mark(self):
        c = self.cli(lang=LANG_DE)
        c.set_parameter([b'?'])
        self.put(self.shipped, 'en', 'game.txt', '@short Games\nNew game help.\n')
        old = c._game_cmds.cmd_game()           # only EN page: the old (translated) text stays
        self.assertNotIn('New game help.', old)
        self.put(self.shipped, 'de', 'game.txt', '@short Spiele\nNeue Spielhilfe.\n')
        c.set_parameter([b'?'])
        self.assertIn('Neue Spielhilfe.', c._game_cmds.cmd_game())


if __name__ == '__main__':
    unittest.main()
