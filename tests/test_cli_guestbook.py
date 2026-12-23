import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Guestbook of the node CLI (SHOUT / GUEST, KOORDINATION>CLI R35, SKIZZE_SHOUTBOX.md). Real CLI
sessions (cli_exec) against a real SQLite database. The table and the gb_* methods are the
interface agreed with DEV-DB (CLI>DB-1, DB>CLI-2). Every case runs against GbSqlite below and, once
sql_db/db_guestbook.py is in the tree, a second time against SQL_Database itself (SQLite in memory).
Invented calls only (MD1ABC, MD2XYZ).
"""
import sqlite3
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from cfg.popt_config import POPT_CFG
from cli.cli_commands import cli_cmd_guestbook as gb
from cli_fake import make_cli
from db_fixtures import make_memory_db

HAS_DB_MIXIN = callable(getattr(make_memory_db(with_data=False), 'gb_add', None))


class GbSqlite:
    """ The DB interface for the guestbook (gb_add/gb_list/gb_total/gb_count/gb_delete) on SQLite """
    def __init__(self):
        self.con = sqlite3.connect(':memory:')
        self.con.execute('CREATE TABLE cli_guestbook (id INTEGER PRIMARY KEY, ts TEXT NOT NULL, '
                         'call TEXT NOT NULL, text TEXT NOT NULL)')

    @staticmethod
    def _ts(value):
        return value.strftime('%Y-%m-%d %H:%M:%S')

    def gb_add(self, call, text, ts, keep):
        cur = self.con.execute('INSERT INTO cli_guestbook (ts, call, text) VALUES (?, ?, ?)',
                               (self._ts(ts), call, text))
        self.con.execute('DELETE FROM cli_guestbook WHERE id NOT IN '
                         '(SELECT id FROM cli_guestbook ORDER BY id DESC LIMIT ?)', (int(keep),))
        return cur.lastrowid

    def gb_list(self, limit):
        return self.con.execute('SELECT id, ts, call, text FROM cli_guestbook ORDER BY id DESC LIMIT ?',
                                (int(limit),)).fetchall()

    def gb_total(self):
        return self.con.execute('SELECT COUNT(*) FROM cli_guestbook').fetchone()[0]

    def gb_count(self, call, since):
        return self.con.execute('SELECT COUNT(*) FROM cli_guestbook WHERE call = ? AND ts >= ?',
                                (call, self._ts(since))).fetchone()[0]

    def gb_delete(self, entry_id):
        return self.con.execute('DELETE FROM cli_guestbook WHERE id = ?', (int(entry_id),)).rowcount == 1


CFG_ON = {'on': True, 'flood_interval_min': 10, 'flood_per_day': 5, 'keep': 50}


class GbCase(unittest.TestCase):
    cfg = CFG_ON
    real_db = False                 # True: SQL_Database with the mixin of DEV-DB

    def setUp(self):
        self.db = make_memory_db(with_data=False) if self.real_db else GbSqlite()
        gb.GB_LOG_THROTTLE.reset()
        patcher = patch.object(POPT_CFG, 'get_guestbook_cfg', create=True, side_effect=lambda: dict(self.cfg))
        patcher.start()
        self.addCleanup(patcher.stop)

    def session(self, call='MD1ABC', sysop=False, guest=False, encoding='UTF-8'):
        c, sent = make_cli('NODE', sysop=sysop, call=call)
        c._connection.fixed_rights_level = 'telnet_guest' if guest else ''
        c._guestbook_cmds._popt_handler = MagicMock(get_database=MagicMock(return_value=self.db))
        c._encoding = (encoding, 'ignore')
        c.change_cli_state(0)                      # connect: ident + C text, then the command state
        c.cli_exec(b'')
        sent.clear()
        return c, sent

    @staticmethod
    def run_line(c, sent, line: bytes) -> bytes:
        sent.clear()
        c.cli_exec(line)
        return b''.join(sent)


class TestGuestbookOn(GbCase):
    def test_shout_and_list(self):
        c, sent = self.session()
        self.assertIn(b'Saved (nr 1)', self.run_line(c, sent, b'SHOUT Gruesse aus dem Testnetz!\r'))
        c2, sent2 = self.session(call='MD2XYZ-7')
        self.run_line(c2, sent2, b'SHO   Node   laeuft\x07 stabil\r')     # blanks/control chars cleaned
        out = self.run_line(c, sent, b'GU\r').decode()
        self.assertIn('=== Guestbook (2 of 2) ===', out)
        lines = [ln for ln in out.split('\r') if ln.strip()]
        self.assertIn('MD2XYZ', lines[1])                                 # newest first, base call
        self.assertNotIn('MD2XYZ-7', out)
        self.assertTrue(lines[1].endswith('Node laeuft stabil'))
        self.assertIn('MD1ABC', lines[2])
        for line in lines:
            self.assertLessEqual(len(line), 79)

    def test_long_text_wrapped_and_limit(self):
        c, sent = self.session()
        text = ('wort ' * 28).strip()                                     # 139 characters
        self.assertIn(b'Saved', self.run_line(c, sent, b'SHOUT ' + text.encode() + b'\r'))
        self.assertIn(b'Too long', self.run_line(c, sent, b'SHOUT ' + b'x' * 141 + b'\r'))
        out = self.run_line(c, sent, b'GUEST 1\r').decode()
        lines = [ln for ln in out.split('\r') if ln.strip()][1:]
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(len(line), 79)
        self.assertTrue(lines[1].startswith(' ' * gb._HEAD_WIDTH))

    def test_empty_text_and_empty_book(self):
        c, sent = self.session()
        self.assertIn(b'SHOUT <text>', self.run_line(c, sent, b'SHOUT\r'))
        self.assertIn(b'empty', self.run_line(c, sent, b'GUEST\r'))
        self.assertIn(b'GUEST [n]', self.run_line(c, sent, b'GUEST abc\r'))

    def test_umlaut_spelled_out_for_ascii_user(self):
        c, sent = self.session()
        self.run_line(c, sent, 'SHOUT Grüße'.encode() + b'\r')
        reader, rsent = self.session(call='MD2XYZ', encoding='ascii')
        out = self.run_line(reader, rsent, b'GUEST\r')
        self.assertIn(b'Gruesse', out)
        out = self.run_line(c, sent, b'GUEST\r')
        self.assertIn('Grüße'.encode(), out)

    def test_flood_limits(self):
        c, sent = self.session()
        self.assertIn(b'Saved', self.run_line(c, sent, b'SHOUT eins\r'))
        self.assertIn(b'Please wait', self.run_line(c, sent, b'SHOUT zwei\r'))
        # another call is not limited by MD1ABC
        c2, sent2 = self.session(call='MD2XYZ')
        self.assertIn(b'Saved', self.run_line(c2, sent2, b'SHOUT hallo\r'))
        # per day: 5 entries in the last 24 h, the newest older than the interval
        for hours in (1, 2, 3, 4, 5):
            self.db.gb_add('MD3ABC', 'alt', datetime.now() - timedelta(hours=hours), 50)
        c3, sent3 = self.session(call='MD3ABC')
        self.assertIn(b'5 per day', self.run_line(c3, sent3, b'SHOUT sechs\r'))
        self.db.gb_add('MD4ABC', 'alt', datetime.now() - timedelta(hours=25), 50)
        c4, sent4 = self.session(call='MD4ABC')
        self.assertIn(b'Saved', self.run_line(c4, sent4, b'SHOUT neu\r'))

    def test_keep(self):
        self.cfg = dict(CFG_ON, keep=3, flood_interval_min=0, flood_per_day=0)
        c, sent = self.session()
        for nr in range(5):
            self.run_line(c, sent, b'SHOUT nr %d\r' % nr)
        self.assertEqual(self.db.gb_total(), 3)
        self.assertIn(b'(3 of 3)', self.run_line(c, sent, b'GUEST 50\r'))

    def test_telnet_guest_reads_only(self):
        c, sent = self.session()
        self.run_line(c, sent, b'SHOUT hallo\r')
        g, gsent = self.session(call='MD2XYZ', guest=True)
        self.assertIn(b'only read', self.run_line(g, gsent, b'SHOUT ich auch\r'))
        self.assertIn(b'hallo', self.run_line(g, gsent, b'GUEST\r'))
        self.assertEqual(self.db.gb_total(), 1)

    def test_delete_sysop_only(self):
        c, sent = self.session()
        self.run_line(c, sent, b'SHOUT weg damit\r')
        self.assertIn(b'Sysop login (SYS) required', self.run_line(c, sent, b'GUEST DEL 1\r'))
        self.assertEqual(self.db.gb_total(), 1)
        s, ssent = self.session(call='MD2XYZ', sysop=True)
        self.assertIn(b'No such entry', self.run_line(s, ssent, b'GUEST DEL 9\r'))
        self.assertIn(b'Deleted (nr 1)', self.run_line(s, ssent, b'GUEST DEL 1\r'))
        self.assertEqual(self.db.gb_total(), 0)

    def test_no_text_variables(self):
        c, sent = self.session()
        self.run_line(c, sent, b'SHOUT $ver $call\r')
        self.assertIn(b'$ver $call', self.run_line(c, sent, b'GUEST\r'))


class TestGuestbookOff(GbCase):
    cfg = dict(CFG_ON, on=False)

    def test_off_commands_do_not_exist(self):
        c, sent = self.session()
        for line in (b'SHOUT hallo\r', b'GUEST\r'):
            self.assertIn(b'Invalid command. Try HELP.', self.run_line(c, sent, line))    # node: TNN text
        self.assertEqual(self.db.gb_total(), 0)
        self.assertNotIn('SHOUT', c.get_allowed_cmds())

    def test_off_without_config_getter(self):
        patch.stopall()
        with patch.object(POPT_CFG, 'get_guestbook_cfg', create=True, new=None):
            self.assertFalse(gb.guestbook_cfg()['on'])

    def test_handler_off_text(self):
        c, _ = self.session()
        self.assertIn('Guestbook is off', c._guestbook_cmds.cmd_shout())


class TestGuestbookFailClosed(GbCase):
    def test_no_database(self):
        c, sent = self.session()
        c._guestbook_cmds._popt_handler = MagicMock(get_database=MagicMock(return_value=None))
        self.assertIn(b'Not available', self.run_line(c, sent, b'SHOUT hallo\r'))
        self.assertIn(b'Not available', self.run_line(c, sent, b'GUEST\r'))

    def test_database_off(self):
        # DB>CLI-1: with the database off gb_count/gb_add/gb_total give None, gb_list []
        c, sent = self.session()
        self.db.gb_count = MagicMock(return_value=None)
        self.db.gb_add = MagicMock(return_value=None)
        self.assertIn(b'Not available', self.run_line(c, sent, b'SHOUT hallo\r'))
        self.db.gb_add.assert_not_called()
        self.cfg = dict(CFG_ON, flood_interval_min=0, flood_per_day=0)
        self.assertIn(b'Not available', self.run_line(c, sent, b'SHOUT hallo\r'))

    def test_database_error(self):
        c, sent = self.session()
        self.db.gb_add = MagicMock(side_effect=RuntimeError('locked'))
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertIn(b'Not available', self.run_line(c, sent, b'SHOUT hallo\r'))

    def test_cfg_values_clamped(self):
        self.cfg = {'on': 1, 'flood_interval_min': -5, 'flood_per_day': 'x', 'keep': 99999}
        cfg = gb.guestbook_cfg()
        self.assertFalse(cfg['on'])                       # only True switches it on
        self.assertEqual((cfg['flood_interval_min'], cfg['flood_per_day'], cfg['keep']), (0, 5, 1000))


@unittest.skipUnless(HAS_DB_MIXIN, 'sql_db/db_guestbook.py (DEV-DB) not in this tree yet')
class TestGuestbookOnRealDb(TestGuestbookOn):
    real_db = True


@unittest.skipUnless(HAS_DB_MIXIN, 'sql_db/db_guestbook.py (DEV-DB) not in this tree yet')
class TestGuestbookFailClosedRealDb(TestGuestbookFailClosed):
    real_db = True


if __name__ == '__main__':
    unittest.main()
