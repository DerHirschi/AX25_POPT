import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import errno
import logging
import unittest

from fnc import str_fnc
from ax25.ax25_ports import ax25Port_KISS
from log_capture import LogCapture


class TestTranslationWarnedOnce(unittest.TestCase):
    def setUp(self):
        str_fnc._STR_WARNED.clear()

    def test_missing_key_once(self):
        with LogCapture() as cap:
            for _ in range(50):
                self.assertEqual(str_fnc.get_strTab('__no_such_key_for_test__'), '__no_such_key_for_test__')
        warn = cap.messages(logging.WARNING)
        self.assertEqual(len(warn), 1)
        self.assertIn('__no_such_key_for_test__', warn[0])

    def test_no_warning_flag(self):
        with LogCapture() as cap:
            str_fnc.get_strTab('__no_such_key_for_test__', warning=False)
        self.assertEqual(cap.records, [])


class TestCloseErrors(unittest.TestCase):
    def test_ebadf_is_debug(self):
        with LogCapture() as cap:
            ax25Port_KISS._log_close_error(2, OSError(errno.EBADF, 'Bad file descriptor'))
        self.assertEqual([r.levelno for r in cap.records], [logging.DEBUG])

    def test_other_error_one_warning(self):
        with LogCapture() as cap:
            ax25Port_KISS._log_close_error(2, RuntimeError('boom'))
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)
        self.assertIn('Port 2', cap.messages(logging.WARNING)[0])


if __name__ == '__main__':
    unittest.main()
