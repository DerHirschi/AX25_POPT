""" save_rx_error: the reason why a refused mail could not be stored (disk full, rights, path) was lost; the
caller only knows 'NOT SAVED'. It must be in the BBS log; the return value stays ''. A failing clean-up after a
successful write is logged too, the file name is still returned (BBS-13). """
import os
import tempfile
import unittest
from unittest import mock

from bbs import bbs_rx_error_store as store
from log_assert import assert_no_logs


class TestRxErrorStoreLog(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_write_error_is_logged(self):
        not_a_dir = os.path.join(self._tmp.name, 'file')
        with open(not_a_dir, 'w') as f:
            f.write('x')
        with self.assertLogs('BBS', level='ERROR') as cm:
            self.assertEqual(store.save_rx_error(b'body', 'BID123', 'MD1BBS', 'test', path=not_a_dir), '')
        self.assertTrue(any('BID123' in line and 'MD1BBS' in line for line in cm.output), cm.output)

    def test_prune_error_is_logged_and_name_returned(self):
        path = os.path.join(self._tmp.name, 'err')
        with mock.patch.object(store, '_prune', side_effect=OSError('locked')):
            with self.assertLogs('BBS', level='WARNING') as cm:
                file = store.save_rx_error(b'body', 'BID124', 'MD1BBS', 'test', path=path)
        self.assertTrue(file and os.path.isfile(file))
        self.assertTrue(any('clean-up' in line and 'locked' in line for line in cm.output), cm.output)

    def test_success_is_quiet(self):
        path = os.path.join(self._tmp.name, 'ok')
        with assert_no_logs(self, 'BBS', level='WARNING'):
            file = store.save_rx_error(b'body', 'BID125', 'MD1BBS', 'test', path=path)
        self.assertTrue(file and os.path.isfile(file))


if __name__ == '__main__':
    unittest.main()
