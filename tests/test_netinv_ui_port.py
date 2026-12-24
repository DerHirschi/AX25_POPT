import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
Fern-S2 E (DEV-GUI-2, CONFIG>KOORDINATION-140 11/12): netinv.running and netinv.reload on the facade - contract,
ok means started (no slow job waits, CORE>GUI-2-6), a second reload while one runs is refused, rights.
"""
import threading
import unittest

from core.net_inventory import ui_port as netinv
from core.ui_port.commands import CommandRefused
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract
from ui_port_area_jobs import JobsMixin


def core_with(running=True):
    core = fake_core()
    core.state = {'running': running, 'reloads': 0}
    core.net_inventory_running = lambda: core.state['running']

    def reload():
        def run():
            core.state['reloads'] += 1
            core.state['running'] = not core.state['running']
        th = threading.Thread(target=run, daemon=True)
        th.start()
        return th
    core.reload_net_inventory = reload
    return core


class TestNetinvUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.net_inventory.ui_port'
    AREA = 'netinv'

    def make_core(self):
        return core_with()


class TestNetinv(JobsMixin, unittest.TestCase):
    def setUp(self):
        self.setup_facade(core_with(running=False))

    def test_running_for_every_role(self):
        self.assertIs(self.viewer.query('netinv.running'), False)
        self.core.state['running'] = True
        self.assertIs(self.viewer.query('netinv.running'), True)

    def test_reload_is_started(self):
        done = self.run_job(self.admin, 'netinv.reload')
        self.assertTrue(done['ok'], done)
        netinv._reloads[id(self.core)].join(2.0)
        self.assertEqual(self.core.state['reloads'], 1)
        self.assertIs(self.viewer.query('netinv.running'), True)       # the page reads the state in its beat

    def test_not_slow_and_no_wait(self):
        from core.ui_port import COMMANDS
        self.assertFalse(COMMANDS['netinv.reload'].slow)

    def test_second_reload_while_one_runs(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.core.reload_net_inventory = lambda: _started(gate.wait)
        self.assertTrue(self.run_job(self.admin, 'netinv.reload')['ok'])
        done = self.run_job(self.admin, 'netinv.reload')
        self.assertFalse(done['ok'])
        self.assertIn('already running', done['error'])
        gate.set()
        netinv._reloads[id(self.core)].join(2.0)
        self.core.reload_net_inventory = lambda: None              # reload without a thread (nothing to do)
        self.assertTrue(self.run_job(self.admin, 'netinv.reload')['ok'])

    def test_core_without_inventory(self):
        del self.core.reload_net_inventory
        del self.core.net_inventory_running
        self.assertIs(self.viewer.query('netinv.running'), False)
        done = self.run_job(self.admin, 'netinv.reload')
        self.assertFalse(done['ok'])

    def test_reload_admin_only(self):
        with self.assertRaises(CommandRefused):
            self.operator.call('netinv.reload')


def _started(target):
    th = threading.Thread(target=target, daemon=True)
    th.start()
    return th


if __name__ == '__main__':
    unittest.main()
