import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 H3 (decision Koordination 22.12.): the maximum time of the DX mode is a safety limit. A follow rule whose
mode the maximum time ended starts it again only after its condition was false once - also over a restart
(data/automation/dx_maxtime.json). Real core/dx_mode.DxMode with fakes around it, no PoPT start.
"""
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager, DX_LATCH_FILE
from automation.sensors import SensorStore
from core.dx_mode import DxMode
from test_automation_rules_s4d import Clock, FakeCfg

RADIO = {'parm_PortTyp': 'KISSSER'}
MAX_S = R.DX_MAX_MIN[0] * 60


class DxMaxTimeLatchTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix='auto_dxlatch_')
        self.addCleanup(shutil.rmtree, self.data, True)
        self.clock = Clock()
        self.conns = {}
        self.rule = R.new_rule('c', {'type': 'alarm', 'alarm': 'conn'},
                               [{'type': 'dx_mode', 'on': True, 'ports': [0], 'follow': True,
                                 'max_min': R.DX_MAX_MIN[0]}])
        self.boot()

    def boot(self):
        """ PoPT start: a new DxMode (always off) and a new manager on the same data folder """
        self.dx = DxMode(core=None, clock=self.clock, data_dir=self.data, port_cfg_get=lambda p: RADIO,
                         cfg_get=lambda: {'ports': [0], 'beacons_off': True, 'max_min': 30, 'bbs_fwd_off': False,
                                          'ft_pause': False, 'text_variant': ''})
        ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda t: None), get_dx_mode=lambda: self.dx,
                             get_all_connections=lambda: self.conns)
        self.man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=FakeCfg(), data_dir=self.data)
        self.man.set_user_rules([self.rule])
        self.step()

    def restart(self):
        self.man.stop()
        self.dx.close()
        self.boot()

    def step(self, n=2):
        for _ in range(n):
            self.clock.t += 0.5
            self.dx.tick()
            self.man.tick()

    def on(self):
        return sorted(self.dx.active_ports())

    def run_out(self):
        self.conns[1] = object()
        self.step()
        self.assertEqual(self.on(), [0])
        self.clock.t += MAX_S + 1
        self.step()
        self.assertEqual(self.on(), [])

    def test_counter_check_condition_false_then_true_starts_again(self):
        self.run_out()
        self.conns.clear()
        self.step()
        self.conns[1] = object()
        self.step()
        self.assertEqual(self.on(), [0])

    def test_restart_does_not_bypass_the_maximum_time(self):
        self.run_out()
        self.restart()                                  # the condition is still true
        self.step(4)
        self.assertEqual(self.on(), [])
        with open(os.path.join(self.data, DX_LATCH_FILE), encoding='utf-8') as f:
            self.assertIn('c', json.load(f))

    def test_condition_false_over_the_restart_frees_it(self):
        self.run_out()
        self.conns.clear()
        self.restart()                                  # false at the start: free
        self.conns[1] = object()
        self.step()
        self.assertEqual(self.on(), [0])

    def test_stop_by_hand_does_not_latch(self):
        self.conns[1] = object()
        self.step()
        self.dx.stop(by='hand')
        self.step()
        self.restart()
        self.step()
        self.assertEqual(self.on(), [0])                # a state rule fires 'on' once after a restart


if __name__ == '__main__':
    unittest.main()
