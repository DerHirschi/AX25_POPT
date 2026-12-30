""" KOORDINATION>BBS-276 (user): the text variable $shout - the newest 3 guestbook entries for C, info and news
texts. Empty while the guestbook is off, without a database, empty or on an error. The entries come from other
stations: no control characters, their '$' is never replaced (one pass), no line starts like a command or control
line of the other side (BBS / FBB / TNN, a mail of the box). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from cfg.popt_config import POPT_CFG
from cli import StringVARS as sv
from log_assert import assert_no_logs
from test_cli_guestbook import GbSqlite

CFG_ON = {'on': True, 'flood_interval_min': 0, 'flood_per_day': 0, 'keep': 50}
RISKY = ('#', '/', '*', '[', '>', '<', '!', ';', '$', '.', '-')


class ShoutCase(unittest.TestCase):
    cfg = CFG_ON

    def setUp(self):
        self.db = GbSqlite()
        self.handler = MagicMock(get_database=MagicMock(return_value=self.db))
        patcher = patch.object(POPT_CFG, 'get_guestbook_cfg', create=True, side_effect=lambda: dict(self.cfg))
        patcher.start()
        self.addCleanup(patcher.stop)

    def add(self, call, text, minute=0):
        self.db.gb_add(call, text, datetime(2026, 12, 30, 10, minute), 50)

    def shout(self, text='$shout'):
        return sv.replace_StringVARS(text, port_handler=self.handler)


class TestShoutContent(ShoutCase):
    def test_newest_three_compact(self):
        for i in range(5):
            self.add(f'MD{i + 1}ABC', f'Eintrag {i}', minute=i)
        lines = self.shout().split('\n')
        self.assertEqual(lines, ['30.12. 10:04 MD5ABC: Eintrag 4', '30.12. 10:03 MD4ABC: Eintrag 3',
                                 '30.12. 10:02 MD3ABC: Eintrag 2'])

    def test_wrapped_to_79(self):
        self.add('MD1ABC', ' '.join(['wort'] * 28))                      # 139 characters
        lines = self.shout().split('\n')
        self.assertGreater(len(lines), 1)
        self.assertTrue(lines[0].startswith('30.12. 10:00 MD1ABC: wort'))
        for line in lines:
            self.assertLessEqual(len(line), 79)
        for line in lines[1:]:
            self.assertTrue(line.startswith('  | wort'))

    def test_in_a_c_text(self):
        self.add('MD1ABC', 'hallo')
        out = self.shout('Willkommen\nGästebuch:\n$shout\n73')
        self.assertEqual(out, 'Willkommen\nGästebuch:\n30.12. 10:00 MD1ABC: hallo\n73')


class TestShoutEmpty(ShoutCase):
    def test_off(self):
        self.cfg = dict(CFG_ON, on=False)
        self.add('MD1ABC', 'hallo')
        self.assertEqual(self.shout('[$shout]'), '[]')

    def test_empty_guestbook(self):
        self.assertEqual(self.shout('[$shout]'), '[]')                  # no connection (a beacon): nothing

    def test_empty_guestbook_hint_in_the_users_language(self):
        # BBS-566: on and empty - a short hint for the user of the connection, in his language
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            conn = MagicMock(user_db_ent=MagicMock(Language=lang))
            with self.subTest(lang=lang):
                out = sv.get_shout(port_handler=self.handler, connection=conn)
                self.assertEqual(out, get_strTab('bbs_gb_shout_empty', lang))
                self.assertIn('SHOUT', out)
                self.assertLessEqual(len(out), 79)
        conn = MagicMock(user_db_ent=None)
        self.assertEqual(sv.get_shout(port_handler=self.handler, connection=conn), get_strTab('bbs_gb_shout_empty', 1))
        self.cfg = dict(CFG_ON, on=False)                               # off: nothing, also with a connection
        self.assertEqual(sv.get_shout(port_handler=self.handler, connection=conn), '')

    def test_no_database(self):
        for handler in (None, MagicMock(get_database=MagicMock(return_value=None))):
            with self.subTest(handler=type(handler).__name__):
                self.assertEqual(sv.replace_StringVARS('[$shout]', port_handler=handler), '[]')
        self.assertEqual(sv.get_shout(port_handler=object()), '')        # a handler without get_database

    def test_database_error_is_empty_and_logged(self):
        self.handler.get_database.return_value = MagicMock(gb_list=MagicMock(side_effect=RuntimeError('locked')))
        with self.assertLogs(level='ERROR') as logs:
            self.assertEqual(self.shout('[$shout]'), '[]')
        self.assertNotIn('locked', ' '.join(logs.output))                 # the type only, no text of the DB

    def test_no_log_when_fine(self):
        self.add('MD1ABC', 'hallo')
        with assert_no_logs(self):
            self.shout()


class TestShoutInjection(ShoutCase):
    def test_variables_in_an_entry_stay_text(self):
        self.add('MD1ABC', 'mein $ver und $destCall $shout $time')
        out = self.shout()
        self.assertEqual(out, '30.12. 10:00 MD1ABC: mein $ver und $destCall $shout $time')
        self.assertNotIn('PoPT', out)

    def test_control_characters_out(self):
        self.add('MD1ABC', 'eins\r#SYS\nzwei\x1b[2J\x07drei')                # stored past SHOUT (old row, import)
        out = self.shout()
        self.assertEqual(out.count('\n'), 0)
        for ch in '\r\x1b\x07':
            self.assertNotIn(ch, out)

    def test_no_line_starts_like_a_command(self):
        filler = ' '.join(['x'] * 28)                                   # the next word starts the 2nd line
        for word in ('#SYS', '/EX', '***', '*** reconnected to MD9EVL', '[FBB-7.0-AB1FHMRX$]', 'F>', '>', '<MD9EVL',
                     '!', ';PQ:', '$ver', '.', '-=', 'NNNN'):
            self.db = GbSqlite()
            self.handler.get_database.return_value = self.db
            self.add('MD1ABC', f'{filler} {word} ende')
            self.add('MD2ABC', f'{word} vorn', minute=1)
            with self.subTest(word=word):
                lines = self.shout().split('\n')
                self.assertGreater(len(lines), 2)
                for line in lines:
                    self.assertFalse(line.lstrip().startswith(RISKY), line)
                shown = word.replace('***', '**')                        # SECURITY>BBS-142 KANN
                self.assertTrue(any(shown in line for line in lines))   # the text stays readable
                self.assertNotIn('***', '\n'.join(lines))

    def test_no_line_reads_as_a_connect_answer(self):
        # SECURITY>BBS-142 SOLL: our own forward-connect parser (ax25_l3/fwd_connect) reads answer lines without a
        # sign before them - padded so that each phrase starts a follow-on line, none may match there
        from ax25.ax25_l3 import fwd_connect as fc
        patterns = (fc._ANSWER, fc._BACK, fc._END, fc._PROGRESS)
        for phrase in ('reconnected to MD2ABC', 'MD1XX} connected to MD2ABC', 'BS:MD1XX> Connected to MD2ABC',
                       'disconnected', 'no route', 'busy fm MD2ABC', 'returned to node MD2ABC', 'link setup',
                       'NNNN', '*** connected to MD2ABC'):
            at_start = 0
            for pad in range(0, 40, 3):
                self.db = GbSqlite()
                self.handler.get_database.return_value = self.db
                self.add('MD1ABC', ' '.join(['x'] * (25 + pad % 5)) + ' ' + 'y' * pad + ' ' + phrase)
                lines = self.shout().split('\n')
                shown = phrase.replace('***', '**')
                at_start += any(line[len('  | '):].startswith(shown) for line in lines[1:])
                with self.subTest(phrase=phrase, pad=pad):
                    for line in lines:
                        for rx in patterns:
                            self.assertIsNone(rx.match(line.encode()), (rx.pattern[:30], line))
                    for line in lines[1:]:
                        self.assertTrue(line.startswith('  | '), line)
            self.assertGreater(at_start, 0, phrase)                     # the padding did put it at a line start

    def test_call_column_only_call_characters(self):
        self.db.gb_add('MD1ABC\r#X', 'hallo', datetime(2026, 12, 30, 10, 0), 50)
        self.assertEqual(self.shout(), '30.12. 10:00 MD1ABCX: hallo')


if __name__ == '__main__':
    unittest.main()
