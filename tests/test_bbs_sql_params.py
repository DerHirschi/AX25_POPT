import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import sqlite3
import unittest

from sql_db.db_main import SQL_Database
from sql_db.sql_str import SQLITE_APRS_TABLES, SQLITE_BBS_TABLES
from sql_db.sqlite import SQL_DB

# Values with quotes must stay values (bound parameters)
QUOTE = "X'OR'1"
OWN, OTHER = 'MD1ABC', 'MD2VIC'


def make_db():
    """ SQL_Database on an in-memory SQLite DB with the real PoPT schema (no files, no port handler). """
    sql = SQL_DB.__new__(SQL_DB)
    sql.conn = sqlite3.connect(':memory:')
    for create in list(SQLITE_BBS_TABLES.values()) + list(SQLITE_APRS_TABLES.values()):
        sql.conn.execute(create)
    ins = ("INSERT INTO pms_in_msg (MSGID, BID, from_call, to_call, to_bbs, size, subject, new, flag, typ) "
           "VALUES (?,?,?,?,?,?,?,?,?,?)")
    sql.conn.executemany(ins, [
        (1, 'B1', 'MD1XYZ', 'ALL', 'WW', 10, 'bulletin', 0, 'E', 'B'),
        (2, 'P1', 'MD1XYZ', OWN, 'MD1NOD', 10, 'own mail', 1, 'E', 'P'),
        (3, 'P2', 'MD1XYZ', OTHER, 'MD1NOD', 10, 'other mail', 1, 'E', 'P'),
        (4, 'P3', 'MD1XYZ', OTHER, 'MD1NOD', 10, 'other old', 0, 'E', 'P'),
    ])
    out = ("INSERT INTO pms_out_msg (MID, BID, from_call, to_call, to_bbs, size, subject, header, msg, type, "
           "flag) VALUES (?,?,?,?,?,?,?,?,?,?,?)")
    sql.conn.executemany(out, [
        (1, 'O1', OWN, 'MD3AAA', 'MD3BBS', 5, 'o1', b'h1', b'm1', 'P', 'F'),
        (2, 'O2', OWN, 'MD3AAA', 'MD3BBS', 5, 'o2', b'h2', b'm2', 'P', 'F'),
    ])
    fwd = ("INSERT INTO pms_fwd_q (FWDID, BID, MID, from_call, from_bbs, from_bbs_call, to_call, to_bbs, "
           "to_bbs_call, fwd_bbs_call, size, subject, type, flag) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    sql.conn.executemany(fwd, [
        ('O1-MD3BBS', 'O1', 1, OWN, 'MD1NOD', 'MD1NOD', 'MD3AAA', 'MD3BBS', 'MD3BBS', 'MD3BBS', 5, 'o1', 'P',
         'F'),
        ('O2-MD3BBS', 'O2', 2, OWN, 'MD1NOD', 'MD1NOD', 'MD3AAA', 'MD3BBS', 'MD3BBS', 'MD3BBS', 5, 'o2', 'P',
         'F'),
    ])
    sql.conn.commit()
    db = SQL_Database.__new__(SQL_Database)
    db.db = sql
    db._access = False
    db.error = False
    return db


class SqlCase(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.conn = self.db.db.conn

    def tearDown(self):
        self.assertFalse(self.db._access)

    def in_row(self, msgid):
        return self.conn.execute("SELECT new, flag FROM pms_in_msg WHERE MSGID=?", (msgid,)).fetchone()

    def flags(self, table, key, col='flag'):
        return dict(self.conn.execute(f"SELECT {key}, {col} FROM {table}").fetchall())


class TestGroupA(SqlCase):
    """ Mail box queries by call and BID. """

    def test_normal_values(self):
        self.assertEqual([r[0] for r in self.db.bbs_get_pn_msg_Tab_by_call(OWN)], [2])
        self.assertEqual(sorted(r[0] for r in self.db.bbs_get_ll(OWN)), [1, 2])
        self.assertEqual(self.db.bbs_get_new_pn_msgCount_for_Call(OTHER), 1)
        self.assertEqual([r[0] for r in self.db.bbs_get_pn_msg_by_msg_id(2, OWN)], [2])
        self.assertEqual(self.db.bbs_get_pn_msg_by_msg_id(3, OWN), [])
        self.assertTrue(self.db.bbs_check_mid_exists('P1'))
        self.assertFalse(self.db.bbs_check_mid_exists('NOPE'))

    def test_quote_in_call_reads_nothing(self):
        self.assertEqual(self.db.bbs_get_pn_msg_Tab_by_call(QUOTE), [])
        self.assertEqual([r[9] for r in self.db.bbs_get_ll(QUOTE)], ['B'])        # bulletins only
        self.assertEqual(self.db.bbs_get_pn_msg_by_msg_id(3, QUOTE), [])
        self.assertEqual(self.db.bbs_get_new_pn_msgCount_for_Call(QUOTE), 0)

    def test_quote_in_call_changes_nothing(self):
        self.db.bbs_set_all_pn_msg_notNew_for_call(QUOTE)
        self.assertEqual(self.in_row(3), (1, 'E'))
        self.assertEqual(self.db.bbs_del_old_pn_msg_by_call(QUOTE), [])
        self.assertEqual(self.in_row(4), (0, 'E'))
        self.db.bbs_del_pn_in_msg_by_IDs([3, 4], QUOTE)
        self.assertEqual((self.in_row(3), self.in_row(4)), ((1, 'E'), (0, 'E')))

    def test_own_call_still_works(self):
        self.db.bbs_set_all_pn_msg_notNew_for_call(OTHER)
        self.assertEqual(self.in_row(3), (0, 'E'))
        self.assertEqual(self.db.bbs_del_old_pn_msg_by_call(OTHER), ['3', '4'])
        self.assertEqual(self.in_row(3), (0, 'DL'))
        self.assertEqual([r[0] for r in self.db.bbs_del_pn_in_msg_by_IDs([2], OWN)], [2])
        self.assertEqual(self.in_row(2), (1, 'DL'))

    def test_quote_in_bid(self):
        self.assertFalse(self.db.bbs_check_mid_exists(QUOTE))


if __name__ == '__main__':
    unittest.main()
