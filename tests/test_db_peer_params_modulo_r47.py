"""
R47 (KOORDINATION>AX25-73, live 2.127.63): an EAX peer has modulo 128. The column was a signed TINYINT (-128..127):
clean_row refused the whole row ('modulo = 128 is no integer for TINYINT'), the peer's parameters were never
stored. Now modulo is TINYINT UNSIGNED in MySQL; an older MySQL table is widened by peer_params_migrate()
(check_tables_exists('peer_params')). SQLite keeps its TINYINT column, which stores 128 as it is.
All calls and values invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest

from log_assert import assert_no_logs
from db_fixtures import FakeMySQL, _bare_database, make_memory_db
from sql_db.db_peer_params import COLUMNS, clean_row, peer_params_tables
from test_db_peer_params import row


class TestRow(unittest.TestCase):
    def test_modulo_8_and_128(self):
        for modulo in (8, 128):
            with self.subTest(modulo=modulo):
                self.assertEqual(dict(zip(COLUMNS, clean_row(row(modulo=modulo))))['modulo'], modulo)

    def test_out_of_range_still_refused(self):
        for bad in (256, 300, -1):
            with self.subTest(modulo=bad):
                with self.assertRaises(ValueError):
                    clean_row(row(modulo=bad))

    def test_other_tinyint_unchanged(self):
        with self.assertRaises(ValueError):
            clean_row(row(ver=128))         # ver and dama stay signed TINYINT

    def test_ddl(self):
        self.assertIn('`modulo` TINYINT UNSIGNED', peer_params_tables(True)['peer_params'])
        self.assertIn('`modulo` TINYINT,', peer_params_tables(False)['peer_params'])


class TestSqlite(unittest.TestCase):
    def test_round_trip_128(self):
        db = make_memory_db(with_data=False)
        self.assertEqual(db.peer_params_put(row(modulo=128)), 1)
        self.assertEqual(db.peer_params_get('MD2XYZ', 1)[0]['modulo'], 128)
        new = db.peer_params_update('MD2XYZ', 1, lambda old: dict(old, links=old['links'] + 1))
        self.assertEqual((new['modulo'], new['links']), (128, 3))

    def test_migrate_does_nothing(self):
        db = make_memory_db(with_data=False)
        db.check_tables_exists('peer_params')
        self.assertEqual(db.peer_params_migrate(), [])


class TestUserDbStore(unittest.TestCase):
    """ the live path: UserDB's store writes the record of a finished EAX link (no WARNING, modulo kept) """

    def test_eax_peer_stored(self):
        from UserDB.peer_params import PeerParamsStore, empty_record
        store = PeerParamsStore(make_memory_db(with_data=False))
        rec = empty_record('MD2EAX', 1, now=1_798_000_000)
        rec.update(links=1, modulo=128, maxframe_min=20, paclen_min=236)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.assertIsNotNone(store.put_link(rec))
        self.assertEqual(store.get('MD2EAX', 1)['modulo'], 128)


class _Info(FakeMySQL):
    """ information_schema answers the column type of peer_params.modulo """

    def __init__(self, case, column_type):
        super().__init__(case=case)
        self.column_type = column_type

    def execute_query_bin(self, query, data):
        super().execute_query_bin(query, data)
        if 'information_schema.columns' in query:
            return [] if self.column_type is None else [(self.column_type,)]
        return []

    def execute_query(self, query):
        super().execute_query(query)
        if query.startswith('ALTER TABLE peer_params MODIFY'):
            self.column_type = 'tinyint unsigned'
        return []


class TestMysqlMigrate(unittest.TestCase):
    def _db(self, column_type):
        backend = _Info(self, column_type)
        return _bare_database(backend, mysql=True), backend

    def _alters(self, backend):
        return [q for q, _d in backend.queries if q.startswith('ALTER')]

    def test_old_signed_column_widened_once(self):
        db, backend = self._db('tinyint(4)')
        self.assertEqual(db.peer_params_migrate(), ['peer_params.modulo'])
        self.assertEqual(self._alters(backend), ['ALTER TABLE peer_params MODIFY `modulo` TINYINT UNSIGNED NULL;'])
        self.assertEqual(db.peer_params_migrate(), [])
        self.assertEqual(len(self._alters(backend)), 1)

    def test_new_table_untouched(self):
        db, backend = self._db('tinyint(3) unsigned')
        self.assertEqual(db.peer_params_migrate(), [])
        self.assertEqual(self._alters(backend), [])

    def test_no_table_untouched(self):
        db, backend = self._db(None)
        self.assertEqual(db.peer_params_migrate(), [])
        self.assertEqual(self._alters(backend), [])

    def test_check_tables_exists_runs_it(self):
        db, backend = self._db('tinyint(4)')
        backend.get_all_tables = lambda: ['peer_params', 'popt_schema']
        with self.assertLogs('PoPT', 'INFO') as logs:
            db.check_tables_exists('peer_params')
        self.assertEqual(len(self._alters(backend)), 1)
        self.assertTrue(any('peer_params.modulo widened' in line for line in logs.output), logs.output)


if __name__ == '__main__':
    unittest.main()
