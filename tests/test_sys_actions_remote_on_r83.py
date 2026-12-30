"""
R83 (KOORDINATION point 7, DEV-Web review W2-1): web.sys.sys_actions switched on from the network stays allowed
(the existing step-up; user line: the remote admin may do everything a local one may, warning and audit instead
of locks), but the core says what it means: the notice names the System-Web actions, a log warning and an audit
line of its own ('web', 'sys_actions_on', by=account). Switching it off, or another listener key: no such line.
Harness of tests/test_cfg_patch_web_core158.py. Calls and addresses: MD<n>xxx, RFC 5737.
"""
import copy
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from cfg.logger_config import logger
from core.ui_port import net_admin
from test_cfg_patch_web_core158 import WEB, DB, _Cfg
from test_ui_port_net_admin_r69 import Base


class SysActionsOn(Base):
    def setUp(self):
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)
        super().setUp()
        web = copy.deepcopy(WEB)
        self.cfg = _Cfg({'web': web, 'db_cfg': DB})
        p = mock.patch('core.ui_port.cfg_port._cfg', lambda: self.cfg)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(self.cfg.areas.get(area, [0, {}])[1]))
        p.start()
        self.addCleanup(p.stop)
        self.core.ui_tasker_thread = threading.current_thread()

    def patch(self, changes):
        self.step_up(False)
        self.adm.query('cfg.get', area='web')          # SECURITY-769: read before write
        self.adm.call('cfg.patch', area='web', changes=changes, base_version=self.cfg.areas['web'][0])
        self.run_jobs()

    def own_audits(self):
        return [c for c in self.sec.audit.call_args_list if c.args[:2] == ('web', 'sys_actions_on')]

    def test_on_from_the_net_warns_and_audits(self):
        with self.assertLogs(logger, 'WARNING') as logs:
            self.patch({'sys.sys_actions': True})
        self.assertIs(self.cfg.areas['web'][1]['sys']['sys_actions'], True)       # allowed, as before
        (notice,) = self.notices('remote_listener')
        self.assertIn('System-Web actions are ON', notice.kwargs['text'])
        self.assertIn('sys_actions switched on from the network', ' '.join(logs.output))
        (audit,) = self.own_audits()
        self.assertIn('by', audit.kwargs)

    def test_other_keys_and_off_say_nothing_of_it(self):
        self.patch({'sys.enabled': True})
        (notice,) = self.notices('remote_listener')
        self.assertNotIn('System-Web actions', notice.kwargs['text'])
        self.cfg.areas['web'][1]['sys']['sys_actions'] = True
        self.patch({'sys.sys_actions': False})                  # narrowing: free, no line
        self.assertEqual(self.own_audits(), [])


if __name__ == '__main__':
    unittest.main()
