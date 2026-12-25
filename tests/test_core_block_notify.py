""" KOORDINATION>CORE-105: a call newly on the rights block list ends its mail sessions at once (notify_blocked) """
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from core import block_notify
from UserDB import mail_access
from log_assert import assert_no_logs


class TestBlockNotify(unittest.TestCase):
    def setUp(self):
        before = POPT_CFG.global_rights
        self.addCleanup(POPT_CFG.set_global_rights, before)
        POPT_CFG.set_global_rights(dict(before, block_list=['MD5OLD']))
        self.told = []
        mail_access.on_revoked(self.told.append)
        self.addCleanup(mail_access.remove_revoked, self.told.append)
        self.addCleanup(block_notify.attach(POPT_CFG))

    def _set(self, calls):
        POPT_CFG.set_global_rights(dict(POPT_CFG.global_rights, block_list=list(calls)))

    def test_new_entry_told_old_not(self):
        self._set(['MD5OLD', 'MD6NEW'])
        self.assertEqual(self.told, ['MD6NEW'])

    def test_ssid_tells_its_base_call(self):
        self._set(['MD5OLD', 'MD7ABC-3'])
        self.assertEqual(self.told, ['MD7ABC'])

    def test_removed_and_unchanged_tell_nothing(self):
        self._set(['MD5OLD'])
        self._set([])
        self.assertEqual(self.told, [])
        self._set(['MD5OLD'])                   # back on the list after it was taken off: blocked again
        self.assertEqual(self.told, ['MD5OLD'])

    def test_through_the_facade_area(self):
        version, value = POPT_CFG.get_area('glb_rights')
        POPT_CFG.set_area('glb_rights', dict(value, block_list=['MD5OLD', 'MD8ABC']), version)
        self.assertEqual(self.told, ['MD8ABC'])

    def test_other_areas_ignored(self):
        before = POPT_CFG.get_block_list()
        self.addCleanup(POPT_CFG.set_block_list, before)
        with mock.patch.object(block_notify, '_listed', side_effect=AssertionError('read')):
            POPT_CFG.set_block_list({1: {'MD6NEW': 1}})     # the port block list: connects, not the mail login
        self.assertEqual(self.told, [])

    def test_failing_notify_logged_block_stands(self):
        with mock.patch('UserDB.mail_access.notify_blocked', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'WARNING'):
            self._set(['MD5OLD', 'MD9ABC'])
        self.assertIn('MD9ABC', POPT_CFG.global_rights['block_list'])

    def test_detach(self):
        detach = block_notify.attach(POPT_CFG)
        detach()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            detach()


class TestCoreAttaches(unittest.TestCase):
    def test_core_start_and_close(self):
        import inspect
        from core import popt_core
        src = inspect.getsource(popt_core.PoPTCore)
        self.assertIn('block_notify.attach(POPT_CFG)', src)
        self.assertIn("step('block list listener', self._block_notify_detach)", src)


if __name__ == '__main__':
    unittest.main()
