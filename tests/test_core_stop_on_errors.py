"""
Bug hunt 'storage and rights' (KOORDINATION>CORE, 22.12.), diagnosis tests/diag_core_disk_rights.py:
D  full disk: one failing step of close_popt (a log file that could not be flushed) skipped the rest of the
   end; the threads kept PoPT alive after SIGTERM. Now every step runs, a failing one is logged.
E2 read-only SQLite file: the BBS init raised SQLSyntaxError; PoPT.py did not catch it and the threads of the
   parts started before kept the process alive. Now the core ends what it started (nothing saved) and
   PoPT.py shows a message (rc 3).
F  data folder renamed while PoPT ran: the saves at the end wrote a new, half data folder (no ports, no
   station) and the next start asked for a new setup. Now nothing is saved when the folder is gone/replaced.
Last resort: exit_guard() ends the process when threads still run after main().
"""
import io
import logging
import threading
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import popt_core as pc
from core.popt_core import PoPTCore, CORE_PART_SLOTS
from tests.log_assert import assert_no_logs


def _stand_in(calls):
    """ a core with mocks for every part close_popt touches; calls collects the order """
    core = PoPTCore.__new__(PoPTCore)
    for name in CORE_PART_SLOTS:
        setattr(core, name, None)
    core._closing = False
    core._data_dir_id = None

    def part(name, fail=None):
        def fnc(*_a, **_kw):
            calls.append(name)
            if fail:
                raise fail
        return fnc
    core._part = part
    core._stop_web = part('web')
    core._shutdown = types.SimpleNamespace(run=part('services'))
    core._core_tasker = types.SimpleNamespace(stop=part('core tasker'))
    core._routing_engine = types.SimpleNamespace(stop=part('routing', OSError(27, 'File too large')))
    core._statistics = types.SimpleNamespace(stop=part('statistics'))
    core._close_aprs_ais = part('APRS')
    core.pipe_manager = types.SimpleNamespace(close_all=part('pipes'))
    core.port_manager = types.SimpleNamespace(close_all_ports=part('ports'))
    core._security = types.SimpleNamespace(stop=part('security'))
    core._bbs = types.SimpleNamespace(close=part('BBS'))
    core.save_popt_data = part('save')
    core._db = object()
    core._close_DB = part('database')
    core._thread_manager = types.SimpleNamespace(wait_for_GC_threads=part('threads'))
    core.api = types.SimpleNamespace(sysmsg_to_gui=lambda *_a: None)
    return core


class TestCloseSteps(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.core = _stand_in(self.calls)
        self._p = [mock.patch.object(pc, 'shutdown_ext_process', lambda *a, **kw: self.calls.append('ext')),
                   mock.patch.object(pc, 'uninstall_security', lambda: None),
                   mock.patch.object(pc.POPT_CFG, 'close_saves', lambda timeout=10: self.calls.append('cfg'))]
        for p in self._p:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._p])

    def test_a_failing_step_does_not_stop_the_end(self):
        with self.assertLogs(pc.logger, logging.ERROR) as cm:
            self.core.close_popt()
        self.assertIn("step 'routing' failed", '\n'.join(cm.output))
        for name in ('routing', 'statistics', 'ports', 'ext', 'security', 'BBS', 'save', 'cfg', 'database',
                     'threads'):
            self.assertIn(name, self.calls)
        self.assertTrue(self.core._ph_end)
        self.assertFalse(self.core.is_running)

    def test_every_step_failing_still_ends(self):
        boom = RuntimeError('x')
        for attr, sub in (('_shutdown', 'run'), ('_core_tasker', 'stop'), ('_statistics', 'stop'),
                          ('pipe_manager', 'close_all'), ('port_manager', 'close_all_ports'),
                          ('_security', 'stop'), ('_bbs', 'close'), ('_thread_manager', 'wait_for_GC_threads')):
            setattr(getattr(self.core, attr), sub, self.core._part(attr, boom))
        self.core.save_popt_data = self.core._part('save', boom)
        self.core._close_DB = self.core._part('database', boom)
        with self.assertLogs(pc.logger, logging.ERROR):
            self.core.close_popt()
        self.assertTrue(self.core._ph_end)
        self.assertIn('database', self.calls)

    def test_save_false_writes_nothing(self):
        with self.assertLogs(pc.logger, logging.ERROR):      # the routing step of the stand-in fails
            self.core.close_popt(save=False)
        self.assertNotIn('save', self.calls)
        self.assertNotIn('cfg', self.calls)
        self.assertIn('database', self.calls)

    def test_second_call_does_nothing(self):
        with self.assertLogs(pc.logger, logging.ERROR):
            self.core.close_popt()
        n = len(self.calls)
        with self.assertLogs(pc.logger, logging.WARNING):
            self.core.close_popt()
        self.assertEqual(len(self.calls), n)

    def test_parts_not_built_are_skipped(self):
        core = PoPTCore.__new__(PoPTCore)        # init failed right after the slots
        for name in CORE_PART_SLOTS:
            setattr(core, name, None)
        core._closing = False
        core._close_aprs_ais = lambda: None
        core.close_popt(save=False)
        self.assertTrue(core._ph_end)


class TestDataFolder(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.core = _stand_in(self.calls)
        self.core._routing_engine = None
        self.core._data_dir_id = (1, 2)
        self._p = [mock.patch.object(pc, 'shutdown_ext_process', lambda *a, **kw: None),
                   mock.patch.object(pc, 'uninstall_security', lambda: None),
                   mock.patch.object(pc.POPT_CFG, 'close_saves', lambda timeout=10: self.calls.append('cfg'))]
        for p in self._p:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self._p])

    def test_replaced_folder_no_save_at_the_end(self):
        with mock.patch.object(pc, 'data_dir_id', return_value=(1, 3)), \
                self.assertLogs(pc.logger, logging.CRITICAL) as cm:
            self.core.close_popt()
        self.assertIn('nothing is saved', cm.output[0])
        self.assertNotIn('save', self.calls)
        self.assertNotIn('cfg', self.calls)
        self.assertIn('database', self.calls)

    def test_missing_folder_no_save(self):
        with mock.patch.object(pc, 'data_dir_id', return_value=None), self.assertLogs(pc.logger, logging.CRITICAL):
            self.core.close_popt()
        self.assertNotIn('save', self.calls)

    def test_same_folder_saves(self):
        with mock.patch.object(pc, 'data_dir_id', return_value=(1, 2)), assert_no_logs(self, pc.logger, logging.ERROR):
            self.core.close_popt()
        self.assertIn('save', self.calls)
        self.assertIn('cfg', self.calls)

    def test_autosave_skipped_when_the_folder_is_gone(self):
        core = PoPTCore.__new__(PoPTCore)
        core._data_dir_id = (1, 2)
        with mock.patch.object(pc, 'data_dir_id', return_value=None), \
                mock.patch.object(pc.PoPTCore, '_start_autosave') as start, \
                self.assertLogs(pc.logger, logging.ERROR) as cm:
            core.save_popt_data(background=True)
        start.assert_not_called()
        self.assertIn('autosave skipped', cm.output[0])

    def test_data_dir_id_of_a_real_folder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pc, 'CFG_data_path', tmp + '/'):
                first = pc.data_dir_id()
                self.assertIsNotNone(first)
                self.assertEqual(pc.data_dir_id(), first)
            with mock.patch.object(pc, 'CFG_data_path', tmp + '/gone/'):
                self.assertIsNone(pc.data_dir_id())


class TestInitAbort(unittest.TestCase):
    def test_failed_init_closes_without_saving_and_raises(self):
        closed = []

        def init_parts(core, gui_app, start_blocked):
            core._security = types.SimpleNamespace(stop=lambda: closed.append('security'))
            raise RuntimeError('attempt to write a readonly database')

        with mock.patch.object(PoPTCore, '_init_parts', init_parts), \
                mock.patch.object(PoPTCore, 'close_popt', lambda core, save=True: closed.append(('close', save))), \
                self.assertLogs(pc.logger, logging.CRITICAL), self.assertRaises(RuntimeError):
            PoPTCore(gui_app=False)
        self.assertEqual(closed, [('close', False)])


class TestStartCore(unittest.TestCase):
    def _start(self, exc):
        import PoPT

        def core_cls(**_kw):
            raise exc
        err = io.StringIO()
        with mock.patch('sys.stderr', err), self.assertLogs(PoPT.logger, logging.CRITICAL):
            res = PoPT._start_core(core_cls, False, types.SimpleNamespace(start_blocked=False))
        return res, err.getvalue()

    def test_read_only_database_is_a_database_error(self):
        from sql_db.sql_Error import SQLSyntaxError
        res, text = self._start(SQLSyntaxError('attempt to write a readonly database'))
        self.assertIsNone(res)
        self.assertIn('database', text)

    def test_any_other_error_gives_a_message(self):
        res, text = self._start(OSError(27, 'File too large'))
        self.assertIsNone(res)
        self.assertIn('OSError', text)
        self.assertIn('File too large', text)


class TestStartErrorText(unittest.TestCase):
    def test_all_languages(self):
        from core import start_errors as se
        self.assertEqual(len(se.START_ERROR), 11)
        self.assertEqual(len(set(se.START_ERROR)), 11)
        for i in range(11):
            text = se.start_error_text(ValueError('bad\nsecond line'), i)
            self.assertIn('ValueError: bad', text)
            self.assertNotIn('second line', text)
            self.assertIn(se.CFG_logging_path, text)
        self.assertTrue(se.start_error_text(KeyError(), 'x').startswith('PoPT cannot start'))
        self.assertIn('{x}', se.start_error_text(ValueError('{x}'), 1))
        for text in se.DB_START_ERROR:
            self.assertIn('{log}', text)


class TestExitGuard(unittest.TestCase):
    def test_returns_rc_when_threads_end(self):
        import PoPT
        th = threading.Thread(target=lambda: None, name='quick')
        th.start()
        only = [threading.current_thread(), th]         # other threads of the test runner do not count
        with mock.patch('threading.enumerate', lambda: list(only)), \
                mock.patch.object(PoPT.os, '_exit', side_effect=AssertionError('must not end')):
            self.assertEqual(PoPT.exit_guard(0, grace=2.0), 0)

    def test_stuck_thread_ends_the_process(self):
        import PoPT
        release = threading.Event()
        th = threading.Thread(target=release.wait, name='MD-stuck')
        th.start()
        self.addCleanup(lambda: (release.set(), th.join(5)))

        class _Exit(Exception):
            pass

        def fake_exit(code):
            raise _Exit(code)
        only = [threading.current_thread(), th]
        with mock.patch('threading.enumerate', lambda: list(only)), \
                mock.patch.object(PoPT.os, '_exit', fake_exit), mock.patch('logging.shutdown'), \
                self.assertLogs(PoPT.logger, logging.ERROR) as cm, self.assertRaises(_Exit) as ex:
            PoPT.exit_guard(3, grace=0.2)
        self.assertEqual(ex.exception.args[0], 3)
        self.assertIn('MD-stuck', cm.output[0])

    def test_main_guarded_turns_errors_into_rc(self):
        import PoPT
        with mock.patch.object(PoPT, 'main', side_effect=RuntimeError('x')), \
                mock.patch.object(PoPT, 'exit_guard', side_effect=lambda rc, **_kw: rc), \
                self.assertLogs(PoPT.logger, logging.CRITICAL):
            self.assertEqual(PoPT.main_guarded([]), 3)
        with mock.patch.object(PoPT, 'main', side_effect=SystemExit(2)), \
                mock.patch.object(PoPT, 'exit_guard', side_effect=lambda rc, **_kw: rc):
            self.assertEqual(PoPT.main_guarded([]), 2)
        with mock.patch.object(PoPT, 'main', return_value=0), \
                mock.patch.object(PoPT, 'exit_guard', side_effect=lambda rc, **_kw: rc):
            self.assertEqual(PoPT.main_guarded([]), 0)


if __name__ == '__main__':
    unittest.main()
