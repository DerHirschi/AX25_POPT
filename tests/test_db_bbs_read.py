"""Read-only BBS queries (sql_db/db_bbs_read.py): MAIL beacon (BBS>DB-8). Invented calls and mails only."""
import unittest
from datetime import datetime, timedelta

from db_fixtures import lock_is_free, make_memory_db, make_mysql_db

NOW = datetime(2026, 12, 20, 18, 0)
OWN_BBS = 'MD1BBS.#BLN.DEU.EU'


def add_in(db, n, typ='P', to_call='MD1ABC', to_bbs=OWN_BBS, new=1, flag='IN', age=timedelta(hours=1),
           from_call='MD2XYZ', subject=b'Test'):
    rx = (NOW - age).strftime('%Y-%m-%d %H:%M:%S')
    db.db.conn.execute(
        "INSERT INTO pms_in_msg (BID, from_call, from_bbs, to_call, to_bbs, size, subject, header, msg, time, "
        "rx_time, new, flag, typ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f'{n}_MD2XYZ', from_call, 'MD2BBS', to_call, to_bbs, 10, subject, b'R:hdr', b'text ' * 3, rx, rx, new,
         flag, typ))


class TestMailBeacon(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)

    def test_new_pn_calls(self):
        add_in(self.db, 1, to_call='MD3CCC')
        add_in(self.db, 2, to_call='MD1ABC')
        add_in(self.db, 3, to_call='MD1ABC')                         # twice: once in the list
        add_in(self.db, 4, to_call='MD4DDD', new=0)                  # read
        add_in(self.db, 5, to_call='MD5EEE', flag='DL')
        add_in(self.db, 6, to_call='MD6FFF', flag='H')
        add_in(self.db, 7, to_call='WP')
        add_in(self.db, 8, to_call='MD7GGG', age=timedelta(days=8))  # too old
        add_in(self.db, 9, typ='B', to_call='ALLE')                  # bulletin
        add_in(self.db, 10, to_call='MD8HHH', to_bbs='MD9BBS.#HH.DEU.EU')
        add_in(self.db, 11, to_call='MD9III', to_bbs='')
        self.assertEqual(self.db.bbs_get_new_pn_calls(now=NOW),
                         ['MD1ABC', 'MD3CCC', 'MD8HHH', 'MD9III'])
        self.assertEqual(self.db.bbs_get_new_pn_calls(own_bbs=OWN_BBS, now=NOW), ['MD1ABC', 'MD3CCC', 'MD9III'])
        self.assertEqual(self.db.bbs_get_new_pn_calls(max_age_days=10, own_bbs=OWN_BBS, now=NOW),
                         ['MD1ABC', 'MD3CCC', 'MD7GGG', 'MD9III'])
        self.assertIn('MD6FFF', self.db.bbs_get_new_pn_calls(exclude_flags=('DL',), now=NOW))
        self.assertIn('WP', self.db.bbs_get_new_pn_calls(exclude_calls=(), now=NOW))
        self.assertTrue(lock_is_free(self.db))

    def test_count_active(self):
        for n, flag in enumerate(('IN', 'IN', 'DL', 'H', 'F')):
            add_in(self.db, n, flag=flag)
        self.assertEqual(self.db.bbs_count_active(), 4)
        self.assertEqual(self.db.bbs_count_active(exclude_flags=('DL', 'H')), 3)
        self.assertEqual(self.db.bbs_count_active(exclude_flags=()), 5)   # empty list excludes nothing

    def test_db_off(self):
        self.db.db = None
        self.assertEqual(self.db.bbs_get_new_pn_calls(now=NOW), [])
        self.assertEqual(self.db.bbs_count_active(), 0)

    def test_mysql_placeholders(self):
        db, fake = make_mysql_db(self, result=[('MD1ABC',)])
        self.assertEqual(db.bbs_get_new_pn_calls(own_bbs=OWN_BBS, now=NOW), ['MD1ABC'])
        query, data = fake.queries[-1]
        self.assertEqual(data, ('P', '2026-12-13 18:00:00', 'DL', 'H', 'WP', OWN_BBS))
        self.assertNotIn(OWN_BBS, query)


if __name__ == '__main__':
    unittest.main()
