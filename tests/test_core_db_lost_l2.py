"""
L2 (gap audit R42 part 2, DB>CORE-17): a database lost in operation was only a log line. DEV-DB's DBBase tells
its state listeners once (in the thread that met the loss, under the DB lock); the core only queues it there and
the core tasker (1 s) shows it: system line in the monitor, notification 'database'/'db_lost', one ERROR line. get_db_state()
gives the state to the status views. Invented values only.
"""
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from core import popt_core
from core.popt_core import PoPTCore, db_lost_text

STATE = {'ok': False, 'backend': 'mysql', 'lost_since': 1766400000.0,
         'reason': '2013: Lost connection to MySQL server during query', 'dropped': 3}


class _Db:
    def __init__(self):
        self.listeners = []

    def add_state_listener(self, cb):
        self.listeners.append(cb)

    def db_state(self):
        return dict(STATE)


def _core(db=None):
    core = PoPTCore.__new__(PoPTCore)            # no start: only the L2 parts
    core._db = db if db is not None else _Db()
    core.api = types.SimpleNamespace(sysmsg_to_gui=mock.Mock())
    import queue
    core._db_lost_q = queue.SimpleQueue()
    if hasattr(core._db, 'add_state_listener'):
        core._db.add_state_listener(core._db_lost_q.put)
    return core


class TestDbLost(unittest.TestCase):

    def test_text_has_reason_in_every_language_or_fallback(self):
        for lang in range(11):
            text = db_lost_text(STATE, lang)
            self.assertIn(STATE['reason'], text)
            self.assertNotIn('{}', text)
        self.assertIn('?', db_lost_text({}, 1))

    def test_listener_only_queues_tasker_shows_once(self):
        core = _core()
        listener = core._db.listeners[0]
        with mock.patch('core.notify.publish') as pub:
            listener(dict(STATE))                   # DB thread: nothing shown yet
            core.api.sysmsg_to_gui.assert_not_called()
            pub.assert_not_called()
            with self.assertLogs(popt_core.logger, 'ERROR') as cm:
                core.db_state_task()
            core.db_state_task()                    # nothing new: nothing again
        core.api.sysmsg_to_gui.assert_called_once()
        self.assertIn(STATE['reason'], core.api.sysmsg_to_gui.call_args[0][0])
        pub.assert_called_once()
        self.assertEqual(pub.call_args[0][0], 'database')
        self.assertEqual(pub.call_args[1]['key'], 'db_lost')
        self.assertTrue(pub.call_args[1]['detail'].startswith('mysql: '))
        self.assertEqual(len(cm.output), 1)

    def test_monitor_gone_keeps_log_and_notify(self):
        core = _core()
        core.api.sysmsg_to_gui.side_effect = RuntimeError('gui closed')
        core._db.listeners[0](dict(STATE))
        with mock.patch('core.notify.publish') as pub, self.assertLogs(popt_core.logger, 'ERROR'):
            core.db_state_task()
        pub.assert_called_once()

    def test_state_getter(self):
        self.assertEqual(_core().get_db_state(), STATE)
        old = _core(db=object())                    # DB layer without db_state (before DEV-DB's L2)
        self.assertIsNone(old.get_db_state())
        old.db_state_task()                         # nothing queued, nothing happens

    def test_real_db_layer(self):
        # counter-check with DEV-DB's DBBase from its L2 merge on (3233d3ea / 675e631c)
        try:
            from tests.db_fixtures import make_memory_db
        except ImportError as ex:
            self.skipTest(str(ex))
        db = make_memory_db(with_data=False)
        if not hasattr(db, 'add_state_listener'):
            self.skipTest("DEV-DB's L2 not merged yet")
        core = _core(db=db)
        self.assertTrue(core.get_db_state()['ok'])

    def test_fallback_once_after_start(self):
        # L13 (R43): db_state()['fallback'] -> one system line, never again; no fallback -> nothing
        core = _core()
        core._db.db_state = lambda: dict(STATE, ok=True, fallback='mysql_connector_missing')
        core._db_fallback_shown = False
        with self.assertLogs(popt_core.logger, 'WARNING'):
            core.db_state_task()
        core.db_state_task()
        core.api.sysmsg_to_gui.assert_called_once()
        self.assertNotIn('{', core.api.sysmsg_to_gui.call_args[0][0])
        quiet = _core()
        quiet._db.db_state = lambda: dict(STATE, ok=True)
        quiet._db_fallback_shown = False
        quiet.db_state_task()
        quiet.api.sysmsg_to_gui.assert_not_called()
        for lang in range(11):
            self.assertTrue(popt_core.db_fallback_text(lang))

    def test_tasker_runs_it_every_second(self):
        from core.core_tasker import PoPTCoreTasker as CoreTasker
        tasker = CoreTasker.__new__(CoreTasker)
        handler = types.SimpleNamespace(db_state_task=mock.Mock())
        tasker._popt_handler = handler
        tasker._db_state_task()
        handler.db_state_task.assert_called_once()
        tasker._popt_handler = types.SimpleNamespace()      # stand-ins without it
        tasker._db_state_task()


if __name__ == '__main__':
    unittest.main()
