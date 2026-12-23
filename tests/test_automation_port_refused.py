import cli  # noqa: F401  (import order: avoids circular imports)
"""
Bug hunt R42 (automation, soak run): a rule beacon on a port that refuses the frame (core_api send_UI ->
False: not_queued, e.g. AXIP without a target, a bad address). Before: BeaconTask ignored the answer, the log
said 'sent', the planner got 'ok' and the send brake counted it, so the next real send waited 600 s. Now:
BeaconTask.send_it returns False, the rule says 'not_sent' and the brake does not count it.
Real BeaconTask with a fake port handler, no PoPT start.
"""
import shutil
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager
from automation.sensors import SensorStore
from schedule.tasks.BeaconTask import BeaconTask
from test_automation_rules_s4d import Clock, FakeCfg

BEACON = [{'type': 'beacon', 'beacon_id': '0:MD1XXX>BEACON'}]


class FakeApi:
    def __init__(self):
        self.ok = True
        self.frames = []

    def send_UI(self, conf):
        if self.ok:
            self.frames.append(conf['text'])
        return self.ok


class PortRefusedTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.cfg = FakeCfg()
        self.cfg.beacons[0]['text'] = 'Hello'
        self.api = FakeApi()
        port = SimpleNamespace(device_is_running=True)
        self.ph = SimpleNamespace(api=self.api, port_manager=SimpleNamespace(
            get_all_ports=lambda: {0: port}, get_port_by_id=lambda pid: None))
        tmp = tempfile.mkdtemp(prefix='auto_refused_')
        self.addCleanup(shutil.rmtree, tmp, True)
        self.man = AutomationManager(get_port_handler=lambda: self.ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=self.cfg, now=lambda: datetime(2026, 12, 22, 12, 0),
                                     data_dir=tmp)
        self.man.set_user_rules([R.new_rule('b', {'type': 'cli', 'command': 'GO'}, BEACON)])
        self.results = []
        self.man.engine.on_result = lambda r, result, reason: self.results.append((result, reason))

    def fire(self):
        self.man.engine.fire('cli', 'GO')
        for _ in range(2):
            self.clock.t += 0.5
            self.man.tick()

    def test_refused_does_not_count(self):
        self.api.ok = False
        with self.assertLogs(level='WARNING') as logs:
            self.fire()
        self.assertEqual(self.results, [('skipped', 'not_sent')])
        self.assertIn('not queued on port 0', '\n'.join(logs.output))
        self.api.ok = True
        self.clock.t += 30                          # well inside the 600 s of the brake
        self.fire()
        self.assertEqual(self.api.frames, [b'Hello'])
        self.assertEqual(self.results[-1], ('ok', ''))

    def test_counter_check_a_queued_frame_counts(self):
        self.fire()
        self.clock.t += 30
        self.fire()
        self.assertEqual(len(self.api.frames), 1)
        self.assertEqual(self.results, [('ok', ''), ('skipped', 'send_brake')])

    def test_beacon_task_answer(self):
        conf = dict(self.cfg.beacons[0])
        self.assertTrue(BeaconTask(self.ph, dict(conf)).send_it())
        self.api.ok = False
        self.assertFalse(BeaconTask(self.ph, dict(conf)).send_it())
        self.assertFalse(BeaconTask(self.ph, dict(conf, text='')).send_it())     # no text: nothing queued
        self.assertFalse(BeaconTask(self.ph, dict(conf, typ='??')).send_it())    # unknown type: nothing


if __name__ == '__main__':
    unittest.main()
