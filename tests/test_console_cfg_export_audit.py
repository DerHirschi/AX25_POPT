import cli  # noqa: F401  (import order: avoids circular imports)
"""
R55 (KOORDINATION>CONFIG-75 3, SECURITY-264 S1): a console export with secrets (PoPT.py --export-cfg ... --with-secrets)
writes an audit line, as the facade's cfg.export does - the sections and the flag, never the path or a value. The audit
never stops the export. Own temporary working directory and Main_CFG (tests/cfg_tmpdir.py); calls MD<n>xxx.
"""
import os
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from log_assert import assert_no_logs

from cfg.popt_config import Main_CFG
from core import console_cfg as C


class ConsoleExportAudit(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.file = os.path.join(os.getcwd(), 'export.json')
        self.out = []

    def export(self, **kw):
        return C.export_cfg(self.cfg, self.file, sections='stations,aprs', out=self.out.append, **kw)

    def test_with_secrets_is_audited(self):
        with mock.patch('core.security.audit_file.audit_offline', return_value=True) as audit, \
                mock.patch.object(C, '_console_user', return_value='sysop'):
            self.assertEqual(self.export(with_secrets=True), C.EXIT_OK)
        audit.assert_called_once()
        args, kw = audit.call_args
        self.assertEqual(args, ('console', 'cfg_export'))
        self.assertEqual((kw['call'], kw['by'], kw['sections'], kw['with_secrets']),
                         ('sysop', 'console', 'stations,aprs', True))
        self.assertNotIn(self.file, repr(audit.call_args))          # never the path
        self.assertTrue(os.path.isfile(self.file))

    def test_without_secrets_no_audit(self):
        """ counter-check: a normal export is not audited """
        with mock.patch('core.security.audit_file.audit_offline', return_value=True) as audit:
            with assert_no_logs(self, 'PoPT', 'ERROR'):
                self.assertEqual(self.export(), C.EXIT_OK)
        audit.assert_not_called()

    def test_audit_failure_never_stops_the_export(self):
        with mock.patch('core.security.audit_file.audit_offline', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertEqual(self.export(with_secrets=True), C.EXIT_OK)
        self.assertTrue(any('not in the audit archive' in line for line in logs.output))
        self.assertTrue(os.path.isfile(self.file))


if __name__ == '__main__':
    unittest.main()
