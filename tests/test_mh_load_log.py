"""MH file load (ax25MHList._load_mh_file): a missing file on the first start is INFO, a broken one WARNING."""
import os
import tempfile
import unittest
from unittest.mock import patch

from ax25.ax25_util import ax25MHList
from ax25.ax25_util.ax25MHList import MHList

from log_assert import assert_no_logs


class TestMHLoadLog(unittest.TestCase):

    def _load(self, path):
        mh = MHList.__new__(MHList)
        mh._MH_db = {}
        with patch.object(ax25MHList, 'CFG_mh_data_file', path):
            mh._load_mh_file()
        return mh

    def test_missing_file_is_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'mh.popt')
            with assert_no_logs(self, 'PoPT', 'WARNING'):
                with self.assertLogs('PoPT', 'INFO') as cm:
                    mh = self._load(path)
            self.assertTrue(any('no MH file yet' in m for m in cm.output))
            self.assertEqual(mh._MH_db, {})

    def test_empty_file_is_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'mh.popt')
            open(path, 'wb').close()
            with self.assertLogs('PoPT', 'WARNING') as cm:
                self._load(path)
            self.assertTrue(any('empty or cut off' in m for m in cm.output))


if __name__ == '__main__':
    unittest.main()
