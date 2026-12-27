"""
SECURITY>PRP-66 TEIL 2: prp_cfg.admin_run_cmd* from a remote GUI admin (cfg.set / set_many). Opening RUN_COMMAND
(switch on, new whitelist entry, other admin_run_cmd* changes) needs gui.remote_system, with the notice
remote_run_cmd; switching off and removing entries are always allowed.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from cfg.default_config import getNew_PRP_cfg
from core.ui_port import net_admin as na


class RunCmdRuleTest(unittest.TestCase):
    def setUp(self):
        self.old = dict(getNew_PRP_cfg(), admin_run_cmd=False, admin_run_cmd_whitelist=['uptime', 'df'])

    def _rules(self, new, remote_system):
        with mock.patch.object(na, '_stored', return_value=self.old), \
                mock.patch.object(na, 'remote_system_on', return_value=remote_system):
            one = na.ARG_RULES['cfg.set']({'area': 'prp_cfg', 'value': new}, None)
            many = na.ARG_RULES['cfg.set_many']({'items': [{'area': 'prp_cfg', 'value': new}]}, None)
        return one, many

    def test_opening_needs_remote_system(self):
        for change in ({'admin_run_cmd': True}, {'admin_run_cmd': 'yes'},
                       {'admin_run_cmd_whitelist': ['uptime', 'df', 'sh']},
                       {'admin_run_cmd_whitelist': ['*']}, {'admin_run_cmd_whitelist': 'sh'},
                       {'admin_run_cmd_timeout': 99}):
            new = dict(self.old, **change)
            self.assertEqual(self._rules(new, False), (na.REMOTE_SYSTEM_TEXT, na.REMOTE_SYSTEM_TEXT), change)
            self.assertEqual(na.run_cmd_widened(self.old, new), True, change)

    def test_closing_always_allowed(self):
        self.old['admin_run_cmd'] = True
        for change in ({'admin_run_cmd': False}, {'admin_run_cmd_whitelist': ['uptime']},
                       {'admin_run_cmd_whitelist': []}, {'admin_run_cmd_whitelist': ['df', 'uptime']}, {}):
            new = dict(self.old, **change)
            self.assertEqual(self._rules(new, False), ('', ''), change)

    def test_refusal_lets_it_through_with_the_switch(self):
        entry = SimpleNamespace(name='cfg.set', local_only=True)
        new = dict(self.old, admin_run_cmd=True)
        with mock.patch.object(na, '_stored', return_value=self.old):
            with mock.patch.object(na, 'remote_system_on', return_value=False):
                self.assertEqual(na.refusal(entry, 'net', 'admin', {'area': 'prp_cfg', 'value': new}),
                                 na.REMOTE_SYSTEM_TEXT)
            with mock.patch.object(na, 'remote_system_on', return_value=True):
                self.assertEqual(na.refusal(entry, 'net', 'admin', {'area': 'prp_cfg', 'value': new}), '')

    def test_notice_when_opened(self):
        entry = SimpleNamespace(name='cfg.set')
        rec = SimpleNamespace(account='MD1ABC')
        with mock.patch.object(na, '_stored', return_value=self.old):
            kind, text = na.plan_notice(entry, {'area': 'prp_cfg', 'value': dict(self.old, admin_run_cmd=True)}, rec)
            self.assertEqual(kind, 'remote_run_cmd')
            self.assertIn('MD1ABC', text)
            self.assertIsNone(na.plan_notice(entry, {'area': 'prp_cfg', 'value': dict(self.old)}, rec))


if __name__ == '__main__':
    unittest.main()
