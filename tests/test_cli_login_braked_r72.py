import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R72 (SECURITY>FILETRANSFER-25 KANN 1, KOORDINATION): BaycomLoginServer.login_braked(call), the public query of the
SYS login brake (HAERTE R40 MUSS-1) for FS PRIVAT/ and FS PACSAT. True while the brake is on (base call, any SSID),
False otherwise, None when it cannot be told (fail closed for the caller); never raises, changes nothing.
Calls invented (MD<n>xxx).
"""
import unittest
from unittest import mock

from cli.cli_main import BaycomLoginServer as B


class TestLoginBraked(unittest.TestCase):
    def setUp(self):
        with B._FAIL_SERIES_LOCK:
            self.saved = dict(B._FAIL_SERIES)
            B._FAIL_SERIES.clear()
        self.addCleanup(self.restore)

    def restore(self):
        with B._FAIL_SERIES_LOCK:
            B._FAIL_SERIES.clear()
            B._FAIL_SERIES.update(self.saved)

    def test_no_brake(self):
        self.assertIs(B.login_braked('MD1ABC'), False)
        for _ in range(B.SYS_BRAKE_FREE - 1):
            B._series_fail('MD1ABC', True)
        self.assertIs(B.login_braked('MD1ABC'), False)

    def test_brake_on_for_every_ssid_and_ends(self):
        clock = [1000.0]
        with mock.patch.object(B, '_clock', lambda: clock[0]):
            for _ in range(B.SYS_BRAKE_FREE):
                B._series_fail('MD1ABC-3', True)
            self.assertIs(B.login_braked('MD1ABC'), True)
            self.assertIs(B.login_braked('md1abc-7'), True)
            self.assertIs(B.login_braked('MD2XYZ'), False)
            clock[0] += B.SYS_BRAKE_BASE_S + 1
            self.assertIs(B.login_braked('MD1ABC'), False)

    def test_query_changes_nothing(self):
        before = dict(B._FAIL_SERIES)
        B.login_braked('MD1ABC')
        self.assertEqual(dict(B._FAIL_SERIES), before)

    def test_error_is_unknown(self):
        with mock.patch.object(B, '_braked', side_effect=RuntimeError('x')), self.assertLogs('PoPT', 'WARNING'):
            self.assertIsNone(B.login_braked('MD1ABC'))


if __name__ == '__main__':
    unittest.main()
