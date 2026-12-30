"""
Wizard W9 'set up the mailbox' (DEV-Wizard, agreed with DEV-BBS: BBS>PLAN-WIZARD-1): kind (PMS / with forward),
BBS call (existing BOX station or a new one), sysop, hierarchical address (bbs_cfg_check.check_regio, needed with
forward), ports (never Telnet/INTERN), radio rule (forward connects never switched on; off when forward goes on
here), save: station + ports, then BBS.apply_cfg / bbs_cfg_check.apply_offline (read-modify-write), real
POPT_CFG in a temp dir, follow-up button on the done page. Example values: calls MD<n>xxx.
"""
import copy
import os
import subprocess
import sys
import tempfile
import unittest

from core.wizard import bbs_wizard
from core.wizard.model import WizardRun

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTS = {
    0: {'parm_PortName': 'Modem', 'parm_PortTyp': 'KISSTCP', 'parm_StationCalls': ['MD1ABC']},
    1: {'parm_PortName': 'AXIP', 'parm_PortTyp': 'AXIP', 'parm_StationCalls': []},
    2: {'parm_PortName': 'Telnet', 'parm_PortTyp': 'TELNET', 'parm_StationCalls': ['MD1ABC']},
}
STATIONS = {'MD1ABC': {'stat_parm_Call': 'MD1ABC', 'stat_parm_cli': 'USER'},
            'MD1ABC-5': {'stat_parm_Call': 'MD1ABC-5', 'stat_parm_cli': 'NODE'}}


def _bbs_cfg(**kw):
    from cfg.default_config import getNew_BBS_cfg
    cfg = getNew_BBS_cfg()
    cfg.update(kw)
    return cfg


class _FakeCfg:

    def __init__(self, bbs=None, stations=None, ports=None):
        self.bbs = bbs or _bbs_cfg()
        self.stations = copy.deepcopy(STATIONS if stations is None else stations)
        self.ports = copy.deepcopy(PORTS if ports is None else ports)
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
        return copy.deepcopy(self.stations)

    def get_stat_CFG_keys(self):
        return list(self.stations)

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


class _FakeBBS:
    """ BBS.apply_cfg contract (BS1b): -> (ok, errors, pending) """

    def __init__(self, cfg, answer=None):
        self.cfg = cfg
        self.got = []
        self.answer = answer

    def apply_cfg(self, new, way=''):
        self.got.append(copy.deepcopy(new))
        self.cfg.log.append('apply_cfg')
        if self.answer is not None:
            return self.answer
        self.cfg.bbs = copy.deepcopy(new)
        return True, [], False


def _build(bbs=None, stations=None, ports=None, **kw):
    return bbs_wizard.build(_bbs_cfg() if bbs is None else bbs, PORTS if ports is None else ports,
                            STATIONS if stations is None else stations, **kw)


def _walk(state=None, **kw):
    run = WizardRun(_build(**kw), state=dict(state or {}))
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            raise AssertionError(f'stuck on {run.current_step().id}: {run.errors}')
    raise AssertionError('no preview')


class TestSteps(unittest.TestCase):

    def test_walk_new_pms(self):
        run = _walk()
        self.assertEqual([s.id for s in run.visible_steps()], ['kind', 'box', 'regio', 'ports', '_preview', '_done'])
        self.assertEqual(run.get('kind'), 'pms')                    # a new mailbox starts as PMS
        self.assertEqual((run.get('box'), run.get('new_call')), ('new', 'MD1ABC-8'))
        self.assertEqual(run.get('sysop'), 'MD1ABC')
        self.assertEqual(run.get('ports'), [0, 1])                  # Telnet never offered
        self.assertEqual(run.sends_fields(), [])                    # nothing here sends by itself

    def test_forward_needs_regio(self):
        run = WizardRun(_build(), state={'kind': 'fwd'})
        run.next()
        run.next()
        self.assertEqual(run.current_step().id, 'regio')
        self.assertFalse(run.next())
        self.assertIn('regio', run.errors)
        self.assertEqual(run.errors['regio'][0], 'wz_err_bb_regio_needed')
        run.set('regio', 'hh.deu.eu')
        self.assertTrue(run.next())

    def test_regio_checked_by_bbs_rules(self):
        for value, key in (('#HH', 'bbs_err_regio_short'), ('#HH.DEUTSCHL.EU', 'bbs_err_regio_part'),
                           ('#HH.DEU.XX', 'bbs_err_regio_continent')):
            with self.subTest(value=value):
                self.assertEqual(bbs_wizard.check_regio(value)[0], key)
        self.assertIsNone(bbs_wizard.check_regio('#hh.deu.eu'))
        run = _walk({'kind': 'fwd', 'regio': '#hh.deu.eu'})
        self.assertEqual(bbs_wizard.address(run.state), 'MD1ABC-8.#HH.DEU.EU')

    def test_pms_without_regio(self):
        run = _walk({'kind': 'pms', 'regio': ''})
        self.assertEqual(bbs_wizard.address(run.state), 'MD1ABC-8')

    def test_existing_box_and_kind(self):
        st = dict(STATIONS, **{'MD1ABC-8': {'stat_parm_cli': 'BOX'}})
        ports = copy.deepcopy(PORTS)
        ports[1]['parm_StationCalls'] = ['MD1ABC-8']
        bbs = _bbs_cfg(user='MD1ABC-8', sysop='MD1ABC', regio='#HH.DEU.EU', enable_fwd=True)
        run = _walk(bbs=bbs, stations=st, ports=ports)
        self.assertEqual((run.get('box'), run.get('kind'), run.get('regio')), ('MD1ABC-8', 'fwd', '#HH.DEU.EU'))
        self.assertEqual(run.get('ports'), [1])
        self.assertNotIn('station', [c.area for c in run.plan()])

    def test_call_checks(self):
        st = dict(STATIONS, **{'MD1ABC-8': {'stat_parm_cli': 'BOX'}})
        for call, key in (('MD1ABC-8', 'wz_err_bb_is_box'), ('MD1ABC-5', 'wz_err_bb_taken'),
                          ('MD1ABC', 'wz_err_bb_taken')):
            with self.subTest(call=call):
                run = WizardRun(_build(stations=st), state={'box': 'new', 'new_call': call})
                run.next()
                self.assertFalse(run.next())
                self.assertEqual(run.errors['new_call'][0], key)
        run = WizardRun(_build(), state={'sysop': 'MD1ABC-8'})
        run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors['sysop'][0], 'wz_err_bb_sysop_is_box')

    def test_no_radio_port(self):
        ports = {2: PORTS[2]}
        run = WizardRun(_build(ports=ports))
        run.next()
        run.next()
        run.next()
        self.assertFalse(run.next())
        self.assertEqual(run.errors[''][0], 'wz_err_bb_no_port')

    def test_plan_and_notes(self):
        run = _walk({'kind': 'fwd', 'regio': '#HH.DEU.EU'})
        keys = [c.text_key for c in run.plan()]
        self.assertEqual(keys, ['wz_ch_bb_station_new', 'wz_ch_bb_kind', 'wz_ch_bb_call', 'wz_ch_bb_sysop',
                                'wz_ch_bb_regio', 'wz_ch_bb_address', 'wz_ch_bb_ports'])
        notes = [n.text_key for n in run.notes()]
        self.assertEqual(notes, ['wz_note_bb_radio', 'wz_note_bb_no_partner', 'wz_note_bb_login',
                                 'wz_note_bb_mailsrv', 'wz_note_bb_signatures'])         # R66 gap list 3, 4

    def test_partners_and_auto_conn(self):
        # forward was off (PMS) with auto_conn on and a partner: the wizard switches auto_conn off and says so
        st = dict(STATIONS, **{'MD1ABC-8': {'stat_parm_cli': 'BOX'}})
        bbs = _bbs_cfg(user='MD1ABC-8', regio='#HH.DEU.EU', enable_fwd=False, auto_conn=True,
                       fwd_bbs_cfg={'MD2BBS': {'dest_call': 'MD2BBS'}})
        run = _walk({'kind': 'fwd'}, bbs=bbs, stations=st)
        self.assertIn('wz_ch_bb_auto_conn_off', [c.text_key for c in run.plan()])
        self.assertIn('wz_note_bb_auto_conn', [n.text_key for n in run.notes()])
        new = bbs_wizard.new_bbs_cfg(bbs, run.state)
        self.assertFalse(new['auto_conn'])
        # forward already on: auto_conn stays as the sysop set it
        bbs_on = dict(bbs, enable_fwd=True)
        run = _walk({'kind': 'fwd'}, bbs=bbs_on, stations=st)
        self.assertNotIn('wz_ch_bb_auto_conn_off', [c.text_key for c in run.plan()])
        self.assertTrue(bbs_wizard.new_bbs_cfg(bbs_on, run.state)['auto_conn'])

    def test_auto_conn_only_guarded_for_calling_partners(self):
        # R42 Block A: auto_conn is the main switch, factory on. Left alone unless a partner would be called
        # (noConnect off, with or without reverseFWD: DEV-BBS BBS-8)
        st = dict(STATIONS, **{'MD1ABC-8': {'stat_parm_cli': 'BOX'}})
        for partners, guarded in (({}, False),
                                  ({'MD2BBS': {'dest_call': 'MD2BBS', 'noConnect': True, 'reverseFWD': True}}, False),
                                  ({'MD2BBS': {'dest_call': 'MD2BBS', 'noConnect': False, 'reverseFWD': False}}, True),
                                  ({'MD2BBS': {'dest_call': 'MD2BBS', 'noConnect': True},
                                    'MD3BBS': {'dest_call': 'MD3BBS'}}, True)):
            bbs = _bbs_cfg(user='MD1ABC-8', regio='#HH.DEU.EU', enable_fwd=False, auto_conn=True,
                           fwd_bbs_cfg=partners)
            run = _walk({'kind': 'fwd'}, bbs=bbs, stations=st)
            self.assertEqual('wz_ch_bb_auto_conn_off' in [c.text_key for c in run.plan()], guarded, partners)
            self.assertEqual(bbs_wizard.new_bbs_cfg(bbs, run.state)['auto_conn'], not guarded, partners)
            notes = {n.text_key: n for n in run.notes()}
            self.assertEqual('wz_note_bb_auto_conn' in notes, guarded, partners)
            if guarded:
                self.assertEqual(notes['wz_note_bb_auto_conn'].args, ('MD3BBS' if 'MD3BBS' in partners else 'MD2BBS',))
        # a new installation with forward: auto_conn stays on, the result says so
        cfg = _FakeCfg(bbs=_bbs_cfg(auto_conn=True))
        box = _FakeBBS(cfg)
        run = _walk({'kind': 'fwd', 'regio': '#HH.DEU.EU'}, bbs=cfg.get_BBS_cfg())
        run.ctx = {'cfg': cfg, 'bbs': box, 'backup': None}
        self.assertTrue(run.finish())
        self.assertTrue(box.got[0]['auto_conn'])
        self.assertEqual(run.results[-1].text_key, 'wz_res_bb_auto_conn_on')


class TestApply(unittest.TestCase):

    def test_order_and_read_modify_write(self):
        bbs = _bbs_cfg(fwd_bbs_cfg={'MD2BBS': {'dest_call': 'MD2BBS', 'l4_hint_sent': True}},
                       local_dist=['LOKAL'], mail_beacon_days=3, auto_conn=True)
        cfg = _FakeCfg(bbs=bbs)
        box = _FakeBBS(cfg)
        run = _walk({'kind': 'fwd', 'regio': '#hh.deu.eu'}, bbs=bbs)
        run.ctx = {'cfg': cfg, 'bbs': box, 'backup': None}
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(cfg.log, ['station', 'port0', 'port1', 'save_ports', 'apply_cfg'])
        self.assertEqual([r.text_key for r in run.results],
                         ['wz_res_bb_station', 'wz_res_bb_ports', 'wz_res_bb_saved', 'wz_res_bb_auto_conn_off'])
        self.assertEqual(cfg.stations['MD1ABC-8']['stat_parm_cli'], 'BOX')
        self.assertEqual(cfg.ports[0]['parm_StationCalls'], ['MD1ABC', 'MD1ABC-8'])
        self.assertEqual(cfg.ports[2]['parm_StationCalls'], ['MD1ABC'])          # Telnet untouched
        new = box.got[0]
        self.assertEqual((new['user'], new['sysop'], new['regio'], new['enable_fwd'], new['auto_conn']),
                         ('MD1ABC-8', 'MD1ABC', '#HH.DEU.EU', True, False))
        self.assertEqual(new['fwd_bbs_cfg'], bbs['fwd_bbs_cfg'])                  # partners and runtime flags kept
        self.assertEqual((new['local_dist'], new['mail_beacon_days']), (['LOKAL'], 3))

    def test_pms(self):
        for auto_conn in (True, False):                  # PMS never touches auto_conn
            cfg = _FakeCfg(bbs=_bbs_cfg(auto_conn=auto_conn, fwd_bbs_cfg={'MD2BBS': {'dest_call': 'MD2BBS'}}))
            box = _FakeBBS(cfg)
            run = _walk({'kind': 'pms'}, bbs=cfg.get_BBS_cfg())
            run.ctx = {'cfg': cfg, 'bbs': box, 'backup': None}
            self.assertTrue(run.finish())
            self.assertFalse(box.got[0]['enable_fwd'])
            self.assertEqual(box.got[0]['auto_conn'], auto_conn)
        self.assertNotIn('wz_res_bb_auto_conn_off', [r.text_key for r in run.results])

    def test_pending_while_forward_runs(self):
        cfg = _FakeCfg()
        run = _walk()
        run.ctx = {'cfg': cfg, 'bbs': _FakeBBS(cfg, answer=(True, [], True)), 'backup': None}
        self.assertTrue(run.finish())
        self.assertIn('wz_res_bb_pending', [r.text_key for r in run.results])

    def test_bbs_refuses(self):
        cfg = _FakeCfg()
        run = _walk()
        run.ctx = {'cfg': cfg, 'bbs': _FakeBBS(cfg, answer=(False, [('regio', 'bbs_err_regio_short', '#HH')], False)),
                   'backup': None, 'lang': 1}
        self.assertFalse(run.finish())
        last = run.results[-1]
        self.assertEqual(last.text_key, 'wz_res_bb_fail')
        self.assertIn('regio: ', last.args[0])
        self.assertIn('#HH', last.args[0])

    def test_without_running_bbs_apply_offline(self):
        cfg = _FakeCfg()
        run = _walk({'kind': 'fwd', 'regio': '#HH.DEU.EU'})
        run.ctx = {'cfg': cfg, 'bbs': None, 'backup': None}
        self.assertTrue(run.finish(), run.results)
        self.assertEqual(cfg.log[-2:], ['bbs', 'request_save'])
        self.assertEqual(cfg.bbs['user'], 'MD1ABC-8')
        self.assertIn('wz_res_bb_next_start', [r.text_key for r in run.results])

    def test_taken_call_refused_late(self):
        cfg = _FakeCfg()
        run = _walk()
        cfg.stations['MD1ABC-8'] = {'stat_parm_cli': 'USER'}       # appeared meanwhile
        results = bbs_wizard.apply(run.state, {'cfg': cfg, 'bbs': None, 'backup': None})
        self.assertEqual(results[0].text_key, 'wz_err_bb_taken')
        self.assertEqual(cfg.log, [])

    def test_texts_exist(self):
        import re
        from cfg.string_tab import STR_TABLE
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for mod in (bbs_wizard,):
            with open(mod.__file__, encoding='utf-8') as fh:
                src = fh.read()
            for key in sorted(set(re.findall(r"'(wz_[a-zA-Z0-9_]+)'", src))):
                self.assertIn(key, STR_TABLE_WIZARD, key)
        for key in ('wz_bb_menu', 'wz_sc_bbs_help', 'wz_bb_next_settings', 'wz_area_bbs', 'wz_area_station'):
            self.assertIn(key, STR_TABLE_WIZARD)
        for key in ('bbs_err_regio_short', 'bbs_err_regio_part', 'bbs_err_regio_continent'):
            self.assertIn(key, STR_TABLE)
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_bb_', 'wz_ch_bb_', 'wz_note_bb_', 'wz_res_bb_', 'wz_err_bb_')):
                self.assertEqual(len({t.count('{}') for t in texts}), 1, key)

    def test_menu_and_tile(self):
        from gui.guiMain import menubar_model
        actions = [action for _head, _label, action, _acc in menubar_model.entries()]
        self.assertIn('wizard_bbs', actions)
        from gui.wizard.center_app import ASSISTANTS
        self.assertIn('bbs', [a[0] for a in ASSISTANTS])


REAL_SAVE = r"""
import json, sys, threading, types
sys.path.insert(0, sys.argv[1])
from core.wizard import bbs_wizard
from core.wizard.model import WizardRun
from cfg.popt_config import POPT_CFG
from cfg.default_config import getNew_port_cfg, getNew_station_cfg

if not POPT_CFG.get_stat_CFGs():
    st = getNew_station_cfg(); st['stat_parm_Call'] = 'MD1ABC'; st['stat_parm_cli'] = 'USER'
    POPT_CFG.set_stat_CFG_fm_conf(st)
    port = getNew_port_cfg(); port.update(parm_PortNr=0, parm_PortName='AXIP', parm_PortTyp='AXIP',
                                          parm_StationCalls=['MD1ABC'])
    POPT_CFG.set_port_CFG_fm_id(0, port)
bbs = None
if sys.argv[3:] == ['bbs']:
    # the real BBS.apply_cfg on a stand-in for the running BBS (no database here)
    from bbs.bbs_main import BBS
    flags = []
    fake = types.SimpleNamespace(_APPLY_LOCK=threading.Lock(), _fwd_connections=[],
                                 set_pms_cfg=lambda: flags.append('reinit'))
    fake.apply_cfg_change = lambda change, way: BBS.apply_cfg_change(fake, change, way)     # R83 A6: apply_cfg uses it
    bbs = types.SimpleNamespace(apply_cfg=lambda cfg, way='bbs.cfg_apply': BBS.apply_cfg(fake, cfg, way))
run = WizardRun(bbs_wizard.build(POPT_CFG.get_BBS_cfg(), POPT_CFG.get_port_CFGs(), POPT_CFG.get_stat_CFGs()),
                state=json.loads(sys.argv[2]), ctx={'bbs': bbs})
while not run.is_preview():
    assert run.next(), run.errors
print('finish', run.finish(), [r.text_key for r in run.results])
if bbs is not None:
    print('reinit', flags)
POPT_CFG.close_saves()      # as PoPT at shutdown: request_save writes in the background (R28 S1)
"""

REAL_FACTORY = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.default_config import getNew_BBS_cfg
print(getNew_BBS_cfg()['auto_conn'])
"""

REAL_READ = r"""
import sys
sys.path.insert(0, sys.argv[1])
from cfg.popt_config import POPT_CFG
b = POPT_CFG.get_BBS_cfg()
print('bbs', b['user'], b['sysop'], b['regio'], b['enable_fwd'], b['auto_conn'])
print('station', POPT_CFG.get_stat_CFGs().get('MD1ABC-8', {}).get('stat_parm_cli'))
print('port0', POPT_CFG.get_port_CFG_fm_id(0).get('parm_StationCalls'))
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
        # auto_conn keeps its factory value: no partner would be called (R42 Block A, factory on since 1f38b7cf)
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'data', 'userdata'))
            # own dir: the subprocess creates data/logs in its cwd (never a shared path like /tmp/data)
            auto = self._py(REAL_FACTORY, tmp).strip()
            out = self._py(REAL_SAVE, tmp, json.dumps({'kind': 'pms'}))
            self.assertIn("'wz_res_bb_station', 'wz_res_bb_ports', 'wz_res_bb_saved', 'wz_res_bb_next_start']", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn(f'bbs MD1ABC-8 MD1ABC  False {auto}', out)
            self.assertIn('station BOX', out)
            self.assertIn("port0 ['MD1ABC', 'MD1ABC-8']", out)
            # second run with the BBS running: the BOX station exists now and is preselected
            out = self._py(REAL_SAVE, tmp, json.dumps({'kind': 'fwd', 'regio': '#HH.DEU.EU'}), 'bbs')
            last = 'wz_res_bb_auto_conn_on' if auto == 'True' else 'wz_res_bb_auto_conn_off'
            self.assertIn(f"['wz_res_backup', 'wz_res_bb_ports', 'wz_res_bb_saved', '{last}']", out)
            self.assertIn("reinit ['reinit']", out)
            out = self._py(REAL_READ, tmp)
            self.assertIn(f'bbs MD1ABC-8 MD1ABC #HH.DEU.EU True {auto}', out)


class TestFollowup(unittest.TestCase):

    def test_done_page_button_opens_settings(self):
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
        wz.apply = lambda s, c: [ApplyResult(True, 'wz_res_bb_saved', ('MD1ABC-8',))]
        run = WizardRun(wz)
        while not run.is_preview():
            self.assertTrue(run.next())
        opened = []
        win = WizardWindow(run, master=root, lang=0, lang_key='',
                           followups=[('wz_bb_next_settings', lambda: opened.append(1))])
        win._finish()
        root.update()
        buttons = []

        def walk(w):
            for c in w.winfo_children():
                if c.winfo_class() == 'TButton':
                    buttons.append(c)
                walk(c)
        walk(win.win)
        follow = [b for b in buttons if b.cget('text').startswith('Forward-Partner')]
        self.assertEqual(len(follow), 1)
        follow[0].invoke()
        self.assertEqual(opened, [1])
        self.assertTrue(win._closed)

    def test_icons_draw(self):
        try:
            import tkinter as tk
            root = tk.Tk()
        except Exception as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        from gui.wizard.icons import draw_icon
        canvas = tk.Canvas(root, width=64, height=64)
        for name in ('mail', 'forward'):
            canvas.delete('all')
            draw_icon(canvas, name, 0, 0, 64, fg='#000000')
            self.assertGreaterEqual(len(canvas.find_all()), 3, name)


if __name__ == '__main__':
    unittest.main()
