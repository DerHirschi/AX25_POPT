"""
Wizard W1 'first start' (DEV-Wizard S2): steps per way, preview, apply through the config setters
and console_setup.save_setup, cancel writes nothing. The real save runs in a fresh interpreter in an
empty temp dir (PoPT writes data/ relative to the working dir).
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import first_start
from core.wizard.model import WizardRun, STEP_PREVIEW

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _FakeCfg:

    def __init__(self, ports=None):
        self.ports = dict(ports or {})
        self.style = None
        self.port_saves = 0

    def save_PORT_CFG_to_file(self):
        self.port_saves += 1

    def get_port_CFGs(self):
        return dict(self.ports)

    def set_port_CFG_fm_id(self, port_id, cfg):
        if not cfg.get('parm_PortTyp'):
            return False
        self.ports[port_id] = dict(cfg)
        return True

    def set_guiCFG_style_name(self, name):
        self.style = name


class _Saver:

    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def __call__(self, call, name='', locator='', qth='', lang=None):
        self.calls.append(dict(call=call, name=name, locator=locator, qth=qth, lang=lang))
        return self.ok


def _ctx(cfg=None, saver=None):
    return dict(cfg=cfg or _FakeCfg(), save_setup=saver or _Saver(), new_port_cfg=lambda: {'parm_TXD': 400},
                backup=None)


def _walk(state):
    """ Run through every step with the given state, returns the run on the preview. """
    run = WizardRun(first_start.build(themes=['clam', 'alt'], cur_theme='clam', cur_lang=0), state=state)
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


class TestSteps(unittest.TestCase):

    def test_visible_steps_per_way(self):
        expect = {
            'serial': ['welcome', 'station', 'modules', 'way', 'port_serial'],     # N131 M3: view step
            'modem': ['welcome', 'station', 'modules', 'way', 'port_modem'],
            'axip': ['welcome', 'station', 'modules', 'way', 'port_axip'],
            'later': ['welcome', 'station', 'modules', 'way'],
        }
        for way, steps in expect.items():
            run = WizardRun(first_start.build(), state={'way': way})
            self.assertEqual([s.id for s in run.visible_steps()][:-2], steps, way)

    def test_defaults(self):
        run = WizardRun(first_start.build(cur_lang=2, cur_locator='JO62QM'))
        self.assertEqual(run.get('lang'), 2)
        self.assertEqual(run.get('way'), first_start.WAY_MODEM)
        self.assertEqual(run.get('modem_host'), '127.0.0.1')
        self.assertEqual(run.get('modem_port'), '8001')
        self.assertEqual(run.get('locator'), 'JO62QM')

    def test_station_errors_block(self):
        run = WizardRun(first_start.build(), state={'call': 'MD1-A-B', 'locator': 'JO62'})
        run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors['call'][0], 'wz_err_call')
        self.assertEqual(run.errors['locator'][0], 'wz_err_locator_short')

    def test_serial_needs_device(self):
        run = WizardRun(first_start.build(), state={'call': 'MD1ABC', 'way': 'serial'})
        run.next(); run.next(); run.next(); run.next()          # N131 M3: + the view step
        self.assertEqual(run.current_step().id, 'port_serial')
        self.assertFalse(run.next())
        self.assertIn('serial_dev', run.errors)
        run.set('serial_dev', '/dev/ttyUSB0')
        self.assertTrue(run.next())
        self.assertEqual(run.current_step().id, STEP_PREVIEW)

    def test_port_name_required(self):
        run = WizardRun(first_start.build(), state={'call': 'MD1ABC', 'way': 'axip', 'port_name_a': ' '})
        run.next(); run.next(); run.next(); run.next()          # N131 M3: + the view step
        self.assertFalse(run.next())
        self.assertIn('port_name_a', run.errors)


class TestPortValues(unittest.TestCase):

    def test_values(self):
        self.assertEqual(first_start.port_values({'way': 'serial', 'serial_dev': '/dev/ttyUSB0', 'serial_baud': '9600',
                                                  'port_name': 'TNC'}),
                         ('KISSSER', ('/dev/ttyUSB0', 9600), 'TNC', 9600))
        self.assertEqual(first_start.port_values({'way': 'modem', 'modem_host': '192.0.2.10', 'modem_port': '10093',
                                                  'port_name_m': 'Modem'}),
                         ('KISSTCP', ('192.0.2.10', 10093), 'Modem', 1200))
        self.assertEqual(first_start.port_values({'way': 'axip', 'axip_port': '10093', 'port_name_a': 'AXIP'}),
                         ('AXIP', ('0.0.0.0', 10093), 'AXIP', 115200))
        self.assertIsNone(first_start.port_values({'way': 'later'}))

    def test_free_port_id(self):
        self.assertEqual(first_start.free_port_id({}), 0)
        self.assertEqual(first_start.free_port_id({0: {}, 1: {}, 3: {}}), 2)
        self.assertIsNone(first_start.free_port_id({i: {} for i in range(10)}))

    def test_build_port_cfg(self):
        cfg = first_start.build_port_cfg({'way': 'modem', 'modem_host': '127.0.0.1', 'modem_port': '8001',
                                          'port_name_m': 'Modem', 'call': 'md1abc'}, 0, {'parm_TXD': 400})
        self.assertEqual(cfg['parm_PortTyp'], 'KISSTCP')
        self.assertEqual(cfg['parm_PortParm'], ('127.0.0.1', 8001))
        self.assertEqual(cfg['parm_StationCalls'], ['MD1ABC'])
        self.assertTrue(cfg['parm_kiss_is_on'])
        self.assertEqual(cfg['parm_TXD'], 400)
        axip = first_start.build_port_cfg({'way': 'axip', 'axip_port': '10093', 'call': 'MD1ABC'}, 1, {})
        self.assertFalse(axip['parm_kiss_is_on'])


class TestApply(unittest.TestCase):

    STATE = {'call': 'md1abc', 'name': 'Max', 'locator': 'jo62qm', 'qth': 'Musterstadt', 'way': 'modem', 'lang': 0}

    def test_plan(self):
        run = _walk(dict(self.STATE))
        keys = [c.text_key for c in run.plan()]
        self.assertEqual(keys, ['wz_ch_lang', 'wz_ch_call', 'wz_ch_name', 'wz_ch_locator', 'wz_ch_qth', 'wz_ch_mod_all',
                                'wz_ch_port'])           # N131 M3: the view (default 'all')
        self.assertEqual(run.sends_fields(), [])
        later = _walk(dict(self.STATE, way='later'))
        self.assertIn('wz_ch_no_port', [c.text_key for c in later.plan()])

    def test_finish_writes_port_and_station(self):
        cfg, saver = _FakeCfg({0: {'parm_PortTyp': 'AXIP'}}), _Saver()
        run = _walk(dict(self.STATE))
        run.ctx = _ctx(cfg, saver)
        self.assertEqual(cfg.ports.keys(), {0})
        self.assertTrue(run.finish())
        self.assertEqual(sorted(cfg.ports), [0, 1])
        self.assertEqual(cfg.ports[1]['parm_PortParm'], ('127.0.0.1', 8001))
        self.assertEqual(cfg.port_saves, 1)
        self.assertEqual(saver.calls, [dict(call='MD1ABC', name='Max', locator='JO62QM', qth='Musterstadt', lang=0)])
        self.assertEqual(cfg.style, 'clam')
        self.assertEqual([r.text_key for r in run.results], ['wz_res_station', 'wz_res_port'])

    def test_station_fail_no_port(self):
        cfg = _FakeCfg()
        run = _walk(dict(self.STATE))
        run.ctx = _ctx(cfg, _Saver(ok=False))
        self.assertFalse(run.finish())
        self.assertEqual([r.text_key for r in run.results], ['wz_res_station_fail'])
        self.assertEqual((cfg.ports, cfg.port_saves), ({}, 0))      # review R17 S1: no port without station

    def test_second_run_updates_same_port(self):
        cfg = _FakeCfg({0: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('127.0.0.1', 8001), 'parm_TXD': 250},
                        1: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093)}})
        run = _walk(dict(self.STATE, port_name_m='Direwolf'))
        run.ctx = _ctx(cfg)
        self.assertTrue(run.finish())
        self.assertEqual(sorted(cfg.ports), [0, 1])
        self.assertEqual(cfg.ports[0]['parm_TXD'], 250)               # own settings of the port stay

    def test_existing_port_keeps_name_and_baud(self):
        """ review R18 NIT: name and baud of an existing port stay; localhost = 127.0.0.1 """
        cfg = _FakeCfg({0: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('localhost', 8001),
                            'parm_PortName': 'DW', 'parm_baud': 9600}})
        run = _walk(dict(self.STATE, port_name_m='Direwolf'))
        run.ctx = _ctx(cfg)
        self.assertTrue(run.finish())
        self.assertEqual(sorted(cfg.ports), [0])
        self.assertEqual((cfg.ports[0]['parm_PortName'], cfg.ports[0]['parm_baud']), ('DW', 9600))

    def test_existing_port_keeps_its_data(self):
        """ review R17b S1: stations are only added, multi-master and multicast stay """
        cfg = _FakeCfg({0: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('127.0.0.1', 8001),
                            'parm_StationCalls': ['MD2NOD', 'MD3BBS'], 'parm_kiss_multi_master': 2,
                            'parm_axip_Multicast': True}})
        run = _walk(dict(self.STATE))
        run.ctx = _ctx(cfg)
        self.assertTrue(run.finish())
        port = cfg.ports[0]
        self.assertEqual(port['parm_StationCalls'], ['MD2NOD', 'MD3BBS', 'MD1ABC'])
        self.assertEqual((port['parm_kiss_multi_master'], port['parm_axip_Multicast']), (2, True))
        cfg.ports[0]['parm_StationCalls'] = ['MD1ABC']
        run = _walk(dict(self.STATE))
        run.ctx = _ctx(cfg)
        self.assertTrue(run.finish())
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD1ABC'])     # not doubled

    def test_theme_taken_back_if_station_fails(self):
        cfg = _FakeCfg()
        cfg.style = 'alt'
        cfg.get_guiCFG_style_name = lambda: cfg.style
        run = _walk(dict(self.STATE, theme='clam'))
        run.ctx = _ctx(cfg, _Saver(ok=False))
        run.finish()
        self.assertEqual(cfg.style, 'alt')

    def test_notes(self):
        self.assertEqual([n.text_key for n in _walk(dict(self.STATE, way='serial', serial_dev='/dev/ttyUSB0')).notes()],
                         ['wz_note_kiss_init'])
        axip = _walk(dict(self.STATE, way='axip')).notes()
        self.assertEqual((axip[0].text_key, axip[0].args), ('wz_note_axip_all', ('10093',)))
        self.assertEqual(_walk(dict(self.STATE, way='later')).notes(), [])

    def test_cancel_writes_nothing(self):
        cfg, saver = _FakeCfg(), _Saver()
        run = _walk(dict(self.STATE))
        run.ctx = _ctx(cfg, saver)
        run.cancel()
        self.assertFalse(run.finish())
        self.assertEqual((cfg.ports, saver.calls, cfg.style, cfg.port_saves), ({}, [], None, 0))


REAL_SAVE = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import first_start
from core.wizard.model import WizardRun
run = WizardRun(first_start.build(themes=['clam'], cur_theme='clam', cur_lang=0), state=json.loads(sys.argv[2]))
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
'''

REAL_READ = r'''
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
port = POPT_CFG.get_port_CFG_fm_id(0)
stat = POPT_CFG.get_stat_CFG_fm_call('MD1ABC')
print('read', POPT_CFG.get_first_setup(), port.get('parm_PortTyp'), tuple(port.get('parm_PortParm')),
      port.get('parm_StationCalls'), bool(stat), POPT_CFG.get_guiCFG_locator(), POPT_CFG.get_guiCFG_language())
'''


class TestRealSave(unittest.TestCase):
    """ Saves with the real POPT_CFG in an empty temp dir, reads it back in a second interpreter. """

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_save_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            state = dict(TestApply.STATE, way='axip', axip_port='10093')
            out = self._py(REAL_SAVE, tmp, json.dumps(state))
            self.assertIn("finish True ['wz_res_station', 'wz_res_port']", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("read True AXIP ('0.0.0.0', 10093) ['MD1ABC'] True JO62QM 0", out)
            self.assertFalse(os.path.isdir(os.path.join(tmp, 'data', 'backup')))     # nothing to back up
            # second run on the existing config: backup first, the same AXIP port is updated, not doubled
            out = self._py(REAL_SAVE, tmp, json.dumps(state))
            self.assertIn("finish True ['wz_res_station', 'wz_res_backup', 'wz_res_port']", out)
            self.assertEqual(sorted(f for f in os.listdir(os.path.join(tmp, 'data')) if f.startswith('port')),
                             ['port0.popt'])
            backups = os.listdir(os.path.join(tmp, 'data', 'backup'))
            self.assertEqual(len(backups), 1)
            self.assertIn('port0.popt', os.listdir(os.path.join(tmp, 'data', 'backup', backups[0])))


OLD_INSTALL = r'''
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
mode = sys.argv[2]
if mode == 'write_port':   # old config with a port only, no station, no flag
    from cfg.default_config import getNew_port_cfg
    port = getNew_port_cfg()
    port.update(parm_PortNr=0, parm_PortName='AXIP', parm_PortTyp='AXIP', parm_PortParm=('0.0.0.0', 10093))
    POPT_CFG.set_port_CFG_fm_id(0, port)
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG._config.pop('first_setup', None)
    POPT_CFG.save_MAIN_CFG_to_file()
elif mode == 'write':      # a config like before the first_setup flag: a station, no flag
    from cfg.default_config import getNew_station_cfg
    stat = getNew_station_cfg()
    stat['stat_parm_Call'] = 'MD1ABC'
    POPT_CFG.set_stat_CFG_fm_conf(stat)
    POPT_CFG._config.pop('first_setup', None)
    POPT_CFG.save_MAIN_CFG_to_file()
elif mode == 'start':
    import PoPT
    print('marked', PoPT._mark_old_install(False), PoPT._mark_old_install(True))
print('flag', POPT_CFG.get_first_setup())
'''


class TestOldInstall(unittest.TestCase):
    """ review R17b M1: an installation from before the flag gets no setup wizard, the flag is set quietly """

    def _py(self, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', OLD_INSTALL, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_old_install_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            self.assertIn('flag False', self._py(tmp, 'write'))
            self.assertIn('flag False', self._py(tmp, 'read'))
            out = self._py(tmp, 'start')
            self.assertIn('marked True False', out)
            self.assertIn('flag True', self._py(tmp, 'read'))      # saved

    def test_old_install_ports_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            self.assertIn('flag False', self._py(tmp, 'write_port'))
            self.assertIn('marked True False', self._py(tmp, 'start'))
            self.assertIn('flag True', self._py(tmp, 'read'))

    def test_empty_install_still_asks(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(tmp, 'start')
            self.assertIn('marked False False', out)
            self.assertIn('flag False', out)


FALLBACK = r'''
import sys, types
sys.path.insert(0, sys.argv[1])
calls = []
new = types.ModuleType('gui.wizard.first_start_app')
def boom(*_args):          # R53: run_first_start(stop_request)
    calls.append('new')
    raise RuntimeError('no display')
new.run_first_start = boom
old = types.ModuleType('setup_wizard.wguiSetup_app')
old.SetupWizardAPP = lambda: calls.append('old')
sys.modules['gui.wizard.first_start_app'] = new
sys.modules['setup_wizard.wguiSetup_app'] = old
import PoPT
PoPT._first_start_wizard()
print('calls', calls)
'''


class TestStartHook(unittest.TestCase):
    """ PoPT.py: a failing new wizard falls back to the old setup window (PoPT stays usable). """

    def test_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            env = dict(os.environ, POPT_LOG_LEVEL='CRITICAL', PYTHONDONTWRITEBYTECODE='1')
            res = subprocess.run([sys.executable, '-c', FALLBACK, REPO], cwd=tmp, capture_output=True, text=True,
                                 timeout=120, env=env)
            self.assertIn("calls ['new', 'old']", res.stdout, res.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
