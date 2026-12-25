"""
R60 (KOORDINATION>FILETRANSFER-48): cfg.schema.ft is pure at import. cfg.ft_cfg builds FT_CFG_LOCK at its first
use (no lock held by the module after the import), cfg.port_kind is in IMPORT_PURE_DEPS. The lock acts as before:
reentrant, one lock for all threads, blocks another thread.
"""
import threading
import unittest

try:
    from tests.test_import_allowed_pure import violations
except ImportError:             # run from tests/
    from test_import_allowed_pure import violations

from cfg import ft_cfg


class TestPureImport(unittest.TestCase):

    def test_schema_and_cfg_pure(self):
        for module in ('cfg.schema.ft', 'cfg.ft_cfg'):
            with self.subTest(module):
                self.assertEqual(violations(module), [])

    def test_port_kind_alone_would_count(self):
        """ counter-check: without cfg.port_kind in the pure sets the schema is not pure """
        try:
            import tests.test_ui_port_arch_s2 as S2
        except ImportError:
            import test_ui_port_arch_s2 as S2
        pure = (S2.IMPORT_PURE | S2.IMPORT_PURE_DEPS) - {'cfg.port_kind'}
        self.assertIn('loads core runtime cfg.port_kind', violations('cfg.schema.ft', pure=pure))


class TestLock(unittest.TestCase):

    def test_reentrant_and_with(self):
        with ft_cfg.FT_CFG_LOCK:
            with ft_cfg.FT_CFG_LOCK:
                self.assertTrue(ft_cfg.FT_CFG_LOCK.acquire(timeout=1))
                ft_cfg.FT_CFG_LOCK.release()

    def test_one_lock_blocks_other_threads(self):
        got = []
        with ft_cfg.FT_CFG_LOCK:
            t = threading.Thread(target=lambda: got.append(ft_cfg.FT_CFG_LOCK.acquire(timeout=0.2)))
            t.start()
            t.join()
        self.assertEqual(got, [False])
        t = threading.Thread(target=lambda: got.append(ft_cfg.FT_CFG_LOCK.acquire(timeout=1)
                                                       and ft_cfg.FT_CFG_LOCK.release() is None))
        t.start()
        t.join()
        self.assertEqual(got, [False, True])

    def test_first_use_from_many_threads_gives_one_lock(self):
        holder = type(ft_cfg.FT_CFG_LOCK)()
        start = threading.Barrier(8)
        locks = []

        def first():
            start.wait()
            locks.append(holder._get())
        threads = [threading.Thread(target=first) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len({id(lock) for lock in locks}), 1)


if __name__ == '__main__':
    unittest.main()
