""" gui/schema/sources._safe: a failing source gives None ("no data") so the window never breaks, but the
reason was swallowed. It must be logged (throttled per source and error type). """
import unittest
from unittest import mock

from cfg.log_helpers import Throttle
from gui.schema import sources
from log_assert import assert_no_logs


def broken_source():
    return {}['missing']


class TestSchemaSourceErrorLog(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_failing_source_is_logged_and_gives_none(self):
        with self.assertLogs('PoPT', level='WARNING') as cm:
            self.assertIsNone(sources._safe(broken_source))
        self.assertTrue(any('broken_source' in line and 'KeyError' in line for line in cm.output), cm.output)

    def test_repeat_is_throttled(self):
        with self.assertLogs('PoPT', level='WARNING') as cm:
            for _ in range(5):
                sources._safe(broken_source)
        self.assertEqual(len([line for line in cm.output if 'broken_source' in line]), 1, cm.output)

    def test_working_source_is_quiet(self):
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertEqual(sources._safe(lambda a: a + 1, 1), 2)


if __name__ == '__main__':
    unittest.main()
