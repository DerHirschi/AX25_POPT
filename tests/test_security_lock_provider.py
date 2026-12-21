"""
R28: login locks of other areas (the BBS call lock, 'bbs_call') show beside the login waits of the
LoginGuard and are lifted by admin.login_unlock (DEV-BBS/berichte/SKIZZE_CALL_SPERRE_GUI.md, variant A).
Fail closed (B-0318): a failing provider costs only its rows, a failing unlock is no unlock.
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import shutil
import tempfile
import unittest

from core.security import install, uninstall
from core.security.admin import SecurityAdmin
from core.security.api import NullSecurity, SecurityAPI
from tests.test_security_core import Clock, make_engine

CALL = 'MD2BBS'


class FakeBBSLock:
    """ Same contract as bbs_user_login.locked_calls / unlock """
    def __init__(self):
        self.locked = {CALL: (5, 1800.0)}

    def rows(self):
        return [{'call': call, 'fails': fails, 'left': left} for call, (fails, left) in self.locked.items()]

    def unlock(self, call):
        return self.locked.pop(call, None) is not None


def boom(*_args):
    raise RuntimeError('provider broken')


class TestLockProvider(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock()
        self.eng = make_engine(self.clock, self.dir)
        self.api = SecurityAPI(self.eng, SecurityAdmin(self.eng))
        install(self.api)
        self.bbs = FakeBBSLock()

    def tearDown(self):
        uninstall()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def _waits(self):
        self.eng.publish_snapshot()
        return self.api.snapshot()['login_waits']

    def test_rows_show_beside_the_login_guard(self):
        for _ in range(6):
            self.api.report('prp', '', 'login_fail', call='MD3PRP')
        self.api.register_lock_provider('bbs_call', self.bbs.rows, self.bbs.unlock)
        waits = self._waits()
        self.assertEqual({(w['service'], w['call']) for w in waits}, {('prp', 'MD3PRP'), ('bbs_call', CALL)})
        self.assertEqual(waits[0]['call'], CALL)                       # longest wait first
        self.assertEqual(waits[0]['fails'], 5)

    def test_unlock_goes_to_the_provider_and_is_audited(self):
        self.api.register_lock_provider('bbs_call', self.bbs.rows, self.bbs.unlock)
        self.assertTrue(self.api.admin.login_unlock('bbs_call', CALL, source='GUI'))
        self.assertNotIn(CALL, self.bbs.locked)
        self.assertEqual(self.eng._audit[-1]['action'], 'login_unlock')
        self.assertFalse(self.api.admin.login_unlock('bbs_call', CALL, source='GUI'))   # nothing left
        self.assertEqual(self._waits(), [])

    def test_bbs_unlock_does_not_lift_the_login_guard(self):
        for _ in range(6):
            self.api.report('bbs_login', '', 'login_fail', call=CALL)
        self.api.register_lock_provider('bbs_call', self.bbs.rows, self.bbs.unlock)
        self.assertTrue(self.api.admin.login_unlock('bbs_call', CALL))
        self.assertGreater(self.api.login_wait('bbs_login', CALL), 0)    # two services, two rows

    def test_failing_rows_cost_only_their_rows(self):
        for _ in range(6):
            self.api.report('prp', '', 'login_fail', call='MD3PRP')
        self.api.register_lock_provider('bbs_call', boom, self.bbs.unlock)
        errors = self.eng.errors
        with self.assertLogs('PoPT', level='ERROR'):
            waits = self._waits()
        self.assertEqual([w['call'] for w in waits], ['MD3PRP'])
        self.assertGreater(self.eng.errors, errors)

    def test_failing_unlock_is_no_unlock(self):
        self.api.register_lock_provider('bbs_call', self.bbs.rows, boom)
        audit = len(self.eng._audit)
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertFalse(self.api.admin.login_unlock('bbs_call', CALL))
        self.assertEqual(len(self.eng._audit), audit)                     # no audit of a lift that did not happen

    def test_unlock_answer_must_be_true(self):
        self.api.register_lock_provider('bbs_call', self.bbs.rows, lambda _call: 'yes')
        self.assertFalse(self.api.admin.login_unlock('bbs_call', CALL))

    def test_unregister_and_bad_arguments(self):
        with self.assertRaises(TypeError):
            self.api.register_lock_provider('bbs_call', self.bbs.rows, None)
        self.api.register_lock_provider('bbs_call', self.bbs.rows, self.bbs.unlock)
        self.api.unregister_lock_provider('bbs_call')
        self.assertEqual(self._waits(), [])
        self.assertFalse(self.api.admin.login_unlock('bbs_call', CALL))  # unknown service: LoginGuard, nothing

    def test_null_security_is_a_no_op(self):
        null = NullSecurity()
        self.assertIsNone(null.register_lock_provider('bbs_call', self.bbs.rows, self.bbs.unlock))
        self.assertIsNone(null.unregister_lock_provider('bbs_call'))

    def test_gui_label(self):
        from gui.security import model
        self.assertEqual(model.service_label('bbs_call', s=lambda key: key), 'sec_svc_bbs_call')


if __name__ == '__main__':
    unittest.main()
