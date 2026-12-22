""" UserDB.get_sort_entr (User-DB overview): no entry lost, last_conn as stored text sorts by date. """
import json
import unittest
from datetime import datetime

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from cfg.logger_config import logger
from tests.log_assert import assert_no_logs


def _entry(call, **kw):
    ent = {'call_str': call, 'Call': call, 'SSID': 0}
    ent.update(kw)
    return ent


class UserDBSortTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        data = {
            'MD1AAA': _entry('MD1AAA', Distance=-1, last_conn='02.01.26 10:00:00', QTH='B'),
            'MD1BBB': _entry('MD1BBB', Distance=-1, last_conn='31.12.25 23:59:59', QTH='B'),
            'MD1CCC': _entry('MD1CCC', Distance=120.5, last_conn=None, QTH='A'),
            'MD1DDD': _entry('MD1DDD', Distance=-1, last_conn='15.06.26 08:00:00', QTH='B'),
            'MD1EEE': _entry('MD1EEE', Distance=7, last_conn='kaputt', QTH='C'),
        }
        with open('data/UserDB.json', 'w') as file:
            json.dump(data, file)
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        self.all = set(self.db.db)

    def test_equal_distance_keeps_every_entry(self):
        for rev in (False, True):
            out = self.db.get_sort_entr('dist', rev)
            self.assertEqual(self.all, set(out))
        asc = list(self.db.get_sort_entr('dist', True))
        self.assertEqual(['MD1AAA', 'MD1BBB', 'MD1DDD', 'ALL', 'MD1EEE', 'MD1CCC'], asc)

    def test_last_conn_text_sorts_by_date(self):
        asc = list(self.db.get_sort_entr('last_conn', True))
        self.assertEqual(['MD1BBB', 'MD1AAA', 'MD1DDD'], [k for k in asc if k in ('MD1AAA', 'MD1BBB', 'MD1DDD')])
        self.assertEqual({'ALL', 'MD1CCC', 'MD1EEE'}, set(asc[:3]))     # never connected / unreadable first
        self.assertEqual(asc, list(reversed(list(self.db.get_sort_entr('last_conn', False)))))

    def test_datetime_last_conn(self):
        self.db.db['MD1CCC'].last_conn = datetime(2026, 7, 1, 12, 0, 0)
        self.assertEqual('MD1CCC', list(self.db.get_sort_entr('last_conn', True))[-1])

    def test_every_flag_keeps_all_and_logs_nothing(self):
        for flag in ('call', 'sysop', 'typ', 'loc', 'qth', 'dist', 'land', 'last_conn'):
            with assert_no_logs(self, logger, level='WARNING'):
                out = self.db.get_sort_entr(flag, False)
            self.assertEqual(self.all, set(out), flag)

    def test_text_ties_ordered_by_call(self):
        asc = [k for k in self.db.get_sort_entr('qth', True) if k.startswith('MD1')]
        self.assertEqual(['MD1CCC', 'MD1AAA', 'MD1BBB', 'MD1DDD', 'MD1EEE'], asc)

    def test_bad_distance_does_not_break(self):
        self.db.db['MD1CCC'].Distance = 'x'
        self.assertEqual(self.all, set(self.db.get_sort_entr('dist', True)))


if __name__ == '__main__':
    unittest.main()
