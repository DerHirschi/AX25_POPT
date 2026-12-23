import cli  # noqa: F401  (import order: avoids circular imports)
"""
Bug hunt R42 H5 (DEV-Plan-Automation, for DEV-Core): PoPTCore.close_popt closes the DX mode before the core tasker
stops and before automation.stop. With the own tasker thread (headless, popt.service, the core restart) a rule, the
CLI or the GUI can still call DxMode.start() in that window: the mode went on again, wrote dx_mode.json active=True
(the next start shows 'was on when PoPT ended') and pushed into closing areas. After close() start() must refuse.
Real core/dx_mode.DxMode and the real AutomationManager, no PoPT start.
"""
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from automation import rules as R
from automation.manager import AutomationManager
from automation.sensors import SensorStore
from core.dx_mode import DxMode
from test_automation_rules_s4d import Clock, FakeCfg

RADIO = {'parm_PortTyp': 'KISSSER'}
CFG = {'ports': [0], 'beacons_off': True, 'max_min': 30, 'bbs_fwd_off': False, 'ft_pause': False,
       'text_variant': ''}


class DxModeClosedTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix='dx_closed_')
        self.addCleanup(shutil.rmtree, self.data, True)
        self.clock = Clock()

    def dx(self):
        return DxMode(core=None, clock=self.clock, data_dir=self.data, port_cfg_get=lambda p: RADIO,
                      cfg_get=lambda: dict(CFG))

    def state(self):
        with open(os.path.join(self.data, 'automation', 'dx_mode.json'), encoding='utf-8') as f:
            return json.load(f)

    def test_counter_check_start_before_close(self):
        dx = self.dx()
        self.assertTrue(dx.start([0], by='hand'))
        self.assertEqual(sorted(dx.active_ports()), [0])

    def test_start_after_close_refused(self):
        dx = self.dx()
        dx.close()
        self.assertFalse(dx.start([0], by='hand'))
        self.assertEqual(sorted(dx.active_ports()), [])
        self.assertFalse(os.path.exists(os.path.join(self.data, 'automation', 'dx_mode.json'))
                         and self.state().get('active'))

    def test_rule_in_the_close_window_and_restart(self):
        """ close_popt order: DX close -> one more tasker round (automation.tick) -> automation.stop -> new
            process on the same data folder: no DX mode, no false hint """
        dx = self.dx()
        ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda t: None), get_dx_mode=lambda: dx,
                             get_all_connections=lambda: {})
        man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=self.clock),
                                clock=self.clock, cfg=FakeCfg(), data_dir=self.data)
        man.set_user_rules([R.new_rule('go', {'type': 'cli', 'command': 'DX'},
                                       [{'type': 'dx_mode', 'on': True, 'ports': [0]}])])
        man.tick()
        dx.close()
        man.engine.fire('cli', 'DX')
        self.clock.t += 0.5
        dx.tick()
        man.tick()
        man.stop()
        self.assertEqual(sorted(dx.active_ports()), [])
        self.assertFalse(self.dx().was_active)                 # the next start shows no 'was on' hint


if __name__ == '__main__':
    unittest.main()
