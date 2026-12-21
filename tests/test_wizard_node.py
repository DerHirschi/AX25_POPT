"""
Wizard W10 'set up the node' (DEV-Wizard, agreed with DEV-NetRom: NETROM>PLAN-WIZARD-1): node call
(existing NODE station or a new one), alias, ports (never Telnet/INTERN), broadcast profile 'standard'
(never l3_max_lt), radio rule (routing only on with the preview tick, never switched off), save in two
steps (station + ports, then RoutingAdmin.apply_config with node_stations), real POPT_CFG and the real
RoutingAdmin in a temp dir, follow-up button on the done page. Example values: calls MD<n>xxx.
"""
import copy
import os
import subprocess
import sys
import tempfile
import time
import unittest

from core.wizard import node_wizard
from core.wizard.model import WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
    2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_StationCalls': ['MD1ABC']},
}
STATIONS = {'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'},
            'MD1ABC-8': {'stat_parm_Call': 'MD1ABC-8', 'stat_parm_cli': 'BOX'}}


def _routing(**kw):
    from core.routing.config import getNew_routing_cfg
    r = getNew_routing_cfg()
    r.update(kw)
    return r


class _FakeCfg:

    def __init__(self, routing=None, stations=None, ports=None):
        self.routing = routing or _routing()
        self.stations = copy.deepcopy(STATIONS if stations is None else stations)
        self.ports = copy.deepcopy(PORTS if ports is None else ports)
        self.log = []

    def get_routing_cfg(self):
        return copy.deepcopy(self.routing)

    def set_routing_cfg(self, routing):
        from core.routing.config import normalize_routing_cfg
        self.log.append('routing')
        self.routing = normalize_routing_cfg(routing)

    def save_MAIN_CFG_to_file(self):
        self.log.append('save')

    def request_save(self):
        self.log.append('request_save')
        return True

    def get_stat_CFGs(self):
        return copy.deepcopy(self.stations)

    def set_stat_CFG_fm_conf(self, conf):
        self.log.append('station')
        self.stations[conf['stat_parm_Call']] = dict(conf)
        return True

    def get_port_CFGs(self):
        return copy.deepcopy(self.ports)

    def set_port_CFG_fm_id(self, pid, cfg):
        self.log.append(f'port{pid}')
        self.ports[pid] = dict(cfg)
        return True

    def save_PORT_CFG_to_file(self):
        self.log.append('save_ports')


class _FakeAdmin:

    def __init__(self, cfg=None):
        self.calls = []
        self.cfg = cfg

    def apply_config(self, draft, base=None, node_stations=None):
        self.calls.append((draft, base, node_stations))
        if self.cfg is not None:
            self.cfg.log.append('admin')
        return dict(cfg=draft, warnings=[], overwritten=[])


def _build(routing=None, stations=None, ports=None, **kw):
    return node_wizard.build(_routing() if routing is None else routing, PORTS if ports is None else ports,
                             STATIONS if stations is None else stations, **kw)


def _walk(state=None, **kw):
    run = WizardRun(_build(**kw), state=dict(state or {}))
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


def _wait(poll, sec=5.0):
    end = time.time() + sec
    while time.time() < end:
        answer = poll()
        if answer is not None:
            return answer
        time.sleep(0.02)
    return None


class TestSteps(unittest.TestCase):

    def test_walk_new_node(self):
        run = _walk({'alias': 'MDABC'})
        self.assertEqual([s.id for s in run.visible_steps()], ['node', 'alias', 'ports', 'params', '_preview', '_done'])
        self.assertEqual((run.get('node'), run.get('new_call')), ('new', 'MD1ABC-5'))
        self.assertEqual(run.get('ports'), [0, 1])                  # Telnet never offered
        self.assertEqual(run.get('profile'), 'std')
        self.assertEqual([f.key for f in run.sends_fields()], ['routing_on'])
        self.assertFalse(run.get('routing_on'))

    def test_suggestion_skips_taken_ssid(self):
        st = dict(STATIONS, **{'MD1ABC-5': {'stat_parm_cli': 'USER'}})
        self.assertEqual(node_wizard.suggest_call(st), 'MD1ABC-6')
        self.assertEqual(node_wizard.suggest_call({}), '')

    def test_existing_node_default(self):
        st = dict(STATIONS, **{'MD1ABC-5': {'stat_parm_cli': 'NODE'}})
        ports = dict(PORTS)
        ports[1] = dict(PORTS[1], parm_StationCalls=['MD1ABC-5'])
        run = _walk(stations=st, ports=ports, routing=_routing(node_call='MD1ABC-5', alias='MDABC'))
        self.assertEqual((run.get('node'), run.get('alias'), run.get('ports')), ('MD1ABC-5', 'MDABC', [1]))
        self.assertNotIn('wz_ch_rn_station_new', [c.text_key for c in run.plan()])

    def test_node_checks(self):
        st = dict(STATIONS, **{'MD1ABC-5': {'stat_parm_cli': 'NODE'}})
        run = WizardRun(_build(stations=st), state={'node': 'new', 'new_call': 'MD1ABC-5'})
        self.assertFalse(run.next())
        self.assertEqual(run.errors['new_call'][0], 'wz_err_rn_is_node')
        run.set('new_call', 'MD1ABC-8')                           # the BBS station
        self.assertFalse(run.next())
        self.assertEqual(run.errors['new_call'][0], 'wz_err_rn_taken')
        run.set('new_call', 'MD1ABC-7')
        self.assertTrue(run.next())
        run.set('alias', 'TOO LONG')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['alias'][0], 'wz_err_nl_alias')

    def test_ports_check(self):
        run = WizardRun(_build(), state={'ports': []})
        run.next(); run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors['ports'][0], 'wz_err_rn_ports')
        run = WizardRun(_build(ports={2: PORTS[2]}))
        run.next(); run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_rn_no_port')

    def test_profile_keep_for_own_values(self):
        params = dict(_routing()['params'], broadcast=60)
        run = WizardRun(_build(routing=_routing(params=params)))
        self.assertEqual(run.get('profile'), 'keep')

    def test_routing_running(self):
        run = _walk(routing=_routing(enabled=True))
        self.assertEqual(run.sends_fields(), [])                   # never switched off, not offered
        keys = [n.text_key for n in run.notes()]
        self.assertIn('wz_note_rn_running', keys)
        self.assertNotIn('wz_ch_rn_routing_on', [c.text_key for c in run.plan()])

    def test_plan_and_notes(self):
        run = _walk({'alias': 'mdabc', 'ports': [1]}, settings_open=lambda: True)
        ch = {c.text_key: c for c in run.plan()}
        self.assertEqual(ch['wz_ch_rn_station_new'].new, 'MD1ABC-5')
        self.assertEqual(ch['wz_ch_rn_alias'].new, 'MDABC')
        self.assertEqual(ch['wz_ch_rn_ports'].new, '1')
        self.assertEqual(ch['wz_ch_rn_routing_on'].new, '✖')
        keys = [n.text_key for n in run.notes()]
        for key in ('wz_note_rn_radio', 'wz_note_rn_no_links', 'wz_note_rn_settings_open'):
            self.assertIn(key, keys)


class TestApply(unittest.TestCase):

    def test_order_and_radio_rule(self):
        cfg = _FakeCfg()
        admin = _FakeAdmin(cfg)
        run = _walk({'alias': 'MDABC'})
        results = node_wizard.apply(run.state, {'cfg': cfg, 'admin': admin, 'backup': None})
        self.assertEqual(_wait(results[-2].poll), (True, 'wz_res_nl_active', ()))
        self.assertEqual(cfg.log, ['station', 'port0', 'port1', 'save_ports', 'admin'])
        self.assertEqual(cfg.stations['MD1ABC-5']['stat_parm_cli'], 'NODE')
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD1ABC', 'MD1ABC-5'])
        self.assertEqual(cfg.ports[2]['parm_StationCalls'], ['MD1ABC'])             # Telnet untouched
        draft, base, nodes = admin.calls[0]
        self.assertEqual((draft['node_call'], draft['alias'], draft['enabled']), ('MD1ABC-5', 'MDABC', False))
        self.assertEqual(nodes, ['MD1ABC-5'])
        self.assertEqual(base['node_call'], '')
        self.assertEqual([r.text_key for r in results],
                         ['wz_res_rn_station', 'wz_res_rn_ports', 'wz_res_rn_saved', 'wz_res_rn_off'])

    def test_with_tick_and_profile(self):
        cfg = _FakeCfg(routing=_routing(params=dict(_routing()['params'], broadcast=60, l3_max_lt=20)))
        admin = _FakeAdmin()
        run = _walk(routing=cfg.routing, state={'profile': 'std'})
        run.set_sends('routing_on', True)
        node_wizard.apply(run.state, {'cfg': cfg, 'admin': admin, 'backup': None})
        draft = admin.calls[0][0]
        self.assertTrue(draft['enabled'])
        self.assertEqual(draft['params']['broadcast'], node_wizard.default_params()['broadcast'])
        self.assertEqual(draft['params']['l3_max_lt'], 20)        # a profile never touches l3_max_lt

    def test_port_taken_away(self):
        st = dict(STATIONS, **{'MD1ABC-5': {'stat_parm_cli': 'NODE'}})
        ports = copy.deepcopy(PORTS)
        ports[0]['parm_StationCalls'].append('MD1ABC-5')
        cfg = _FakeCfg(stations=st, ports=ports)
        run = _walk({'ports': [1]}, stations=st, ports=ports)
        node_wizard.apply(run.state, {'cfg': cfg, 'admin': _FakeAdmin(), 'backup': None})
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD1ABC'])
        self.assertEqual(cfg.ports[1]['parm_StationCalls'], ['MD1ABC-5'])
        self.assertNotIn('station', cfg.log)

    def test_without_engine(self):
        cfg = _FakeCfg()
        results = node_wizard.apply(_walk().state, {'cfg': cfg, 'admin': None, 'backup': None})
        self.assertEqual(cfg.routing['node_call'], 'MD1ABC-5')
        self.assertFalse(cfg.routing['enabled'])
        self.assertEqual(results[-1].text_key, 'wz_res_nl_next_start')
        self.assertEqual(cfg.log[-2:], ['routing', 'request_save'])      # background save (R28 S1)

    def test_without_engine_fake_without_request_save(self):
        class _OldCfg(_FakeCfg):
            request_save = None
        cfg = _OldCfg()
        node_wizard.apply(_walk().state, {'cfg': cfg, 'admin': None, 'backup': None})
        self.assertEqual(cfg.log[-2:], ['routing', 'save'])

    def test_taken_call_refused_late(self):
        cfg = _FakeCfg()
        run = _walk()
        cfg.stations['MD1ABC-5'] = {'stat_parm_cli': 'USER'}       # appeared meanwhile
        results = node_wizard.apply(run.state, {'cfg': cfg, 'admin': None, 'backup': None})
        self.assertEqual(results[0].text_key, 'wz_err_rn_taken')
        self.assertEqual(cfg.log, [])

    def test_texts_exist(self):
        import re
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        with open(node_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-zA-Z0-9_]+)'", src))):
            self.assertIn(key, STR_TABLE_WIZARD, key)
        for key in ('wz_rn_menu', 'wz_sc_node_help', 'wz_rn_next_link', 'wz_area_node', 'wz_area_station'):
            self.assertIn(key, STR_TABLE_WIZARD)
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_rn_', 'wz_ch_rn_', 'wz_note_rn_', 'wz_res_rn_', 'wz_err_rn_')):
                self.assertEqual(len({t.count('{}') for t in texts}), 1, key)


REAL_ADMIN = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.routing.admin import RoutingAdmin
from core.wizard import node_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_port_cfg, getNew_station_cfg


class Engine:          # only what RoutingAdmin.apply_config needs; no routing thread
    popt = None
    virtual_ports = set()
    reloads = 0

    def reload_config(self, wait=0):
        Engine.reloads += 1


if not POPT_CFG.get_stat_CFGs():
    st = getNew_station_cfg(); st['stat_parm_Call'] = 'MD1ABC'; st['stat_parm_cli'] = 'USER'
    POPT_CFG.set_stat_CFG_fm_conf(st)
    port = getNew_port_cfg(); port.update(parm_PortNr=0, parm_PortName='AXIP', parm_PortTyp='AXIP',
                                          parm_StationCalls=['MD1ABC'])
    POPT_CFG.set_port_CFG_fm_id(0, port)
run = WizardRun(node_wizard.build(POPT_CFG.get_routing_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs()),
                state=json.loads(sys.argv[2]),
                ctx={'admin': None if sys.argv[3:] == ['no_engine'] else RoutingAdmin(Engine())})
while not run.is_preview():
    assert run.next(), run.errors
if run.sends_fields():
    run.set_sends('routing_on', True)
print('finish', run.finish(), [r.text_key for r in run.results])
poll = next((r.poll for r in run.results if getattr(r, 'poll', None) is not None), None)
if poll is not None:
    poll.thread.join(10)
    print('poll', poll(), 'reloads', Engine.reloads)
POPT_CFG.close_saves()      # as PoPT at shutdown: the wizard saves in the background (R28 S1)
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
r = POPT_CFG.get_routing_cfg()
print('routing', r['enabled'], r['node_call'], r['alias'])
print('station', POPT_CFG.get_stat_CFGs().get('MD1ABC-5', {}).get('stat_parm_cli'))
print('port0', POPT_CFG.get_port_CFG_fm_id(0).get('parm_StationCalls'))
"""


class TestRealSave(unittest.TestCase):

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_through_real_routing_admin_twice(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_ADMIN, tmp, json.dumps({'alias': 'MDABC'}))
            self.assertIn("'wz_res_rn_station', 'wz_res_rn_ports', 'wz_res_rn_saved', 'wz_res_rn_on'", out)
            self.assertIn("poll (True, 'wz_res_nl_active', ()) reloads 1", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn('routing True MD1ABC-5 MDABC', out)
            self.assertIn('station NODE', out)
            self.assertIn("port0 ['MD1ABC', 'MD1ABC-5']", out)
            # second run: the node exists now and is preselected; routing runs and stays on
            out = self._py(REAL_ADMIN, tmp, json.dumps({'alias': 'MDXYZ'}))
            self.assertIn("['wz_res_backup', 'wz_res_rn_ports', 'wz_res_rn_saved', 'wz_res_rn_on']", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn('routing True MD1ABC-5 MDXYZ', out)

    def test_without_engine_request_save(self):
        # no routing engine: validate + set_routing_cfg + request_save; close_saves() writes it (R28 S1)
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_ADMIN, tmp, json.dumps({'alias': 'MDABC'}), 'no_engine')
            self.assertIn("'wz_res_rn_saved', 'wz_res_nl_next_start'", out)
            self.assertNotIn('poll', out)
            out = self._py(REAL_READ, tmp)
            self.assertIn('routing True MD1ABC-5 MDABC', out)
            self.assertIn('station NODE', out)


class TestFollowup(unittest.TestCase):

    def test_done_page_button_opens_next(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as ex:
            self.skipTest(f'no display: {ex}')
        root.withdraw()
        try:
            from gui.wizard.tk_wizard import WizardWindow
            from core.wizard.model import ApplyResult
            wz = _build()
            wz.apply = lambda s, c: [ApplyResult(True, 'wz_res_rn_saved', ('MD1ABC-5',))]
            run = WizardRun(wz)
            while not run.is_preview():
                self.assertTrue(run.next())
            opened = []
            win = WizardWindow(run, master=root, lang=0, lang_key='',
                               followups=[('wz_rn_next_link', lambda: opened.append(1))])
            win._finish()
            root.update()
            buttons = []

            def walk(w):
                for c in w.winfo_children():
                    if c.winfo_class() == 'TButton':
                        buttons.append(c)
                    walk(c)
            walk(win.win)
            follow = [b for b in buttons if b.cget('text').startswith('NET/ROM')]
            self.assertEqual(len(follow), 1)
            follow[0].invoke()
            self.assertEqual(opened, [1])
            self.assertTrue(win._closed)
        finally:
            root.destroy()


if __name__ == '__main__':
    unittest.main()
