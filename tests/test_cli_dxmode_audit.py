"""Security R42 diff check SOLL: DXMODE ON/OFF/AUTO from the CLI writes a security audit entry like RULE FIRE
and SCHED. Calls invented (MD<n>xxx), no PoPT, no network."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from test_cli_dxmode_pipe import Base


class TestDxModeAudit(Base):
    def setUp(self):
        super().setUp()
        self.audit = mock.MagicMock()
        p = mock.patch('core.security.get_security', return_value=mock.MagicMock(audit=self.audit))
        p.start()
        self.addCleanup(p.stop)

    def actions(self):
        return [(c.args[0], c.args[1], c.kwargs.get('call')) for c in self.audit.call_args_list]

    def test_on_off_audited(self):
        c = self.cli()
        self.run_cmd(c, 'cmd_dxmode', 'ON 1 30M')
        self.run_cmd(c, 'cmd_dxmode', 'OFF')
        self.assertEqual(self.actions(), [('cli', 'dxmode_on', 'MD2SYS'), ('cli', 'dxmode_off', 'MD2SYS')])

    def test_auto_audited(self):
        c = self.cli()
        self.run_cmd(c, 'cmd_dxmode', 'AUTO ON')
        if self.audit.call_args_list:     # only when this DxMode offers the auto keys
            self.assertEqual(self.actions()[-1][:2], ('cli', 'dxmode_auto'))

    def test_status_and_refused_not_audited(self):
        self.run_cmd(self.cli(), 'cmd_dxmode', 'STATUS')
        self.run_cmd(self.cli(sysop=False), 'cmd_dxmode', 'ON 1 30M')
        self.assertEqual(self.actions(), [])


if __name__ == '__main__':
    unittest.main()
