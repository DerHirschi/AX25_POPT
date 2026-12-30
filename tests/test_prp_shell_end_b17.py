"""
Audit B17 (PRIO 77/104, prp.md D.10 end reason 'local'): prp.shell_state shows the running console session
(who, how long, idle - never a line or output) and prp.shell_end ends it from the settings with reason 'local'.
Invented calls MD<n>xxx only.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from core.ui_port import COMMANDS, QUERIES
from prp.prp_shell import ui_port as up
from prp.prp_shell.server import ShellServer
from prp.prp_shell.session import END_LOCAL
from test_prp_shell_k1b import _Facade

OWNER = 'MD2ABC'


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _session(clock):
    return SimpleNamespace(owner=OWNER, started=clock.t - 125, last_input=clock.t - 20, _clock=clock,
                           close=mock.Mock())


def _server(session):
    sec = mock.Mock(active=True, _engine=SimpleNamespace(errors=0))
    sec.audit_healthy.return_value = True
    server = ShellServer(admin_handler=SimpleNamespace(), cfg_getter=dict, sec_getter=lambda: sec)
    server.sec = sec
    server.session = session
    server.client = OWNER
    server._ip = lambda: ''
    return server


class SessionState(_Facade):
    def test_no_shell(self):
        with mock.patch('prp.prp_shell.server.active_server', return_value=None):
            self.assertIsNone(up.shell_state(None)['session'])

    def test_running_shell(self):
        clock = _Clock()
        server = _server(_session(clock))
        with mock.patch('prp.prp_shell.server.active_server', return_value=server):
            self.assertEqual(up.shell_state(None)['session'], {'owner': OWNER, 'age_s': 125, 'idle_s': 20})

    def test_read_error_is_no_session(self):
        with mock.patch('prp.prp_shell.server.active_server', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertIsNone(up.shell_state(None)['session'])


class ShellEnd(_Facade):
    def test_ends_with_reason_local(self):
        session = _session(_Clock())
        server = _server(session)
        with mock.patch('prp.prp_shell.server.active_server', return_value=server):
            self.assertEqual(up.shell_end(None), {'ended': True, 'owner': OWNER})
        session.close.assert_called_once_with(END_LOCAL)
        self.assertIsNone(server.session)
        self.assertEqual(server._last_end, 'local')
        audit = server.sec.audit
        self.assertTrue(any('shell_end' in str(c) and 'local' in str(c) for c in audit.call_args_list))

    def test_race_end_between_read_and_close(self):
        """ SECURITY>PRP-105 KANN: the shell ends by itself (idle) after shell_end read it: close is idempotent,
        no error, one audit line only, the end reason stays the first """
        session = _session(_Clock())
        server = _server(session)
        real_close = server.close

        def close_late(reason, audited=True):
            real_close('idle')                  # the PRP tasker was first
            real_close(reason, audited)
        with mock.patch('prp.prp_shell.server.active_server', return_value=server), \
                mock.patch.object(server, 'close', side_effect=close_late):
            up.shell_end(None)
        session.close.assert_called_once_with('idle')
        ends = [c for c in server.sec.audit.call_args_list if 'shell_end' in str(c)]
        self.assertEqual(len(ends), 1)
        self.assertEqual(server._last_end, 'idle')

    def test_nothing_to_end(self):
        with mock.patch('prp.prp_shell.server.active_server', return_value=None):
            self.assertEqual(up.shell_end(None), {'ended': False, 'owner': ''})

    def test_registered_local_admin(self):
        cmd = COMMANDS['prp.shell_end']
        self.assertTrue(cmd.local_only)
        self.assertEqual(cmd.role, 'admin')
        self.assertTrue(QUERIES['prp.shell_state'].local_only)

    def test_class_remote_system_without_step_up(self):
        """ SECURITY>PRP-105: like the other console names, ending asks no step-up """
        from core.ui_port import net_admin as na
        self.assertIn('prp.shell_end', na.REMOTE_SYSTEM)
        self.assertNotIn('prp.shell_end', na.CORE_ONLY)
        self.assertEqual(na.step_up_need(SimpleNamespace(name='prp.shell_end'), {}), '')
        self.assertIn('prp.shell_state', na.SAFE_REMOTE)

    def test_nothing_to_end_writes_no_audit(self):
        """ SECURITY>PRP-105 KANN 1 """
        with mock.patch('prp.prp_shell.server.active_server', return_value=None), \
                mock.patch.object(up, '_audit') as audit:
            up.shell_end(None)
        audit.assert_not_called()
        self.sec.audit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
