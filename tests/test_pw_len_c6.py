"""C6 (user 29.12., KOORDINATION>CORE-235): the PRP (console) password can only be set from 10 characters on -
rights_manager.set_prp_password, the console tool (--for prp) and the access wizard. The SYS/BayCom login password
keeps its 8 characters and is set when shorter than 16, with a warning (log, console, job result), never a block;
the warning never carries the password or its length.
Counter-check: PRP_PW_MIN_LEN back to 8 - test_prp_nine_refused is red. Calls invented."""
import unittest
from types import SimpleNamespace
from unittest import mock

from prp import prp_password
from prp.prp_password import BAYCOM_SECRET_WARN_LEN, sys_password_warning
from test_prp_password import _manager


class Prp(unittest.TestCase):
    def test_prp_nine_refused(self):
        rights, _db = _manager()
        self.assertIn('10', rights.set_prp_password('MD1ABC', 'a1b2c3d4e'))
        self.assertEqual(rights.set_prp_password('MD1ABC', 'a1b2c3d4e5'), '')

    def test_console_check(self):
        from core import console_access as ca
        self.assertEqual(ca.PRP_MIN_LEN, prp_password.PRP_PW_MIN_LEN)
        self.assertIn('10', ca.check_password(ca.TARGET_PRP, 'x' * 9))

    def test_wizard(self):
        from core.wizard.access_wizard import NEW, check_prp
        self.assertTrue(check_prp({'prp': NEW, 'prp_pw': 'x' * 9, 'prp_pw2': 'x' * 9}))
        self.assertEqual(check_prp({'prp': NEW, 'prp_pw': 'x' * 10, 'prp_pw2': 'x' * 10}), [])


class SysBayCom(unittest.TestCase):
    def test_eight_still_set_with_a_warning(self):
        from UserDB import rights_manager as rm
        rights, _db = _manager()
        with self.assertLogs(rm.logger, 'WARNING') as cm:
            self.assertEqual(rights.set_sys_login_password('MD2ABC', 'Kurz-123'), '')
        self.assertNotIn('Kurz-123', '\n'.join(cm.output))
        self.assertIn('8', rights.set_sys_login_password('MD2ABC', 'kurz'))        # under 8: refused as before

    def test_warning_text(self):
        self.assertTrue(sys_password_warning('x' * (BAYCOM_SECRET_WARN_LEN - 1)))
        self.assertEqual(sys_password_warning('x' * BAYCOM_SECRET_WARN_LEN), '')
        self.assertEqual(sys_password_warning(''), '')
        self.assertNotIn('xxxx', sys_password_warning('xxxxxxxxx'))

    def test_command_result(self):
        from UserDB import userdb_ui_port as up
        rights = mock.Mock()
        rights.set_sys_login_password.return_value = ''
        with mock.patch.object(up, '_rights_manager', return_value=rights):
            short = up._sys_password_set.__wrapped__ if hasattr(up._sys_password_set, '__wrapped__') \
                else up._sys_password_set
            self.assertTrue(short(SimpleNamespace(), 'MD2ABC', 'Kurz-123')['warning'])
            self.assertEqual(short(SimpleNamespace(), 'MD2ABC', 'Lang-genug-1234567')['warning'], '')

    def test_console_shows_it(self):
        from core import console_access as ca
        lines = []
        with mock.patch.object(ca, 'set_password', return_value=''), \
                mock.patch.object(ca, 'read_password', return_value='Kurz-123'):
            self.assertEqual(ca.run_set_password('MD2ABC', ca.TARGET_SYS, out=lines.append), ca.EXIT_OK)
        self.assertTrue(any(line.startswith('Warning: BayCom') for line in lines), lines)


if __name__ == '__main__':
    unittest.main()
