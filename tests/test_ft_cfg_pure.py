"""
R60 (KOORDINATION>FILETRANSFER-48): cfg.schema.ft is pure at import. cfg.ft_cfg builds FT_CFG_LOCK at its first
use (no lock held by the module after the import), cfg.port_kind is in IMPORT_PURE_DEPS. The lock acts as before:
reentrant, one lock for all threads, blocks another thread.
"""
import threading
import unittest

from cfg import ft_cfg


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
