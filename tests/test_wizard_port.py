"""
Wizard W2 'add a port' (DEV-Wizard): steps per kind, port clashes, radio rule for the start,
apply through the config setters and the port manager (fakes), local probes on 127.0.0.1.
Example values: ports from 10093, calls MD<n>xxx.
"""
import os
import socket
import subprocess
import sys
import tempfile
import unittest

from core.wizard import port_wizard, probes
from core.wizard.model import PROBE_FAIL, PROBE_OK, PROBE_WARN, WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIONS = {'MD1ABC': 'USER', 'MD2NOD': 'NODE'}


class _FakeCfg:

    def __init__(self, ports=None):
        self.ports = dict(ports or {})
        self.port_saves = 0

    def get_port_CFGs(self):
        return dict(self.ports)

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)
        return True

    def save_PORT_CFG_to_file(self):
        self.port_saves += 1


class _Port:
    device_is_running = False


class _FakePM:
    """ Port manager without apply_port_cfg (ai-dev today): the wizard falls back to reinit_port. """

    def __init__(self):
        self.reinit = []
        self.ports = {}

    def reinit_port(self, port_id):
        self.reinit.append(port_id)
        self.ports[port_id] = _Port()

    def get_port_by_id(self, port_id):
        return self.ports.get(port_id)


class _FakePM_T2(_FakePM):
    """ With DEV-Core T2 apply_port_cfg. """

    def __init__(self, answer='live'):
        super().__init__()
        self.answer = answer
        self.applied = []

    def apply_port_cfg(self, port_id):
        self.applied.append(port_id)
        return self.answer


def _ctx(cfg=None, pm=None):
    return dict(cfg=cfg or _FakeCfg(), port_manager=pm, new_port_cfg=lambda: {'parm_TXD': 400}, backup=None)


def _walk(state, port_cfgs=None, stations=None, devices=lambda: ['/dev/ttyUSB0'], ctx=None):
    run = WizardRun(port_wizard.build(port_cfgs or {}, STATIONS if stations is None else stations, devices),
                    state=state, ctx=ctx)
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


def _axip(nr=1, port=10093):
    return {'parm_PortNr': nr, 'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', port)}


class TestSteps(unittest.TestCase):

    def test_steps_per_kind(self):
        for kind, step in (('serial', 'serial'), ('modem', 'modem'), ('axip', 'axip'), ('telnet', 'telnet'),
                           ('kernel', 'kernel')):
            run = WizardRun(port_wizard.build({}, STATIONS), state={'kind': kind})
            ids = [s.id for s in run.visible_steps()]
            self.assertIn(step, ids)
            self.assertEqual(('stations' in ids), kind != 'telnet', kind)
            self.assertEqual(ids[0], 'kind')
            self.assertEqual(ids[-3:], ['name', '_preview', '_done'])

    def test_name_follows_kind_until_typed(self):
        run = _walk({'kind': 'axip'})
        self.assertEqual(run.get('port_name'), 'AXIP')
        run = _walk({'kind': 'axip', 'port_name': 'Mein Link'})
        self.assertEqual(run.get('port_name'), 'Mein Link')
        # chosen first, changed back to another kind: the name follows
        run = WizardRun(port_wizard.build({}, STATIONS), state={'kind': 'modem'})
        while run.current_step().id != 'name':
            self.assertTrue(run.next(), run.errors)
        self.assertEqual(run.get('port_name'), 'Modem')
        run.goto('kind')
        run.set('kind', 'kernel')
        while run.current_step().id != 'name':
            self.assertTrue(run.next(), run.errors)
        self.assertEqual(run.get('port_name'), 'AX25')

    def test_stations_needed(self):
        run = WizardRun(port_wizard.build({}, STATIONS), state={'kind': 'modem', 'stations': []})
        while run.current_step().id != 'stations':
            self.assertTrue(run.next(), run.errors)
        self.assertFalse(run.next())
        self.assertEqual(run.errors['stations'][0], 'wz_err_no_station')

    def test_default_all_stations(self):
        run = _walk({'kind': 'modem'})
        self.assertEqual(run.get('stations'), ['MD1ABC', 'MD2NOD'])


def _to_step(state, step_id):
    run = WizardRun(port_wizard.build({}, STATIONS), state=state)
    while run.current_step().id != step_id:
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    return run


class TestLinkStep(unittest.TestCase):
    """ R42: TX confirmation, T1 at most, T1 random addition (step 'link', radio kinds) """

    def _applied(self, state):
        run = _walk(state)
        cfg = _FakeCfg()
        port_wizard.apply(run.state, _ctx(cfg))
        return run, next(iter(cfg.ports.values()))

    def test_only_radio_kinds(self):
        for kind in ('serial', 'modem', 'axip', 'telnet', 'kernel'):
            run = WizardRun(port_wizard.build({}, STATIONS), state={'kind': kind})
            self.assertEqual('link' in [s.id for s in run.visible_steps()], kind in ('serial', 'modem', 'kernel'),
                             kind)

    def test_factory_values_from_default_config(self):
        from cfg.default_config import getNew_port_cfg, port_type_defaults
        for kind, typ in (('modem', 'KISSTCP'), ('serial', 'KISSSER'), ('kernel', 'AX25KERNEL')):
            want = getNew_port_cfg()
            want.update(port_type_defaults(typ))
            run, port = self._applied({'kind': kind})
            for key in ('parm_T1_max', 'parm_T1_jitter'):
                self.assertEqual(port[key], want[key], (kind, key))
            self.assertEqual(port['parm_tx_confirm'], want['parm_tx_confirm'] if kind != 'kernel' else 'off', kind)
            # no value fields while the factory values are ticked
            run.goto('link')
            self.assertEqual([f.key for f in run.current_step().fields if f.is_visible(run.state)], ['link_factory'])
        self.assertEqual(self._applied({'kind': 'modem'})[1]['parm_tx_confirm'], 'ptt')    # R42 new KISS port

    def test_own_values(self):
        run, port = self._applied({'kind': 'modem', 'link_factory': False, 'tx_confirm': 'off',
                                   't1_max': '12000', 't1_jitter': '0'})
        self.assertEqual((port['parm_tx_confirm'], port['parm_T1_max'], port['parm_T1_jitter']), ('off', 12000, 0))
        texts = {c.text_key: c.new for c in run.plan()}
        self.assertEqual((texts['wz_ch_tx_confirm'], texts['wz_ch_t1_max'], texts['wz_ch_t1_jitter']),
                         ('\u2716', '12000 ms', '0 %'))
        self.assertNotIn('wz_note_tx_confirm', [n.text_key for n in run.notes()])

    def test_tx_confirm_only_on_modem(self):
        run = _to_step({'kind': 'serial', 'serial_dev': '/dev/ttyUSB0', 'link_factory': False}, 'link')
        self.assertNotIn('tx_confirm', [f.key for f in run.current_step().fields if f.is_visible(run.state)])
        run = _walk({'kind': 'serial'})
        self.assertNotIn('wz_ch_tx_confirm', [c.text_key for c in run.plan()])
        self.assertNotIn('wz_note_tx_confirm', [n.text_key for n in run.notes()])
        run = _walk({'kind': 'modem'})
        self.assertEqual({c.text_key: c.new for c in run.plan()}['wz_ch_tx_confirm'], '\u2714')
        self.assertIn('wz_note_tx_confirm', [n.text_key for n in run.notes()])

    def test_limits_from_port_limits(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        low, high = PORT_LIMITS['parm_T1_max']
        for bad in (str(low - 1), str(high + 1), 'abc'):
            run = _to_step({'kind': 'kernel', 'link_factory': False}, 'link')
            run.set('t1_max', bad)
            self.assertFalse(run.next(), bad)
            self.assertEqual(run.errors['t1_max'], ('wz_err_pw_range', (low, high)))
        run.set('t1_max', '')
        self.assertFalse(run.next())                # required while the own values are asked
        run.set('t1_max', str(high))
        self.assertTrue(run.next(), run.errors)
        low, high = PORT_LIMITS['parm_T1_jitter']
        run = _to_step({'kind': 'kernel', 'link_factory': False}, 'link')
        self.assertEqual(run.get('t1_jitter'), str(port_wizard.link_factory('kernel')['parm_T1_jitter']))
        run.set('t1_jitter', str(high + 1))
        self.assertFalse(run.next())
        self.assertIn('t1_jitter', run.errors)

    def test_values_stay_when_factory_ticked_again(self):
        _run, port = self._applied({'kind': 'modem', 'link_factory': True, 't1_max': '9000', 'tx_confirm': 'off'})
        self.assertEqual(port['parm_T1_max'], port_wizard.link_factory('modem')['parm_T1_max'])
        self.assertEqual(port['parm_tx_confirm'], 'ptt')

    def test_texts(self):
        from cfg.string_tab_wizard import _DE_EN_NL
        keys = ('wz_pw_link_title', 'wz_pw_link_help', 'wz_pw_link_factory', 'wz_pw_tx_confirm',
                'wz_pw_tx_confirm_help', 'wz_pw_txc_ptt', 'wz_pw_txc_off', 'wz_pw_t1_max', 'wz_pw_t1_max_help',
                'wz_pw_t1_jitter', 'wz_pw_t1_jitter_help', 'wz_err_pw_range', 'wz_ch_tx_confirm', 'wz_ch_t1_max',
                'wz_ch_t1_jitter', 'wz_note_tx_confirm')
        for key in keys:
            self.assertEqual(len(_DE_EN_NL[key]), 3, key)


class _DwCfg(_FakeCfg):
    """ _FakeCfg with the 'ext_process' list (managed programs) """

    def __init__(self, ports=None):
        super().__init__(ports)
        self.ext = []
        self.saves = 0

    def get_ext_process_cfg(self):
        return [dict(i) for i in self.ext]

    def set_ext_process_cfg(self, lst):
        self.ext = [dict(i) for i in lst]

    def request_save(self):
        self.saves += 1
        return True


class TestManagedDirewolf(unittest.TestCase):
    """ 'let PoPT start Dire Wolf' (KOORDINATION GO, API core/ext_process/direwolf_setup.py of DEV-Direwolf) """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.exe = os.path.join(tmp.name, 'direwolf')
        with open(self.exe, 'w') as f:
            f.write('#!/bin/sh\nexit 0\n')
        os.chmod(self.exe, 0o755)

    def _build(self, exe=None, audio=(('plughw:2,0', 'USB Audio'),)):
        exe = self.exe if exe is None else exe
        return port_wizard.build({}, STATIONS, lambda: ['/dev/ttyUSB0'], find_exe=lambda: exe,
                                 audio=lambda: list(audio))

    def _walk(self, state, **kw):
        run = WizardRun(self._build(**kw), state=dict({'kind': 'modem', 'dw_managed': True}, **state))
        for _ in range(12):
            if run.is_preview():
                return run
            if not run.next():
                raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
        raise AssertionError('no preview')

    def _visible(self, run):
        return [f.key for f in run.current_step().fields if f.is_visible(run.state)]

    def test_off_by_default(self):
        run = _walk({'kind': 'modem'})
        self.assertFalse(run.get('dw_managed'))
        self.assertNotIn('direwolf', [s.id for s in run.visible_steps()])
        self.assertEqual([f.key for f in run.sends_fields()], ['start_now'])

    def test_step_order_and_defaults(self):
        run = self._walk({})
        ids = [s.id for s in run.visible_steps()]
        self.assertEqual(ids[:6], ['kind', 'modem', 'stations', 'direwolf', 'link', 'name'])
        self.assertEqual((run.get('dw_exe'), run.get('dw_adevice'), run.get('dw_ptt')), (self.exe, 'plughw:2,0', 'none'))
        self.assertEqual([f.key for f in run.sends_fields()], ['dw_start'])     # start_now hidden: dw_start says it
        self.assertFalse(run.get('dw_start'))
        run.goto('modem')
        self.assertNotIn('modem_host', self._visible(run))

    def test_no_program_found_only_a_hint(self):
        run = WizardRun(self._build(exe=''), state={'kind': 'modem', 'dw_managed': True})
        while run.current_step().id != 'direwolf':
            self.assertTrue(run.next(), run.errors)
        self.assertIn('dw_missing', self._visible(run))
        self.assertFalse(run.next())
        self.assertEqual(run.errors['dw_exe'][0], 'wz_err_required')
        run.set('dw_exe', '/nowhere/direwolf')
        self.assertFalse(run.next())
        self.assertEqual(run.errors['dw_exe'][0], 'wz_err_pw_dw')     # the check of DEV-Direwolf's API
        run.set('dw_exe', self.exe)
        self.assertTrue(run.next(), run.errors)

    def test_ptt_fields(self):
        run = WizardRun(self._build(), state={'kind': 'modem', 'dw_managed': True})
        while run.current_step().id != 'direwolf':
            self.assertTrue(run.next(), run.errors)
        for ptt, extra in (('none', []), ('serial', ['dw_ptt_device', 'dw_ptt_line']), ('cm108', ['dw_ptt_device']),
                           ('gpio', ['dw_ptt_gpio'])):
            run.set('dw_ptt', ptt)
            vis = self._visible(run)
            self.assertEqual([k for k in vis if k in ('dw_ptt_device', 'dw_ptt_line', 'dw_ptt_gpio')], extra, ptt)
        run.set('dw_ptt', 'serial')
        run.set('dw_ptt_device', 'kein gerät')
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_pw_dw')
        run.set('dw_ptt_device', '/dev/ttyUSB0')
        self.assertTrue(run.next(), run.errors)
        self.assertEqual(port_wizard.dw_gen(run.state),
                         {'adevice': 'plughw:2,0', 'ptt_type': 'serial', 'ptt_device': '/dev/ttyUSB0',
                          'ptt_line': 'RTS', 'modem': 1200})
        # Lückenprüfung L4: the modem is chosen here (factory 1200), it reaches the instance
        self.assertEqual([c.value for c in port_wizard.modem_choices()], ['300', '1200', '2400', '4800', '9600'])
        run.set('dw_modem', '9600')
        self.assertEqual(port_wizard.dw_gen(run.state)['modem'], 9600)
        inst, errors = port_wizard.dw_instance(run.state, {'parm_PortNr': 0, 'parm_StationCalls': ['MD1ABC'],
                                                           'parm_PortParm': ('127.0.0.1', 10094)}, check_files=False)
        self.assertEqual(errors, [])
        self.assertEqual(inst['gen']['modem'], 9600)

    def test_apply_without_tick(self):
        cfg = _DwCfg()
        pm = _FakePM()
        run = self._walk({'modem_port': '8002'})
        self.assertIn('wz_note_pw_dw_later', [n.text_key for n in run.notes()])
        res = port_wizard.apply(run.state, dict(_ctx(cfg, pm)))
        self.assertEqual([r.text_key for r in res], ['wz_res_pw_dw_saved', 'wz_res_port_saved', 'wz_res_pw_dw_later'])
        port = cfg.ports[0]
        self.assertEqual((port['parm_PortTyp'], tuple(port['parm_PortParm']), port['parm_ext_instance']),
                         ('KISSTCP', ('127.0.0.1', 8002), 'dw-port0'))
        inst = cfg.ext[0]
        self.assertEqual((inst['name'], inst['exe'], inst['conf_mode'], inst['autostart'], inst['kiss_port']),
                         ('dw-port0', self.exe, 'popt', False, 8002))
        self.assertEqual((inst['gen']['mycall'], inst['gen']['adevice']), ('MD1ABC', 'plughw:2,0'))
        self.assertTrue(inst['tx_confirm'])                 # R42: new instance, PTT lines in the log
        self.assertEqual(port['parm_tx_confirm'], 'ptt')    # ... and the port uses them
        self.assertEqual(pm.reinit, [])                     # nothing started
        self.assertEqual(cfg.saves, 1)

    def test_apply_with_tick_starts(self):
        cfg = _DwCfg()
        pm = _FakePM()
        run = self._walk({})
        run.set_sends('dw_start', True)
        plan = {c.text_key: c for c in run.plan()}
        self.assertTrue(plan['wz_ch_pw_dw_start'].sends)
        self.assertNotIn('wz_note_pw_dw_later', [n.text_key for n in run.notes()])
        res = port_wizard.apply(run.state, dict(_ctx(cfg, pm)))
        self.assertEqual([r.text_key for r in res][-1], 'wz_res_port_starting')
        self.assertTrue(cfg.ext[0]['autostart'])
        self.assertEqual(pm.reinit, [0])

    def test_apply_refuses_bad_instance(self):
        cfg = _DwCfg()
        run = self._walk({})
        run.state['dw_exe'] = '/nowhere/direwolf'          # gone between the step and finish
        res = port_wizard.apply(run.state, dict(_ctx(cfg)))
        self.assertEqual(res[-1].text_key, 'wz_res_pw_dw_fail')
        self.assertFalse(res[-1].ok)
        self.assertEqual((cfg.ext, cfg.ports, cfg.port_saves), ([], {}, 0))

    def test_texts(self):
        from cfg.string_tab_wizard import _DE_EN_NL
        for key in ('wz_pw_dw_managed', 'wz_pw_dw_managed_help', 'wz_pw_dw_title', 'wz_pw_dw_help', 'wz_pw_dw_exe',
                    'wz_pw_dw_exe_hint', 'wz_pw_dw_missing', 'wz_pw_dw_adevice', 'wz_pw_dw_adevice_hint',
                    'wz_pw_dw_ptt', 'wz_pw_dw_ptt_none', 'wz_pw_dw_ptt_serial', 'wz_pw_dw_ptt_cm108',
                    'wz_pw_dw_ptt_gpio', 'wz_pw_dw_ptt_device', 'wz_pw_dw_ptt_device_hint', 'wz_pw_dw_ptt_line',
                    'wz_pw_dw_ptt_gpio_pin', 'wz_pw_dw_start', 'wz_err_pw_dw', 'wz_pr_pw_dw_later', 'wz_ch_pw_dw',
                    'wz_ch_pw_dw_audio', 'wz_ch_pw_dw_ptt', 'wz_ch_pw_dw_start', 'wz_note_pw_dw',
                    'wz_note_pw_dw_later', 'wz_res_pw_dw_fail', 'wz_res_pw_dw_saved', 'wz_res_pw_dw_later'):
            self.assertEqual(len(_DE_EN_NL[key]), 3, key)


class TestConflicts(unittest.TestCase):

    def test_axip_same_udp_port(self):
        ports = {0: _axip(0, 10093)}
        self.assertEqual(port_wizard.port_conflict({'kind': 'axip', 'axip_port': '10093'}, ports), 0)
        self.assertIsNone(port_wizard.port_conflict({'kind': 'axip', 'axip_port': '10094'}, ports))
        run = WizardRun(port_wizard.build(ports, STATIONS), state={'kind': 'axip', 'axip_port': '10093'})
        run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_port_used')
        self.assertEqual(run.errors[''][1], (0, 'AXIP'))

    def test_probe_skips_own_port(self):
        ports = {0: _axip(0, 10093)}
        run = WizardRun(port_wizard.build(ports, STATIONS), state={'kind': 'axip', 'axip_port': '10093'})
        run.next()
        res = run.run_probe(run.current_step().probes[0])
        self.assertEqual((res.status, res.text_key, res.args), (PROBE_WARN, 'wz_pr_skip_own', (0,)))

    def test_serial_modem_kernel_telnet(self):
        ports = {0: {'parm_PortTyp': 'KISSSER', 'parm_PortParm': ('/dev/ttyUSB0', 9600)},
                 1: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('127.0.0.1', 8001)},
                 2: {'parm_PortTyp': 'AX25KERNEL', 'parm_PortParm': ('ax0', 0)},
                 3: {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('127.0.0.1', 10095)}}
        c = port_wizard.port_conflict
        self.assertEqual(c({'kind': 'serial', 'serial_dev': '/dev/ttyUSB0'}, ports), 0)
        self.assertIsNone(c({'kind': 'serial', 'serial_dev': '/dev/ttyUSB1'}, ports))
        self.assertEqual(c({'kind': 'modem', 'modem_host': '127.0.0.1', 'modem_port': '8001'}, ports), 1)
        self.assertIsNone(c({'kind': 'modem', 'modem_host': '192.0.2.10', 'modem_port': '8001'}, ports))
        self.assertEqual(c({'kind': 'modem', 'modem_host': 'localhost', 'modem_port': '8001'}, ports), 1)
        self.assertEqual(c({'kind': 'kernel', 'kernel_iface': 'ax0'}, ports), 2)
        self.assertEqual(c({'kind': 'telnet', 'tn_bind': '0.0.0.0', 'tn_port': '10095'}, ports), 3)
        self.assertIsNone(c({'kind': 'axip', 'axip_port': '10095'}, ports))


class TestTelnet(unittest.TestCase):

    def test_needs_node(self):
        run = WizardRun(port_wizard.build({}, {'MD1ABC': 'USER'}), state={'kind': 'telnet'})
        run.next()
        self.assertEqual(run.current_step().id, 'telnet')
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_no_node')

    def test_cfg_and_notes(self):
        run = _walk({'kind': 'telnet', 'tn_port': '10096'})
        self.assertEqual(run.get('tn_bind'), '127.0.0.1')
        self.assertEqual(run.get('tn_station'), 'MD2NOD')
        keys = [n.text_key for n in run.notes()]
        self.assertIn('wz_note_telnet_local', keys)
        self.assertNotIn('wz_note_telnet_open', keys)
        cfg = port_wizard.build_port_cfg(run.state, 4, {'parm_TXD': 400})
        self.assertEqual(cfg['parm_PortTyp'], 'TELNET')
        self.assertEqual(cfg['parm_PortParm'], ('127.0.0.1', 10096))
        self.assertEqual(cfg['parm_telnet']['station'], 'MD2NOD')
        self.assertFalse(cfg['parm_telnet']['guest_login'])
        self.assertEqual(cfg['parm_StationCalls'], ['MD2NOD'])
        self.assertFalse(cfg['parm_kiss_is_on'])

    def test_open_bind_and_guest_warned(self):
        run = _walk({'kind': 'telnet', 'tn_bind': '0.0.0.0', 'tn_port': '10096', 'tn_guest': True})
        keys = [n.text_key for n in run.notes()]
        self.assertIn('wz_note_telnet_open', keys)
        self.assertIn('wz_note_telnet_guest', keys)
        self.assertNotIn(True, [n.radio for n in run.notes()])
        self.assertEqual(run.sends_fields(), [])


class TestMesh(unittest.TestCase):
    """ Lückenprüfung Meshtastic L1: a mesh port from the wizard (Meshtastic over WiFi, MeshCore over USB). """

    def test_meshtastic_over_wifi(self):
        cfg, pm = _FakeCfg(), _FakePM()
        run = _walk({'kind': 'mesh', 'mesh_target': '192.0.2.30'}, ctx=_ctx(cfg, pm))
        ids = [s.id for s in run.visible_steps()]
        self.assertIn('mesh', ids)
        self.assertIn('stations', ids)
        self.assertNotIn('link', ids)                   # no T1 / TX confirmation on a mesh port
        self.assertEqual(run.get('port_name'), 'Mesh')
        self.assertEqual(run.get('mesh_port'), '4403')
        self.assertEqual([f.key for f in run.sends_fields()], ['start_now'])    # LoRa: radio rule
        self.assertIn('wz_note_mesh', [n.text_key for n in run.notes()])
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(pm.reinit, [])                 # not started without the tick
        port = cfg.ports[0]
        self.assertEqual((port['parm_PortTyp'], port['parm_PortParm']), ('MESHTASTIC', ('192.0.2.30', 4403)))
        self.assertEqual(port['parm_meshtastic']['conn'], 'tcp')
        self.assertFalse(port['parm_meshtastic']['bridge_console'])      # no guest access by default
        self.assertEqual(port['parm_meshtastic']['bridge_nodes'], {})
        self.assertFalse(port['parm_kiss_is_on'])
        self.assertEqual(port['parm_MaxFrame'], 1)
        self.assertEqual(port['parm_StationCalls'], ['MD1ABC', 'MD2NOD'])

    def test_meshcore_on_usb_started_with_tick(self):
        cfg, pm = _FakeCfg(), _FakePM()
        run = _walk({'kind': 'mesh', 'mesh_backend': 'MESHCORE', 'mesh_target': '/dev/ttyACM0'},
                    ctx=_ctx(cfg, pm))
        self.assertTrue(port_wizard.mesh_serial(run.state))        # no TCP port field for a USB device
        self.assertEqual(port_wizard.mesh_tcp_port(run.state), 0)
        run.set_sends('start_now', True)
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(pm.reinit, [0])
        port = cfg.ports[0]
        self.assertEqual((port['parm_PortTyp'], port['parm_PortParm']), ('MESHCORE', ('/dev/ttyACM0', 0)))
        self.assertEqual(port['parm_meshcore']['conn'], 'serial')
        self.assertNotIn('parm_meshtastic', port)

    def test_meshcore_default_tcp_port(self):
        run = _walk({'kind': 'mesh', 'mesh_backend': 'MESHCORE', 'mesh_target': '192.0.2.31'})
        self.assertEqual(run.get('mesh_port'), '5000')

    def test_target_needed_and_same_device_refused(self):
        run = _to_step({'kind': 'mesh'}, 'mesh')
        self.assertFalse(run.next())
        self.assertIn('mesh_target', run.errors)
        ports = {1: {'parm_PortNr': 1, 'parm_PortName': 'Mesh', 'parm_PortTyp': 'MESHCORE',
                     'parm_PortParm': ('/dev/ttyACM0', 0)}}
        c = port_wizard.port_conflict
        self.assertEqual(c({'kind': 'mesh', 'mesh_target': '/dev/ttyACM0'}, ports), 1)
        self.assertIsNone(c({'kind': 'mesh', 'mesh_target': '/dev/ttyACM1'}, ports))

    def test_texts(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_pw_mesh', 'wz_pw_mesh_help', 'wz_pw_mesh_title', 'wz_pw_mesh_step_help',
                    'wz_pw_mesh_backend', 'wz_pw_mesh_target', 'wz_pw_mesh_target_help', 'wz_pw_mesh_info',
                    'wz_note_mesh', 'wz_note_mesh_lib'):
            self.assertTrue(all(STR_TABLE_WIZARD[key]), key)


class TestRadioRule(unittest.TestCase):

    def test_radio_kinds_have_start_switch(self):
        for kind in ('serial', 'modem', 'kernel'):
            run = _walk({'kind': kind})
            self.assertEqual([f.key for f in run.sends_fields()], ['start_now'], kind)
            self.assertFalse(run.get('start_now'))
            run.set('start_now', True)       # only set_sends switches it on
            self.assertFalse(run.get('start_now'))
        for kind in ('axip', 'telnet'):
            self.assertEqual(_walk({'kind': kind, 'tn_port': '10096'}).sends_fields(), [], kind)

    def test_radio_notes_honest(self):
        """ review R17b S3: the notes say PoPT answers incoming connects """
        self.assertIn('wz_note_modem', [n.text_key for n in _walk({'kind': 'modem'}).notes()])
        self.assertIn('wz_note_kernel', [n.text_key for n in _walk({'kind': 'kernel'}).notes()])
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key in ('wz_note_modem', 'wz_note_kernel'):
            self.assertIn('connectet', STR_TABLE_WIZARD[key][0])

    def test_radio_port_not_started_without_tick(self):
        cfg, pm = _FakeCfg(), _FakePM()
        run = _walk({'kind': 'modem'}, ctx=_ctx(cfg, pm))
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(pm.reinit, [])
        self.assertEqual([r.text_key for r in run.results], ['wz_res_port_saved', 'wz_res_port_next_start'])
        self.assertEqual(cfg.port_saves, 1)
        self.assertEqual(cfg.ports[0]['parm_PortTyp'], 'KISSTCP')
        self.assertEqual(cfg.ports[0]['parm_PortParm'], ('127.0.0.1', 8001))
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD1ABC', 'MD2NOD'])

    def test_radio_port_started_with_tick(self):
        cfg, pm = _FakeCfg({0: _axip(0)}), _FakePM()
        run = _walk({'kind': 'serial', 'serial_dev': '/dev/ttyUSB0'}, port_cfgs=cfg.ports, ctx=_ctx(cfg, pm))
        run.set_sends('start_now', True)
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(pm.reinit, [1])
        res = run.results[-1]
        self.assertEqual(res.text_key, 'wz_res_port_starting')
        self.assertIsNone(res.poll())
        pm.ports[1].device_is_running = True
        self.assertEqual(res.poll(), (True, 'wz_res_port_running', (1,)))


class TestApply(unittest.TestCase):

    def test_axip_starts_at_once(self):
        cfg, pm = _FakeCfg(), _FakePM()
        run = _walk({'kind': 'axip', 'axip_port': '10094'}, ctx=_ctx(cfg, pm))
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(pm.reinit, [0])
        self.assertEqual(cfg.ports[0]['parm_PortParm'], ('0.0.0.0', 10094))
        self.assertIn('wz_note_port_start', [n.text_key for n in run.notes()])

    def test_core_t2_live_needs_no_reinit(self):
        pm = _FakePM_T2('live')
        run = _walk({'kind': 'axip', 'axip_port': '10094'}, ctx=_ctx(_FakeCfg(), pm))
        self.assertTrue(run.finish())
        self.assertEqual((pm.applied, pm.reinit), ([0], []))
        pm = _FakePM_T2('reinit')
        run = _walk({'kind': 'axip', 'axip_port': '10094'}, ctx=_ctx(_FakeCfg(), pm))
        self.assertTrue(run.finish())
        self.assertEqual((pm.applied, pm.reinit), ([0], [0]))

    def test_no_port_manager(self):
        run = _walk({'kind': 'axip'}, ctx=_ctx(_FakeCfg(), None))
        self.assertTrue(run.finish())
        self.assertEqual(run.results[-1].text_key, 'wz_res_port_next_start')

    def test_clash_appearing_after_start_is_refused(self):
        cfg = _FakeCfg()
        run = _walk({'kind': 'axip', 'axip_port': '10093'}, ctx=_ctx(cfg, _FakePM()))
        cfg.ports[0] = _axip(0, 10093)     # e.g. the port settings saved one meanwhile
        self.assertFalse(run.finish())
        self.assertEqual(cfg.port_saves, 0)

    def test_start_error_reported(self):
        class Broken(_FakePM):
            def reinit_port(self, port_id):
                raise RuntimeError('x')
        run = _walk({'kind': 'axip'}, ctx=_ctx(_FakeCfg(), Broken()))
        run.finish()
        self.assertEqual([r.ok for r in run.results], [True, False])

    def test_poll_timeout(self):
        now = [0.0]
        poll = port_wizard.port_poll(_FakePM(), 3, timeout=5, clock=lambda: now[0])
        self.assertIsNone(poll())
        now[0] = 6
        self.assertEqual(poll(), (False, 'wz_res_port_not_running', (3,)))

    def test_cancel_writes_nothing(self):
        cfg = _FakeCfg()
        run = _walk({'kind': 'axip'}, ctx=_ctx(cfg, _FakePM()))
        run.cancel()
        self.assertEqual((cfg.ports, cfg.port_saves), ({}, 0))


class TestProbes(unittest.TestCase):

    def test_udp_busy_and_free(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(('127.0.0.1', 0))
            busy = sock.getsockname()[1]
            self.assertEqual(probes.udp_free(busy, '127.0.0.1').status, PROBE_FAIL)
        finally:
            sock.close()
        self.assertEqual(probes.udp_free(busy, '127.0.0.1').status, PROBE_OK)

    def test_tcp_reachable_and_free(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            srv.bind(('127.0.0.1', 0))
            srv.listen(1)
            port = srv.getsockname()[1]
            self.assertEqual(probes.tcp_reachable('127.0.0.1', port).status, PROBE_OK)
            self.assertEqual(probes.tcp_free(port, '127.0.0.1').status, PROBE_FAIL)
        finally:
            srv.close()
        res = probes.tcp_reachable('127.0.0.1', port)
        self.assertEqual(res.status, PROBE_WARN)
        self.assertEqual(probes.tcp_reachable('127.0.0.1', 'x').status, PROBE_WARN)

    def test_serial_and_kernel(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(probes.serial_present(os.path.join(tmp, 'ttyNONE')).status, PROBE_WARN)
            dev = os.path.join(tmp, 'ttyFAKE')
            open(dev, 'w').close()
            if not sys.platform.startswith('win'):
                self.assertEqual(probes.serial_present(dev).status, PROBE_OK)
                os.makedirs(os.path.join(tmp, 'net', 'ax0'))
                if sys.platform.startswith('linux'):
                    self.assertEqual(probes.kernel_iface('ax0', os.path.join(tmp, 'net')).status, PROBE_OK)
                    self.assertEqual(probes.kernel_iface('ax1', os.path.join(tmp, 'net')).status, PROBE_WARN)
        self.assertEqual(probes.serial_present('').status, PROBE_FAIL)
        self.assertEqual(probes.kernel_iface('../x').status, PROBE_FAIL)

    def test_probe_blocks_until_override(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(('0.0.0.0', 0))
            busy = str(sock.getsockname()[1])
            run = WizardRun(port_wizard.build({}, STATIONS), state={'kind': 'axip', 'axip_port': busy})
            run.next()
            probe = run.current_step().probes[0]
            self.assertEqual(run.run_probe(probe).status, PROBE_FAIL)
            self.assertFalse(run.next())
            self.assertEqual(run.errors[''][0], 'wz_pr_bind_busy')
            run.override_probe(probe.id)
            self.assertTrue(run.next())
        finally:
            sock.close()


REAL_SAVE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from core.wizard import port_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
state = json.loads(sys.argv[2])
run = WizardRun(port_wizard.build(POPT_CFG.get_port_CFGs(), {'MD1ABC': 'USER', 'MD2NOD': 'NODE'}), state=state,
                ctx={'port_manager': None})
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
for pid, cfg in sorted(POPT_CFG.get_port_CFGs().items()):
    print('port', pid, cfg['parm_PortTyp'], tuple(cfg['parm_PortParm']), cfg['parm_StationCalls'],
          cfg.get('parm_telnet', {}).get('station', '-'))
"""


class TestRealSave(unittest.TestCase):
    """ Real POPT_CFG in an empty temp dir: two wizard runs add port 0 and 1, a second interpreter reads them. """

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_two_ports(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            out = self._py(REAL_SAVE, tmp, json.dumps({'kind': 'axip', 'axip_port': '10093'}))
            self.assertIn("'wz_res_port_saved', 'wz_res_port_next_start']", out)
            out = self._py(REAL_SAVE, tmp, json.dumps({'kind': 'telnet', 'tn_port': '10094'}))
            self.assertIn("finish True ['wz_res_backup', 'wz_res_port_saved', 'wz_res_port_next_start']", out)
            # the same AXIP port again: refused, nothing written
            out = self._py(REAL_SAVE.replace("assert run.next(), run.errors", "break"), tmp,
                           json.dumps({'kind': 'axip', 'axip_port': '10093'}))
            self.assertIn('finish False', out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("port 0 AXIP ('0.0.0.0', 10093) ['MD1ABC', 'MD2NOD'] -", out)
            self.assertIn("port 1 TELNET ('127.0.0.1', 10094) ['MD2NOD'] MD2NOD", out)
            self.assertEqual(sorted(f for f in os.listdir(os.path.join(tmp, 'data')) if f.startswith('port')),
                             ['port0.popt', 'port1.popt'])

    def test_managed_direwolf(self):
        # the instance goes into the main config (request_save), the port names it; a second process reads both
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            exe = os.path.join(tmp, 'direwolf')
            with open(exe, 'w') as f:
                f.write('#!/bin/sh\nexit 0\n')
            os.chmod(exe, 0o755)
            save = REAL_SAVE.replace("print('finish'", "POPT_CFG.close_saves() if False else None\nprint('finish'")
            save += "POPT_CFG.close_saves()\n"
            out = self._py(save, tmp, json.dumps({'kind': 'modem', 'modem_port': '10093', 'dw_managed': True,
                                                  'dw_exe': exe, 'dw_adevice': 'plughw:1,0'}))
            self.assertIn("'wz_res_pw_dw_saved', 'wz_res_port_saved', 'wz_res_pw_dw_later']", out)
            out = self._py(REAL_READ + """
for i in POPT_CFG.get_ext_process_cfg():
    print('inst', i['name'], i['conf_mode'], i['autostart'], i['kiss_port'], i['gen']['mycall'], i['tx_confirm'])
print('ext', POPT_CFG.get_port_CFG_fm_id(0).get('parm_ext_instance'))
""", tmp)
            self.assertIn("port 0 KISSTCP ('127.0.0.1', 10093)", out)
            self.assertIn('inst dw-port0 popt False 10093 MD1ABC True', out)
            self.assertIn('ext dw-port0', out)


class TestNoTk(unittest.TestCase):

    def test_core_part_without_tk(self):
        code = ('import sys\n'
                'class Block:\n'
                '    def find_spec(self, name, path=None, target=None):\n'
                '        if name.split(".")[0] in ("tkinter", "_tkinter", "gui", "matplotlib"):\n'
                '            raise ImportError("blocked " + name)\n'
                'sys.meta_path.insert(0, Block())\n'
                'from core.wizard import port_wizard, probes\n'
                'w = port_wizard.build({}, {"MD1ABC": "USER"})\n'
                'print("ok", len(w.steps))\n')
        out = subprocess.run([sys.executable, '-c', code], cwd=REPO, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith('ok'), out.stdout)


if __name__ == '__main__':
    unittest.main()
