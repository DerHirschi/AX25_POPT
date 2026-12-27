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
