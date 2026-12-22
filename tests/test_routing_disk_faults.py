"""
Disk faults in the routing modules (CORE>NETROM-12): debug_log.stop() never raises on a full disk, history does not
build a new data folder when the old one vanished while running.
"""
import logging
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from core.routing.history import RoutingHistory


class TestHistoryMissingDataFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_hist_')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_data_folder_gone_nothing_created(self):
        data = os.path.join(self.tmp, 'data')
        os.mkdir(data)
        hist = RoutingHistory(os.path.join(data, 'routing'))
        hist._flush({'a.jsonl': ['{}']})
        self.assertTrue(os.path.isfile(os.path.join(data, 'routing', 'a.jsonl')))
        shutil.rmtree(data)                                   # renamed / removed while running
        with self.assertLogs('PoPT', level='WARNING') as logs:
            hist._flush({'a.jsonl': ['{}']})
            hist._flush({'a.jsonl': ['{}']})
        self.assertFalse(os.path.exists(data), 'a half new data folder was built')
        self.assertEqual(len([r for r in logs.records if 'missing' in r.getMessage()]), 1)   # logged once
        self.assertEqual(hist.errors, 2)

    def test_routing_folder_itself_still_created(self):
        data = os.path.join(self.tmp, 'data')
        os.mkdir(data)
        hist = RoutingHistory(os.path.join(data, 'routing'))
        hist._flush({'b.jsonl': ['{}']})
        self.assertTrue(os.path.isdir(os.path.join(data, 'routing')))


class TestDebugLogStop(unittest.TestCase):
    def test_stop_on_full_disk_does_not_raise(self):
        from core.routing.debug_log import RoutingDebugLog
        tmp = tempfile.mkdtemp(prefix='popt_dlog_')
        dlog = RoutingDebugLog(path=os.path.join(tmp, 'routing.log'))
        try:
            dlog.start()
            self.assertTrue(dlog.active)
            listener, handler = dlog._listener, dlog._file
            real_stop, real_close = listener.stop, handler.close

            def stop_then_fail():
                real_stop()                                    # the thread ends, the last flush "fails"
                raise OSError(28, 'No space left on device')

            def close_then_fail():
                real_close()
                raise OSError(27, 'File too large')

            with patch.object(listener, 'stop', side_effect=stop_then_fail), \
                    patch.object(handler, 'close', side_effect=close_then_fail), \
                    self.assertLogs('PoPT', level='WARNING') as logs:
                dlog.stop()                                    # must not raise
            self.assertEqual(len(logs.records), 2)
            self.assertFalse(dlog.active)
            self.assertIsNone(dlog._listener)
            self.assertNotIn(dlog._queue_handler, dlog._root.handlers)
        finally:
            if dlog.active:
                dlog.stop()
            logging.getLogger('PoPT').removeHandler(dlog._mirror)    # assertLogs puts the old handlers back
            shutil.rmtree(tmp, ignore_errors=True)

if __name__ == '__main__':
    unittest.main()
