"""
Wizard W4 'set up APRS' (DEV-Wizard, agreed with DEV-APRS: APRS>PLAN-WIZARD-1/-2): parts, position from
the locator, radio rule (APRS beacon and I-Gate only with the preview tick, IS->RF never), passcode never
in the preview, read-modify-write of the APRS configs, apply order like the APRS settings window, real
POPT_CFG in a temp dir. Example values: calls MD<n>xxx, locator JO62QM.
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import aprs_wizard
from core.wizard.model import KIND_PASSWORD, Probe, WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
    2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_StationCalls': ['MD1ABC']},
}
STATIONS = ['MD1ABC', 'MD2NOD']
PASSCODE = '12345'


def _ais(**kw):
    cfg = {'ais_call': '', 'ais_pass': '', 'ais_filter': 'r/0/0/99999', 'ais_loc': '', 'ais_lat': 0.0,
           'ais_lon': 0.0, 'ais_host': ('192.0.2.10', 14580), 'ais_active': False, 'aprs_beacons': {},
           'aprs_msg_keep_days': 7}     # a key the wizard does not know (DEV-APRS adds keys)
    cfg.update(kw)
    return cfg


def _igate(**kw):
    cfg = {'igate_active': True, 'igate_rf_to_is': True, 'igate_is_to_rf': False, 'igate_ports': [],
           'igate_max_distance': 80}
    cfg.update(kw)
    return cfg



def _destroy(root):
    """ addCleanup: the Tk root goes also when setUp or the test fails (a left root takes the images of
    later tests, DEV-Testwache 'image pyimageN doesn't exist') """
    try:
        root.destroy()
    except Exception:
        pass

class _FakeCfg:

    def __init__(self, ais=None, igate=None):
        self.ais = _ais() if ais is None else ais
        self.igate = _igate() if igate is None else igate
        self.log = []

    def get_CFG_aprs_ais(self):
        return copy.deepcopy(self.ais)

    def set_CFG_aprs_ais(self, data):
        self.log.append('set_ais')
        self.ais = copy.deepcopy(data)

    def get_CFG_aprs_igate(self):
        return copy.deepcopy(self.igate)

    def set_CFG_aprs_igate(self, data):
        self.log.append('set_igate')
        self.igate = copy.deepcopy(data)

    def save_MAIN_CFG_to_file(self):
        self.log.append('save')


class _FakeAis:

    def __init__(self, cfg, fail=''):
        self.cfg = cfg
        self.fail = fail

    def save_conf_to_file(self):
        if self.fail == 'save':
            raise RuntimeError('disk full')
        self.cfg.log.append('ais_save')

    def reinit(self):
        if self.fail == 'reinit':
            raise RuntimeError('aprs down')
        self.cfg.log.append('reinit')


def _sched(intervall=0):
    return {'repeat_min': intervall}


def _beacon():
    return {'be_scheduler_cfg': {}, 'be_text': '', 'be_symbol': '', 'be_from': 'NOCALL', 'be_via': '',
            'be_wide': 0, 'be_ports': [], 'be_enabled': False}


def _build(ais=None, igate=None, locator='JO62QM', settings_open=None):
    return aprs_wizard.build(_ais() if ais is None else ais, _igate() if igate is None else igate, PORTS,
                             STATIONS, locator, settings_open)


def _walk(state=None, **kw):
    run = WizardRun(_build(**kw), state=dict(state or {}))
    while not run.is_preview():
        assert run.next(), run.errors
    return run


def _apply(run, cfg, ais=None):
    return aprs_wizard.apply(run.state, {'cfg': cfg, 'ais': ais, 'backup': None,
                                         'new_beacon_cfg': _beacon, 'new_schedule': _sched})


class TestSteps(unittest.TestCase):

    def test_walk_with_defaults(self):
        run = _walk()
        self.assertEqual([s.id for s in run.visible_steps()], ['start', 'station', 'symbol', 'beacon', '_preview', '_done'])
        self.assertEqual(run.get('parts'), ['beacon'])
        self.assertEqual(run.get('aprs_call'), 'MD1ABC')
        self.assertEqual(run.get('locator'), 'JO62QM')
        self.assertEqual(run.get('symbol'), '/-')
        self.assertEqual(run.get('be_ports'), [0])      # port with an own station, never Telnet
        self.assertEqual(run.get('be_path'), 'WIDE1-1')
        self.assertFalse(run.get('enable_beacon'))

    def test_all_parts(self):
        run = _walk({'parts': ['beacon', 'is', 'igate']})
        self.assertEqual([s.id for s in run.visible_steps()],
                         ['start', 'station', 'symbol', 'beacon', 'is', 'igate', '_preview', '_done'])
        self.assertEqual(run.get('is_call'), 'MD1ABC')
        self.assertEqual(run.get('is_radius'), '50')
        self.assertFalse(run.get('is_active'))
        self.assertEqual(run.get('igate_ports'), [0, 1])
        self.assertFalse(run.get('enable_igate'))

    def test_no_part_only_station(self):
        run = _walk({'parts': []})
        self.assertEqual([s.id for s in run.visible_steps()], ['start', 'station', 'symbol', '_preview', '_done'])

    def test_virtual_ports_never_offered(self):
        self.assertEqual(aprs_wizard.radio_ports(PORTS), [0, 1])
        run = WizardRun(_build())
        step = [s for s in run.wizard.steps if s.id == 'beacon'][0]
        values = [c.value for c in step.fields[0].get_choices(run.state)]
        self.assertEqual(values, [0, 1])

    def test_locator_checks(self):
        run = WizardRun(_build(locator=''), state={'parts': []})
        run.next()
        self.assertEqual(run.current_step().id, 'station')
        self.assertFalse(run.next())
        self.assertIn('locator', run.errors)
        run.set('locator', 'JO62')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['locator'][0], 'wz_err_locator_short')     # plan W4: not dropped silently
        run.set('locator', 'ZZ99ZZ')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['locator'][0], 'wz_err_locator')
        run.set('locator', 'jo62qm')
        self.assertTrue(run.next())

    def test_ais_locator_wins(self):
        run = WizardRun(_build(ais=_ais(ais_loc='JO40AA', ais_call='MD2NOD-10'), locator='JO62QM'))
        run.next()
        self.assertEqual((run.get('locator'), run.get('aprs_call')), ('JO40AA', 'MD2NOD-10'))

    def test_beacon_needs_a_port_and_short_comment(self):
        run = WizardRun(_build(), state={'be_ports': []})
        run.next(), run.next(), run.next()
        self.assertEqual(run.current_step().id, 'beacon')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['be_ports'][0], 'wz_err_aw_choose_port')
        run.set('be_ports', [1])
        run.set('be_comment', 'x' * 41)
        self.assertFalse(run.next())
        self.assertEqual(run.errors['be_comment'], ('wz_err_text', (40,)))
        run.set('be_comment', 'PoPT-Node, QRV 2 m')
        self.assertTrue(run.next())

    def test_passcode_field(self):
        field = [f for f in _build().fields() if f.key == 'is_pass'][0]
        self.assertEqual(field.kind, KIND_PASSWORD)
        self.assertTrue(field.secret)
        self.assertIsNone(aprs_wizard.check_passcode('12345'))
        self.assertIsNone(aprs_wizard.check_passcode('-1'))
        self.assertIsNone(aprs_wizard.check_passcode(''))
        self.assertEqual(aprs_wizard.check_passcode('12a45'), ('wz_err_aw_passcode', ()))
        # the error never echoes the value
        self.assertNotIn('12a45', repr(aprs_wizard.check_passcode('12a45')))

    def test_is_probe_goes_online_only_on_request(self):
        step = [s for s in _build().steps if s.id == 'is'][0]
        probe = step.probes[0]
        self.assertTrue(probe.online)
        self.assertTrue(probe.asks_first)
        self.assertFalse(Probe('x', 'k', lambda s: None).asks_first)


class TestPlanAndNotes(unittest.TestCase):

    def test_position_and_filter(self):
        lat, lon = aprs_wizard.position('JO62QM')
        self.assertAlmostEqual(lat, 52.52, places=1)
        self.assertAlmostEqual(lon, 13.38, places=1)
        self.assertEqual(aprs_wizard.is_filter('JO62QM', '50'), f'r/{lat:.2f}/{lon:.2f}/50')
        self.assertIsNone(aprs_wizard.position('JO62'))
        self.assertEqual(aprs_wizard.is_filter('', '50'), '')

    def test_passcode_never_in_the_plan(self):
        run = _walk({'parts': ['is'], 'is_pass': PASSCODE})
        text = repr([(c.text_key, c.new, c.old, c.args) for c in run.plan()])
        self.assertNotIn(PASSCODE, text)
        self.assertIn('wz_ch_aw_is_pass_new', text)
        run = _walk({'parts': ['is']}, ais=_ais(ais_pass='54321'))
        keys = [c.text_key for c in run.plan()]
        self.assertIn('wz_ch_aw_is_pass_kept', keys)
        self.assertNotIn('54321', repr([(c.new, c.old, c.args) for c in run.plan()]))
        run = _walk({'parts': ['is']})
        self.assertIn('wz_ch_aw_is_pass_none', [c.text_key for c in run.plan()])
        self.assertIn('wz_note_aw_no_pass', [n.text_key for n in run.notes()])

    def test_is_to_rf_never_offered(self):
        run = _walk({'parts': ['igate']})
        self.assertNotIn('igate_is_to_rf', [f.key for f in run.wizard.fields()])
        is_to_rf = [c for c in run.plan() if c.text_key == 'wz_ch_aw_is_to_rf'][0]
        self.assertEqual(is_to_rf.new, '✖')
        run = _walk({'parts': ['igate']}, igate=_igate(igate_is_to_rf=True))
        self.assertIn('wz_note_aw_is_to_rf', [n.text_key for n in run.notes()])

    def test_notes(self):
        run = _walk({'parts': ['beacon', 'igate']}, ais=_ais(aprs_beacons={'MD1ABC': _beacon()}),
                    settings_open=lambda: True)
        run.set_sends('enable_igate', True)
        keys = [n.text_key for n in run.notes()]
        for key in ('wz_note_aw_radio', 'wz_note_aw_beacon_replaced', 'wz_note_aw_igate_no_is',
                    'wz_note_aw_settings_open'):
            self.assertIn(key, keys)
        self.assertTrue([n for n in run.notes() if n.text_key == 'wz_note_aw_radio'][0].radio)

    def test_passcode_warning_only_with_aprs_function(self):
        orig = aprs_wizard.passcode_fits
        try:
            aprs_wizard.passcode_fits = lambda call, code: False
            run = _walk({'parts': ['is'], 'is_pass': PASSCODE})
            self.assertIn('wz_note_aw_passcode', [n.text_key for n in run.notes()])
            aprs_wizard.passcode_fits = lambda call, code: None     # no function at DEV-APRS: no warning
            self.assertNotIn('wz_note_aw_passcode', [n.text_key for n in run.notes()])
            aprs_wizard.passcode_fits = lambda call, code: False
            run = _walk({'parts': ['is'], 'is_pass': '-1'})            # receive only: a hint, no warning
            keys = [n.text_key for n in run.notes()]
            self.assertNotIn('wz_note_aw_passcode', keys)
            self.assertIn('wz_note_aw_no_pass', keys)
        finally:
            aprs_wizard.passcode_fits = orig

    def test_real_passcode_function(self):
        try:
            from ax25aprs.aprs_passcode import passcode_matches
        except ImportError:
            self.skipTest('ax25aprs.aprs_passcode not merged yet (DEV-APRS d8e8e772)')
        import aprslib
        good = str(aprslib.passcode('MD1ABC'))
        self.assertTrue(aprs_wizard.passcode_fits('MD1ABC-10', good))
        self.assertIs(aprs_wizard.passcode_fits('MD1ABC', str((int(good) + 1) % 32768)), False)
        run = _walk({'parts': ['is'], 'is_call': 'MD1ABC-10', 'is_pass': good})
        self.assertNotIn('wz_note_aw_passcode', [n.text_key for n in run.notes()])
        self.assertNotIn(good, repr([(n.text_key, n.args) for n in run.notes()]))


class TestApply(unittest.TestCase):

    def test_radio_rule_without_ticks(self):
        cfg = _FakeCfg(ais=_ais(aprs_beacons={'MD2NOD': dict(_beacon(), be_from='MD2NOD', be_enabled=True)}))
        old_igate = copy.deepcopy(cfg.igate)
        run = _walk({'parts': ['beacon', 'igate'], 'be_comment': 'QTH Testhausen'})
        results = _apply(run, cfg)
        beacon = cfg.ais['aprs_beacons']['MD1ABC']
        self.assertFalse(beacon['be_enabled'])
        self.assertEqual((beacon['be_from'], beacon['be_symbol'], beacon['be_via'], beacon['be_wide']),
                         ('MD1ABC', '/-', 'WIDE1-1', 0))
        self.assertEqual((beacon['be_ports'], beacon['be_text'], beacon['be_scheduler_cfg']),
                         ([0], 'QTH Testhausen', {'repeat_min': 30}))
        self.assertTrue(cfg.ais['aprs_beacons']['MD2NOD']['be_enabled'])     # other beacons stay
        self.assertEqual(cfg.igate, old_igate)                                # I-Gate untouched
        self.assertNotIn('set_igate', cfg.log)
        self.assertEqual([r.text_key for r in results],
                         ['wz_res_aw_saved', 'wz_res_aw_next_start', 'wz_res_aw_beacon_off', 'wz_res_aw_igate_off'])

    def test_with_ticks(self):
        cfg = _FakeCfg(igate=_igate(igate_active=False, igate_is_to_rf=True))
        run = _walk({'parts': ['beacon', 'igate'], 'igate_ports': [1]})
        run.set_sends('enable_beacon', True)
        run.set_sends('enable_igate', True)
        _apply(run, cfg)
        self.assertTrue(cfg.ais['aprs_beacons']['MD1ABC']['be_enabled'])
        self.assertEqual((cfg.igate['igate_active'], cfg.igate['igate_rf_to_is'], cfg.igate['igate_ports']),
                         (True, True, [1]))
        self.assertTrue(cfg.igate['igate_is_to_rf'])        # never touched by the wizard (shown as a warning)
        self.assertEqual(cfg.igate['igate_max_distance'], 80)

    def test_read_modify_write_and_position(self):
        cfg = _FakeCfg()
        run = _walk({'parts': ['is'], 'is_pass': PASSCODE, 'is_radius': '25'})
        run.set('is_active', True)
        _apply(run, cfg)
        self.assertEqual(cfg.ais['aprs_msg_keep_days'], 7)        # unknown key kept
        self.assertEqual(cfg.ais['ais_host'], ('192.0.2.10', 14580))
        self.assertEqual((cfg.ais['ais_call'], cfg.ais['ais_pass'], cfg.ais['ais_active']), ('MD1ABC', PASSCODE, True))
        self.assertEqual(cfg.ais['ais_loc'], 'JO62QM')
        self.assertAlmostEqual(cfg.ais['ais_lat'], 52.52, places=1)
        self.assertTrue(cfg.ais['ais_filter'].endswith('/25'))
        self.assertEqual(cfg.ais['aprs_beacons'], {})

    def test_empty_passcode_keeps_the_old_one(self):
        cfg = _FakeCfg(ais=_ais(ais_pass='54321'))
        run = _walk({'parts': ['is']}, ais=_ais(ais_pass='54321'))
        _apply(run, cfg)
        self.assertEqual(cfg.ais['ais_pass'], '54321')

    def test_order_like_settings_window(self):
        cfg = _FakeCfg()
        results = _apply(_walk(), cfg, _FakeAis(cfg))
        self.assertEqual(cfg.log, ['ais_save', 'set_ais', 'save', 'reinit'])
        self.assertNotIn('wz_res_aw_next_start', [r.text_key for r in results])

    def test_runtime_save_fails_nothing_written(self):
        cfg = _FakeCfg()
        results = _apply(_walk(), cfg, _FakeAis(cfg, fail='save'))
        self.assertEqual(cfg.log, [])
        self.assertFalse(results[-1].ok)

    def test_reinit_fails(self):
        cfg = _FakeCfg()
        results = _apply(_walk(), cfg, _FakeAis(cfg, fail='reinit'))
        self.assertIn('save', cfg.log)
        self.assertFalse(results[-1].ok)

    def test_cancel_writes_nothing(self):
        cfg = _FakeCfg()
        before = copy.deepcopy(cfg.ais)
        run = WizardRun(_build(), ctx={'cfg': cfg, 'backup': None})
        run.next()
        run.cancel()
        self.assertEqual((cfg.ais, cfg.log), (before, []))

    def test_texts_exist(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        import re
        with open(aprs_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-zA-Z0-9_]+)'", src))):
            if key.endswith('_'):
                continue
            self.assertIn(key, STR_TABLE_WIZARD, key)
        run = WizardRun(_build())
        for field in run.wizard.fields():
            for choice in field.get_choices(run.state):
                if str(choice.label_key).startswith('wz_'):
                    self.assertIn(choice.label_key, STR_TABLE_WIZARD, choice.label_key)
        for key in ('wz_aw_menu', 'wz_sc_aprs_help', 'wz_probe_online_ask', 'wz_area_aprs', 'wz_area_aprs_beacon',
                    'wz_area_aprs_is', 'wz_area_igate'):
            self.assertIn(key, STR_TABLE_WIZARD)
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_aw_', 'wz_ch_aw_', 'wz_note_aw_', 'wz_res_aw_')):
                self.assertEqual(len({t.count('{}') for t in texts}), 1, key)


REAL_SAVE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import aprs_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
ports = {0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']}}
state = json.loads(sys.argv[2])
run = WizardRun(aprs_wizard.build(POPT_CFG.get_CFG_aprs_ais(), POPT_CFG.get_CFG_aprs_igate(), ports, ['MD1ABC'],
                                  'JO62QM'), state=state, ctx={'ais': None, 'backup': None})
while not run.is_preview():
    assert run.next(), run.errors
for key in state.get('_ticks', []):
    run.set_sends(key, True)
print('finish', run.finish(), [r.text_key for r in run.results])
POPT_CFG.close_saves()      # as PoPT at shutdown: the wizard saves in the background (R28 S1)
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
ais = POPT_CFG.get_CFG_aprs_ais()
ig = POPT_CFG.get_CFG_aprs_igate()
for call, b in sorted(ais['aprs_beacons'].items()):
    print('beacon', call, b['be_enabled'], b['be_ports'], b['be_via'], b['be_symbol'], b['be_scheduler_cfg']['repeat_min'])
print('ais', ais['ais_loc'], round(ais['ais_lat'], 1), round(ais['ais_lon'], 1), ais['ais_active'], bool(ais['ais_pass']))
print('igate', ig['igate_active'], ig['igate_rf_to_is'], ig['igate_is_to_rf'], ig['igate_ports'])
"""


class TestRealSave(unittest.TestCase):
    """ Real POPT_CFG in an empty temp dir; a second interpreter reads what the wizard saved. """

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_beacon_off_then_igate_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_SAVE, tmp, json.dumps({'parts': ['beacon'], 'be_interval': '60'}))
            self.assertIn("finish True", out)
            out = self._py(REAL_SAVE, tmp, json.dumps({'parts': ['is', 'igate'], 'is_pass': PASSCODE,
                                                       '_ticks': ['enable_igate']}))
            self.assertIn("finish True", out)
            self.assertNotIn(PASSCODE, out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("beacon MD1ABC False [0] WIDE1-1 /- 60", out)
            self.assertIn("ais JO62QM 52.5 13.4 False True", out)
            self.assertIn("igate True True False [0]", out)


class TestWindow(unittest.TestCase):
    """ Tk display: parts as check boxes, symbol tiles, passcode masked, the radio ticks only in the
    preview, the server probe does not start by itself (internet). """

    def setUp(self):
        try:
            import tkinter as tk
            self.tk = tk
            self.root = tk.Tk()
        except Exception:
            self.skipTest('Tk not available')
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.run = WizardRun(_build(), state={'parts': ['beacon', 'is', 'igate']})
        self.applied = []
        self.run.wizard.apply = lambda state, ctx: self.applied.append(dict(state)) or []
        from gui.wizard.tk_wizard import WizardWindow
        self.win = WizardWindow(self.run, master=self.root, lang=0, lang_key='')
        self.root.update_idletasks()


    def _all(self, widget, cls):
        out = []
        for child in widget.winfo_children():
            if isinstance(child, cls):
                out.append(child)
            out += self._all(child, cls)
        return out

    def test_walk(self):
        from tkinter import ttk
        checks = [str(c.cget('text')) for c in self._all(self.win._body, ttk.Checkbutton) + self._all(self.win._body, ttk.Label)]
        self.assertTrue(any('APRS-Bake' in t for t in checks), checks)
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'station')
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'symbol')
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'beacon')
        texts = [str(c.cget('text')) for c in self._all(self.win._body, ttk.Checkbutton) + self._all(self.win._body, ttk.Label)]
        self.assertFalse(any('einschalten' in t for t in texts), texts)     # sends-field not on the step
        self.win._next()
        self.assertEqual(self.run.current_step().id, 'is')
        self.assertNotIn('aprs_is', self.run.probe_results)                 # online probe: only on click
        shows = [e.cget('show') for e in self._all(self.win._body, ttk.Entry)]
        self.assertIn('•', shows)
        self.win._next()
        self.win._next()
        self.assertTrue(self.run.is_preview())
        texts = [str(c.cget('text')) for c in self._all(self.win._body, ttk.Checkbutton) + self._all(self.win._body, ttk.Label)]
        self.assertTrue(any('APRS-Bake jetzt einschalten' in t for t in texts), texts)
        self.assertTrue(any('I-Gate jetzt einschalten' in t for t in texts), texts)


if __name__ == '__main__':
    unittest.main()
