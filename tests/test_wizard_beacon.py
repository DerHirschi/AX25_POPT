"""
Wizard W3 'set up a beacon' (DEV-Wizard): steps, calls of the port, destination/via/text checks,
radio rule (saved switched off without the tick), apply through the config setters (fake and real),
the core rebuilds its beacon tasks. Example values: calls MD<n>xxx.
"""
import datetime
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import beacon_wizard
from core.wizard.model import KIND_MEMO, WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_StationCalls': ['MD1ABC', 'MD2NOD']},
    1: {'parm_PortName': 'AXIP', 'parm_StationCalls': ['MD2NOD']},
    2: {'parm_PortName': 'Leer', 'parm_StationCalls': []},
}
STATIONS = ['MD1ABC', 'MD2NOD', 'MD3XYZ']


class _FakeCfg:

    def __init__(self, beacons=None):
        self.beacons = list(beacons or [])
        self.saves = 0

    def get_Beacon_tasks(self):
        return list(self.beacons)

    def set_Beacon_tasks(self, data):
        self.beacons = list(data)

    def save_MAIN_CFG_to_file(self):
        self.saves += 1


class _FakeCore:

    def __init__(self, fail=False):
        self.reinit = 0
        self.fail = fail

    def reinit_beacon_task(self):
        if self.fail:
            raise RuntimeError('scheduler down')
        self.reinit += 1


def _ctx(cfg, core=None):
    return {'cfg': cfg, 'popt_handler': core, 'backup': None}


def _build(ports=None, stations=None, beacons=None, switch=True, settings_open=None):
    return beacon_wizard.build(PORTS if ports is None else ports, STATIONS if stations is None else stations,
                               beacons, switch, settings_open)


def _walk(state=None, ctx=None, **kw):
    run = WizardRun(_build(**kw), state=state or {}, ctx=ctx)
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


class TestSteps(unittest.TestCase):

    def test_walk_with_defaults(self):
        run = _walk()
        self.assertEqual([s.id for s in run.visible_steps()],
                         ['port', 'call', 'dest', 'text', 'interval', '_preview', '_done'])
        self.assertEqual(run.get('port_id'), 0)
        self.assertEqual(run.get('own_call'), 'MD1ABC')
        self.assertEqual(run.get('dest_call'), 'BEACON')
        self.assertEqual(run.get('text'), 'MD1ABC - $ver')
        self.assertEqual(run.get('interval'), '30')
        self.assertFalse(run.get('enable_now'))
        text_field = run.wizard.steps[3].fields[0]
        self.assertEqual((text_field.kind, text_field.max_len), (KIND_MEMO, 256))
        # the counter counts like the check: filled-in $ver and wrapped lines
        self.assertEqual(text_field.length('x' * 100, run.state), 101)
        self.assertGreater(text_field.length('$ver', run.state), 4)

    def test_calls_follow_port(self):
        run = WizardRun(_build(), state={'port_id': 1})
        run.next()
        self.assertEqual(run.current_step().id, 'call')
        self.assertEqual([c.value for c in run.current_step().fields[0].get_choices(run.state)], ['MD2NOD'])
        self.assertEqual(run.get('own_call'), 'MD2NOD')
        # a port without stations offers all own stations
        self.assertEqual(beacon_wizard.port_calls(PORTS, 2, STATIONS), STATIONS)
        # the text default follows the call until the user types
        run.next()
        run.next()
        self.assertEqual(run.get('text'), 'MD2NOD - $ver')

    def test_first_port_with_station_is_default(self):
        ports = {0: {'parm_PortName': 'Leer', 'parm_StationCalls': []}, 3: dict(PORTS[1])}
        self.assertEqual(WizardRun(_build(ports=ports)).get('port_id'), 3)

    def test_no_port_no_station(self):
        run = WizardRun(_build(ports={}))
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_bw_no_port')
        run = WizardRun(_build(stations=[]))
        self.assertTrue(run.next())
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_bw_no_station')

    def test_dest_and_via_checks(self):
        for state, key, err in (({'dest_call': ''}, 'dest_call', 'wz_err_required'),
                                ({'dest_call': 'MD1-A-B'}, 'dest_call', 'wz_err_call'),
                                ({'via': 'MD2DIG MD1-A-B'}, 'via', 'wz_err_call'),
                                ({'via': ' '.join(f'MD{i}DIG' for i in range(1, 10))}, 'via', 'wz_err_bw_vias')):
            run = WizardRun(_build(), state=state)
            run.next(), run.next()
            self.assertEqual(run.current_step().id, 'dest')
            self.assertFalse(run.next(), state)
            self.assertEqual(run.errors[key][0], err, state)
        for dest in ('BEACON', 'ID', 'CQ', 'QST', 'md1abc-3'):
            self.assertIsNone(beacon_wizard.checks.check_call(dest), dest)
        self.assertEqual(beacon_wizard.vias(' md2dig, MD3DIG-1 '), ['MD2DIG', 'MD3DIG-1'])

    def test_text_checks(self):
        run = WizardRun(_build(), state={'text': ''})
        for _ in range(3):
            run.next()
        self.assertEqual(run.current_step().id, 'text')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['text'][0], 'wz_err_required')
        run.set('text', 'Ä\n' * 85 + 'Ä')   # 257 bytes in UTF-8 (2 per Ä, line ends as \r)
        self.assertFalse(run.next())
        self.assertEqual(run.errors['text'], ('wz_err_bw_text_long', (257, 256)))
        run.set('text', ('x' * 63 + '\n') * 4)     # 256 bytes, short lines: nothing wrapped
        self.assertTrue(run.next())
        # long lines are wrapped at 79 characters as BeaconTask sends them: the break counts
        self.assertEqual(beacon_wizard.text_bytes('x' * 100), 101)

    def test_expand_text(self):
        now = datetime.datetime(2026, 12, 20, 21, 5, 0)
        out = beacon_wizard.expand_text('MD1ABC $ver\n$date $time port $portNr $uptime', 2, now=now, ver='2.0')
        self.assertEqual(out, 'MD1ABC PoPT 2.0\r20.12.2026 21:05:00 port 2 $uptime')
        # $ver is counted with the real version, not with the four letters
        self.assertGreater(beacon_wizard.text_bytes('$ver'), 4)


class TestNotes(unittest.TestCase):

    def _keys(self, run):
        return [n.text_key for n in run.notes()]

    def test_radio_note_always(self):
        run = _walk()                     # '$ver' is filled in already: no variables note
        self.assertEqual(self._keys(run), ['wz_note_bw_radio'])
        self.assertTrue(run.notes()[0].radio)
        run = _walk({'text': 'up $uptime'})
        self.assertEqual(self._keys(run), ['wz_note_bw_radio', 'wz_note_bw_vars'])
        self.assertEqual([f.key for f in run.sends_fields()], ['enable_now'])

    def test_switch_off_same_and_open_settings(self):
        old = {'port_id': 0, 'own_call': 'MD1ABC', 'dest_call': 'BEACON'}
        run = _walk({'text': 'MD1ABC QTH Testhausen'}, beacons=[old], switch=False, settings_open=lambda: True)
        self.assertEqual(self._keys(run), ['wz_note_bw_radio', 'wz_note_bw_switch_off', 'wz_note_bw_same',
                                           'wz_note_bw_settings_open'])

    def test_plan(self):
        run = _walk({'via': 'md2dig', 'interval': '60', 'text': 'Hallo\nWelt'})
        plan = {c.text_key: c for c in run.plan()}
        self.assertEqual(plan['wz_ch_bw_from_to'].new, 'MD1ABC > BEACON via MD2DIG')
        self.assertEqual(plan['wz_ch_bw_interval'].new, '60')
        self.assertEqual(plan['wz_ch_bw_text'].new, 'Hallo\nWelt')
        self.assertEqual(plan['wz_ch_bw_text'].args, (10, 256))
        self.assertEqual(plan['wz_ch_bw_state'].new, '✖')
        self.assertEqual({c.area for c in run.plan()}, {'beacon'})


class TestApply(unittest.TestCase):

    def test_saved_switched_off_without_tick(self):
        cfg, core = _FakeCfg([{'own_call': 'MD3XYZ'}]), _FakeCore()
        run = _walk({'via': 'MD2DIG', 'interval': '20', 'text': 'MD1ABC\r\nQTH'}, ctx=_ctx(cfg, core))
        run.set('enable_now', True)       # set() never switches on a sends-field
        self.assertTrue(run.finish(), run.results)
        self.assertEqual([r.text_key for r in run.results], ['wz_res_bw_saved', 'wz_res_bw_off'])
        self.assertEqual(cfg.saves, 1)
        self.assertEqual(core.reinit, 1)
        self.assertEqual(len(cfg.beacons), 2)
        self.assertEqual(cfg.beacons[0], {'own_call': 'MD3XYZ'})    # old beacon untouched
        new = cfg.beacons[1]
        self.assertFalse(new['is_enabled'])
        self.assertEqual((new['port_id'], new['own_call'], new['dest_call'], new['via_calls']),
                         (0, 'MD1ABC', 'BEACON', ['MD2DIG']))
        self.assertEqual((new['typ'], new['text'], new['task_typ']), ('Text', 'MD1ABC\nQTH', 'BEACON'))
        self.assertEqual(new['scheduler_cfg']['repeat_min'], 20)
        self.assertTrue(new['scheduler_cfg']['set_interval'])

    def test_switched_on_with_tick(self):
        cfg, core = _FakeCfg(), _FakeCore()
        run = _walk(ctx=_ctx(cfg, core))
        run.set_sends('enable_now', True)
        self.assertTrue(run.finish(), run.results)
        self.assertTrue(cfg.beacons[0]['is_enabled'])
        self.assertEqual(run.results[-1].text_key, 'wz_res_bw_on')
        self.assertEqual(run.results[-1].args, (30,))

    def test_without_core_and_core_error(self):
        cfg = _FakeCfg()
        run = _walk(ctx=_ctx(cfg, None))
        self.assertTrue(run.finish())
        self.assertEqual(len(cfg.beacons), 1)
        cfg = _FakeCfg()
        run = _walk(ctx=_ctx(cfg, _FakeCore(fail=True)))
        self.assertFalse(run.finish())
        self.assertEqual(run.results[-1].text_key, 'wz_apply_error')
        self.assertEqual(len(cfg.beacons), 1)      # saved; the beacon runs after the next start

    def test_cancel_writes_nothing(self):
        cfg = _FakeCfg()
        run = _walk(ctx=_ctx(cfg, _FakeCore()))
        run.cancel()
        self.assertFalse(run.finish())
        self.assertEqual((cfg.beacons, cfg.saves), ([], 0))

    def test_texts_exist(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        import re
        with open(beacon_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-z0-9_]+)'", src))):
            if key == 'wz_bw_min_':
                continue
            self.assertIn(key, STR_TABLE_WIZARD, key)
        for minutes in beacon_wizard.INTERVALS:
            self.assertIn('wz_bw_min_' + minutes, STR_TABLE_WIZARD)
        self.assertIn('wz_area_beacon', STR_TABLE_WIZARD)
        self.assertIn('wz_bw_menu', STR_TABLE_WIZARD)


REAL_SAVE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import beacon_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
ports = {0: {'parm_PortName': 'Modem', 'parm_StationCalls': ['MD1ABC']}}
run = WizardRun(beacon_wizard.build(ports, ['MD1ABC'], POPT_CFG.get_Beacon_tasks()), state=json.loads(sys.argv[2]),
                ctx={'popt_handler': None})
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
POPT_CFG.close_saves()      # as PoPT at shutdown: the wizard saves in the background (R28 S1)
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
for b in POPT_CFG.get_Beacon_tasks():
    print('beacon', b['port_id'], b['own_call'], b['dest_call'], b['is_enabled'], b['scheduler_cfg']['repeat_min'],
          repr(b['text']))
"""


class TestRealSave(unittest.TestCase):
    """ Real POPT_CFG in an empty temp dir: two wizard runs add two beacons, a second interpreter reads them. """

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_two_beacons(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_SAVE, tmp, json.dumps({'text': 'MD1ABC QTH Testhausen'}))
            self.assertIn("finish True", out)
            self.assertIn("'wz_res_bw_saved', 'wz_res_bw_off'", out)
            out = self._py(REAL_SAVE, tmp, json.dumps({'dest_call': 'ID', 'interval': '60'}))
            self.assertIn("'wz_res_bw_saved', 'wz_res_bw_off'", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("beacon 0 MD1ABC BEACON False 30 'MD1ABC QTH Testhausen'", out)
            self.assertIn("beacon 0 MD1ABC ID False 60 'MD1ABC - $ver'", out)


class TestNoTk(unittest.TestCase):

    def test_core_part_without_tk(self):
        code = ('import sys\n'
                'class Block:\n'
                '    def find_spec(self, name, path=None, target=None):\n'
                '        if name.split(".")[0] in ("tkinter", "_tkinter", "gui", "matplotlib"):\n'
                '            raise ImportError("blocked " + name)\n'
                'sys.meta_path.insert(0, Block())\n'
                'from core.wizard import beacon_wizard\n'
                'from core.wizard.model import WizardRun\n'
                'run = WizardRun(beacon_wizard.build({0: {"parm_StationCalls": ["MD1ABC"]}}, ["MD1ABC"]))\n'
                'print("ok", len(run.wizard.steps), beacon_wizard.text_bytes("$ver") > 4)\n')
        out = subprocess.run([sys.executable, '-c', code], cwd=REPO, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), 'ok 5 True')


if __name__ == '__main__':
    unittest.main()
