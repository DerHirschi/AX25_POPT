"""
PRIO 106 step 3b: remote GPIO in the running PoPT (prp/prp_gpio/wiring.py, PRP_GPIO.md sections 5/6): the switch
(off, exactly True, local only), registration at the hub, rights through is_cli_right with the login, the audit
fail closed. Each with its counter-check.
"""
import types
import unittest
from unittest import mock

from cfg.cfg_transfer import IMPORT_NEVER_SWITCHED_ON
from cfg.default_config import getNew_PRP_cfg
from prp.prp_admin.prp_admin_modules.cfg_rules_const import protected_cfg_reason
from prp.prp_gpio import proto as P
from prp.prp_gpio import wiring


class SwitchTest(unittest.TestCase):
    def _cfg(self, value):
        return mock.patch('cfg.popt_config.POPT_CFG', types.SimpleNamespace(prp_cfg=value))

    def test_off_from_the_factory(self):
        self.assertIs(getNew_PRP_cfg()['ui_gpio_enabled'], False)

    def test_only_exactly_true(self):
        for value, on in (({'ui_gpio_enabled': True}, True), ({'ui_gpio_enabled': 1}, False),
                          ({'ui_gpio_enabled': 'true'}, False), ({}, False), (None, False)):
            with self.subTest(value=value), self._cfg(value), mock.patch.object(wiring, 'UI_AVAILABLE', True):
                self.assertIs(wiring.gpio_enabled(), on)

    def test_off_while_prp_ui_is_not_available(self):
        """ the R43 switch of PRP over UI (ui_const.UI_AVAILABLE) holds the service off too """
        with self._cfg({'ui_gpio_enabled': True}), mock.patch.object(wiring, 'UI_AVAILABLE', False):
            self.assertFalse(wiring.gpio_enabled())

    def test_unreadable_is_off(self):
        with mock.patch('cfg.popt_config.POPT_CFG', new_callable=mock.PropertyMock) as cfg:
            type(cfg).prp_cfg = mock.PropertyMock(side_effect=OSError('cfg'))
            self.assertFalse(wiring.gpio_enabled())

    def test_local_only(self):
        self.assertIsNotNone(protected_cfg_reason('prp_cfg.ui_gpio_enabled'))     # remote SET_CONFIG
        self.assertIn(('ui_gpio_enabled',), IMPORT_NEVER_SWITCHED_ON['prp_cfg'])  # a file never switches it on


class RegisterTest(unittest.TestCase):
    def test_registered_with_digi_limit_and_switch(self):
        hub = mock.Mock()
        core = mock.Mock()
        wiring.register(hub, core)
        args, kw = hub.register_service.call_args
        self.assertEqual(args[:2], (P.SERVICE_ID, P.SERVICE_NAME))
        self.assertEqual(kw['max_digis'], 2)
        self.assertIs(kw['enabled'], wiring.gpio_enabled)

    def test_register_error_logged_not_raised(self):
        hub = mock.Mock()
        hub.register_service.side_effect = ValueError('id')
        with self.assertLogs(level='WARNING'):
            wiring.register(hub, mock.Mock())

    def test_same_service_per_core(self):
        core = mock.Mock()
        self.assertIs(wiring.get_service(core), wiring.get_service(core))
        self.assertIsNot(wiring.get_service(core), wiring.get_service(mock.Mock()))


class RightsTest(unittest.TestCase):
    def test_is_cli_right_with_login(self):
        core = mock.Mock()
        with mock.patch('UserDB.rights_manager.PRPRightsManager') as man:
            man.return_value.is_cli_right.return_value = True
            self.assertTrue(wiring.make_has_right(core)('MD1OPR-2', 'gpio_set'))
            man.return_value.is_cli_right.assert_called_with('MD1OPR-2', 'gpio_set', True)
            man.return_value.is_cli_right.return_value = 1                  # only exactly True
            self.assertFalse(wiring.make_has_right(core)('MD1OPR-2', 'gpio_set'))

    def test_remote_lock_refuses_first(self):
        """ SECURITY>KOORDINATION-540 SOLL 2: with the remote lock set no right counts, the rights are not even
        asked; the refusal is logged through remote_lock.refused """
        core = mock.Mock()
        with mock.patch('UserDB.rights_manager.PRPRightsManager') as man, \
                mock.patch.object(wiring, 'is_remote_locked', return_value=True), \
                mock.patch.object(wiring, 'remote_lock_refused') as said:
            man.return_value.is_cli_right.return_value = True
            for name in ('gpio_read', 'gpio_set'):
                self.assertIs(wiring.make_has_right(core)('MD1OPR-2', name), False)
            man.return_value.is_cli_right.assert_not_called()
            said.assert_called_with('PRP GPIO gpio_set', 'MD1OPR-2')
        with mock.patch('UserDB.rights_manager.PRPRightsManager') as man, \
                mock.patch.object(wiring, 'is_remote_locked', return_value=False):
            man.return_value.is_cli_right.return_value = True
            self.assertTrue(wiring.make_has_right(core)('MD1OPR-2', 'gpio_read'))

    def test_remote_lock_through_the_service(self):
        """ the same with the real lock file: a set lock answers NO_RIGHT to READ and SET at the Pi """
        import os
        import shutil
        import tempfile
        from core.security import remote_lock
        from prp.prp_gpio.server import GpioService
        from prp_gpio_fake import FakeAudit, FakeGpio
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        old_path = remote_lock._path
        remote_lock.set_path(os.path.join(folder, 'security', remote_lock.FILE_NAME))
        self.addCleanup(remote_lock.set_path, old_path)
        with mock.patch('core.security.get_security', return_value=mock.Mock()):
            self.assertTrue(remote_lock.set_remote_locked(True, by='test'))
        self.assertTrue(remote_lock.is_remote_locked())
        gpio = FakeGpio()
        with mock.patch('UserDB.rights_manager.PRPRightsManager') as man, \
                mock.patch.object(wiring, 'remote_lock_refused'):
            man.return_value.is_cli_right.return_value = True
            svc = GpioService(lambda: gpio, wiring.make_has_right(mock.Mock()), FakeAudit())
            for request, refused in ((P.req_read(0), P.ST_NO_READ_RIGHT), (P.req_set([(17, 1, 60)]), None)):
                answer = P.decode_answer(svc.handle('MD1OPR-2', request, {'digis': 0}),
                                         P.decode_request(request)[0], n_set=1)
                self.assertIn(answer.status, (refused,) if refused else (P.ST_NO_READ_RIGHT, P.ST_NO_SET_RIGHT))
        self.assertEqual(gpio.writes, [])

    def test_unknown_right_refused_today(self):
        """ until DEV-Rechte adds gpio_read/gpio_set to FUNCTION_RIGHTS nobody has them (fail closed) """
        from UserDB.rights_manager import PRPRightsManager
        rights = PRPRightsManager(types.SimpleNamespace(userDB=mock.Mock()))
        with mock.patch.object(PRPRightsManager, '_known_cli_right', return_value=False):
            self.assertFalse(rights.is_cli_right('MD1OPR', 'gpio_read', True))


class AuditTest(unittest.TestCase):
    def _sec(self, active=True, healthy=True, errors=0, write_fails=False):
        sec = mock.Mock(active=active)
        sec.audit_healthy.return_value = healthy
        sec._engine = types.SimpleNamespace(errors=errors)

        def audit(*a, **k):
            if write_fails:
                sec._engine.errors += 1
        sec.audit.side_effect = audit
        return sec

    def test_written(self):
        sec = self._sec()
        audit = wiring._Audit(lambda: sec)
        self.assertTrue(audit.healthy())
        self.assertTrue(audit('gpio_remote', 'MD1OPR-2', pin=17, level=None))
        args, kw = sec.audit.call_args
        self.assertEqual(args, ('prp', 'gpio_remote'))
        self.assertEqual((kw['call'], kw['by'], kw['pin'], kw['level']), ('MD1OPR', 'prp-ui:MD1OPR-2', 17, ''))

    def test_not_healthy_or_failed(self):
        for sec in (self._sec(active=False), self._sec(healthy=False), self._sec(healthy=1),
                    self._sec(errors=None), self._sec(write_fails=True)):
            with self.subTest(sec=sec):
                self.assertFalse(wiring._Audit(lambda s=sec: s)('gpio_remote', 'MD1OPR', pin=1))
        self.assertFalse(wiring._Audit(lambda: self._sec(healthy=False)).healthy())
        no_check = mock.Mock(spec=['active', 'audit'], active=True)
        self.assertFalse(wiring._Audit(lambda: no_check).healthy())


if __name__ == '__main__':
    unittest.main()
