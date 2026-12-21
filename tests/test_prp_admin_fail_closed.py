"""
B-0318 on the PRP admin (SECURITY>PRP-13 points 2 and 3): errors stay visible in the log, throttled.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.log_helpers import Throttle
from cfg.logger_config import PRP_ADMIN_LOG
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_sig import remote_supports_sig


class TestFailClosedLogs(unittest.TestCase):
    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        p.start()
        self.addCleanup(p.stop)

    def test_unreadable_version_logs_once(self):
        """ (2) a version that cannot be compared: no signature required, but one WARNING """
        ident = SimpleNamespace(software='PoPT', version='x.y')
        with self.assertLogs(PRP_ADMIN_LOG, level='WARNING') as logs:
            self.assertFalse(remote_supports_sig(ident))
            self.assertFalse(remote_supports_sig(ident))
        self.assertEqual(len([line for line in logs.output if 'version not readable' in line]), 1)

    def test_failed_denied_report_logs_and_refusal_stays(self):
        """ (3) report_conn raises: _report_denied does not raise and logs one WARNING """
        handler = SimpleNamespace(_prp_root=SimpleNamespace(connection=None))
        with mock.patch('core.security.report_conn', side_effect=RuntimeError('db gone')), \
                self.assertLogs(PRP_ADMIN_LOG, level='WARNING') as logs:
            prpAdmin_handler.PRPAdminHandler._report_denied(handler, 1)
            prpAdmin_handler.PRPAdminHandler._report_denied(handler, 1)
        lines = [line for line in logs.output if 'cmd_denied failed' in line]
        self.assertEqual(len(lines), 1)
        self.assertNotIn('db gone', lines[0])


if __name__ == '__main__':
    unittest.main()
