import cli  # noqa: F401  (import order: avoids circular imports)
"""
Bug hunt R42 (automation, soak run): a sysop message rule with an empty text for 'off' (editor or import,
'off': '') put an empty line 'Automation: ' into the monitor and the log on every 'off' (in the soak run
half of all monitor lines). Now an empty or blank text gives no message. Fakes only, no PoPT start.
"""
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager
from automation.sensors import SensorStore
from test_automation_rules_s4d import Clock, FakeCfg


class EmptySysopMsgTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.msgs = []
        self.conns = {}
        ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=self.msgs.append),
                             get_all_connections=lambda: self.conns)
        tmp = tempfile.mkdtemp(prefix='auto_sysmsg_')
        self.addCleanup(shutil.rmtree, tmp, True)
        self.man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=FakeCfg(), data_dir=tmp)

    def flap(self, act):
        self.man.set_user_rules([R.new_rule('c', {'type': 'alarm', 'alarm': 'conn'}, [act])])
        for value in (True, False, True, False):
            if value:
                self.conns[1] = object()
            else:
                self.conns.clear()
            self.clock.t += 0.5
            self.man.tick()

    def test_empty_off_text(self):
        self.flap({'type': 'sysop_msg', 'on': 'Link up', 'off': '', 'hold_s': 0})
        self.assertEqual(self.msgs, ['Automation: Link up'] * 2)

    def test_blank_on_text(self):
        self.flap({'type': 'sysop_msg', 'on': '  ', 'off': 'down', 'hold_s': 0})
        self.assertEqual(self.msgs, ['Automation: down'] * 2)

    def test_counter_check_both_texts(self):
        self.flap({'type': 'sysop_msg', 'on': 'up', 'off': 'down', 'hold_s': 0})
        self.assertEqual(self.msgs, ['Automation: up', 'Automation: down'] * 2)


if __name__ == '__main__':
    unittest.main()
