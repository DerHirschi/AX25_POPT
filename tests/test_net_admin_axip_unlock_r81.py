"""
KOORDINATION>CORE-232 (R81, the user's decision 29.12., Security's proposal): routing.axip_unlock - an AXIP
address lock released by hand - asks a step-up 'switch' from a network admin each call, as the other 22 setters of
SECURITY>CORE-173. Not locked (the remote admin may do everything), audited as every network command (the call
stays readable: no secret). KNOWN_GAPS is empty: the candidate's ratchet. Counter-check: without the STEP_UP entry
test_step_up_each_call and test_no_gap_left are red. Calls MD<n>xxx; nothing is written.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace
from unittest import mock

import core.ui_port  # noqa: F401  (registers everything)
from core.ui_port import commands as cmds
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS

REC = SimpleNamespace(account='MD5ADM')
NAME = 'routing.axip_unlock'


def setUpModule():
    from core.ui_port import areas
    areas.load()


class AxipUnlock(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(na, 'remote_system_on', return_value=False)
        p.start()
        self.addCleanup(p.stop)
        self.entry = COMMANDS[NAME]

    def test_the_command_as_before(self):
        self.assertTrue(self.entry.local_only)
        self.assertEqual(self.entry.role, 'admin')

    def test_step_up_each_call(self):
        for args in ({'call': 'MD2AXP', 'port_id': None}, {'call': 'MD2AXP', 'port_id': 3}):
            with self.subTest(args=args):
                self.assertEqual(na.refusal(self.entry, 'net', 'admin', dict(args), REC), '')    # not locked
                self.assertEqual(na.step_up_need(self.entry, dict(args), REC), 'switch')

    def test_no_predicate_no_always(self):
        self.assertNotIn(NAME, getattr(na, 'STEP_UP_IF', {}))
        self.assertNotIn(NAME, getattr(na, 'STEP_UP_ALWAYS', ()))
        self.assertNotIn(NAME, na.CORE_ONLY)

    def test_no_gap_left(self):
        self.assertEqual(dict(na.KNOWN_GAPS), {})
        self.assertIn(NAME, na.STEP_UP)

    def test_audit_keeps_the_call(self):
        line = cmds._audit_args(NAME, {'call': 'MD2AXP', 'port_id': 3})
        self.assertIn('MD2AXP', str(line))


if __name__ == '__main__':
    unittest.main()
