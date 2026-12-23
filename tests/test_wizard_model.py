"""
Wizard framework (DEV-Wizard S0): navigation, checks, nothing written before finish(), radio rule,
probes, field checks. Tk-free; core/wizard must not import tkinter or gui.*.
"""
import os
import subprocess
import sys
import unittest

from core.wizard import checks
from core.wizard.model import (ApplyResult, Change, Choice, Field, Probe, ProbeResult, Step, Wizard,
                               WizardRun, KIND_BOOL, KIND_CHOICE, KIND_INFO, KIND_PASSWORD,
                               PROBE_FAIL, PROBE_OK, ERR_REQUIRED, STEP_PREVIEW, STEP_DONE)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Sink:
    """ Stands for the config setters: records every call. """

    def __init__(self):
        self.calls = []

    def apply(self, state, ctx):
        self.calls.append(dict(state))
        return [ApplyResult(True, 'wz_res_saved')]


def _wizard(sink, probe_fnc=None):
    steps = [
        Step('station', 't_station', fields=[
            Field('call', 'call', required=True, check=checks.check_call),
            Field('name', 'text', default='Op', check=checks.check_name),
            Field('hint', KIND_INFO, label_key='t_hint'),
        ]),
        Step('kind', 't_kind', fields=[
            Field('way', KIND_CHOICE, choices=[Choice('axip', 'c_axip', icon='axip'),
                                               Choice('later', 'c_later')]),
        ]),
        Step('axip', 't_axip', visible=lambda s: s.get('way') == 'axip', fields=[
            Field('udp', 'int', default='10093', required=True, check=checks.check_port_number),
            Field('beacon', KIND_BOOL, default=True, sends=True),
            Field('pw', KIND_PASSWORD),
        ], check=lambda s: [('udp', 'e_low', ())] if checks.to_int(s.get('udp')) == 1 else [],
             probes=[Probe('free', 'p_free', probe_fnc or (lambda s: ProbeResult(PROBE_OK)),
                           needs_ok=True)]),
    ]

    def plan(state):
        return [Change('station', 'ch_call', new=state['call']),
                Change('port', 'ch_pw', new=state.get('pw', ''), secret=True),
                Change('beacon', 'ch_beacon', new=state.get('beacon'), sends=True)]

    return Wizard('test', 't_title', steps, plan, sink.apply)


class TestNavigation(unittest.TestCase):

    def setUp(self):
        self.sink = _Sink()
        self.run = WizardRun(_wizard(self.sink))

    def test_defaults_and_required(self):
        self.assertEqual(self.run.get('name'), 'Op')
        self.assertEqual(self.run.get('way'), 'axip')    # first choice
        self.assertNotIn('hint', self.run.state)          # info fields hold no value
        self.assertFalse(self.run.next())
        self.assertEqual(self.run.errors, {'call': (ERR_REQUIRED, ())})
        self.assertEqual(self.run.current_step().id, 'station')

    def test_field_check_error(self):
        self.run.set('call', 'MD1-A-B')
        self.assertFalse(self.run.next())
        self.assertEqual(self.run.errors['call'][0], 'wz_err_call')
        self.run.set('call', 'MD1ABC')
        self.assertNotIn('call', self.run.errors)        # set() clears the error of the field
        self.assertTrue(self.run.next())
        self.assertEqual(self.run.current_step().id, 'kind')

    def test_hidden_step_skipped_both_ways(self):
        self.run.set('call', 'MD1ABC')
        self.run.next()
        self.run.set('way', 'later')
        self.assertTrue(self.run.next())
        self.assertEqual(self.run.current_step().id, STEP_PREVIEW)
        self.assertEqual(self.run.position(), (3, 4))
        self.assertTrue(self.run.back())
        self.assertEqual(self.run.current_step().id, 'kind')

    def test_back_keeps_values(self):
        self.run.set('call', 'MD1ABC')
        self.run.next()
        self.run.back()
        self.assertEqual(self.run.get('call'), 'MD1ABC')
        self.assertFalse(self.run.back())                # first step

    def test_step_check(self):
        self._to_axip()
        self.run.set('udp', '1')
        self.assertFalse(self.run.next())
        self.assertEqual(self.run.errors, {'udp': ('e_low', ())})
        self.run.set('udp', '70000')
        self.assertFalse(self.run.next())
        self.assertEqual(self.run.errors['udp'][0], 'wz_err_port_number')

    def test_goto_only_backwards(self):
        self._to_axip()
        self.assertFalse(self.run.goto(STEP_PREVIEW))
        self.assertTrue(self.run.goto('station'))
        self.assertEqual(self.run.current_step().id, 'station')

    def _to_axip(self):
        self.run.set('call', 'MD1ABC')
        self.assertTrue(self.run.next())
        self.assertTrue(self.run.next())
        self.assertEqual(self.run.current_step().id, 'axip')


class TestFinish(unittest.TestCase):

    def setUp(self):
        self.sink = _Sink()
        self.run = WizardRun(_wizard(self.sink), state={'call': 'MD1ABC', 'way': 'later'})

    def test_nothing_written_before_finish(self):
        self.assertTrue(self.run.next())
        self.assertTrue(self.run.next())
        self.assertTrue(self.run.is_preview())
        self.assertEqual(self.sink.calls, [])
        self.assertTrue(self.run.finish())
        self.assertEqual(len(self.sink.calls), 1)
        self.assertTrue(self.run.is_done())
        self.assertFalse(self.run.finish())             # only once
        self.assertEqual(len(self.sink.calls), 1)

    def test_finish_only_on_preview(self):
        self.assertFalse(self.run.finish())
        self.assertEqual(self.sink.calls, [])

    def test_cancel_writes_nothing(self):
        self.run.next()
        self.run.next()
        self.run.cancel()
        self.assertFalse(self.run.finish())
        self.assertFalse(self.run.next())
        self.assertEqual(self.sink.calls, [])

    def test_finish_rechecks_all_steps(self):
        self.run.next()
        self.run.next()
        self.run.state['call'] = 'BAD CALL!'             # changed behind the run's back
        self.assertFalse(self.run.finish())
        self.assertEqual(self.run.current_step().id, 'station')
        self.assertIn('call', self.run.errors)
        self.assertEqual(self.sink.calls, [])

    def test_apply_exception_becomes_result(self):
        def boom(state, ctx):
            raise RuntimeError('disk full')
        wiz = Wizard('x', 't', [Step('a', 't')], lambda s: [], boom)
        run = WizardRun(wiz)
        run.next()
        self.assertFalse(run.finish())
        self.assertEqual(run.results[0].text_key, 'wz_apply_error')
        self.assertEqual(run.current_step().id, STEP_DONE)

    def test_secret_masked_in_preview(self):
        self.run.state['pw'] = 'geheim'
        changes = {c.text_key: c for c in self.run.plan()}
        self.assertEqual(changes['ch_pw'].shown_new(), '••••')
        self.assertEqual(changes['ch_call'].shown_new(), 'MD1ABC')


class TestRadioRule(unittest.TestCase):

    def setUp(self):
        self.run = WizardRun(_wizard(_Sink()), state={'call': 'MD1ABC', 'beacon': True})

    def test_sends_field_off_despite_default_and_state(self):
        self.assertIs(self.run.get('beacon'), False)
        self.run.set('beacon', True)
        self.assertIs(self.run.get('beacon'), False)

    def test_only_explicit_switch_turns_on(self):
        self.run.set_sends('beacon', True)
        self.assertIs(self.run.get('beacon'), True)
        self.run.set('beacon', False)
        self.assertIs(self.run.get('beacon'), False)
        with self.assertRaises(KeyError):
            self.run.set_sends('name', True)

    def test_tick_dropped_when_a_value_changes(self):
        """hunt 22.12.: a tick belongs to the values it was given for (back, change, forward)"""
        self.run.set('way', 'axip')
        self.run.set_sends('beacon', True)
        self.run.set('way', 'axip')                      # same value (a display re-sets it): tick stays
        self.run.set('name', 'Op')
        self.assertIs(self.run.get('beacon'), True)
        self.run.set('udp', '10094')                     # a real change: tick gone, ask again
        self.assertIs(self.run.get('beacon'), False)
        self.run.set_sends('beacon', True)
        self.run.set('call', 'MD2XYZ')                   # also a change in another step
        self.assertIs(self.run.get('beacon'), False)

    def test_sends_fields_only_visible(self):
        self.run.set('way', 'later')
        self.assertEqual(self.run.sends_fields(), [])
        self.run.set('way', 'axip')
        self.assertEqual([f.key for f in self.run.sends_fields()], ['beacon'])


class TestProbes(unittest.TestCase):

    def _run(self, fnc):
        run = WizardRun(_wizard(_Sink(), fnc), state={'call': 'MD1ABC'})
        run.next()
        run.next()
        return run

    def test_failed_probe_blocks_until_override(self):
        run = self._run(lambda s: ProbeResult(PROBE_FAIL, 'p_busy', (10093,)))
        probe = run.current_step().probes[0]
        self.assertEqual(run.run_probe(probe).status, PROBE_FAIL)
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''], ('p_busy', (10093,)))
        run.override_probe('free')
        self.assertTrue(run.next())

    def test_probe_exception_is_fail(self):
        def boom(state):
            raise OSError('no device')
        run = self._run(boom)
        res = run.run_probe(run.current_step().probes[0])
        self.assertEqual((res.status, res.text_key), (PROBE_FAIL, 'wz_probe_error'))

    def test_probe_not_run_does_not_block(self):
        run = self._run(None)
        self.assertTrue(run.next())


class TestDescription(unittest.TestCase):

    def test_duplicate_keys_refused(self):
        with self.assertRaises(ValueError):
            Wizard('x', 't', [Step('a', 't', [Field('k')]), Step('b', 't', [Field('k')])],
                   lambda s: [], lambda s, c: [])
        with self.assertRaises(ValueError):
            Wizard('x', 't', [Step('a', 't'), Step('a', 't')], lambda s: [], lambda s, c: [])

    def test_unknown_kind_is_text(self):
        self.assertEqual(Field('k', 'colour').kind, 'text')


class TestChecks(unittest.TestCase):

    def test_call(self):
        for call in ('MD1ABC', 'md1abc', 'MD1ABC-15', ' MD1ABC-0 '):
            self.assertTrue(checks.is_valid_call(call), call)
        for call in ('', 'MD1-A-B', 'MD1ABC-16', 'MD1ABCDE', 'MD1ABC-', 'M', 'MD1ÄBC', None):
            self.assertFalse(checks.is_valid_call(call), call)

    def test_locator(self):
        for loc in ('JO62', 'JO62QM', 'jo62qm', 'JO62QM55', 'JO62QM55AB', 'JO62 QM'):
            self.assertTrue(checks.is_valid_locator(loc), loc)
        for loc in ('', 'J', 'JO6', 'ZZ99ZZ', 'JO62Z', 'JO62ZZ', 'JOAAQM', '1234'):
            self.assertFalse(checks.is_valid_locator(loc), loc)
        self.assertIsNone(checks.check_locator('JO62QM'))
        self.assertEqual(checks.check_locator('JO62')[0], 'wz_err_locator_short')
        self.assertEqual(checks.check_locator('ZZ99ZZ')[0], 'wz_err_locator')

    def test_port_and_host(self):
        self.assertIsNone(checks.check_port_number('10093'))
        for val in ('0', '65536', 'x', ''):
            self.assertIsNotNone(checks.check_port_number(val), val)
        for host in ('192.0.2.1', '2001:db8::1', 'localhost', 'node.example.org'):
            self.assertTrue(checks.is_valid_host(host), host)
        for host in ('', '192.0.2.300', 'bad host', '-x.example', 'a..b'):
            self.assertFalse(checks.is_valid_host(host), host)

    def test_name(self):
        self.assertIsNone(checks.check_name('Op'))
        self.assertIsNotNone(checks.check_name('a\nb'))
        self.assertIsNotNone(checks.check_name('x' * 21))


class TestNoTk(unittest.TestCase):

    def test_import_without_tk_and_gui(self):
        code = (
            "import sys\n"
            "class B:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] in ('tkinter', '_tkinter', 'gui', 'matplotlib'):\n"
            "            raise ImportError('blocked ' + name)\n"
            "sys.meta_path.insert(0, B())\n"
            "import core.wizard.model, core.wizard.checks\n"
            "print('ok')\n")
        res = subprocess.run([sys.executable, '-c', code], cwd=REPO, capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(res.stdout.strip(), 'ok', res.stderr)



class TestStaleProbe(unittest.TestCase):

    def test_answer_for_old_values_dropped(self):
        from core.wizard.model import Field, Probe, ProbeResult, Step, Wizard, PROBE_OK
        run_ref = {}

        def slow(state):
            run_ref['run'].set('x', 'new')      # the user typed while the probe ran
            return ProbeResult(PROBE_OK, 'k')
        probe = Probe('p', 'l', slow)
        wizard = Wizard('t', 't', [Step('s', 't', fields=[Field('x')], probes=[probe])], lambda s: [],
                        lambda s, c: [])
        run = WizardRun(wizard)
        run_ref['run'] = run
        res = run.run_probe(probe)
        self.assertEqual(res.status, PROBE_OK)
        self.assertNotIn('p', run.probe_results)

if __name__ == '__main__':
    unittest.main()


class TestReportAndChecklist(unittest.TestCase):
    """ W17 additions: file field kind, preview report, done page checklist. """

    def _run(self, checklist=None, report=None):
        from core.wizard.model import KIND_FILE
        steps = [Step('file', 't_file', fields=[Field('path', KIND_FILE, 't_path', required=True)])]
        wizard = Wizard('rc', 't_title', steps, lambda s: [], lambda s, c: [ApplyResult(True, 'r_ok')],
                        report=report, checklist=checklist)
        return WizardRun(wizard, state={'path': '/x/node.tnb'})

    def test_file_kind_kept(self):
        from core.wizard.model import KIND_FILE, KINDS
        self.assertIn(KIND_FILE, KINDS)
        self.assertEqual(Field('p', KIND_FILE).kind, KIND_FILE)

    def test_report(self):
        self.assertEqual(self._run().report(), '')
        self.assertEqual(self._run(report=lambda s: 'line ' + s['path']).report(), 'line /x/node.tnb')

    def test_checklist_only_after_finish(self):
        run = self._run(checklist=lambda s, r: [('Routing', ['Z. 3 PARMS 5', 'Z. 4 X']), ('empty', [])])
        self.assertEqual(run.checklist(), [])
        run.next()
        self.assertTrue(run.finish())
        self.assertEqual(run.checklist(), [('Routing', ['Z. 3 PARMS 5', 'Z. 4 X'])])     # empty groups dropped
        self.assertEqual(run.checklist_text(), 'Routing\n  [ ] Z. 3 PARMS 5\n  [ ] Z. 4 X\n')
        self.assertEqual(self._run().checklist(), [])
