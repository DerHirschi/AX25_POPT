"""
L1 (Lücken-Audit R42 Teil 2): the database cannot be opened (SQLite locked/broken, MySQL unreachable).
Before, PoPT stopped with a CRITICAL line in the log only; from a desktop icon nothing was seen. Now the
message goes to stderr, the log and, with GUI, into a message box; exit code 3.
"""
import io
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
import PoPT
from core import start_errors
from core.start_errors import DB_START_ERROR, db_start_error_text
from sql_db.sql_Error import SQLConnectionError


def _failing_core(**_kw):
    raise SQLConnectionError


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_log_path(self):
        self.assertEqual(len(DB_START_ERROR), 11)
        self.assertEqual(len(set(DB_START_ERROR)), 11)
        for i, text in enumerate(DB_START_ERROR):
            self.assertIn('{log}', text, i)
            self.assertIn('SQLite', text, i)
            self.assertIn('MySQL', text, i)

    def test_language_and_fallback(self):
        self.assertTrue(db_start_error_text(0).startswith('PoPT kann nicht starten'))
        self.assertTrue(db_start_error_text(99).startswith('PoPT cannot start'))
        self.assertTrue(db_start_error_text('x').startswith('PoPT cannot start'))
        self.assertIn(start_errors.CFG_logging_path, db_start_error_text(1))

    def test_broken_config_still_gives_a_text(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_guiCFG_language', side_effect=KeyError('gui_main_parm')):
            self.assertTrue(db_start_error_text().startswith('PoPT cannot start'))


class TestStartCore(unittest.TestCase):
    args = SimpleNamespace(start_blocked=False)

    def _run(self, gui, core_cls=_failing_core):
        err = io.StringIO()
        with mock.patch.object(PoPT, '_show_gui_error') as box, redirect_stderr(err), \
                mock.patch.object(start_errors, 'db_start_error_text', return_value='TEXT'), \
                self.assertLogs(PoPT.logger, 'CRITICAL') as cm:
            res = PoPT._start_core(core_cls, gui, self.args)
        return res, box, err.getvalue(), cm.output

    def test_gui_start_shows_a_box(self):
        res, box, err, logs = self._run(gui=True)
        self.assertIsNone(res)
        box.assert_called_once_with('TEXT')
        self.assertIn('TEXT', err)
        self.assertIn('database cannot be opened', logs[0])

    def test_without_gui_console_and_log_only(self):
        res, box, err, _ = self._run(gui=False)
        self.assertIsNone(res)
        box.assert_not_called()
        self.assertIn('TEXT', err)

    def test_damaged_sqlite_file(self):
        import sqlite3

        def damaged(**_kw):
            raise sqlite3.DatabaseError('file is not a database')
        res, box, _, logs = self._run(gui=True, core_cls=damaged)
        self.assertIsNone(res)
        box.assert_called_once_with('TEXT')
        self.assertIn('file is not a database', logs[0])

    def test_real_damaged_file_raises_what_is_caught(self):
        # the SQLite backend itself, on a file with garbage: the error must be one _start_core catches
        import os
        import sqlite3
        import tempfile
        from cfg.constant import CFG_data_path
        from sql_db import sqlite as sqlite_mod
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, 'popt_db_l1_test'), 'wb') as f:
                f.write(b'no database ' * 400)
            # the backend opens CFG_data_path + name: point it at the temp dir
            with mock.patch.object(sqlite_mod, 'CFG_data_path', tmp + os.sep):
                with self.assertRaises((SQLConnectionError, sqlite3.Error)):
                    sqlite_mod.SQL_DB({'database': 'popt_db_l1_test'})
        self.assertTrue(CFG_data_path)

    def test_core_comes_back(self):
        core = object()
        with mock.patch.object(PoPT, '_show_gui_error') as box:
            self.assertIs(PoPT._start_core(lambda **kw: core, True, self.args), core)
        box.assert_not_called()

    def test_other_errors_are_not_hidden(self):
        # bug hunt 'storage and rights' (diag E2): any init error ends the start with a message (rc 3 in
        # _run_locked) instead of leaving PoPT.py; the traceback stays in the log
        def boom(**_kw):
            raise RuntimeError('bug')
        with mock.patch.object(PoPT, '_show_gui_error') as box, redirect_stderr(io.StringIO()) as err, \
                self.assertLogs(PoPT.logger, 'CRITICAL') as cm:
            self.assertIsNone(PoPT._start_core(boom, True, self.args))
        self.assertIn('RuntimeError: bug', box.call_args[0][0])
        self.assertIn('RuntimeError: bug', err.getvalue())
        self.assertIn('Traceback', '\n'.join(cm.output))


class TestRunLocked(unittest.TestCase):
    def test_exit_code_3_and_no_gui(self):
        args = SimpleNamespace(start_blocked=False, setup=False)
        with mock.patch('core.popt_core.PoPTCore', side_effect=SQLConnectionError), \
                mock.patch.object(PoPT, '_mark_old_install'), \
                mock.patch.object(PoPT.POPT_CFG, 'get_first_setup', return_value=True), \
                mock.patch('core.headless.ShutdownRequest.install'), \
                mock.patch.object(PoPT, '_show_gui_error') as box, \
                mock.patch('gui.guiMain.guiMain.PoPT_GUI_Main', create=True) as gui_main, \
                redirect_stderr(io.StringIO()), self.assertLogs(PoPT.logger, 'CRITICAL'):
            rc = PoPT._run_locked(args, gui=True, tool=False, first_setup=False)
        self.assertEqual(rc, 3)
        box.assert_called_once()
        gui_main.assert_not_called()

    def test_core_keeps_the_error(self):
        # popt_core re-raises the original error (was: a new, empty SQLConnectionError)
        import inspect
        from core.popt_core import PoPTCore
        src = inspect.getsource(PoPTCore.__init__)
        self.assertNotIn('raise SQLConnectionError\n', src)


if __name__ == '__main__':
    unittest.main()
