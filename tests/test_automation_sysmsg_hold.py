import cli  # noqa: F401  (import order: avoids circular imports)
"""
Decision Koordination 22.12. after the soak run R42: the same sysop message of a rule at most once per
hold_s (default 60 s, per action, 0 = every message). Messages held back are counted and the next one shown
says '(+n)'. A flapping trigger (connections on a busy node) no longer fills monitor and log.
Fakes only, no PoPT start.
"""
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from automation import rule_api
from automation import rules as R
from automation.manager import SYSMSG_HOLD_KEYS_MAX, AutomationManager
from automation.rules_store import check_rule
from automation.sensors import SensorStore
from test_automation_rules_s4d import Clock, FakeCfg


class HoldTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.msgs = []
        self.conns = {}
        ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=self.msgs.append),
                             get_all_connections=lambda: self.conns)
        tmp = tempfile.mkdtemp(prefix='auto_hold_')
        self.addCleanup(shutil.rmtree, tmp, True)
        self.man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=FakeCfg(), data_dir=tmp)

    def rule(self, **act):
        a = {'type': 'sysop_msg', 'on': 'up', 'off': 'down'}
        a.update(act)
        self.man.set_user_rules([R.new_rule('c', {'type': 'alarm', 'alarm': 'conn'}, [a])])

    def flap(self, times, step=1.0):
        for _ in range(times):
            for value in (True, False):
                if value:
                    self.conns[1] = object()
                else:
                    self.conns.clear()
                self.clock.t += step / 2
                self.man.tick()

    def test_default_60_s_with_count(self):
        self.rule()
        self.flap(10)                                   # 10 s: up/down 10 times each
        self.assertEqual(self.msgs, ['Automation: up', 'Automation: down'])
        self.clock.t += 60
        self.flap(1)
        self.assertEqual(self.msgs[2:], ['Automation: up (+9)', 'Automation: down (+9)'])
        self.clock.t += 61
        self.flap(1)
        self.assertEqual(self.msgs[4:], ['Automation: up', 'Automation: down'])      # count starts new

    def test_hold_0_every_message(self):
        self.rule(hold_s=0)
        self.flap(5)
        self.assertEqual(len(self.msgs), 10)

    def test_own_hold(self):
        self.rule(hold_s=5)
        self.flap(4, step=2.0)                          # every 2 s
        self.assertEqual(self.msgs, ['Automation: up', 'Automation: down',
                                     'Automation: up (+2)', 'Automation: down (+2)'])

    def test_clock_set_back_is_not_a_wall(self):
        self.rule()
        self.flap(1)
        self.clock.t -= 3600                            # clock set back an hour
        self.flap(1)
        self.assertEqual(len(self.msgs), 4)

    def test_broken_hold_uses_default(self):
        for bad in (float('nan'), -1, 'x', 10 ** 9):
            self.man._msg_hold.clear()
            self.assertEqual(self.man._hold_msg('r', 't', bad), 0)
            self.assertIsNone(self.man._hold_msg('r', 't', bad))       # held: default 60 s

    def test_bounded(self):
        self.rule()
        for i in range(SYSMSG_HOLD_KEYS_MAX * 3):
            self.man._hold_msg('c', f'text {i}', 60)
        self.assertLessEqual(len(self.man._msg_hold), SYSMSG_HOLD_KEYS_MAX)

    def test_removed_rule_forgotten(self):
        self.rule()
        self.flap(1)
        self.assertTrue(self.man._msg_hold)
        self.man.set_user_rules([])
        self.clock.t += 0.5
        self.man.tick()
        self.assertEqual(self.man._msg_hold, {})

    def test_check_and_field(self):
        base = R.new_rule('c', {'type': 'cli', 'command': 'GO'}, [{'type': 'sysop_msg', 'on': 'x', 'hold_s': 30}])
        self.assertEqual(check_rule(base), [])
        for bad in (-1, 86401, float('inf'), 'x'):
            rule = R.new_rule('c', {'type': 'cli', 'command': 'GO'}, [{'type': 'sysop_msg', 'on': 'x', 'hold_s': bad}])
            self.assertTrue(check_rule(rule), bad)
        field = [f for f in rule_api.fields('sysop_msg', 'action') if f['key'] == 'hold_s'][0]
        self.assertEqual((field['default'], field['unit'], len(field['label'])), (60, 's', 11))


if __name__ == '__main__':
    unittest.main()
