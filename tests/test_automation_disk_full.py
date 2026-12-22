"""
Bug hunt R42 (automation): a full disk. Every file the automation writes keeps the old content and leaves no
half temp file behind; PoPT keeps running. Fakes only (the full disk is an OSError ENOSPC), no PoPT start.
"""
import errno
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime
from unittest import mock

from automation.manager import BRAKE_STATE_FILE, AutomationManager
from automation.sensor_history import SensorHistory
from automation.sensors import SensorStore


def disk_full(*_a, **_k):
    raise OSError(errno.ENOSPC, 'No space left on device')


class DiskFullTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='auto_full_')
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_sensor_history_keeps_old_file(self):
        path = os.path.join(self.tmp, 'sensors', 'history.json')
        hist = SensorHistory()
        hist.add('cpuTemp', 'num', 40.0)
        self.assertTrue(hist.save(path))
        before = open(path, encoding='utf-8').read()
        hist.add('cpuTemp', 'num', 41.0)
        with mock.patch('automation.sensor_history.json.dump', side_effect=disk_full), \
                self.assertLogs(level='ERROR'):
            self.assertFalse(hist.save(path))
        self.assertEqual(open(path, encoding='utf-8').read(), before)
        self.assertEqual(os.listdir(os.path.dirname(path)), ['history.json'])     # no temp file left

    def test_counter_check_save_and_load(self):
        path = os.path.join(self.tmp, 'h.json')
        hist = SensorHistory()
        hist.add('cpuTemp', 'num', 40.0)
        self.assertTrue(hist.save(path))
        self.assertEqual(os.listdir(self.tmp), ['h.json'])
        self.assertTrue(SensorHistory().load(path))

    def test_send_brake_state_and_rules_keep_running(self):
        man = AutomationManager(get_port_handler=lambda: None, now=lambda: datetime(2026, 12, 22, 9, 0), cfg={},
                                store=SensorStore(), data_dir=self.tmp)
        sent = []
        man.engine.executors['beacon'] = lambda act, ev, r: sent.append(r['id'])
        man.set_user_rules([{'id': 'b', 'trigger': {'type': 'cli', 'command': 'GO'},
                             'actions': [{'type': 'beacon', 'beacon_id': '0:MD1ABC>BEACON'}]}])
        man.tick()
        with mock.patch('automation.manager.json.dump', side_effect=disk_full), \
                self.assertLogs(level='WARNING') as logs:
            man.engine.fire('cli', 'GO')
            man.tick()
        self.assertEqual(sent, ['b'])                        # the send went out
        self.assertIn('send brake state not written', '\n'.join(logs.output))
        self.assertEqual(os.listdir(os.path.join(self.tmp, 'automation')), [])     # no temp file
        self.assertFalse(os.path.exists(os.path.join(self.tmp, BRAKE_STATE_FILE)))
        man.tick()
        man.engine.fire('cli', 'GO')
        man.tick()
        self.assertEqual(sent, ['b'])                        # the brake still holds (in memory)
        self.assertTrue(json.dumps(man.engine.brake.state()))


if __name__ == '__main__':
    unittest.main()
