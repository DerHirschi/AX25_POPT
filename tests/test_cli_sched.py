import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
CLI SCHED (cli/cli_commands/cli_cmd_sched.py; SKIZZE_SCHEDULER §5.2, S5) on a real Planner (schedule/planner.py)
with a fake clock, the commands run in the owner thread (tick in the test). No PoPT start, no Tk.
"""
import subprocess
import sys
import unittest
from datetime import datetime

from cli_fake import LANG_EN, make_cli
from cli.cli_commands import cli_cmd_sched as S
from schedule import planner as P
from schedule.plan_rules import IntervalRule

LANG_DE = 0
NOW = datetime(2026, 12, 22, 10, 0, 0).timestamp()


class _Prov:
    source = 'test'

    def __init__(self, clock, runs, cmd=False):
        self.clock, self.runs, self.cmd = clock, runs, cmd

    def action(self, spec, trigger):
        self.runs.append((spec['eid'], trigger))
        return P.OK, ''

    def entries(self):
        out = [dict(eid='beacon:1', kind='BEACON', title='BEACON', target='MD1XXX', port_ids=(1,),
                    rule=IntervalRule(1200, self.clock), action=self.action),
               dict(eid='aprs:1', kind='APRS-BEACON', title='APRS', target='WIDE2-2', port_ids=(1, 3),
                    rule=IntervalRule(1800, self.clock), action=self.action),
               dict(eid='job:db', kind='JOB', title='DB backup', mode='observe', rule=IntervalRule(7200, self.clock))]
        if self.cmd:
            out.append(dict(eid='cmd:1', kind='CMD', title='script', rule=IntervalRule(3000, self.clock),
                            action=self.action))
        return out


class SchedBase(unittest.TestCase):
    def setUp(self):
        self.t = [NOW]
        self.runs = []
        clock = lambda: self.t[0]      # noqa: E731
        self.pl = P.Planner(cfg=dict(cmd_enabled=True), clock=clock)
        self.pl.register(_Prov(clock, self.runs, cmd=True))
        self.pl.tick(NOW)               # this thread owns the planner: commands run at once

    def set_brake(self, fnc):
        """ a test brake; since 62f4f652 the planner wants peek/take (plan_brake.make_brake) """
        try:
            from schedule.plan_brake import make_brake
        except ImportError:                 # planner before 62f4f652
            self.pl._remote_brake = fnc
            return
        self.pl._remote_brake = make_brake(fnc, self.pl._clock)

    def cli(self, sysop=True, lang=LANG_EN, planner='real', rights=()):
        c, _sent = make_cli('NODE', lang=lang, sysop=sysop, call='MD2SYS')
        tasker = c._sched_cmds._popt_handler.get_scheduled_tasker.return_value
        tasker.get_planner.return_value = self.pl if planner == 'real' else planner
        c.rights_manager.is_cli_right.side_effect = lambda call, right, *a, **k: right in rights
        c.is_unproven_guest = lambda: False
        return c

    def run_cmd(self, c, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return c._sched_cmds.cmd_sched()


class TestRead(SchedBase):
    def test_list_numbers_and_columns(self):
        c = self.cli()
        out = self.run_cmd(c)
        lines = out.strip('\r').split('\r')
        self.assertEqual(lines[0], ' # Next runs')
        self.assertTrue(lines[1].startswith(' Nr Time'), lines[1])
        self.assertIn('  1 10:20', out)
        self.assertIn('Beacon', out)
        self.assertIn('BEACON / MD1XXX / P1', out)
        self.assertIn('display only', out)              # the observed job
        self.assertTrue(all(len(x) <= 79 for x in lines), lines)
        self.assertEqual(c._sched_cmds._last, ['beacon:1', 'aprs:1', 'cmd:1', 'job:db'])

    def test_kind_filter_and_count(self):
        out = self.run_cmd(self.cli(), 'N 1 APRS')
        self.assertIn('APRS / WIDE2-2 / P1,P3', out)
        self.assertNotIn('MD1XXX', out)
        self.assertIn('see HELP SCHED', self.run_cmd(self.cli(), 'N 99'))          # out of range: usage
        self.assertIn('see HELP SCHED', self.run_cmd(self.cli(), 'N ²'))      # not an ASCII digit

    def test_detail(self):
        c = self.cli()
        self.run_cmd(c)
        out = self.run_cmd(c, 'I 1')
        self.assertIn('Next run', out)
        self.assertIn('in 20 min', out)
        self.assertIn('ID               beacon:1', out)
        self.assertIn('ok 0, skipped 0, error 0', out)
        self.assertIn('\r Last run         -\r', out)              # 7-bit, no em dash
        self.assertIn('ID               aprs:1', self.run_cmd(c, 'I aprs:1'))     # an eid works too
        self.assertIn('No entry 9.', self.run_cmd(c, 'I 9'))

    def test_history(self):
        c = self.cli()
        self.assertIn('Nothing has run since the start.', self.run_cmd(c, 'H'))
        self.pl.report('job:db', P.ERROR, 'backup: busy', ts=NOW - 60)
        self.pl.tick(NOW)
        out = self.run_cmd(c, 'H 5 JOB ERR')
        self.assertIn('DB backup', out)
        self.assertIn('error', out)
        self.assertIn('Nothing has run', self.run_cmd(c, 'H OK'))

    def test_exception_text_only_with_sys(self):
        """ SECURITY>CLI-12 S3: without SYS only the type name of an exception (no hosts, ports, paths) """
        self.pl.report('job:db', P.ERROR, "exception: OSError(113, 'no route to host 192.0.2.7:10093')", ts=NOW - 60)
        self.pl.tick(NOW)
        user = self.cli(sysop=False, rights=('sched_view',))
        for args in ('H', 'I job:db'):
            self.assertNotIn('192.0.2.7', self.run_cmd(user, args), args)
        self.assertIn('OSError', self.run_cmd(user, 'I job:db'))
        self.assertIn('OSError(113', self.run_cmd(self.cli(), 'I job:db'))      # SYS sees the full text

    def test_short_exception(self):
        self.assertEqual(S.short_exception("exception: ValueError('x/y')"), 'exception: ValueError')
        self.assertEqual(S.short_exception('exception: socket.gaierror(-2)'), 'exception: socket.gaierror')
        self.assertEqual(S.short_exception('exception: (1, 2)'), 'exception')
        self.assertEqual(S.short_exception('backup: busy'), 'backup: busy')

    def test_broken_right_is_logged(self):
        """ SECURITY>CLI-12 S2: fail closed, but not silent """
        c = self.cli(sysop=False)

        def broken(*_a, **_k):
            raise RuntimeError('db')
        c.sysop_right = broken
        with self.assertLogs(S.logger, 'ERROR'):
            self.assertIn('You lack the right sched_view.', self.run_cmd(c))

    def test_german(self):
        out = self.run_cmd(self.cli(lang=LANG_DE))
        self.assertIn(' # Nächste Termine', out)
        self.assertIn('Bake', out)

    def test_no_planner(self):
        self.assertIn('The planner is not running.', self.run_cmd(self.cli(planner=None)))


class TestRights(SchedBase):
    def test_before_sys_nothing(self):
        c = self.cli(sysop=False)
        self.assertIn('You lack the right sched_view.', self.run_cmd(c))
        self.assertIn('You lack the right sched_view.', self.run_cmd(c, 'T 1 Y'))
        self.assertEqual(self.runs, [])

    def test_view_right_reads_but_cannot_run(self):
        c = self.cli(sysop=False, rights=('sched_view',))
        self.assertIn('Next runs', self.run_cmd(c))
        self.assertIn('You lack the right sched_admin.', self.run_cmd(c, 'T 1 Y'))
        self.assertIn('You lack the right sched_admin.', self.run_cmd(c, 'S 1'))
        self.assertEqual(self.runs, [])
        self.assertIsNone(self.pl.entry('beacon:1')['suspended_until'])

    def test_unproven_guest_never(self):
        c = self.cli(sysop=False, rights=('sched_view', 'sched_admin'))
        c.is_unproven_guest = lambda: True
        self.assertIn('sched_view', self.run_cmd(c))

    def test_admin_right_needs_a_proven_call(self):
        """ RECHTE>CLI-4: sched_admin without SYS only for a proven call """
        c = self.cli(sysop=False, rights=('sched_view', 'sched_admin'))
        self.run_cmd(c)
        c.call_unproven = lambda: True
        self.assertIn('You lack the right sched_admin.', self.run_cmd(c, 'T 1 Y'))
        self.assertEqual(self.runs, [])
        c.call_unproven = lambda: False
        self.assertIn('Run: BEACON', self.run_cmd(c, 'T 1 Y'))

        def broken():
            raise RuntimeError('x')
        c.call_unproven = broken
        self.assertIn('You lack the right sched_admin.', self.run_cmd(c, 'S 1'))      # fail closed

    def test_function_rights_texts(self):
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        self.assertEqual(CLI_FUNCTION_RIGHTS['sched_view'], 'Zeitplaner: Aufgaben ansehen ohne SYS (sched_view)')
        self.assertEqual(CLI_FUNCTION_RIGHTS['sched_admin'],
                         'Zeitplaner: auslösen, aussetzen und fortsetzen ohne SYS (sched_admin)')

    def test_hidden_before_sys(self):
        from cli.cli_const import CLI_SYSOP_ONLY_CMDS
        self.assertEqual(CLI_SYSOP_ONLY_CMDS.get('SCHED'), 'sched_view')


class TestTrigger(SchedBase):
    def test_question_first_then_run(self):
        c = self.cli()
        self.run_cmd(c)
        out = self.run_cmd(c, 'T 1')
        self.assertIn('Beacon: BEACON', out)
        self.assertIn('Port: P1', out)
        self.assertIn('SCHED T 1 Y', out)
        self.assertEqual(self.runs, [])
        self.assertIn('Not run.', self.run_cmd(c, 'T 1 N'))
        self.assertEqual(self.runs, [])
        out = self.run_cmd(c, 'T 1 Y')
        self.assertIn('Run: BEACON', out)
        self.assertEqual(self.runs, [('beacon:1', 'manual:cli:MD2SYS')])
        self.assertEqual(self.pl.history(1)[0]['trigger'], 'manual:cli:MD2SYS')

    def test_german_j(self):
        c = self.cli(lang=LANG_DE)
        self.run_cmd(c)
        self.assertIn('SCHED T 1 J', self.run_cmd(c, 'T 1'))
        self.assertIn('Ausgelöst: BEACON', self.run_cmd(c, 'T 1 J'))

    def test_cmd_is_remote_forbidden(self):
        c = self.cli()
        self.run_cmd(c)
        out = self.run_cmd(c, 'T 3 Y')                  # cmd:1 is third in the list
        self.assertIn('not allowed remotely', out)
        self.assertEqual(self.runs, [])

    def test_observe_only(self):
        c = self.cli()
        self.run_cmd(c)
        self.assertIn('Not run: display only', self.run_cmd(c, 'T 4 Y'))
        self.assertIn('Not run: display only', self.run_cmd(c, 'S 4'))

    def test_remote_brake_refuses(self):
        self.set_brake(lambda eid, by: (False, 'send_brake', 60))
        c = self.cli()
        self.run_cmd(c)
        self.assertIn('Not run: send brake', self.run_cmd(c, 'T 1 Y'))
        self.assertEqual(self.runs, [])

    def test_loop_is_braked_by_the_real_brake(self):
        """ DEV-Koordination: a loop 'SCHED T 1 J' is braked (the planner's own RemoteBrake, 62f4f652) """
        try:
            from schedule.plan_brake import RemoteBrake
        except ImportError:
            self.skipTest('planner before 62f4f652')
        self.pl._remote_brake = RemoteBrake(self.pl._clock)
        c = self.cli(sysop=False, rights=('sched_view', 'sched_admin'))
        c.call_unproven = lambda: False
        self.run_cmd(c)
        self.assertIn('Run: BEACON', self.run_cmd(c, 'T 1 Y'))
        for _ in range(10):
            out = self.run_cmd(c, 'T 1 Y')
            self.assertIn('Not run: send brake', out)
            self.assertIn('Possible again', out)
        self.assertEqual(len(self.runs), 1)

    def test_retry_time_shown(self):
        self.set_brake(lambda eid, by: (False, 'send_brake', 600))
        c = self.cli()
        self.run_cmd(c)
        out = self.run_cmd(c, 'T 1 Y')
        self.assertIn('Not run: send brake', out)
        self.assertIn('Possible again in 10 min.', out)
        self.assertEqual(self.runs, [])

    def test_no_brake_fail_closed(self):
        """ SECURITY>CLI-12 M1: a planner without a send brake: T is refused, loop 'T 1 Y' sends nothing """
        self.pl._remote_brake = None
        c = self.cli()
        self.run_cmd(c)
        for _ in range(5):
            self.assertIn('the planner has no send brake', self.run_cmd(c, 'T 1 Y'))
        self.assertEqual(self.runs, [])
        self.assertIn('SCHED T 1 Y', self.run_cmd(c, 'T 1'))       # the question still works

    def test_no_call_fail_closed(self):
        c = self.cli()
        self.run_cmd(c)
        c._sched_cmds._to_call_str = ''
        c._to_call_str = ''
        self.assertIn('no send brake', self.run_cmd(c, 'T 1 Y'))
        self.assertEqual(self.runs, [])

    def test_number_without_list(self):
        self.assertIn('No entry 1.', self.run_cmd(self.cli(), 'T 1 Y'))
        self.assertEqual(self.runs, [])

    def test_bad_confirm(self):
        c = self.cli()
        self.run_cmd(c)
        self.assertIn('see HELP SCHED', self.run_cmd(c, 'T 1 X'))
        self.assertEqual(self.runs, [])


class TestSuspend(SchedBase):
    def test_suspend_and_resume(self):
        c = self.cli()
        self.run_cmd(c)
        out = self.run_cmd(c, 'S 1')
        self.assertIn('Suspended: BEACON (until further notice)', out)
        self.assertEqual(self.pl.entry('beacon:1')['suspended_until'], float('inf'))
        self.assertIn('Not run: suspended', self.run_cmd(c, 'S 1'))
        self.assertIn('Resumed: BEACON', self.run_cmd(c, 'R 1'))
        self.assertIsNone(self.pl.entry('beacon:1')['suspended_until'])
        self.assertIn('BEACON is not suspended.', self.run_cmd(c, 'R 1'))

    def test_cmd_entry_not_from_remote(self):
        """ SECURITY>CLI-12 S1: S/R of a CMD entry without SYS refused in the CLI (the planner does it too) """
        c = self.cli(sysop=False, rights=('sched_view', 'sched_admin'))
        c.call_unproven = lambda: False
        self.run_cmd(c)
        self.assertIn('not allowed remotely', self.run_cmd(c, 'S 3'))
        self.assertIsNone(self.pl.entry('cmd:1')['suspended_until'])
        self.assertIn('not allowed remotely', self.run_cmd(c, 'R 3'))
        self.assertIn('Suspended: BEACON', self.run_cmd(c, 'S 1'))      # other kinds as before

    def test_durations(self):
        self.assertEqual(S.suspend_until('2H', NOW), NOW + 7200)
        self.assertEqual(S.suspend_until('3d', NOW), NOW + 3 * 86400)
        self.assertEqual(S.suspend_until('MORGEN', NOW), datetime(2026, 12, 23).timestamp())
        self.assertIsNone(S.suspend_until('', NOW))
        for bad in ('0H', '169H', '31D', 'XH', '1W', '²H'):
            self.assertIs(S.suspend_until(bad, NOW), False, bad)

    def test_suspend_for_hours_shows_the_time(self):
        c = self.cli()
        self.run_cmd(c)
        self.assertIn('Suspended: BEACON (12:00)', self.run_cmd(c, 'S 1 2H'))
        self.assertIn('see HELP SCHED', self.run_cmd(c, 'S 1 200H'))


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        from cfg.string_tab_stationtext import STR_TABLE_STATIONTEXT as T
        keys = [k for k in T if k.startswith('cli_sched_')]
        self.assertEqual(len(keys), 21)
        for k in keys:
            self.assertEqual(len(T[k]), 11, k)
            for i, text in enumerate(T[k]):
                self.assertEqual(text.count('{'), T[k][1].count('{'), (k, i))
                self.assertLessEqual(len(text), 76, (k, i))

    def test_help_pages(self):
        import os
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'help')
        for lang in ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp'):
            with open(os.path.join(base, lang, 'sched.txt'), encoding='utf-8') as f:
                lines = f.read().split('\n')
            self.assertTrue(all(len(x) <= 79 for x in lines), lang)
            self.assertEqual(sum(1 for x in lines if x.startswith('@syntax')), 8, lang)    # + PAUSE|RESUME (B5)


class TestNoTk(unittest.TestCase):
    def test_module_imports_no_gui(self):
        """ the CLI never imports gui/ (gui/__init__.py loads matplotlib with TkAgg) """
        code = ('import sys, cli; import cli.cli_commands.cli_cmd_sched; '
                'bad = sorted(m for m in sys.modules if m == "gui" or m.startswith(("gui.", "tkinter", "matplotlib"))); '
                'print(",".join(bad))')
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        self.assertEqual(out.stdout.strip(), '')



class PausePlanner:
    """ the B5 surface of schedule/planner.Planner (2272b691) on top of the real planner """
    def __init__(self, real, forbid_cli=True):
        self.real, self.forbid_cli, self.by, self.calls = real, forbid_cli, None, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def pause_all(self, by='gui'):
        self.calls.append(('pause', by))
        if self.forbid_cli and by.startswith('cli:'):
            return False, 'remote_forbidden'
        self.by = by
        return True, ''

    def resume_all(self, by='gui'):
        self.calls.append(('resume', by))
        if self.forbid_cli and by.startswith('cli:'):
            return False, 'remote_forbidden'
        self.by = None
        return True, ''

    def is_paused_all(self):
        return self.by is not None

    def paused_by(self):
        return self.by


class TestPauseAll(SchedBase):
    """ B5 (SCHEDULER>CLI-9): SCHED PAUSE / SCHED RESUME and the head line while paused """
    def test_list_shows_the_pause(self):
        pp = PausePlanner(self.pl)
        c = self.cli(planner=pp)
        self.assertNotIn('Planner paused', self.run_cmd(c))
        pp.by = 'gui'
        self.assertIn('Planner paused (by gui).', self.run_cmd(c))

    def test_core_refuses_from_the_cli(self):
        pp = PausePlanner(self.pl)
        c = self.cli(planner=pp)
        self.assertIn('Only at the station (GUI) or by restarting PoPT.', self.run_cmd(c, 'PAUSE'))
        self.assertFalse(pp.is_paused_all())
        self.assertEqual(pp.calls, [('pause', 'cli:MD2SYS')])

    def test_pause_and_resume_when_the_core_allows(self):
        pp = PausePlanner(self.pl, forbid_cli=False)
        c = self.cli(planner=pp)
        self.assertIn('nothing starts until SCHED RESUME', self.run_cmd(c, 'PAUSE'))
        self.assertTrue(pp.is_paused_all())
        self.assertIn('Planner paused (by cli:MD2SYS).', self.run_cmd(c))
        self.assertIn('Planner runs again.', self.run_cmd(c, 'RESUME'))
        self.assertFalse(pp.is_paused_all())                    # counter-check

    def test_audit_for_pause_and_resume(self):
        """ SECURITY>SCHEDULER-3: get_security().audit('scheduler', 'pause'|'resume', call=CALL) """
        from unittest.mock import MagicMock, patch
        pp = PausePlanner(self.pl, forbid_cli=False)
        c = self.cli(planner=pp)
        sec = MagicMock()
        with patch('core.security.get_security', return_value=sec):
            self.run_cmd(c, 'PAUSE')
            self.run_cmd(c, 'RESUME')
        self.assertEqual([x.args for x in sec.audit.call_args_list], [('scheduler', 'pause'), ('scheduler', 'resume')])
        self.assertEqual(sec.audit.call_args.kwargs, {'call': 'MD2SYS'})
        sec.reset_mock()
        pp.forbid_cli = True
        with patch('core.security.get_security', return_value=sec):
            self.run_cmd(c, 'RESUME')                           # refused by the core: no audit
        sec.audit.assert_not_called()

    def test_remote_lock_no_resume(self):
        """ Security condition 1: remote lock on (sysop_right False) or a failing check -> nothing changes """
        pp = PausePlanner(self.pl, forbid_cli=False)
        pp.by = 'gui'
        c = self.cli(planner=pp)
        c.sysop_right = lambda right=None, *a, **k: right != 'sched_admin'   # reading stays, admin locked
        self.assertIn('You lack the right sched_admin', self.run_cmd(c, 'RESUME'))

        def boom(right=None, *a, **k):
            if right == 'sched_admin':
                raise RuntimeError('x')
            return True
        c.sysop_right = boom
        self.assertIn('You lack the right sched_admin', self.run_cmd(c, 'RESUME'))
        self.assertEqual(pp.calls, [])
        self.assertTrue(pp.is_paused_all())

    def test_needs_the_admin_right(self):
        pp = PausePlanner(self.pl, forbid_cli=False)
        c = self.cli(sysop=False, planner=pp, rights=('sched_view',))
        self.assertIn('You lack the right sched_admin', self.run_cmd(c, 'PAUSE'))
        self.assertEqual(pp.calls, [])

    def test_real_planner(self):
        """ the real planner: RESUME from the CLI is always refused; PAUSE from the CLI since 74cbf5d1 """
        if not hasattr(self.pl, 'pause_all'):
            self.skipTest('planner without pause_all')
        c = self.cli()
        out = self.run_cmd(c, 'PAUSE')
        if self.pl.is_paused_all():
            self.assertIn('nothing starts until SCHED RESUME', out)
            self.assertIn('Planner paused (by cli:MD2SYS).', self.run_cmd(c))
        else:
            self.assertIn('Only at the station (GUI) or by restarting PoPT.', out)
        out = self.run_cmd(c, 'RESUME')                          # allowed since 1c262942
        self.assertTrue('Planner runs again.' in out or 'Only at the station (GUI)' in out, out)
        self.pl.resume_all(by='gui')
        self.assertFalse(self.pl.is_paused_all())

    def test_old_core_without_pause(self):
        class Old:
            def __init__(self, real):
                self.real = real

            def __getattr__(self, name):
                if name in ('pause_all', 'resume_all', 'is_paused_all', 'paused_by'):
                    raise AttributeError(name)
                return getattr(self.real, name)
        c = self.cli(planner=Old(self.pl))
        self.assertIn('This planner cannot pause.', self.run_cmd(c, 'PAUSE'))
        self.assertNotIn('Planner paused', self.run_cmd(c))
        self.assertIn('SCHED [N|H]', self.run_cmd(c, 'PAUSE 1'))     # with a number: usage


if __name__ == '__main__':
    unittest.main()
