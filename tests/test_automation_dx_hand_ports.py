import cli  # noqa: F401  (import order: avoids circular imports)
"""
Bug hunt R42 (automation <-> DX mode <-> send brake, H1): a state rule with the action 'DX mode on' and follow
started the DX mode on port 0; the sysop then took port 1 into the running mode by hand. When the rule went off,
it ended the whole mode, port 1 of the sysop too (DxMode keeps the first owner and has no stop per port). Now the
rule ends the mode only while no one else added ports; else it stays on (the sysop decision wins), logged.
Real core/dx_mode.DxMode with fakes around it, no PoPT start.
"""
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


class DxHandPortsTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix='auto_dxhand_')
        self.addCleanup(shutil.rmtree, self.data, True)
        self.clock = Clock()
        self.conns = {}
        self.dx = DxMode(core=None, clock=self.clock, data_dir=self.data, port_cfg_get=lambda p: RADIO,
                         cfg_get=lambda: {'ports': [0], 'beacons_off': True, 'max_min': 30, 'bbs_fwd_off': False,
                                          'ft_pause': False, 'text_variant': ''})
        ph = SimpleNamespace(api=SimpleNamespace(sysmsg_to_gui=lambda t: None), get_dx_mode=lambda: self.dx,
                             get_all_connections=lambda: self.conns)
        self.man = AutomationManager(get_port_handler=lambda: ph, store=SensorStore(clock=self.clock),
                                     clock=self.clock, cfg=FakeCfg(), data_dir=self.data)
        self.man.set_user_rules([R.new_rule('c', {'type': 'alarm', 'alarm': 'conn'},
                                            [{'type': 'dx_mode', 'on': True, 'ports': [0], 'follow': True}])])
        self.step()

    def step(self):
        for _ in range(2):
            self.clock.t += 0.5
            self.dx.tick()
            self.man.tick()

    def conn(self, on):
        if on:
            self.conns[1] = object()
        else:
            self.conns.clear()
        self.step()

    def test_hand_port_stays(self):
        self.conn(True)
        self.assertEqual(sorted(self.dx.active_ports()), [0])
        self.dx.start([1], by='hand')
        self.conn(False)
        self.assertEqual(sorted(self.dx.active_ports()), [0, 1])         # left on, the sysop ends it

    def test_counter_check_own_mode_ends(self):
        self.conn(True)
        self.conn(False)
        self.assertEqual(sorted(self.dx.active_ports()), [])

    def test_new_mode_starts_the_list_new(self):
        self.conn(True)
        self.dx.start([1], by='hand')
        self.dx.stop(by='hand')                                         # the sysop ended everything
        self.conn(False)
        self.conn(True)                                                 # the rule starts a new mode on port 0
        self.conn(False)
        self.assertEqual(sorted(self.dx.active_ports()), [])


if __name__ == '__main__':
    unittest.main()
