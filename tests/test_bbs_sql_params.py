import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import sqlite3
import unittest

from sql_db.db_main import SQL_Database
from sql_db.sql_str import SQLITE_APRS_TABLES, SQLITE_BBS_TABLES
from sql_db.sqlite import SQL_DB

# Values with quotes must stay values (bound parameters)
QUOTE = "X'OR'1"
QUOTE_LIST = "X') OR ('1'='1"
NUM_LIST = "1) OR (1=1"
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
    sql.conn.execute("INSERT INTO fwdPaths (path, destBBS, fromBBS, hops, lastUpdate) "
                     "VALUES ('MD3BBS>MD1NOD', 'MD3BBS', 'MD3BBS', 1, '2026-12-19 05:00:00')")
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



class TestGroupB(SqlCase):
    """ Forward queue, out mails and GUI actions by BID, FWD-ID, MID. """

    def test_normal_values(self):
        self.assertTrue(self.db.bbs_check_fwdID_exists('O1-MD3BBS'))
        self.assertEqual(sorted(r[0] for r in self.db.bbs_get_outMsg_by_BID(['O1', 'O2'])), ['O1', 'O2'])
        self.assertEqual(self.db.bbs_ack_fwdQ_by_FWD_ID('O1-MD3BBS', 'S-'), [('O1', 'MD3BBS')])
        self.assertEqual([r[0] for r in self.db.bbs_get_fwdPaths_lowHop('MD3BBS')], ['MD3BBS'])
        self.assertEqual([r[0] for r in self.db.bbs_get_fwdPaths_mostCurrent('MD3BBS')], ['MD3BBS'])
        self.assertEqual(len(self.db.bbs_get_in_msg_by_BID('P1')), 1)
        self.db.bbs_set_fwd_q_fwdActive(['O2-MD3BBS'])
        self.assertEqual(self.flags('pms_fwd_q', 'FWDID'), {'O1-MD3BBS': 'S-', 'O2-MD3BBS': '$'})
        self.db.bbs_outMsg_release_wait_by_list(['O2-MD3BBS'])
        self.db.bbs_del_in_msg_by_BID_list(['B1', 'P3'])
        self.assertEqual(self.flags('pms_in_msg', 'BID'), {'B1': 'DL', 'P1': 'E', 'P2': 'E', 'P3': 'DL'})
        self.db.bbs_unhold_msg_by_BID(['P1'])
        self.db.bbs_del_out_msg_by_BID_list(['O1'])
        self.assertEqual(self.flags('pms_out_msg', 'BID'), {'O1': 'DL', 'O2': 'F'})
        self.db.bbs_trash_in_msg_by_MID([1, 2])
        self.assertEqual(sorted(self.flags('pms_in_msg', 'MSGID')), [3, 4])
        self.assertEqual(self.db.bbs_get_outMsg_by_BID([]), [])

    def test_quote_in_lists(self):
        before = (self.flags('pms_in_msg', 'BID'), self.flags('pms_out_msg', 'BID'), self.flags('pms_fwd_q', 'FWDID'))
        self.assertEqual(self.db.bbs_get_outMsg_by_BID([QUOTE_LIST]), [])
        self.db.bbs_set_fwd_q_fwdActive([QUOTE_LIST])
        self.db.bbs_outMsg_release_wait_by_list([QUOTE_LIST])
        self.db.bbs_del_fwdQ_by_FWDID([QUOTE_LIST])
        self.db.bbs_unhold_msg_by_BID([QUOTE_LIST])
        self.db.bbs_del_in_msg_by_BID_list([QUOTE_LIST])
        self.db.bbs_del_out_msg_by_BID_list([QUOTE_LIST])
        self.db.bbs_trash_in_msg_by_MID([NUM_LIST])
        self.db.bbs_trash_out_msg_by_MID([NUM_LIST])
        after = (self.flags('pms_in_msg', 'BID'), self.flags('pms_out_msg', 'BID'), self.flags('pms_fwd_q', 'FWDID'))
        self.assertEqual(after, before)

    def test_quote_in_single_values(self):
        before = (self.flags('pms_in_msg', 'BID'), self.flags('pms_out_msg', 'BID'), self.flags('pms_fwd_q', 'FWDID'))
        self.assertFalse(self.db.bbs_check_fwdID_exists(QUOTE))
        self.assertEqual(self.db.bbs_ack_fwdQ_by_FWD_ID(QUOTE, 'S-'), [])
        self.assertEqual(self.db.bbs_get_fwdPaths_lowHop(QUOTE), [])
        self.assertEqual(self.db.bbs_get_fwdPaths_mostCurrent(QUOTE), [])
        self.assertEqual(self.db.bbs_get_in_msg_by_BID(QUOTE), [])
        self.assertEqual(self.db.bbs_get_in_msg_by_MID(QUOTE), [])
        self.assertEqual(self.db.bbs_get_out_msg_by_MID(QUOTE), [])
        self.assertEqual(self.db.bbs_get_sv_msg_for_GUI(QUOTE), [])
        self.db.bbs_set_in_msg_notNew(QUOTE)
        self.db.bbs_del_in_msg_by_BID(QUOTE)
        self.db.bbs_del_out_msg_by_BID(QUOTE)
        self.db.bbs_del_sv_msg_by_MID(QUOTE)
        self.db.pms_setFlag_outMsg_by_MID(QUOTE, 'E')
        self.db.pms_setFlag_fwdQ_by_MID(QUOTE, 'E')
        after = (self.flags('pms_in_msg', 'BID'), self.flags('pms_out_msg', 'BID'), self.flags('pms_fwd_q', 'FWDID'))
        self.assertEqual(after, before)
        self.assertEqual(self.in_row(2), (1, 'E'))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pms_out_msg").fetchone()[0], 2)
        self.db.pms_copy_outMsg_by_MID(QUOTE)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pms_out_msg").fetchone()[0], 2)


if __name__ == '__main__':
    unittest.main()
