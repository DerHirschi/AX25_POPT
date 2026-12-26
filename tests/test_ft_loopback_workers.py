import cli  # noqa: F401  (import order: avoids circular imports)
"""Flake R66 (test_ft_log 'lb.run() False : DIDADIT' under full load): FtLoopback.run counted its steps while the
DIDADIT file check ran in its worker thread, so the steps ran out before a slow worker was done. run() now waits
for an FT worker (bounded by max_wait_s) instead of counting. DIDADIT itself does not hang: the port thread polls
the worker (rx_finish_poll). Temporary folders only."""
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import ft_loopback
from ax25.ax25_ft import ax25FileTransfer as aft
from ft_loopback import ft_env
from test_ft_didadit import PrepLoopback

DATA = bytes(range(256)) * 4


class TestRunWaitsForTheWorker(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_lbw_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def _slow_check(self, gate):
        real = aft.DidaditMODE._rx_check

        def slow(mode, *a, **kw):
            gate()
            return real(mode, *a, **kw)
        return mock.patch.object(aft.DidaditMODE, '_rx_check', slow)

    def test_slow_file_check_under_load(self):
        """ a check that takes longer than the steps last (as on a loaded host) still ends DONE """
        with ft_env(self.dl), self._slow_check(lambda: time.sleep(1.0)):
            lb = PrepLoopback(pac_len=64)
            lb.start_tx(self.src, 'DIDADIT')
            self.assertTrue(lb.run(max_steps=300))
        self.assertEqual(os.listdir(self.dl), ['src.bin'])
        with open(os.path.join(self.dl, 'src.bin'), 'rb') as fh:
            self.assertEqual(fh.read(), DATA)

    def test_a_hanging_worker_still_fails_in_time(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        with ft_env(self.dl), self._slow_check(lambda: hold.wait(30)):
            lb = PrepLoopback(pac_len=64)
            lb.start_tx(self.src, 'DIDADIT')
            t0 = time.monotonic()
            self.assertFalse(lb.run(max_steps=300, max_wait_s=0.5))
            self.assertLess(time.monotonic() - t0, 15)
            hold.set()
            self.assertTrue(lb.run())               # the worker ends: the transfer goes on to DONE

    def test_worker_names_are_the_real_ones(self):
        with open(aft.__file__, encoding='utf-8') as fh:
            names = set(re.findall(r"threading\.Thread\(target=\w+, name='([^']+)'", fh.read()))
        self.assertEqual(names, set(ft_loopback.WORKER_THREADS))


if __name__ == '__main__':
    unittest.main()
