"""
P164 S6 (KOORDINATION>BBS-244, CORE>BBS-26), R82. Invented calls MD<n>xxx.
- M6: bbs_get_msg_fwd_check reads and marks in one transaction, marks only the rows read, and writes nothing when
  no mail waits (it runs every minute: no empty commit).
- M8: bbs_fwd_paths_delete_older(before, should_stop) deletes fwdPaths/fwdNodes rows not updated since before, in
  portions; None when the DB is off.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from datetime import datetime
from unittest import mock

from db_fixtures import make_memory_db, make_mysql_db


def mail(db, bid, flag='$'):
    return db.bbs_insert_msg_fm_fwd({
        'bid_mid': bid, 'sender': 'MD1ABC', 'sender_bbs': 'MD1BBS.#TST.DEU.EU', 'flag': flag,
        'message_type': 'P', 'recipient_bbs': 'MD3BBS.#TST.DEU.EU', 'receiver': 'MD3XYZ', 'subject': 'test',
        'path': [], 'msg': b'hello\r\n', 'header': b'R:261229/0100Z @:MD1BBS\r\n', 'message_size': 7,
        'time': '2026-12-29 01:00:00', 'fwd_path': []})


def flags(db):
    return {r[0]: r[1] for r in db._send_query("SELECT BID, flag FROM pms_in_msg ORDER BY MSGID;") or ()}


class TestFwdCheck(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_marks_the_rows_read(self):
        mail(self.db, 'A1MD1BBS')
        mail(self.db, 'A2MD1BBS')
        mail(self.db, 'A3MD1BBS', flag='F')
        self.assertEqual([r[1] for r in self.db.bbs_get_msg_fwd_check()], ['A1MD1BBS', 'A2MD1BBS'])
        self.assertEqual(set(flags(self.db).values()), {'F'})
        self.assertEqual(list(self.db.bbs_get_msg_fwd_check() or ()), [])

    def test_mail_stored_after_the_select_stays_waiting(self):
        mail(self.db, 'A1MD1BBS')
        real = self.db._send_query_bin

        def select_then_store(query, data=()):
            res = real(query, data)
            if query.startswith("SELECT * FROM pms_in_msg WHERE flag='$'"):
                self.db.db.conn.execute(
                    "INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, path, msg,"
                    " header, time, rx_time, flag, typ) VALUES ('A2MD1BBS', 'MD1ABC', '', 'MD3XYZ', '', 7, 't', '[]',"
                    " x'00', x'00', '', '', '$', 'P');")
            return res
        with mock.patch.object(self.db, '_send_query_bin', side_effect=select_then_store):
            got = self.db.bbs_get_msg_fwd_check()
        self.assertEqual([r[1] for r in got], ['A1MD1BBS'])
        self.assertEqual(flags(self.db), {'A1MD1BBS': 'F', 'A2MD1BBS': '$'})     # checked next minute

    def test_nothing_waiting_writes_nothing(self):
        mail(self.db, 'A1MD1BBS', flag='F')
        with mock.patch.object(self.db, '_commit_query_bin') as write, \
                mock.patch.object(self.db, '_commit_query') as write2:
            self.assertFalse(self.db.bbs_get_msg_fwd_check())
        write.assert_not_called()
        write2.assert_not_called()


def path_row(db, path, last, dest='MD3BBS'):
    db.db.conn.execute("INSERT INTO fwdPaths (path, destBBS, fromBBS, hops, lastUpdate) VALUES (?, ?, 'MD2BBS', 2, ?);",
                       (path, dest, last))


def node_row(db, node, last):
    db.db.conn.execute("INSERT INTO fwdNodes (node, lastUpdate) VALUES (?, ?);", (node, last))


def count(db, table):
    return db.db.conn.execute(f"SELECT COUNT(*) FROM {table};").fetchone()[0]


class TestFwdPathsDelete(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        for n in range(5):
            path_row(self.db, f'MD2BBS>MD{n}OLD', f'2016-0{n + 1}-01 10:00:00')
        path_row(self.db, 'MD2BBS>MD3NEW', '2026-12-28 10:00:00')
        node_row(self.db, 'MD4OLD', '2016-01-01 10:00:00')
        node_row(self.db, 'MD4NEW', '2026-12-28 10:00:00')
        self.db.db.conn.commit()

    def test_deletes_older_rows_of_both_tables(self):
        self.assertEqual(self.db.bbs_fwd_paths_delete_older(datetime(2020, 1, 1)), 6)
        self.assertEqual([r[0] for r in self.db.db.conn.execute("SELECT path FROM fwdPaths")], ['MD2BBS>MD3NEW'])
        self.assertEqual([r[0] for r in self.db.db.conn.execute("SELECT node FROM fwdNodes")], ['MD4NEW'])
        self.assertEqual(self.db.bbs_fwd_paths_delete_older('2020-01-01 00:00:00'), 0)

    def test_text_cutoff_and_boundary(self):
        self.assertEqual(self.db.bbs_fwd_paths_delete_older('2016-03-01 10:00:00'), 3)   # strictly older: 01, 02 + node
        self.assertEqual(count(self.db, 'fwdPaths'), 4)

    def test_portions_and_stop(self):
        with mock.patch.object(self.db, '_pace') as pace:
            self.assertEqual(self.db.bbs_fwd_paths_delete_older(datetime(2020, 1, 1), batch=2), 6)
        self.assertGreaterEqual(pace.call_count, 2)
        self.setUp()
        calls = []

        def stop():
            calls.append(1)
            return len(calls) > 1
        self.assertEqual(self.db.bbs_fwd_paths_delete_older(datetime(2020, 1, 1), should_stop=stop, batch=2), 2)
        self.assertEqual(count(self.db, 'fwdPaths'), 4)

    def test_off_and_none(self):
        self.assertIsNone(self.db.bbs_fwd_paths_delete_older(None))
        self.db.db = None
        self.assertIsNone(self.db.bbs_fwd_paths_delete_older(datetime(2020, 1, 1)))


class TestMySQL(unittest.TestCase):

    def test_placeholders(self):
        db, fake = make_mysql_db(case=self, result=[])
        self.assertEqual(db.bbs_fwd_paths_delete_older(datetime(2020, 1, 1)), 0)
        self.assertFalse(db.bbs_get_msg_fwd_check())
        for query, _data in fake.queries:
            self.assertNotIn('2020-01-01', query)
        self.assertFalse([q for q, _d in fake.queries if q.startswith('UPDATE')])


if __name__ == '__main__':
    unittest.main()
