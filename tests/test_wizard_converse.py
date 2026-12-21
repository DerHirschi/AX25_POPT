"""
Wizard W15 'set up converse' (DEV-Wizard, agreed with DEV-Converse: CONVERSE>PLAN-WIZARD-1): flood
protection, host name, own converse call (station type CONV and its ports), one host link partner (L2 with port and digipeaters, NET/ROM, accept), radio rule
(partner and master switch only on with the preview tick), read-modify-write of the converse settings,
the running converse reloads, real POPT_CFG in a temp dir. Example values: calls MD<n>xxx.
"""
import copy
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import converse_wizard
from core.wizard.model import WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP'},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP'},
    2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET'},
}
STATIONS = {'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'},
            'MD1ABC-5': {'stat_parm_Call': 'MD1ABC-5', 'stat_parm_cli': 'NODE'}}


def _conv(**kw):
    cfg = {'rate_lines': 20, 'rate_window': 10, 'host_enabled': False, 'hostname': '', 'host_ssid': 0,
           'host_links': [], 'host_limits': {}, 'trace': False, 'irc_future': {'x': 1}}   # unknown key stays
    cfg.update(kw)
    return cfg


class _FakeCfg:

    def __init__(self, conv=None, stations=None):
        self.conv = _conv() if conv is None else conv
        self.stations = copy.deepcopy(STATIONS if stations is None else stations)
        self.ports = copy.deepcopy(PORTS)
        self.log = []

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

    def get_converse_cfg(self):
        return copy.deepcopy(self.conv)

    def set_converse_cfg(self, data):
        self.log.append('set')
        self.conv = copy.deepcopy(data)

    def request_save(self):
        self.log.append('save')
        return True


class _FakeConv:

    def __init__(self, cfg, fail=False):
        self.cfg, self.fail = cfg, fail

    def reload_cfg(self):
        if self.fail:
            raise RuntimeError('converse down')
        self.cfg.log.append('reload')


def _build(conv=None, l4=False, settings_open=None, stations=None, ports=None):
    return converse_wizard.build(_conv() if conv is None else conv, PORTS if ports is None else ports, 'MD2NOD-3',
                                 lambda: l4, settings_open, stations=STATIONS if stations is None else stations)


def _walk(state=None, **kw):
    run = WizardRun(_build(**kw), state=dict(state or {}))
    while not run.is_preview():
        assert run.next(), (run.current_step().id, run.errors)
    return run


def _apply(run, cfg, conv=None):
    return converse_wizard.apply(run.state, {'cfg': cfg, 'converse': conv, 'backup': None})


LINK = {'links': 'yes', 'partner_call': 'MD3CNV-2', 'via': 'MD5DIG'}


class TestSteps(unittest.TestCase):

    def test_walk_local_only(self):
        run = _walk()
        self.assertEqual([s.id for s in run.visible_steps()], ['local', 'host', 'conv', 'links', '_preview', '_done'])
        self.assertEqual(run.get('conv'), 'none')
        self.assertEqual((run.get('flood'), run.get('hostname'), run.get('links')), ('std', '', 'no'))
        self.assertEqual(run.sends_fields(), [])              # nothing dials out without a partner

    def test_walk_with_partner(self):
        run = _walk(LINK)
        self.assertEqual([s.id for s in run.visible_steps()],
                         ['local', 'host', 'conv', 'links', 'partner', 'way', 'name', '_preview', '_done'])
        self.assertEqual((run.get('mode'), run.get('port_id')), ('l2', 0))
        self.assertFalse(run.get('enable_links'))
        self.assertEqual([f.key for f in run.sends_fields()], ['enable_links'])

    def test_l4_and_accept_skip_the_port(self):
        for mode in ('l4', 'accept'):
            run = _walk(dict(LINK, mode=mode))
            self.assertNotIn('way', [s.id for s in run.visible_steps()])

    def test_flood_keep_for_own_values(self):
        run = WizardRun(_build(conv=_conv(rate_lines=30, rate_window=5)))
        self.assertEqual(run.get('flood'), 'keep')
        self.assertEqual(converse_wizard.flood_key(_conv(rate_lines=0)), 'off')
        self.assertEqual(converse_wizard.flood_key(_conv(rate_lines=10, rate_window=20)), 'strict')

    def test_hostname_check(self):
        run = WizardRun(_build())
        run.next()
        run.set('hostname', 'ab')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['hostname'][0], 'wz_err_cw_hostname')
        run.set('hostname', 'md2nod')
        self.assertTrue(run.next())

    def test_partner_checks(self):
        conv = _conv(host_links=[{'name': 'md3cnv', 'call': 'MD3CNV', 'mode': 'accept', 'port_id': -1, 'via': [],
                                  'enabled': True, 'host': ''}])
        run = WizardRun(_build(conv=conv), state={'links': 'yes', 'partner_call': 'MD3CNV-5'})
        for _ in range(4):
            run.next()
        self.assertEqual(run.current_step().id, 'partner')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['partner_call'][0], 'wz_err_cw_exists')
        run.set('partner_call', 'MD4NEW')
        self.assertTrue(run.next())
        self.assertEqual(run.current_step().id, 'way')
        run.set('via', ' '.join(f'MD{i}DIG' for i in range(1, 9)))
        self.assertFalse(run.next())
        self.assertEqual(run.errors['via'], ('wz_err_nl_digis', (7,)))
        run.set('via', '')
        self.assertTrue(run.next())
        run.set('partner_host', 'x' * 16)
        self.assertFalse(run.next())
        self.assertEqual(run.errors['partner_host'][0], 'wz_err_cw_partner_host')

    def test_full_list(self):
        links = [{'name': f'md{i}abc', 'call': f'MD{i}ABC', 'mode': 'accept', 'port_id': -1, 'via': [],
                  'enabled': False, 'host': ''} for i in range(10)]
        run = WizardRun(_build(conv=_conv(host_links=links)), state={'links': 'yes', 'partner_call': 'MD4NEW'})
        for _ in range(4):
            run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''], ('wz_err_cw_full', (10,)))

    def test_virtual_ports_never_offered(self):
        self.assertEqual(converse_wizard.radio_ports(PORTS), [0, 1])

    def test_notes(self):
        run = _walk(dict(LINK, mode='l4'), settings_open=lambda: True)
        keys = [n.text_key for n in run.notes()]
        for key in ('wz_note_cw_radio', 'wz_note_cw_agree', 'wz_note_cw_no_l4', 'wz_note_cw_settings_open'):
            self.assertIn(key, keys)
        run = _walk(dict(LINK, mode='l4'), l4=True)
        self.assertNotIn('wz_note_cw_no_l4', [n.text_key for n in run.notes()])
        conv = _conv(host_links=[{'name': 'md3cnv', 'call': 'MD3CNV', 'mode': 'accept', 'port_id': -1, 'via': [],
                                  'enabled': True, 'host': ''}])
        run = _walk(conv=conv)
        self.assertIn(('wz_note_cw_master_off', (1,)), [(n.text_key, n.args) for n in run.notes()])

    def test_plan(self):
        run = _walk(dict(LINK, flood='strict', hostname='md2nod'))
        changes = {c.text_key: c for c in run.plan()}
        self.assertEqual((changes['wz_ch_cw_flood'].new, changes['wz_ch_cw_flood'].old), ('10 / 20 s', '20 / 10 s'))
        self.assertEqual(changes['wz_ch_cw_hostname'].new, 'md2nod')
        self.assertEqual(changes['wz_ch_cw_partner'].new, 'MD3CNV-2')
        self.assertEqual(changes['wz_ch_cw_way'].new, 'AX.25, Port 0 via MD5DIG')
        other = {c.text_key: c.new for c in _walk(dict(LINK, mode='l4')).plan()}
        self.assertEqual(other['wz_ch_cw_way'], 'NET/ROM')
        other = {c.text_key: c.new for c in _walk(dict(LINK, mode='accept')).plan()}
        self.assertEqual(other['wz_ch_cw_way_accept'], '✔')
        self.assertNotIn('wz_ch_cw_way', other)
        self.assertEqual(changes['wz_ch_cw_links_on'].new, '✖')
        run = _walk()
        self.assertEqual([c for c in run.plan() if c.text_key == 'wz_ch_cw_hostname'][0].new, 'md2nod (auto)')


CONV = {'conv': 'new'}


class TestConvCall(unittest.TestCase):

    def test_walk_new_call(self):
        run = _walk(CONV)
        self.assertEqual([s.id for s in run.visible_steps()][:5], ['local', 'host', 'conv', 'conv_ports', 'links'])
        self.assertEqual(run.get('conv_new_call'), 'MD1ABC-6')            # sysop call, SSID 6
        self.assertEqual(run.get('conv_ports'), [0, 1])                   # no Telnet
        self.assertEqual(run.sends_fields(), [])                          # the station only answers

    def test_existing_conv_is_default(self):
        st = dict(STATIONS, **{'MD1ABC-7': {'stat_parm_Call': 'MD1ABC-7', 'stat_parm_cli': 'CONV'}})
        ports = dict(PORTS)
        ports[1] = dict(PORTS[1], parm_StationCalls=['MD1ABC-7'])
        run = _walk(stations=st, ports=ports)
        self.assertEqual((run.get('conv'), run.get('conv_ports')), ('MD1ABC-7', [1]))
        keys = [c.text_key for c in run.plan()]
        self.assertNotIn('wz_ch_cw_station_new', keys)
        self.assertIn('wz_ch_cw_conv_ports', keys)

    def test_checks(self):
        st = dict(STATIONS, **{'MD1ABC-7': {'stat_parm_Call': 'MD1ABC-7', 'stat_parm_cli': 'CONV'}})
        run = WizardRun(_build(stations=st), state={'conv': 'new', 'conv_new_call': 'MD1ABC-5'})
        run.next(), run.next()
        self.assertEqual(run.current_step().id, 'conv')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['conv_new_call'][0], 'wz_err_cw_taken')        # the node
        run.set('conv_new_call', 'MD1ABC-7')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['conv_new_call'][0], 'wz_err_cw_is_conv')
        run.set('conv_new_call', 'MD1ABC-9')
        self.assertTrue(run.next())
        run.set('conv_ports', [])
        self.assertFalse(run.next())
        self.assertEqual(run.errors['conv_ports'][0], 'wz_err_cw_conv_ports')

    def test_plan_and_note(self):
        run = _walk(dict(CONV, conv_ports=[0]))
        changes = {c.text_key: c for c in run.plan()}
        self.assertEqual(changes['wz_ch_cw_station_new'].new, 'MD1ABC-6')
        self.assertEqual(changes['wz_ch_cw_conv_ports'].new, 'MD1ABC-6: 0')
        self.assertIn(('wz_note_cw_conv_call', ('MD1ABC-6',)), [(n.text_key, n.args) for n in run.notes()])

    def test_apply_station_then_converse(self):
        cfg = _FakeCfg()
        results = _apply(_walk(dict(CONV, conv_ports=[1])), cfg, _FakeConv(cfg))
        st = cfg.stations['MD1ABC-6']
        self.assertEqual(st['stat_parm_cli'], 'CONV')
        self.assertEqual(cfg.ports[1]['parm_StationCalls'], ['MD1ABC-6'])
        self.assertNotIn('parm_StationCalls', cfg.ports[0])
        self.assertEqual(cfg.log, ['station', 'port1', 'save_ports', 'set', 'save', 'reload'])
        self.assertEqual([r.text_key for r in results][:3], ['wz_res_cw_station', 'wz_res_cw_conv_ports',
                                                              'wz_res_cw_saved'])

    def test_taken_call_refused_late(self):
        cfg = _FakeCfg()
        run = _walk(CONV)
        cfg.stations['MD1ABC-6'] = {'stat_parm_Call': 'MD1ABC-6', 'stat_parm_cli': 'BOX'}
        results = _apply(run, cfg)
        self.assertEqual((results[-1].ok, results[-1].text_key), (False, 'wz_err_cw_taken'))
        self.assertEqual(cfg.log, [])                                     # nothing saved

    def test_none_touches_no_station(self):
        cfg = _FakeCfg()
        _apply(_walk(), cfg)
        self.assertEqual(cfg.log, ['set', 'save'])


class TestApply(unittest.TestCase):

    def test_radio_rule_without_tick(self):
        cfg = _FakeCfg()
        results = _apply(_walk(LINK), cfg)
        link = cfg.conv['host_links'][0]
        self.assertEqual((link['name'], link['call'], link['mode'], link['port_id'], link['via'], link['enabled']),
                         ('md3cnv', 'MD3CNV-2', 'l2', 0, ['MD5DIG'], False))
        self.assertFalse(cfg.conv['host_enabled'])
        self.assertEqual(cfg.conv['irc_future'], {'x': 1})
        self.assertEqual([r.text_key for r in results], ['wz_res_cw_saved', 'wz_res_cw_next_start', 'wz_res_cw_link_off'])

    def test_with_tick(self):
        cfg = _FakeCfg()
        run = _walk(dict(LINK, mode='accept', partner_host='md3cnv'))
        run.set_sends('enable_links', True)
        _apply(run, cfg)
        link = cfg.conv['host_links'][0]
        self.assertEqual((link['mode'], link['port_id'], link['via'], link['enabled'], link['host']),
                         ('accept', -1, [], True, 'md3cnv'))
        self.assertTrue(cfg.conv['host_enabled'])

    def test_other_partners_and_master_stay(self):
        old = {'name': 'md9old', 'call': 'MD9OLD', 'mode': 'accept', 'port_id': -1, 'via': [], 'enabled': True,
               'host': ''}
        cfg = _FakeCfg(conv=_conv(host_links=[old], host_enabled=True))
        _apply(_walk(LINK, conv=_conv(host_links=[old], host_enabled=True)), cfg)
        self.assertEqual(cfg.conv['host_links'][0], old)
        self.assertFalse(cfg.conv['host_links'][1]['enabled'])
        self.assertTrue(cfg.conv['host_enabled'])                 # never switched off by the wizard

    def test_local_only_and_order(self):
        cfg = _FakeCfg()
        run = _walk({'flood': 'off', 'hostname': 'md2nod'})
        results = _apply(run, cfg, _FakeConv(cfg))
        self.assertEqual((cfg.conv['rate_lines'], cfg.conv['hostname'], cfg.conv['host_links']), (0, 'md2nod', []))
        self.assertEqual(cfg.log, ['set', 'save', 'reload'])
        self.assertEqual([r.text_key for r in results], ['wz_res_cw_saved'])

    def test_reload_fails(self):
        cfg = _FakeCfg()
        results = _apply(_walk(), cfg, _FakeConv(cfg, fail=True))
        self.assertIn('save', cfg.log)
        self.assertFalse(results[-1].ok)

    def test_texts_exist(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        import re
        with open(converse_wizard.__file__, encoding='utf-8') as fh:
            src = fh.read()
        for key in sorted(set(re.findall(r"'(wz_[a-zA-Z0-9_]+)'", src))):
            if key.endswith('_'):
                continue
            self.assertIn(key, STR_TABLE_WIZARD, key)
        for k in ('std', 'strict', 'off', 'keep'):
            self.assertIn('wz_cw_flood_' + k, STR_TABLE_WIZARD)
        for key in ('wz_cw_menu', 'wz_sc_converse_help', 'wz_area_converse', 'wz_area_converse_link'):
            self.assertIn(key, STR_TABLE_WIZARD)
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_cw_', 'wz_ch_cw_', 'wz_note_cw_', 'wz_res_cw_', 'wz_err_cw_')):
                self.assertEqual(len({t.count('{}') for t in texts}), 1, key)


REAL_SAVE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import converse_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
ports = {0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP'}}
state = json.loads(sys.argv[2])
run = WizardRun(converse_wizard.build(POPT_CFG.get_converse_cfg(), ports, 'MD2NOD-3',
                                      stations=POPT_CFG.get_stat_CFGs()), state=state,
                ctx={'converse': None, 'backup': None})
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
POPT_CFG.close_saves()      # as PoPT at shutdown: the wizard saves in the background (R28 S1)
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
c = POPT_CFG.get_converse_cfg()
print('conv', c['rate_lines'], c['rate_window'], c['hostname'], c['host_enabled'])
for l in c['host_links']:
    print('link', l['name'], l['call'], l['mode'], l['port_id'], l['via'], l['enabled'])
for call, st in sorted(POPT_CFG.get_stat_CFGs().items()):
    print('station', call, st.get('stat_parm_cli'))
"""


class TestRealSave(unittest.TestCase):

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_two_runs(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_SAVE, tmp, json.dumps({'flood': 'strict'}))
            self.assertIn('finish True', out)
            out = self._py(REAL_SAVE, tmp, json.dumps(dict(LINK)))
            self.assertIn('finish True', out)
            out = self._py(REAL_READ, tmp)
            self.assertIn('conv 10 20  False', out)
            self.assertIn("link md3cnv MD3CNV-2 l2 0 ['MD5DIG'] False", out)

    def test_conv_station(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_SAVE, tmp, json.dumps({'conv': 'new', 'conv_new_call': 'MD1ABC-6',
                                                       'conv_ports': [0]}))
            self.assertIn("finish True ['wz_res_cw_station', 'wz_res_cw_conv_ports'", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn('station MD1ABC-6 CONV', out)
            # second run: the station is offered as the existing one and nothing new is added
            out = self._py(REAL_SAVE, tmp, json.dumps({}))
            self.assertIn("finish True ['wz_res_cw_conv_ports'", out)


if __name__ == '__main__':
    unittest.main()
