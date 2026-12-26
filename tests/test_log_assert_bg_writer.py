"""
KOORDINATION>TESTWACHE-80: a CFG-Writer log line of an earlier test must not fall into the assert_no_logs of a later
one (pi1, test_settings_r58_reads). assert_no_logs waits for the background writer of the main config first.

Counter test: test_1 leaves a slow background save behind (an artificial sleep in the write, nothing written);
test_2 opens assert_no_logs('PoPT') right away and waits inside longer than the write takes. Without the wait in
the helper test_2 is red, with it green. Order by name in one class (unittest sorts).
"""
import threading
import time
import unittest
from unittest import mock

from cfg import popt_config
from tests.log_assert import assert_no_logs

SLOW_S = 0.6
_started = threading.Event()


def _slow_write(path, write, mode=None):
    _started.set()
    time.sleep(SLOW_S)                              # written nothing: the test copy's data folder stays as it is


class BgWriterLeftBehind(unittest.TestCase):
    def test_1_leave_a_slow_save(self):
        cfg = popt_config.POPT_CFG
        if getattr(cfg, '_writer_closed', True):
            self.skipTest('writer closed in this process')
        patcher = mock.patch.object(popt_config, 'write_file_atomic', _slow_write)
        patcher.start()
        _started.clear()
        self.assertTrue(cfg.request_save())
        self.assertTrue(_started.wait(2.0), 'the writer started the save')
        # the patch stays until the write is done: the writer looks the name up when it writes
        threading.Thread(target=lambda: (cfg.flush_saves(5.0), patcher.stop()), daemon=True).start()

    def test_2_next_test_sees_no_foreign_log(self):
        with assert_no_logs(self, 'PoPT'):
            time.sleep(SLOW_S + 0.3)


if __name__ == '__main__':
    unittest.main()
