"""
Bug hunt DB migration (22.12.): a SQLite DB of PoPT before 2.117.0 keeps its mails in pms_pn_msg / pms_bl_msg.
update_db_tables moves them into pms_in_msg (typ 'P' / 'B'). The old code read the rows by position as if they
began with MSGID; the old tables have none -> IndexError at every start (PoPT did not start), nothing moved.
The DDL below is the one of 2.116 (sql_db/sql_str.py before e58700e8). All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import sqlite3
import types
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from sql_db.db_main import SQL_Database, SQLITE_DB_FILE
from sql_db.sql_Error import SQLSyntaxError

OLD_DDL = ("CREATE TABLE {tab} (\n"
           "	`BID` varchar(20) NOT NULL,\n"
           "	`from_call` VARCHAR(100) NOT NULL,\n"
           "	`from_bbs` VARCHAR(100) NULL,\n"
           "	`to_call` varchar(100) NOT NULL,\n"
           "	`to_bbs` varchar(100) NULL,\n"
           "	`size` BIGINT UNSIGNED NULL,\n"
           "	`subject` varchar(100) NULL,\n"
           "	`header` BLOB,\n"
           "	`msg` LONGBLOB,\n"
           "	`path` VARCHAR(2048) NULL,\n"
           "	`time` varchar(30) NULL,\n"
           "	`rx_time` varchar(30) NULL,\n"
           "	`new` TINYINT(1) DEFAULT 1 NOT NULL,\n"
           " `flag` varchar(2) DEFAULT 'IN' NOT NULL,\n"
           "	PRIMARY KEY (BID)\n"
           ");\n")
COLS = ('BID', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'size', 'subject', 'header', 'msg', 'path', 'time',
        'rx_time', 'new', 'flag')


def old_row(n, minute):
    return (f'{n:06d}MD2BBS', f'MD{n % 9 + 1}ABC', 'MD2BBS.#TST.DEU.EU', 'MD3XYZ', 'MD4BBS.#TST.DEU.EU', 100 + n,
            f'subject {n}', f'R:231201/{n:04d}Z @:MD2BBS'.encode(), (f'body {n} ' * 5).encode(),
            'MD5BBS MD2BBS', '2023-12-01 10:00:00', f'2023-12-01 10:{minute:02d}:00', n % 2, 'IN')


class TestOldMailTables(TmpDataDirMixin, unittest.TestCase):

    def path(self):
        return os.path.join('data', SQLITE_DB_FILE)

    def make_old(self, pn=(), bl=(), tables=('pms_pn_msg', 'pms_bl_msg')):
        conn = sqlite3.connect(self.path())
        for tab, rows in (('pms_pn_msg', pn), ('pms_bl_msg', bl)):
            if tab in tables:
                conn.execute(OLD_DDL.format(tab=tab))
                conn.executemany(f"INSERT INTO {tab} ({', '.join(COLS)}) VALUES ({', '.join('?' * 14)})", rows)
        conn.commit()
        conn.close()

    def start(self, fail_drop=False):
        """ The start sequence of the core (_init_DB) """
        with mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace()), \
                mock.patch('sql_db.db_main.MYSQL', False):
            db = SQL_Database(port_handler=None)
        self.assertFalse(db.error)
        with self.assertLogs('PoPT', 'INFO'):
            for group in ('bbs', 'aprs', 'port_stat'):
                db.check_tables_exists(group)
            try:
                if fail_drop:
                    real = db._run

                    def run(query, data=None, commit=False):
                        if query.startswith('DROP TABLE pms_bl_msg'):
                            raise SQLSyntaxError('disk I/O error')
                        return real(query, data, commit)
                    with mock.patch.object(db, '_run', side_effect=run), self.assertRaises(SQLSyntaxError):
                        db.update_db_tables()
                else:
                    db.update_db_tables()
            finally:
                db.close_db()

    def rows(self, query):
        conn = sqlite3.connect(self.path())
        try:
            return conn.execute(query).fetchall()
        finally:
            conn.close()

    def tables(self):
        return {r[0] for r in self.rows("SELECT name FROM sqlite_master WHERE type='table'")}

    def moved(self):
        return self.rows(f"SELECT {', '.join(COLS)}, typ FROM pms_in_msg ORDER BY MSGID")

    def test_both_tables_moved_by_name(self):
        pn = [old_row(n, 50 - n) for n in range(1, 6)]
        bl = [old_row(n, 30 + n) for n in range(11, 14)]
        self.make_old(pn, bl)
        self.start()
        got = self.moved()
        want = sorted([r + ('P',) for r in pn] + [r + ('B',) for r in bl], key=lambda r: r[11])
        self.assertEqual(got, want)                     # every column in its place, oldest rx_time first
        self.assertFalse({'pms_pn_msg', 'pms_bl_msg'} & self.tables())

    def test_second_start_changes_nothing(self):
        self.make_old([old_row(n, n) for n in range(1, 4)], [old_row(9, 9)])
        self.start()
        first = self.moved()
        self.start()
        self.assertEqual(self.moved(), first)

    def test_only_one_old_table(self):
        self.make_old(pn=[old_row(1, 1), old_row(2, 2)], tables=('pms_pn_msg',))
        self.start()
        self.assertEqual([r[-1] for r in self.moved()], ['P', 'P'])
        self.assertNotIn('pms_pn_msg', self.tables())

    def test_same_bid_in_both_tables_stays_twice(self):
        self.make_old([old_row(7, 1)], [old_row(7, 2)])
        self.start()
        self.assertEqual([(r[0], r[-1]) for r in self.moved()], [('000007MD2BBS', 'P'), ('000007MD2BBS', 'B')])

    def test_failure_leaves_the_old_tables_and_no_half_copy(self):
        self.make_old([old_row(n, n) for n in range(1, 4)], [old_row(9, 9)])
        self.start(fail_drop=True)
        self.assertEqual(self.moved(), [])              # rolled back: copy and DROP are one transaction
        self.assertTrue({'pms_pn_msg', 'pms_bl_msg'} <= self.tables())
        self.start()                                    # the next start does it
        self.assertEqual(len(self.moved()), 4)

    def test_already_moved_mail_not_copied_again(self):
        """ MySQL commits at DROP: a start stopped after the copy must not copy a second time """
        pn = [old_row(n, n) for n in range(1, 4)]
        self.make_old(pn, [])
        self.start()
        conn = sqlite3.connect(self.path())
        conn.execute(OLD_DDL.format(tab='pms_pn_msg'))
        conn.executemany(f"INSERT INTO pms_pn_msg ({', '.join(COLS)}) VALUES ({', '.join('?' * 14)})",
                         pn + [old_row(8, 8)])
        conn.commit()
        conn.close()
        self.start()
        self.assertEqual(sorted(r[0] for r in self.moved()), sorted(r[0] for r in pn + [old_row(8, 8)]))


if __name__ == '__main__':
    unittest.main()
