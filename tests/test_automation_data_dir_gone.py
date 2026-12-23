import cli  # noqa: F401  (import order: avoids circular imports)
"""
Bug hunt R42 (DEV-Core, storage: CORE>PLAN-AUTOMATION-17, diag F): the data folder is removed or renamed while
PoPT runs. Before: the sensor history (sensor_history.json) and the rule core's state (time_done.json,
send_brake.json) made a new, half data folder with makedirs. Now: nothing is written when the core says the
data folder is gone or replaced (PoPTCore.data_dir_ok), and only the sub folder 'automation' is ever made, never
the data folder itself. Temp folders only, no PoPT start.
"""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager
from automation.sensor_history import SensorHistory, subfolder_ready
from automation.sensors import SensorManager, SensorStore
from test_automation_rules_s4d import Clock, FakeCfg


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='auto_gone_')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.data = os.path.join(self.root, 'data')
        os.mkdir(self.data)

    def gone(self):
        os.rename(self.data, self.data + '_moved')


class SubfolderTest(Base):
    def test_makes_only_the_sub_folder(self):
        self.assertTrue(subfolder_ready(os.path.join(self.data, 'automation')))
        self.assertTrue(os.path.isdir(os.path.join(self.data, 'automation')))

    def test_never_the_data_folder(self):
        self.gone()
        self.assertFalse(subfolder_ready(os.path.join(self.data, 'automation')))
        self.assertFalse(os.path.exists(self.data))


class SensorHistoryTest(Base):
    def test_history_does_not_make_data(self):
        hist = SensorHistory()
        path = os.path.join(self.data, 'automation', 'sensor_history.json')
        self.assertTrue(hist.save(path))
        self.gone()
        with self.assertLogs(level='ERROR'):
            self.assertFalse(hist.save(path))
        self.assertFalse(os.path.exists(self.data))

    def test_manager_asks_the_core(self):
        state = {'ok': True}
        path = os.path.join(self.data, 'automation', 'sensor_history.json')
        man = SensorManager([], store=SensorStore(), history=SensorHistory(), history_path=path,
                            data_ok=lambda: state['ok'])
        self.assertTrue(man._save())
        os.remove(path)
        state['ok'] = False                         # replaced folder: it exists, but is not the one of the start
        with self.assertLogs(level='WARNING'):
            self.assertFalse(man._save())
        self.assertFalse(os.path.exists(path))

    def test_failing_check_is_gone(self):
        man = SensorManager([], store=SensorStore(), history=SensorHistory(),
                            history_path=os.path.join(self.data, 'automation', 'h.json'), data_ok=lambda: 1 / 0)
        with self.assertLogs(level='WARNING'):
            self.assertFalse(man._save())


class RuleStateTest(Base):
    def make(self, ok):
        clock = Clock()
        ph = SimpleNamespace(api=None, data_dir_ok=lambda: ok['v'])
        man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=clock), clock=clock,
                                cfg=FakeCfg(), data_dir=self.data)
        man.set_user_rules([R.new_rule('b', {'type': 'cli', 'command': 'GO'},
                                       [{'type': 'beacon', 'beacon_id': '9:MD9XXX>NONE'}])])
        return man

    def test_state_not_written_when_gone(self):
        ok = {'v': True}
        man = self.make(ok)
        man._write_brake({'last': [], 'hist': {}, 'global': []})
        self.assertTrue(os.path.isfile(os.path.join(self.data, 'automation', 'send_brake.json')))
        self.gone()
        man._write_brake({'last': [], 'hist': {}, 'global': []})            # core check still True:
        self.assertFalse(os.path.exists(self.data))                         # the sub folder rule holds
        ok['v'] = False
        with self.assertLogs(level='WARNING'):
            man._write_time_done({'x': ['2026-12-22', 480]})
        self.assertFalse(os.path.exists(self.data))

    def test_counter_check_sub_folder_made(self):
        man = self.make({'v': True})
        man._write_time_done({'x': ['2026-12-22', 480]})
        self.assertTrue(os.path.isfile(os.path.join(self.data, 'automation', 'time_done.json')))


if __name__ == '__main__':
    unittest.main()
