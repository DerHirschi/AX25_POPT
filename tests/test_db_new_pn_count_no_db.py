""" SQL_Database.bbs_get_new_pn_msgCount_for_Call: with the DB off or the connection lost, _run returns
None and None[0] raised a TypeError that the (IndexError, ValueError) handler never caught; the login
ctext (cliBOX) and the MR command broke. The intended fallback is 0. """
import unittest
from unittest import mock

from sql_db.db_main import SQL_Database


def _db(result):
    db = SQL_Database.__new__(SQL_Database)
    db._send_query_bin = mock.Mock(return_value=result)
    return db


class TestNewPnCountNoDb(unittest.TestCase):
    def test_no_result_is_zero(self):
        for result in (None, [], ()):
            self.assertEqual(_db(result).bbs_get_new_pn_msgCount_for_Call('MD1ABC'), 0, result)

    def test_bad_row_is_zero(self):
        for result in ([(None, None)], [(1, 'x')], [()]):
            self.assertEqual(_db(result).bbs_get_new_pn_msgCount_for_Call('MD1ABC'), 0, result)

    def test_count_is_returned(self):
        self.assertEqual(_db([(7, 3)]).bbs_get_new_pn_msgCount_for_Call('MD1ABC'), 3)


if __name__ == '__main__':
    unittest.main()
