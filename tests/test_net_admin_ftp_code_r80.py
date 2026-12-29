"""
R80 (SECURITY>KOORDINATION-781, KOORDINATION>CORE-209): the FTP code from afar for an admin. ftp_code_state is no
longer core-only and needs no step-up (no secret); ftp_code_make and ftp_code_delete need the step-up like the
passwords ('switch', with gui.step_up on) - make shows its secret only through the reveal gate (secret_result,
DEV-FileTransfer's facade). ft.paths (four folder names) leaves REMOTE_SYSTEM (SECURITY-783).
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  import order of PoPT
from core.ui_port import net_admin

NAMES = ('userdb.ftp_code_make', 'userdb.ftp_code_delete', 'userdb.ftp_code_state')


class FtpCodeTables(unittest.TestCase):
    def test_not_core_only(self):
        for name in NAMES:
            self.assertNotIn(name, net_admin.CORE_ONLY, name)

    def test_step_up(self):
        need = {n: net_admin.step_up_need(SimpleNamespace(name=n), {}) for n in NAMES}
        self.assertEqual(need, {'userdb.ftp_code_make': 'switch', 'userdb.ftp_code_delete': 'switch',
                                'userdb.ftp_code_state': ''})

    def test_never_always_and_not_remote_system(self):
        for name in NAMES:
            self.assertNotIn(name, net_admin.STEP_UP_ALWAYS)
            self.assertNotIn(name, net_admin.REMOTE_SYSTEM)


class FtPaths(unittest.TestCase):
    """ SECURITY>KOORDINATION-783: ft.paths for a remote admin without switch and step-up; ft.send stays """

    def test_tables(self):
        self.assertNotIn('ft.paths', net_admin.REMOTE_SYSTEM)
        self.assertIn('ft.send', net_admin.REMOTE_SYSTEM)
        self.assertIn('ft.paths', net_admin.SAFE_REMOTE)
        self.assertEqual(net_admin.step_up_need(SimpleNamespace(name='ft.paths'), {}), '')


class PipeReads(unittest.TestCase):
    """ KOORDINATION>CORE-208, SECURITY>CORE-160: pipe.of free for a remote admin; pipe.cfgs (command lines) and
    starting stay REMOTE_SYSTEM """

    def test_tables(self):
        self.assertNotIn('pipe.of', net_admin.REMOTE_SYSTEM)
        self.assertIn('pipe.of', net_admin.SAFE_REMOTE)
        self.assertEqual(net_admin.step_up_need(SimpleNamespace(name='pipe.of'), {}), '')
        self.assertNotIn('pipe.cfgs', net_admin.SAFE_REMOTE)
        for name in ('pipe.cfgs', 'pipe.attach', 'pipe.detach', 'pipe.remove', 'pipe.save'):
            self.assertIn(name, net_admin.REMOTE_SYSTEM)


if __name__ == '__main__':
    unittest.main()
