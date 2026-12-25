"""POP3 maildrop on a real (memory) SQLite DB (KOORDINATION>BBS-126, bbs_pop3.md 3.3, 3.5): sql_db/db_bbs_pop3.py
and bbs/mail_server/maildrop.Maildrop. Invented calls and mails only."""
import unittest
from datetime import datetime

from bbs.mail_server.maildrop import Maildrop, MaildropOff
from db_fixtures import lock_is_free, make_memory_db
from sql_db.db_bbs_pop3 import POP3_MARK


def add_in(db, n, typ='P', to_call='MD1XYZ', flag='IN', new=1, bid=None):
    rx = datetime(2026, 12, 25, 10, 0).strftime('%Y-%m-%d %H:%M:%S')
    bid = bid or f'{n}_MD2BBS'
    db.db.conn.execute(
        "INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, time, "
        "rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid, 'MD2ABC', 'MD2BBS.#NRW.DEU.EU', to_call, 'MD1BOX.#NRW.DEU.EU', 10, b'Betreff', b'R:261225/0958',
         b'Text\n', rx, rx, new, flag, typ))
    return bid


def flag_of(db, bid):
    return db.db.conn.execute("SELECT flag, new FROM pms_in_msg WHERE BID = ?;", (bid,)).fetchone()


class World:
    def __init__(self):
        self.db = db = make_memory_db(with_data=False)
        self.a = add_in(db, 1)
        self.b = add_in(db, 2, to_call='MD1XYZ-5')          # SSID counts for the base call
        self.dl = add_in(db, 3, flag='DL')
        self.h = add_in(db, 4, flag='H')
        self.bl = add_in(db, 5, typ='B', to_call='MD1XYZ')  # a bulletin is never in the maildrop
        self.other = add_in(db, 6, to_call='MD1XYZA')       # longer call, not an SSID
        self.c = add_in(db, 7)
        db.db.conn.commit()         # a rollback of the test below must not take the rows with it

    def drop(self, **kw):
        return Maildrop(self.db, 'MD1XYZ', 'MD1BOX', 'MD1BOX.#NRW.DEU.EU', **kw)


class TestMaildropDB(unittest.TestCase):
    def test_content_and_order(self):
        w = World()
        drop = w.drop()
        self.assertEqual([bid for _m, bid in drop.rows], [w.a, w.b, w.c])
        self.assertEqual(drop.total, 3)
        self.assertTrue(lock_is_free(w.db))

    def test_limit(self):
        w = World()
        drop = w.drop(max_msgs=2)
        self.assertEqual(len(drop), 2)
        self.assertEqual(drop.total, 3)

    def test_message_and_read(self):
        w = World()
        drop = w.drop()
        data = drop.message(1)
        self.assertIn(b'Subject: Betreff\r\n', data)
        self.assertEqual(drop.size(1), len(data))
        self.assertEqual(flag_of(w.db, w.a)[1], 1)
        drop.set_read(1)
        self.assertEqual(flag_of(w.db, w.a)[1], 0)

    def test_trash_at_quit_and_untrash(self):
        w = World()
        drop = w.drop()
        changed = drop.update([1, 3])
        self.assertEqual(changed, [w.a, w.c])
        self.assertEqual(flag_of(w.db, w.a), ('DL', 0))
        self.assertEqual(flag_of(w.db, w.b), ('IN', 1))
        log = w.db.db.conn.execute("SELECT action, by_call, via FROM pms_hold_log WHERE bid = ?;", (w.a,)).fetchall()
        self.assertEqual(log, [('trash', 'MD1XYZ', 'POP3')])
        self.assertEqual(w.db.bbs_trash_apply([w.a], 'untrash', by_call='MD1BOX', via='GUI'), [w.a])
        self.assertEqual(flag_of(w.db, w.a)[0], 'IN')
        self.assertTrue(lock_is_free(w.db))

    def test_trashed_meanwhile_skipped(self):
        w = World()
        drop = w.drop()
        w.db.bbs_trash_apply([w.a], 'trash', by_call='MD1BOX', via='BOX')
        self.assertIsNone(drop.message(1))
        self.assertEqual(drop.update([1, 2]), [w.b])

    def test_dele_mode_read(self):
        w = World()
        drop = w.drop(dele_mode='read')
        self.assertEqual(drop.update([1]), [w.a])
        self.assertEqual(flag_of(w.db, w.a), ('IN', 0))
        marks = w.db.db.conn.execute("SELECT mark FROM pms_in_mark WHERE BID = ?;", (w.a,)).fetchall()
        self.assertEqual(marks, [(POP3_MARK,)])
        self.assertEqual([bid for _m, bid in w.drop(dele_mode='read').rows], [w.b, w.c])
        self.assertEqual(len(w.drop()), 3)       # trash mode still sees it

    def test_update_is_one_transaction(self):
        """ Gegenprobe: an error in the middle leaves everything as it was """
        w = World()
        drop = w.drop()
        real = w.db._run
        calls = {'n': 0}

        def failing(query, data=None, commit=False):
            if query.startswith('UPDATE pms_in_msg SET new = 0'):
                calls['n'] += 1
                if calls['n'] == 2:
                    raise RuntimeError('disk full')
            return real(query, data, commit)
        w.db._run = failing
        with self.assertRaises(MaildropOff), self.assertLogs('PoPT', 'WARNING'):
            drop.update([1, 2])
        w.db._run = real
        self.assertEqual(flag_of(w.db, w.a), ('IN', 1))
        self.assertEqual(flag_of(w.db, w.b), ('IN', 1))
        self.assertTrue(lock_is_free(w.db))

    def test_db_off(self):
        w = World()
        w.db.db = None
        with self.assertRaises(MaildropOff):
            w.drop()


if __name__ == '__main__':
    unittest.main()
