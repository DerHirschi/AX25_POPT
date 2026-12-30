"""
Wizard W7 'add a forward partner' (DEV-Wizard, plan §5 W7): partner call and H address, way (port, digis or the
AXIP address), software of the partner (fwd_mode, bin_mode), what goes over it, radio rule (no outgoing forward
without the tick in the preview), save through BBS.apply_cfg / bbs_cfg_check.apply_offline (read-modify-write,
same checks as the BBS settings), real POPT_CFG in a temp dir, menu entry and the follow-up of the mailbox wizard.
Example values: calls MD<n>xxx, addresses RFC 5737, ports from 10093.
"""
import copy
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import fwd_wizard
from core.wizard.model import WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
    2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_StationCalls': ['MD1ABC']},
}
STATIONS = {'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'},
            'MD1ABC-8': {'stat_parm_Call': 'MD1ABC-8', 'stat_parm_cli': 'BOX'}}
PARTNER = {'dest_call': 'md2bbs-8', 'regio': '#hh.deu.eu'}


def _bbs_cfg(**kw):
    from cfg.default_config import getNew_BBS_cfg
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1ABC-8', sysop='MD1ABC', regio='#HH.DEU.EU', enable_fwd=True)
    cfg.update(kw)
    return cfg


class _FakeCfg:

    def __init__(self, bbs=None):
        self.bbs = copy.deepcopy(_bbs_cfg() if bbs is None else bbs)
        self.log = []

    def get_BBS_cfg(self):
        return copy.deepcopy(self.bbs)

    def set_BBS_cfg(self, cfg):
        self.log.append('bbs')
        self.bbs = copy.deepcopy(cfg)

    def request_save(self):
        self.log.append('request_save')
        return True

    def get_stat_CFGs(self):
        return copy.deepcopy(STATIONS)

    def get_stat_CFG_keys(self):
        return list(STATIONS)

    def get_port_CFGs(self):
        return copy.deepcopy(PORTS)


class _FakeBBS:
    """ BBS.apply_cfg contract (BS1b): -> (ok, errors, pending) """

    def __init__(self, cfg, answer=None):
        self.cfg = cfg
        self.got = []
        self.answer = answer

    def apply_cfg(self, new, way=''):
        self.got.append(copy.deepcopy(new))
        if self.answer is not None:
            return self.answer
        self.cfg.bbs = copy.deepcopy(new)
        return True, [], False


def _build(bbs=None, **kw):
    return fwd_wizard.build(_bbs_cfg() if bbs is None else bbs, PORTS, STATIONS, **kw)


def _walk(state=None, **kw):
    run = WizardRun(_build(**kw), state=dict(state or {}))
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


def _stuck(state, step_id, **kw):
    """ -> errors of step_id after next() there """
    run = WizardRun(_build(**kw), state=dict(state))
    while run.current_step().id != step_id:
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    if run.next():
        raise AssertionError(f'{step_id} passed')
    return run.errors


class TestSteps(unittest.TestCase):

    def test_walk_radio_partner(self):
        run = _walk(dict(PARTNER, via='md3dig md4dig'))
        self.assertEqual([s.id for s in run.visible_steps()][:4], ['partner', 'way', 'software', 'what'])
        entry = fwd_wizard.new_partner(run.state)
        self.assertEqual((entry['dest_call'], entry['regio'], entry['port_id'], entry['via_calls']),
                         ('MD2BBS-8', '#HH.DEU.EU', 0, ['MD3DIG', 'MD4DIG']))
        self.assertEqual(fwd_wizard.partner_key(run.get('dest_call')), 'MD2BBS')

    def test_partner_checks(self):
        self.assertIn('dest_call', _stuck({'dest_call': 'kein call', 'regio': '#HH.DEU.EU'}, 'partner'))
        errs = _stuck({'dest_call': 'MD1ABC-3', 'regio': '#HH.DEU.EU'}, 'partner')
        self.assertEqual(errs['dest_call'][0], 'wz_err_fw_own')         # bbs_err_partner_own of the BBS rules
        bbs = _bbs_cfg(fwd_bbs_cfg={'MD2BBS': {'dest_call': 'MD2BBS', 'port_id': 0}})
        self.assertEqual(_stuck(PARTNER, 'partner', bbs=bbs)['dest_call'], ('wz_err_fw_exists', ('MD2BBS',)))
        self.assertEqual(_stuck({'dest_call': 'MD2BBS', 'regio': 'HH'}, 'partner')['regio'][0], 'bbs_err_regio_short')

    def test_needs_the_mailbox(self):
        errs = _stuck(PARTNER, 'partner', bbs=_bbs_cfg(user='NOCALL'))
        self.assertEqual(errs[''], ('wz_err_fw_no_bbs', ()))

    def test_ports_without_telnet(self):
        run = _walk(PARTNER)
        run.goto('way')
        port_field = run.current_step().fields[0]
        self.assertEqual([c.value for c in port_field.get_choices(run.state)], [0, 1])

    def test_axip_way(self):
        errs = _stuck(dict(PARTNER, port=1, axip_host='192.0.2.10', axip_port='0'), 'way')
        self.assertIn('axip_port', errs)
        run = _walk(dict(PARTNER, port=1, axip_host='192.0.2.10', axip_port='10094', via='MD3DIG'))
        entry = fwd_wizard.new_partner(run.state)
        self.assertEqual(entry['axip_add'], ('192.0.2.10', 10094))
        self.assertIn('192.0.2.10:10094', {c.text_key: c.new for c in run.plan()}['wz_ch_fw_way'])
        run.goto('way')
        self.assertNotIn('via', [f.key for f in run.current_step().fields if f.is_visible(run.state)])

    def test_too_many_digis(self):
        errs = _stuck(dict(PARTNER, via='MD3A MD3B MD3C MD3D MD3E MD3F MD3G MD3H'), 'way')
        self.assertEqual(errs['via_calls'][0], 'bbs_err_via_many')

    def test_software_sets_protocol(self):
        for sw, mode, binary in (('popt', 'AUTO', True), ('fbb', 'FBB', True), ('openbcm', 'AUTO', False),
                                 ('other', 'AUTO', False)):
            entry = fwd_wizard.new_partner(_walk(dict(PARTNER, software=sw)).state)
            self.assertEqual((entry['fwd_mode'], entry['bin_mode']), (mode, binary), sw)

    def test_what(self):
        entry = fwd_wizard.new_partner(_walk(dict(PARTNER, pn_fwd=False, bl='none')).state)
        self.assertEqual((entry['pn_fwd'], entry['bl_fwd']), (False, False))
        entry = fwd_wizard.new_partner(_walk(PARTNER).state)
        self.assertEqual((entry['pn_fwd'], entry['bl_fwd']), (True, True))


class TestRadioRule(unittest.TestCase):

    def test_no_outgoing_forward_by_default(self):
        run = _walk(PARTNER)
        self.assertEqual([f.key for f in run.sends_fields()], ['connect'])
        entry = fwd_wizard.new_partner(run.state)
        self.assertEqual((entry['noConnect'], entry['reverseFWD']), (True, False))
        self.assertEqual(entry['scheduler_cfg']['repeat_min'], fwd_wizard.SCHEDULE_MIN)
        plan = {c.text_key: c for c in run.plan()}
        self.assertEqual(plan['wz_ch_fw_connect'].new, '✖')
        self.assertFalse(plan['wz_ch_fw_connect'].sends)
        self.assertTrue([n for n in run.notes() if n.radio])

    def test_tick_calls_every_30_min(self):
        run = _walk(PARTNER)
        run.set_sends('connect', True)
        entry = fwd_wizard.new_partner(run.state)
        self.assertEqual((entry['noConnect'], entry['reverseFWD']), (False, True))
        self.assertTrue({c.text_key: c for c in run.plan()}['wz_ch_fw_connect'].sends)
        from fnc.str_fnc import get_strTab
        self.assertIn(str(fwd_wizard.SCHEDULE_MIN), get_strTab('wz_fw_connect', 0))

    def test_main_switch_off_note(self):
        # auto_conn (main switch of the automatic calls, R42 Block A) is never touched; off -> said with the tick
        for auto_conn, tick, shown in ((False, True, True), (False, False, False), (True, True, False)):
            run = _walk(PARTNER, bbs=_bbs_cfg(auto_conn=auto_conn))
            if tick:
                run.set_sends('connect', True)
            self.assertEqual('wz_note_fw_auto_conn_off' in [n.text_key for n in run.notes()], shown, (auto_conn, tick))
            cfg = _FakeCfg(_bbs_cfg(auto_conn=auto_conn))
            run.ctx = {'cfg': cfg, 'bbs': None, 'backup': None}
            run.finish()
            self.assertEqual(cfg.bbs['auto_conn'], auto_conn)

    def test_pms_note(self):
        run = _walk(PARTNER, bbs=_bbs_cfg(enable_fwd=False))
        self.assertIn('wz_note_fw_pms', [n.text_key for n in run.notes()])


class TestApply(unittest.TestCase):

    def test_read_modify_write(self):
        other = dict(fwd_wizard.new_partner({'dest_call': 'MD5BBS', 'regio': '#M.DEU.EU', 'port': 0}),
                     l4_hint_sent=True, conn_script=['C MD5BBS'])
        cfg = _FakeCfg(_bbs_cfg(fwd_bbs_cfg={'MD5BBS': other, 'NOCALL': {}}, local_theme=['XY']))
        bbs = _FakeBBS(cfg)
        run = _walk(PARTNER)
        run.ctx = {'cfg': cfg, 'bbs': bbs, 'backup': None}
        self.assertTrue(run.finish())
        self.assertEqual([r.text_key for r in run.results],
                         ['wz_res_fw_saved', 'wz_res_fw_connect_off'])
        new = bbs.got[0]
        self.assertEqual(sorted(new['fwd_bbs_cfg']), ['MD2BBS', 'MD5BBS'])
        self.assertEqual(new['fwd_bbs_cfg']['MD5BBS'], other)               # untouched, runtime flag kept
        self.assertEqual(new['local_theme'], ['XY'])
        self.assertNotIn('l4_hint_sent', new['fwd_bbs_cfg']['MD2BBS'])

    def test_checks_of_the_bbs_settings_pass(self):
        from bbs import bbs_cfg_check
        cfg = _FakeCfg()
        run = _walk(dict(PARTNER, port=1, axip_host='192.0.2.10', axip_port='10094'))
        new = fwd_wizard.new_bbs_cfg(cfg.get_BBS_cfg(), run.state)
        ok, errors, _warn, _new = bbs_cfg_check.prepare(new, cfg)
        self.assertTrue(ok, errors)

    def test_bbs_refuses(self):
        cfg = _FakeCfg()
        bbs = _FakeBBS(cfg, answer=(False, [('MD2BBS.port_id', 'bbs_err_port_unknown', 7)], False))
        run = _walk(PARTNER)
        run.ctx = {'cfg': cfg, 'bbs': bbs, 'backup': None}
        run.finish()
        self.assertFalse(run.results[-1].ok)
        self.assertEqual(run.results[-1].text_key, 'wz_res_bb_fail')

    def test_without_running_bbs_apply_offline(self):
        cfg = _FakeCfg()
        run = _walk(PARTNER)
        run.set_sends('connect', True)
        run.ctx = {'cfg': cfg, 'bbs': None, 'backup': None}
        run.finish()
        self.assertEqual([r.text_key for r in run.results],
                         ['wz_res_fw_saved', 'wz_res_bb_next_start', 'wz_res_fw_connect_on'])
        self.assertEqual(cfg.log, ['bbs', 'request_save'])
        self.assertFalse(cfg.bbs['fwd_bbs_cfg']['MD2BBS']['noConnect'])

    def test_partner_added_meanwhile_refused(self):
        cfg = _FakeCfg()
        run = _walk(PARTNER)
        cfg.bbs['fwd_bbs_cfg'] = {'MD2BBS': {'dest_call': 'MD2BBS'}}
        run.ctx = {'cfg': cfg, 'bbs': None, 'backup': None}
        run.finish()
        self.assertEqual(run.results[-1].text_key, 'wz_err_fw_exists')
        self.assertEqual(cfg.log, [])

    def test_texts_exist(self):
        from cfg.string_tab_wizard import _DE_EN_NL
        wz = _build()
        keys = {'wz_fw_title', 'wz_fw_menu', 'wz_fw_next_settings', 'wz_bb_next_partner'}
        for step in wz.steps:
            keys |= {step.title_key, step.help_key}
            for f in step.fields:
                keys |= {f.label_key, f.help_key}
                if isinstance(f.choices, list):
                    keys |= {c.label_key for c in f.choices} | {c.help_key for c in f.choices}
        run = _walk(PARTNER)
        keys |= {c.text_key for c in run.plan()} | {n.text_key for n in run.notes()}
        run.ctx = {'cfg': _FakeCfg(), 'bbs': None, 'backup': None}
        run.finish()
        keys |= {r.text_key for r in run.results}
        keys |= {'wz_err_fw_no_bbs', 'wz_err_fw_own', 'wz_err_fw_exists', 'wz_err_fw_regio_needed', 'wz_res_fw_connect_on',
                 'wz_note_fw_auto_conn_off'}
        from fnc.str_fnc import get_strTab
        for key in sorted(k for k in keys if k):
            self.assertTrue(key in _DE_EN_NL or get_strTab(key, 0, warning=False) != key, key)

    def test_menu(self):
        from gui.guiMain import menubar_model
        actions = [action for _head, _label, action, _acc in menubar_model.entries()]
        self.assertIn('wizard_fwd', actions)


REAL_SAVE = r"""
import json, sys, threading, types
sys.path.insert(0, sys.argv[1])
from core.wizard import fwd_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_port_cfg, getNew_station_cfg

if not POPT_CFG.get_stat_CFGs():
    for call, cli in (('MD1ABC', 'USER'), ('MD1ABC-8', 'BOX')):
        st = getNew_station_cfg(); st['stat_parm_Call'] = call; st['stat_parm_cli'] = cli
        POPT_CFG.set_stat_CFG_fm_conf(st)
    port = getNew_port_cfg(); port.update(parm_PortNr=0, parm_PortName='AXIP', parm_PortTyp='AXIP',
                                          parm_StationCalls=['MD1ABC', 'MD1ABC-8'])
    POPT_CFG.set_port_CFG_fm_id(0, port)
    POPT_CFG.save_PORT_CFG_to_file()
    b = POPT_CFG.get_BBS_cfg(); b.update(user='MD1ABC-8', sysop='MD1ABC', regio='#HH.DEU.EU'); POPT_CFG.set_BBS_cfg(b)
bbs = None
if sys.argv[3:] == ['bbs']:
    # the real BBS.apply_cfg on a stand-in for the running BBS (no database here)
    from bbs.bbs_main import BBS
    flags = []
    fake = types.SimpleNamespace(_APPLY_LOCK=threading.Lock(), _fwd_connections=[],
                                 set_pms_cfg=lambda: flags.append('reinit'))
    fake.apply_cfg_change = lambda change, way: BBS.apply_cfg_change(fake, change, way)     # R83 A6: apply_cfg uses it
    bbs = types.SimpleNamespace(apply_cfg=lambda cfg, way='bbs.cfg_apply': BBS.apply_cfg(fake, cfg, way))
run = WizardRun(fwd_wizard.build(POPT_CFG.get_BBS_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs()),
                state={k: v for k, v in json.loads(sys.argv[2]).items() if k != 'connect'}, ctx={'bbs': bbs})
if json.loads(sys.argv[2]).get('connect'):
    run.set_sends('connect', True)
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
POPT_CFG.close_saves()      # as PoPT at shutdown: request_save writes in the background (R28 S1)
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
for call, p in sorted(POPT_CFG.get_BBS_cfg()['fwd_bbs_cfg'].items()):
    print('partner', call, p['dest_call'], p['regio'], p['port_id'], tuple(p['axip_add']), p['noConnect'],
          p['reverseFWD'], p['fwd_mode'], p['bin_mode'])
"""


class TestRealSave(unittest.TestCase):

    def _py(self, code, cwd, *args):
        env = dict(os.environ, POPT_LOG_LEVEL='ERROR', PYTHONDONTWRITEBYTECODE='1')
        res = subprocess.run([sys.executable, '-c', code, REPO] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=120, env=env)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        return res.stdout

    def test_offline_then_through_real_apply_cfg(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            state = dict(PARTNER, port=0, axip_host='192.0.2.10', axip_port='10094', software='openbcm')
            out = self._py(REAL_SAVE, tmp, json.dumps(state))
            self.assertIn("'wz_res_fw_saved', 'wz_res_bb_next_start', 'wz_res_fw_connect_off']", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("partner MD2BBS MD2BBS-8 #HH.DEU.EU 0 ('192.0.2.10', 10094) True False AUTO False", out)
            # second partner with the BBS running and the tick set
            state = {'dest_call': 'MD3BBS', 'regio': '#B.DEU.EU', 'port': 0, 'axip_host': '198.51.100.7',
                     'axip_port': '10095', 'connect': True}
            out = self._py(REAL_SAVE, tmp, json.dumps(state), 'bbs')
            self.assertIn("['wz_res_backup', 'wz_res_fw_saved', 'wz_res_fw_connect_on']", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn("partner MD2BBS MD2BBS-8", out)
            self.assertIn("partner MD3BBS MD3BBS #B.DEU.EU 0 ('198.51.100.7', 10095) False True AUTO True", out)


class TestFollowup(unittest.TestCase):

    def _buttons(self, win):
        buttons = []

        def walk(w):
            for c in w.winfo_children():
                if c.winfo_class() == 'TButton':
                    buttons.append(c)
                walk(c)
        walk(win.win)
        return buttons

    def test_done_page_buttons(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.withdraw()
        from gui.wizard.tk_wizard import WizardWindow
        from core.wizard.model import ApplyResult
        wz = _build()
        wz.apply = lambda s, c: [ApplyResult(True, 'wz_res_fw_saved', ('MD2BBS-8',))]
        run = WizardRun(wz, state=dict(PARTNER))
        while not run.is_preview():
            self.assertTrue(run.next(), run.errors)
        opened = []
        win = WizardWindow(run, master=root, lang=0, lang_key='',
                           followups=[('wz_fw_next_settings', lambda: opened.append(1))])
        win._finish()
        root.update()
        follow = [b for b in self._buttons(win) if b.cget('text').startswith('BBS-Einstellungen')]
        self.assertEqual(len(follow), 1)
        follow[0].invoke()
        self.assertEqual(opened, [1])

    def test_mailbox_wizard_offers_this_one(self):
        import inspect
        from gui.wizard import bbs_app
        src = inspect.getsource(bbs_app.open_bbs_wizard)
        self.assertIn("'wz_bb_next_partner'", src)
        self.assertIn("'wz_fw_next_settings'", src)


class TestNoTk(unittest.TestCase):

    def test_core_without_tk(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import core.wizard.fwd_wizard; "
                "print('tkinter' in sys.modules)")
        res = subprocess.run([sys.executable, '-c', code, REPO], capture_output=True, text=True, timeout=60)
        self.assertEqual(res.stdout.strip(), 'False', res.stderr[-1000:])


if __name__ == '__main__':
    unittest.main()
