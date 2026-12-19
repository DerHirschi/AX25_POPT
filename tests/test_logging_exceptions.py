import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from types import SimpleNamespace

from ax25.ax25Error import AX25EncodingERROR, AX25DecodingERROR, AX25DeviceERROR, AX25DeviceFAIL, \
    AX25ConnectionERROR, log_device_fail
from bbs.bbs_Error import bbsInitError
from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError
from log_capture import LogCapture


class TestExceptionsDoNotLog(unittest.TestCase):
    """ Log guide: an exception writes nothing when it is created; the handler writes one line. """

    def _silent(self, factory):
        with LogCapture('PoPT') as cap, LogCapture('BBS') as bbs:
            exc = factory()
        self.assertEqual(cap.records + bbs.records, [], repr(exc))
        return exc

    def test_ax25_exceptions_are_silent(self):
        frame = SimpleNamespace(payload=b'hello')
        port = SimpleNamespace(port_id=3)
        enc = self._silent(lambda: AX25EncodingERROR(frame))
        self.assertIn("b'hello'", str(enc))
        self._silent(lambda: AX25DecodingERROR(frame))
        dev = self._silent(lambda: AX25DeviceERROR(OSError(9, 'Bad file descriptor'), port))
        self.assertEqual(str(dev), 'Port 3: device error: [Errno 9] Bad file descriptor')
        fail = self._silent(lambda: AX25DeviceFAIL(port))
        self.assertEqual(str(fail), 'Port 3: device init failed')
        self.assertEqual(str(self._silent(lambda: AX25DeviceFAIL())), 'device init failed')

    def test_connection_error_never_dumps_station_cfg(self):
        conn = SimpleNamespace(port_id=1, uid='A:B', get_stat_cfg={'stat_parm_sys_pw': 'secret'})
        exc = self._silent(lambda: AX25ConnectionERROR(conn))
        self.assertNotIn('secret', str(exc))
        self.assertIn('port 1', str(exc))

    def test_bbs_and_sql_exceptions_are_silent(self):
        self.assertEqual(str(self._silent(lambda: bbsInitError('UnicodeEncodeError'))), 'UnicodeEncodeError')
        self.assertEqual(str(self._silent(lambda: SQLConnectionError('no db'))), 'no db')
        self.assertEqual(str(self._silent(lambda: SQLSyntaxError('near x'))), 'near x')
        self.assertEqual(str(self._silent(lambda: SQLConnectionError())), '')

    def test_log_device_fail_one_line(self):
        with LogCapture('PoPT') as cap:
            log_device_fail(SimpleNamespace(port_id=2), 'no serial device')
        self.assertEqual(cap.messages(logging.ERROR), ['Port 2: device init failed: no serial device'])
        self.assertEqual(cap.records[0].module, 'test_logging_exceptions')


if __name__ == '__main__':
    unittest.main()
