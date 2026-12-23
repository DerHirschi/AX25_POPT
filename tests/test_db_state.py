"""
L2 (gap audit R42 part 2): a database lost in operation was only a log line ("connection lost, database
disabled"), while BBS mails, APRS, statistics and BIDs were dropped without a word. DBBase now keeps the state
(db_state: lost since, reason, calls answered without the database) and tells its listeners once, so the core can
show it (monitor, notify, status). Text for it: string key db_lost_msg (11 languages). All values are invented.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import threading
import unittest
from datetime import datetime

from cfg.string_tab_db import STR_TABLE_DB
from sql_db.sql_Error import SQLConnectionError
from db_fixtures import make_memory_db


class Lost:
    """ backend stand-in that fails like a lost MySQL server """
    def execute_query(self, query):
        raise SQLConnectionError('2013: Lost connection to MySQL server during query')

    execute_query_bin = execute_insert = lambda self, *a: self.execute_query('')

    def commit_query(self):
        pass

    def rollback(self):
        pass


class TestDbState(unittest.TestCase):

    def setUp(self):
        self.db = make_memory_db(with_data=False)
        self.db.check_tables_exists('port_stat')
        self.calls = []
        self.db.add_state_listener(self.calls.append)

    def lose(self):
        self.db.db = Lost()
        with self.assertLogs('PoPT', 'ERROR'):
            return self.db._run("SELECT 1;")

    def test_ok_while_open(self):
        state = self.db.db_state()
        self.assertEqual((state['ok'], state['lost_since'], state['reason'], state['dropped']), (True, None, '', 0))
        self.assertEqual(state['backend'], 'sqlite')

    def test_loss_is_told_once_with_the_reason(self):
        self.assertIsNone(self.lose())
        self.assertEqual(len(self.calls), 1)
        state = self.calls[0]
        self.assertFalse(state['ok'])
        self.assertIsNotNone(state['lost_since'])
        self.assertIn('Lost connection', state['reason'])
        self.db._run("SELECT 1;")                           # nothing more to tell
        self.assertEqual(len(self.calls), 1)

    def test_calls_after_the_loss_are_counted(self):
        self.lose()
        self.assertEqual(self.db.PortStat_get_data_f_port_range(1, datetime(2026, 11, 3)), [])
        self.db._run("INSERT INTO x VALUES (1);", commit=True)
        self.assertEqual(self.db.db_state()['dropped'], 2)

    def test_listener_error_does_not_stop_the_others(self):
        got = []

        def broken(_state):
            raise RuntimeError('listener')
        self.db.remove_state_listener(self.calls.append)
        self.db.add_state_listener(broken)
        self.db.add_state_listener(got.append)
        self.db.db = Lost()
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.db._run("SELECT 1;")
        self.assertEqual(len(got), 1)
        self.assertTrue(any('state listener failed' in line for line in logs.output))

    def test_removed_listener_is_not_called(self):
        self.db.remove_state_listener(self.calls.append)
        self.lose()
        self.assertEqual(self.calls, [])

    def test_no_database_at_start_is_no_loss(self):
        db = make_memory_db(with_data=False)
        db.db, db.error = None, True                        # as after a failed start (L1)
        db.add_state_listener(self.calls.append)
        self.assertIsNone(db._run("SELECT 1;"))
        state = db.db_state()
        self.assertEqual((state['ok'], state['lost_since'], state['dropped']), (False, None, 0))
        self.assertEqual(self.calls, [])

    def test_loss_in_another_thread(self):
        self.db.db = Lost()
        worker = threading.Thread(target=lambda: self.db._run("SELECT 1;"), daemon=True)
        with self.assertLogs('PoPT', 'ERROR'):
            worker.start()
            worker.join(5)
        self.assertEqual(len(self.calls), 1)

    def test_text_in_all_languages(self):
        row = STR_TABLE_DB['db_lost_msg']
        self.assertEqual(len(row), 11)
        for text in row:
            self.assertEqual(text.count('{}'), 1, text)
            self.assertIn('PoPT', text)


if __name__ == '__main__':
    unittest.main()
