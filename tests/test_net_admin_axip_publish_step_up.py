""" KOORDINATION>CORE-185 (SECURITY>KOORDINATION-727): udbsync.axip_publish_set sends the own AXIP address to every
sync partner - from the net it needs the step-up when gui.step_up is on, like udbsync.key_set. Calls MD<n>xxx,
addresses RFC 5737 names; nothing is written to data/. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest

from core.ui_port import net_admin as N
from core.ui_port import secret_gate
from core.ui_port.commands import CommandRefused
from test_ui_port_net_admin_r69 import Base

NAME = 'udbsync.axip_publish_set'


class TestAxipPublishStepUp(Base):
    def test_in_the_list(self):
        from core.ui_port.commands import COMMANDS
        self.assertIn(NAME, N.STEP_UP)
        self.cmd(NAME, args={'call': str, 'addr': str})
        self.assertEqual(N.step_up_need(COMMANDS[NAME], {'call': 'MD2BBS', 'addr': 'box.example.net:10093'}), 'switch')

    def test_refused_without_step_up(self):
        self.cmd(NAME, args={'call': str, 'addr': str})
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(NAME, call='MD2BBS', addr='box.example.net:10093')
        self.run_jobs()
        self.assertEqual(self.ran, [])

    def test_runs_with_step_up(self):
        self.cmd(NAME, args={'call': str, 'addr': str})
        self.step_up(True)
        self.rec(self.adm).mark_step_up(time.monotonic())
        self.adm.call(NAME, call='MD2BBS', addr='box.example.net:10093')
        self.run_jobs()
        self.assertEqual(self.ran, [(NAME, {'call': 'MD2BBS', 'addr': 'box.example.net:10093'})])

    def test_switch_off_runs(self):
        self.cmd(NAME, args={'call': str, 'addr': str})
        self.adm.call(NAME, call='MD2BBS', addr='')
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)


if __name__ == '__main__':
    unittest.main()
