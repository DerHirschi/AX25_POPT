import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R71 (SECURITY>RECHTE-41 S2, KOORDINATION): facade setters get the cfg.set rules.

sched.set_options writes planner_cfg itself. From the net it bypassed gui.remote_system: an admin could turn on
cmd_enabled (the planner's shell commands). Now net_admin.FACADE_ITEMS names what such a command would write and
_cfg_rule checks it like cfg.set: a new value of a LOCAL_FIELD of a FILE_AREA only with remote_system; turning
cmd_enabled off is always allowed (CLOSE_ALWAYS). Calls invented; nothing is written to data/.
"""
import types
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from core.ui_port import net_admin

STORED_OFF = {'cmd_enabled': False, 'history_file': False, 'log_skips': False}
STORED_ON = {'cmd_enabled': True, 'history_file': True, 'log_skips': False}


def _entry(name):
    return types.SimpleNamespace(name=name, local_only=True)


class TestPlannerOptionsFromTheNet(unittest.TestCase):

    def setUp(self):
        self.stored = dict(STORED_OFF)
        self.remote_system = False
        for target, attr, value in (
                (POPT_CFG, 'get_planner_cfg', lambda: dict(self.stored)),
                (net_admin, 'remote_system_on', lambda: self.remote_system),
                (net_admin, '_stored', lambda area: dict(self.stored) if area == 'planner_cfg' else {})):
            p = mock.patch.object(target, attr, value)
            p.start()
            self.addCleanup(p.stop)
        self.rec = types.SimpleNamespace(account='MD1ADM', peer='192.0.2.10')

    def refused(self, options, origin='net', name='sched.set_options'):
        return net_admin.refusal(_entry(name), origin, 'admin', {'options': options}, self.rec)

    def test_cmd_enabled_on_needs_remote_system(self):
        self.assertEqual(self.refused({'cmd_enabled': True}), net_admin.REMOTE_SYSTEM_TEXT)
        self.remote_system = True
        self.assertEqual(self.refused({'cmd_enabled': True}), '')

    def test_history_file_on_needs_remote_system(self):
        self.assertEqual(self.refused({'history_file': True}), net_admin.REMOTE_SYSTEM_TEXT)

    def test_off_always(self):
        self.stored = dict(STORED_ON)
        self.assertEqual(self.refused({'cmd_enabled': False}), '')

    def test_other_options_and_unchanged(self):
        self.assertEqual(self.refused({'log_skips': True}), '')
        self.assertEqual(self.refused({}), '')
        self.assertEqual(self.refused({'cmd_enabled': False}), '', 'sent back as it is')
        self.stored = {}            # nothing stored: the defaults are no change of the client
        self.assertEqual(self.refused({}), '')

    def test_local_is_free(self):
        self.assertEqual(self.refused({'cmd_enabled': True}, origin='local'), '')

    def test_bad_options_core_only(self):
        """fail-closed: what the rule cannot compute is core_only"""
        self.assertEqual(net_admin.refusal(_entry('sched.set_options'), 'net', 'admin', {'options': 'x'},
                                           self.rec), net_admin.CORE_ONLY_TEXT)
        self.assertEqual(net_admin.refusal(_entry('sched.set_options'), 'net', 'admin', None, self.rec),
                         net_admin.CORE_ONLY_TEXT)

    def test_cfg_set_the_same(self):
        """the same area over cfg.set: the same answers, turning off included"""
        def cfg_set(value):
            return net_admin.refusal(_entry('cfg.set'), 'net', 'admin', {'area': 'planner_cfg', 'value': value},
                                     self.rec)
        self.assertEqual(cfg_set(dict(STORED_OFF, cmd_enabled=True)), net_admin.REMOTE_SYSTEM_TEXT)
        self.stored = dict(STORED_ON)
        self.assertEqual(cfg_set(dict(STORED_ON, cmd_enabled=False)), '')

    def test_no_step_up_or_notice_without_an_endpoint(self):
        self.assertEqual(net_admin.step_up_need(_entry('sched.set_options'), {'options': {'log_skips': True}},
                                                self.rec), '')
        self.assertIsNone(net_admin.plan_notice(_entry('sched.set_options'), {'options': {'log_skips': True}},
                                                self.rec))


class TestFacadeRegistry(unittest.TestCase):

    def test_every_facade_setter_has_the_rule(self):
        for name in net_admin.FACADE_ITEMS:
            with self.subTest(name=name):
                self.assertIn(name, net_admin.ARG_RULES)
        self.assertIn('sched.set_options', net_admin.FACADE_ITEMS)

    def test_the_command_is_local_only(self):
        """the rule only runs for local_only commands (refusal returns '' for net-open ones)"""
        import schedule.sched_ui_port  # noqa: F401  registers the commands
        import bbs.bbs_ui_port_mailsrv  # noqa: F401  bbs.mailsrv_apply (DEV-BBS, R71)
        import bbs.bbs_ui_port_settings  # noqa: F401  bbs.cfg_apply (DEV-BBS, R72)
        import ax25aprs.aprs_ui_port  # noqa: F401  aprs.settings_save (SECURITY>KOORDINATION-461 S1)
        from core.ui_port import areas
        areas.load()        # every area module as the station loads them (FACADE_ITEMS spans routing, wizard ...)
        from core.ui_port.commands import COMMANDS
        for name in net_admin.FACADE_ITEMS:
            with self.subTest(name=name):
                self.assertTrue(COMMANDS[name].local_only)


if __name__ == '__main__':
    unittest.main()
