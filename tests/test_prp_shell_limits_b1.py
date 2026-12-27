"""
R73, follow-up of B1 (DEV-Core afaa86532): while an AX.25 connection serves a link, transfer, forward or pipe the
PRP tasker stands, and with it ServerShell.task() - the only place that holds a running shell to its limits (idle,
session length, switched off, logout, revoked; prp.md D.10). PRPremote.recheck_rights, which the connection calls
in those states, now runs the shell's limits too (prpAdmin_handler.shell_limits). Calls are made up for the test.
"""
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import test_prp_conn_gate_b1 as gate
import test_prp_shell_k6 as k6
from prp.prp_admin.prpAdmin_handler import PRPAdminHandler
from prp.prp_remote import PRPremote
from prp.prp_shell.server import END_OFF
from prp.prp_shell.session import END_REVOKED, END_TIME
from prp.prp_tx_buffer import PrpTxBuffer


def _remote(admin):
    prp = PRPremote.__new__(PRPremote)
    prp._uid = 'MD1AAA:MD2BBB'
    prp._state_manager = mock.Mock()
    prp._prp_admin = admin
    return prp


def _admin(shell):
    admin = PRPAdminHandler.__new__(PRPAdminHandler)
    admin._shell = shell
    admin._prp_root = mock.Mock(uid='MD1AAA:MD2BBB')
    return admin


class ShellLimitsWhileTaskerStands(unittest.TestCase):
    def test_recheck_runs_the_shell_limits(self):
        shell = mock.Mock()
        prp = _remote(_admin(shell))
        prp.recheck_rights()
        prp._state_manager.recheck_rights.assert_called_once_with()
        shell.task.assert_called_once_with()

    def test_a_shell_ended_by_its_limits_while_the_tasker_stands(self):
        """ the real ServerShell.task: session time over -> the shell ends with 'time' """
        from prp.prp_shell import server as srv
        shell = srv.ShellServer.__new__(srv.ShellServer)
        session = mock.Mock(timeouts=mock.Mock(return_value=END_TIME))
        shell.session = session
        shell._clock, shell._next_check = (lambda: 0.0), 1e9
        shell.close = mock.Mock()
        prp = _remote(_admin(shell))
        prp.recheck_rights()
        shell.close.assert_called_once_with(END_TIME)

    def test_a_failing_limit_check_ends_the_shell(self):
        shell = mock.Mock(task=mock.Mock(side_effect=RuntimeError('x')))
        admin = _admin(shell)
        with mock.patch.object(PRPAdminHandler, 'close_shell') as close:      # its log is throttled (shared key)
            _remote(admin).recheck_rights()
        close.assert_called_once_with('error')

    def test_without_shell_or_admin_nothing_happens(self):
        _remote(_admin(None)).recheck_rights()
        prp = _remote(None)
        prp.recheck_rights()                                    # no admin handler (stand-in): no error
        prp._state_manager.recheck_rights.assert_called_once_with()


@unittest.skipUnless(k6.LINUX, 'needs /bin/sh')
class RealShellDuringTransfer(k6._Base):
    """ SECURITY>PRP-90 condition 3: a connection with ft_obj set and a real open shell - after the session time,
    switching off and a revoked right the process group is gone at once, and no PRP byte leaves before the transfer
    ends (the end message is no PRP frame of its own: the client learns it with its next request) """

    def busy_conn(self):
        self.shell.send('open')
        self.answer()
        self.assertIsNotNone(self.server.session, self.kinds())
        proc = self.server.session.proc
        self.assertIsNone(proc.poll())
        prp = _remote(_admin(self.server))
        prp._tx_buffer = PrpTxBuffer()
        prp.tasker = mock.Mock()
        c = gate.conn(ft_obj=object(), _prp_remote=prp)
        c.tx_buf_rawData.buffer_write(b'file data')
        return c, proc

    def ends(self, c, proc, reason):
        with mock.patch.object(self.server, 'close', wraps=self.server.close) as close:
            c._app_cron_prp()
        close.assert_called_once_with(reason)
        self.assertIsNone(self.server.session)
        self.assertIsNotNone(proc.wait(timeout=5))                  # SIGKILL to the group, not queued
        c._prp_remote.tasker.assert_not_called()
        self.assertEqual(bytes(c._get_payload_fm_tx_buffer()), b'file data')    # no PRP byte in the transfer

    def test_session_time(self):
        c, proc = self.busy_conn()
        self.server.session.started -= 25 * 3600
        self.ends(c, proc, END_TIME)

    def test_switched_off(self):
        c, proc = self.busy_conn()
        self.cfg['admin_shell'] = False
        self.ends(c, proc, END_OFF)

    def test_revoked(self):
        c, proc = self.busy_conn()
        self.server._admin.has_admin_access = False
        self.server._next_check = 0.0                               # the D.5 recheck is due
        self.ends(c, proc, END_REVOKED)

    def test_output_limit_holds_while_prp_may_not_run(self):
        """ KOORDINATION: the output limit (admin_shell_out_kb) also cuts while prp_may_run is False: the reader
        thread of the session keeps at most out_kb of a command line, the rest is dropped and counted """
        self.cfg['admin_shell_out_kb'] = 1
        c, proc = self.busy_conn()
        self.assertFalse(gate.prp_may_run(c))
        self.shell.send('line', "head -c 4096 /dev/zero | tr '\\0' a")
        self.answer()
        session = self.server.session
        deadline = time.monotonic() + 10
        while session.dropped < 3072 and time.monotonic() < deadline:
            c._app_cron_prp()
            time.sleep(0.05)
        self.assertEqual(session.dropped, 3072)
        # A2 (efdfc23b2, D.7): each drop is told once - the answer to the line (from the output thread) may already
        # have told the client part or all of it; what it told plus what is left adds up to the limit's cut
        told = sum(int(t) for k, t in self.kinds() if k == 'dropped')
        shown = sum(len(t) for k, t in self.kinds() if k == 'out')
        data, _more, dropped = session.take(1 << 20)
        self.assertEqual(told + dropped, 3072)
        self.assertLessEqual(shown + len(data), 1024)
        self.assertIsNotNone(self.server.session)                   # within its time: the shell stays
        self.assertIsNone(proc.poll())
        self.assertEqual(bytes(c._get_payload_fm_tx_buffer()), b'file data')

    def test_conditions_hold_the_shell_stays(self):
        c, proc = self.busy_conn()
        c._app_cron_prp()
        self.assertIsNotNone(self.server.session)
        self.assertIsNone(proc.poll())


class ReapOutsideTheCron(unittest.TestCase):
    """ SECURITY>PRP-91 KANN: close() runs in the connection's cron too; a process that SIGKILL does not reap at once
    holds the caller at most REAP_NOW_S, the rest waits in a daemon thread """

    def fake(self, ends_at_once):
        from prp.prp_shell import session as ses
        proc = mock.Mock(pid=4242)
        waits = []

        def wait(timeout):
            waits.append(timeout)
            if not ends_at_once and len(waits) == 1:
                raise ses.subprocess.TimeoutExpired('sh', timeout)
            return -9
        proc.wait.side_effect = wait
        s = ses.ShellSession.__new__(ses.ShellSession)
        s._lock, s.ended, s.proc = ses.threading.Lock(), '', proc
        return ses, s, proc, waits

    def test_a_hanging_process_does_not_hold_the_caller(self):
        ses, s, proc, waits = self.fake(ends_at_once=False)
        with mock.patch.object(ses.os, 'killpg') as kill, mock.patch.object(ses.threading, 'Thread') as thread:
            s.close(ses.END_TIME)
        kill.assert_called_once_with(4242, ses.signal.SIGKILL)
        self.assertEqual(waits, [ses.REAP_NOW_S])
        proc.stdout.close.assert_not_called()                       # the reaper closes them
        kw = thread.call_args.kwargs
        self.assertTrue(kw['daemon'])
        kw['target'](*kw['args'])                                   # run the reaper here
        self.assertEqual(waits, [ses.REAP_NOW_S, ses.REAP_WAIT_S])
        proc.stdout.close.assert_called_once_with()
        proc.stdin.close.assert_called_once_with()

    def test_a_process_that_ends_at_once_is_reaped_inline(self):
        ses, s, proc, waits = self.fake(ends_at_once=True)
        with mock.patch.object(ses.os, 'killpg'), mock.patch.object(ses.threading, 'Thread') as thread:
            s.close(ses.END_TIME)
            s.close(ses.END_TIME)                                   # idempotent
        thread.assert_not_called()
        self.assertEqual(waits, [ses.REAP_NOW_S])
        proc.stdout.close.assert_called_once_with()

    def test_the_reaper_never_raises(self):
        from prp.prp_shell import session as ses
        proc = mock.Mock()
        proc.wait.side_effect = ses.subprocess.TimeoutExpired('sh', 5)
        ses._reap(proc)
        proc.wait.side_effect = RuntimeError('x')
        ses._reap(proc)
        self.assertEqual(proc.stdout.close.call_count, 2)


if __name__ == '__main__':
    unittest.main()
