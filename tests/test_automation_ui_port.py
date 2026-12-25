""" automation/automation_ui_port.py: automation.reload (G16, KOORDINATION>CORE) """
import unittest
from unittest import mock

import automation.automation_ui_port  # noqa: F401  (registers automation.reload; the core loads it at start)
from core.ui_port import COMMANDS, LocalClient
from test_ui_port_s2_facade import Rec, fake_core
from ui_port_area_check import AreaContract


class TestAutomationUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'automation.automation_ui_port'
    AREA = 'automation'
    SAMPLE_ARGS = {'lang': 'de', 'rule_id': 'r1', 'rule': {'id': 'r1', 'trigger': {'type': 'cli', 'command': 'GO'},
                                                          'actions': [{'type': 'sysop_msg', 'on': 'x'}]},
                   'confirmed': False, 'expect': ''}       # automation.rules_* (R64)


class TestAutomationReload(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.client = LocalClient(self.core, role='operator')
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done'})

    def run_job(self):
        self.client.call('automation.reload')
        self.core.ui_jobs.run_fast()
        self.core.ui_events.drain_owned()
        return [f for k, f in self.rec.got if k == 'job_done'][-1]

    def test_reload(self):
        auto = mock.Mock()
        self.core.get_automation = lambda: auto
        self.assertTrue(self.run_job()['ok'])
        auto.reload_rules.assert_called_once_with()
        self.assertTrue(COMMANDS['automation.reload'].local_only)

    def test_no_automation(self):
        self.core.get_automation = lambda: None
        self.assertEqual(self.run_job()['error'], 'no automation')
