import cli  # noqa: F401  (import order: avoids circular imports)
"""
K2 (DEV-Config): the main config is saved in the background. Main_CFG.request_save() takes the
snapshot in the calling thread, the CFG-Writer thread writes it; close_saves() at shutdown.
"""
import threading
import unittest
from unittest.mock import patch

from cfg import popt_config
from cfg.constant import CFG_data_path, CFG_MAIN_data_file
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

MAIN_FILE = CFG_data_path + CFG_MAIN_data_file
WAIT = 30   # upper bound only; the waits return as soon as the writer is done (CONFIG-23)


class RequestSaveTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()

    def tearDown(self):
        self.cfg.close_saves(timeout=WAIT)
        super().tearDown()

    def test_background_file_equals_synchronous_save(self):
        self.cfg.save_MAIN_CFG_to_file()
        sync = self.read_bytes(MAIN_FILE)
        self.cfg.set_rx_echo_cfg({'links': []})     # unchanged content, new snapshot
        self.assertTrue(self.cfg.request_save())
        self.assertTrue(self.cfg.flush_saves(WAIT))
        self.assertEqual(self.read_bytes(MAIN_FILE), sync)

    def test_written_in_the_writer_thread(self):
        threads = []
        real = popt_config.write_file_atomic

        def spy(path, fn, *args, **kwargs):
            threads.append(threading.current_thread().name)
            return real(path, fn, *args, **kwargs)

        with patch.object(popt_config, 'write_file_atomic', spy):
            self.cfg.request_save()
            self.assertTrue(self.cfg.flush_saves(WAIT))
        self.assertEqual(threads, ['CFG-Writer'])

    def test_no_thread_without_request_save(self):
        self.cfg.save_MAIN_CFG_to_file()
        self.assertIsNone(self.cfg._writer)
        self.assertTrue(self.cfg.close_saves(timeout=1))

    def test_older_background_state_never_replaces_newer_sync_save(self):
        # writer thread got an old snapshot, a newer one is saved synchronously before it writes
        self.cfg.set_rx_echo_cfg({'links': [(0, 1, ['MD1ABC'])]})
        gen, old_raw = self.cfg._dump_snapshot()
        self.cfg._bg_gen = gen                                  # what request_save() records
        self.cfg.set_rx_echo_cfg({'links': []})
        self.cfg.save_MAIN_CFG_to_file()                       # newer state, synchronous
        new = self.read_bytes(MAIN_FILE)
        self.cfg._write_from_writer(MAIN_FILE, lambda file: file.write(old_raw))
        self.assertEqual(self.read_bytes(MAIN_FILE), new)
        self.assertEqual(Main_CFG().get_rx_echo_links(), [])

    def test_older_snapshot_is_not_submitted_after_newer(self):
        gen_old, raw_old = self.cfg._dump_snapshot()
        self.cfg.request_save()                                 # newer snapshot with the writer
        with patch.object(self.cfg, '_dump_snapshot', return_value=(gen_old, raw_old)):
            self.assertTrue(self.cfg.request_save())            # late thread with the old one
        self.assertGreater(self.cfg._bg_gen, gen_old)

    def test_close_saves_writes_pending_and_ends_thread(self):
        self.cfg.set_rx_echo_cfg({'links': [(0, 1, ['MD1ABC'])]})
        self.cfg.request_save()
        self.assertTrue(self.cfg.close_saves(timeout=WAIT))
        # own writer only: other tests' config objects may have writers of their own (R28 S1)
        self.assertFalse(self.cfg._writer._thread.is_alive())
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(0, 1, ('MD1ABC',))])

    def test_after_close_saves_requests_are_synchronous(self):
        self.cfg.request_save()
        self.cfg.close_saves(timeout=WAIT)
        self.cfg.set_rx_echo_cfg({'links': [(1, 2, ['MD2XYZ'])]})
        self.assertTrue(self.cfg.request_save())
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(1, 2, ('MD2XYZ',))])

    def test_failed_background_write_is_written_at_close(self):
        self.cfg.save_MAIN_CFG_to_file()
        old = self.read_bytes(MAIN_FILE)
        real = popt_config.write_file_atomic

        def failing(path, fn, *args, **kwargs):
            if threading.current_thread().name == 'CFG-Writer':
                raise OSError('disk full')
            return real(path, fn, *args, **kwargs)

        self.cfg.set_rx_echo_cfg({'links': [(0, 1, ['MD1ABC'])]})
        with patch.object(popt_config, 'write_file_atomic', failing), \
                self.assertLogs('PoPT', 'ERROR'):
            self.cfg.request_save()
            self.assertTrue(self.cfg.flush_saves(WAIT))
            self.assertEqual(self.read_bytes(MAIN_FILE), old)  # old file kept
        with self.assertLogs('PoPT', 'INFO'):
            self.cfg.close_saves(timeout=WAIT)                    # rewrites it synchronously
        self.assertEqual(Main_CFG().get_rx_echo_links(), [(0, 1, ('MD1ABC',))])

    def test_concurrent_requests_end_with_newest_state(self):
        def worker(n):
            for i in range(20):
                self.cfg.set_rx_echo_cfg({'links': [(0, 1, [f'MD{n}A{i:02d}'[:6]])]})
                self.cfg.request_save()

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(1, 4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.cfg.request_save()
        self.assertTrue(self.cfg.close_saves(timeout=WAIT))
        self.assertEqual(Main_CFG().get_rx_echo_links(), self.cfg.get_rx_echo_links())


class CoreHooksTest(unittest.TestCase):
    """ core/popt_core.py: autosave requests, shutdown closes (the two K2 lines, agreed with DEV-Core). """
    def test_core_lines(self):
        import inspect
        from core import popt_core
        src = inspect.getsource(popt_core)
        self.assertIn('POPT_CFG.request_save()', src)
        self.assertNotIn('POPT_CFG.save_MAIN_CFG_to_file()', src)
        # close_popt (R42 ac852064, steps): the data save first, the config writer closed right after
        save = src.index("step('save', self.save_popt_data)")
        close = src.index("step('config writer', POPT_CFG.close_saves, timeout=10)")
        self.assertLess(save, close)
        self.assertEqual(src[save:close].count('\n'), 1)


if __name__ == '__main__':
    unittest.main()
