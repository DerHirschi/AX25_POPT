"""
Helper of test_wizard_e2e_headless (not a test itself): one phase of the wizard end to end run, started by the
test in a temp folder that looks like an installation (own empty data/). Prints one line 'RESULT <json>'.

    A  first start wizard (no core, like PoPT.py before the core starts)
    B  core without GUI; every other wizard through its real menu function (gui/wizard/*_app.open_*), the
       window replaced by a stand-in (no Tk window); then the running core is asked; counter checks
    C  a new process reads the saved config (no core)
    D  core again from that config: what the wizards set is there after a restart

Nothing transmits: every radio tick stays off. The only listener is a telnet port on 127.0.0.1.
Example values only: calls MD..., addresses RFC 5737, ports given by the test (from 10093 up).
"""
import copy
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.getcwd())

PHASE = sys.argv[1]
AXIP_PORT, TN_PORT = sys.argv[2], sys.argv[3]
OUT = {'fail': []}


def fail(*args):
    OUT['fail'].append(' '.join(str(a) for a in args))


def walk(run, state, name):
    for key, value in state.items():
        run.set(key, value)
    for _ in range(30):
        if run.is_preview():
            return True
        step = run.current_step().id
        if not run.next():
            fail(name, 'stuck on', step, run.errors)
            return False
    fail(name, 'no preview')
    return False


def poll_all(run, name, sec=20.0):
    """ The answers of the running core (port runs, routing took the config) """
    out = []
    for res in run.results:
        if getattr(res, 'poll', None) is None:
            continue
        end = time.monotonic() + sec
        answer = None
        while answer is None and time.monotonic() < end:
            answer = res.poll()
            if answer is None:
                time.sleep(0.1)
        out.append([res.text_key, list(answer) if answer else None])
    return out


def settle(run, sec=30.0):
    """ S2: a save that runs in the core (PendingResult, core/wizard/remote.py) - wait for its rows like the window
    does (tk_wizard._poll_result) """
    from core.wizard.model import PendingResult
    pending = [r for r in run.results if isinstance(r, PendingResult)]
    if not pending:
        return
    end = time.monotonic() + sec
    while time.monotonic() < end:
        answer = pending[0].poll()
        if answer is not None:
            run.results = list(answer)
            return
        time.sleep(0.1)


def results(run):
    return [[r.ok, r.text_key] for r in run.results]


def tcp_open(port) -> bool:
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=3):
            return True
    except OSError:
        return False


class _Window:
    """ Stand-in for gui.wizard.tk_wizard.WizardWindow: keeps the run, no Tk window """

    def __init__(self, run, master=None, on_close=None, **_kw):
        self.run = run
        self._closed = False
        self._on_close = on_close

    def close(self):
        if not self._closed:
            self._closed = True
            if self._on_close is not None:
                self._on_close(self.run)


class _MainGui:
    """ What the wizard menu functions use of the main window """
    main_win = None

    def __init__(self, core):
        self._core = core
        self._client = None

    def get_PH_mainGUI(self):
        return self._core

    def get_ui_client(self):
        """ like the main window (S2): one local UI client of the core """
        if self._client is None:
            from core.ui_port.client import LocalClient
            self._client = LocalClient(self._core)
        return self._client


def _patch_window():
    import gui.wizard.tk_wizard as tk_wizard
    tk_wizard.WizardWindow = _Window       # before the *_app modules import it


def _start_core():
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from core.popt_core import PoPTCore
    core = PoPTCore(gui_app=False)
    end = time.monotonic() + 30
    while time.monotonic() < end and not core.is_running:
        time.sleep(0.1)
    return core


def _ports_up(core, count, sec=20.0):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        ports = core.get_all_ports() or {}
        if len(ports) >= count and all(getattr(p, 'device_is_running', False) for p in ports.values()):
            return True
        time.sleep(0.2)
    return False


def _beacons(core):
    return sorted([t[1].get('own_call'), t[1].get('dest_call'), bool(t[1].get('is_enabled'))]
                  for t in core._scheduled_tasker._scheduled_tasks_q
                  if isinstance(t[1], dict) and 'dest_call' in t[1] and 'text' in t[1])


def _bbs_settled(core, sec=15.0):
    """ The BBS takes a new config in its 2 s cron (set_pms_cfg -> _reinit), not at once: wait for it """
    from cfg.popt_config import POPT_CFG
    want = POPT_CFG.get_BBS_cfg()
    end = time.monotonic() + sec
    while time.monotonic() < end:
        bbs = core.get_bbs()
        if bbs.get_pms_cfg().get('user') == want.get('user') and \
                bbs.get_fwd_partner_calls() == sorted(k for k, v in (want.get('fwd_bbs_cfg') or {}).items() if v):
            return True
        time.sleep(0.2)
    return False


def _core_view(core):
    from UserDB.UserDBmain import USER_DB
    from core.wizard.access_wizard import access_info
    engine = core.get_routing_engine()
    bbs = core.get_bbs()
    conv = core.get_loConverse()
    return {
        'ports': {str(pid): [type(p).__name__, bool(getattr(p, 'device_is_running', False))]
                  for pid, p in (core.get_all_ports() or {}).items()},
        'telnet_listens': tcp_open(TN_PORT),
        'access': access_info(USER_DB, 'MD1ABC'),
        'beacons': _beacons(core),
        'aprs_loc': core.get_aprs_ais().ais_loc,
        'bbs_user': bbs.get_pms_cfg().get('user'),
        'bbs_partners': bbs.get_fwd_partner_calls(),
        'fwd_no_connect': bool(bbs.get_fwdCfg('MD2BBS').get('noConnect')),
        'conv_rate_lines': conv._engine.limits.get('rate_lines'),
        'routing_node': engine.node_call,
        'routing_enabled': bool(engine.enabled),
    }


def _cfg_view():
    from cfg.popt_config import POPT_CFG
    from UserDB.UserDBmain import USER_DB
    from core.wizard.access_wizard import access_info
    bbs = POPT_CFG.get_BBS_cfg()
    routing = POPT_CFG.get_routing_cfg()
    conv = POPT_CFG.get_converse_cfg()
    return {
        'stations': sorted(POPT_CFG.get_stat_CFGs().keys()),
        'ports': {str(k): [v.get('parm_PortTyp'), list(v.get('parm_PortParm') or [])]
                  for k, v in POPT_CFG.get_port_CFGs().items()},
        'beacons': sorted([b['own_call'], b['dest_call'], bool(b['is_enabled'])] for b in POPT_CFG.get_Beacon_tasks()),
        'aprs_loc': POPT_CFG.get_CFG_aprs_ais().get('ais_loc'),
        'bbs_user': bbs.get('user'),
        'bbs_partners': sorted((bbs.get('fwd_bbs_cfg') or {}).keys()),
        'conv_hostname': conv.get('hostname'),
        'conv_rate_lines': conv.get('rate_lines'),
        'routing_node': routing.get('node_call'),
        'routing_enabled': bool(routing.get('enabled')),
        'routing_links': sorted(str(link.get('call')) for link in routing.get('links') or []),
        'access': access_info(USER_DB, 'MD1ABC'),
    }


def phase_a():
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    _patch_window()
    from cfg.popt_config import POPT_CFG
    from gui.wizard.first_start_app import _FirstStartWindow
    app = _FirstStartWindow()            # the same build as the real first start window
    if walk(app.run, {'call': 'MD1ABC', 'name': 'Test', 'locator': 'JO62QM', 'qth': 'Testhausen', 'way': 'axip',
                      'axip_port': AXIP_PORT}, 'first_start'):
        app.run.finish()
    OUT['first_start'] = results(app.run)
    POPT_CFG.close_saves()


def phase_b():
    _patch_window()
    core = _start_core()
    try:
        _phase_b(core)
    finally:
        core.close_popt()


def _phase_b(core):
    from cfg.popt_config import POPT_CFG
    gui = _MainGui(core)
    OUT['ports_up_at_start'] = _ports_up(core, 1)
    from core.wizard import access_wizard
    from gui.wizard.access_app import open_access_wizard
    from gui.wizard.aprs_app import open_aprs_wizard
    from gui.wizard.bbs_app import open_bbs_wizard
    from gui.wizard.beacon_app import open_beacon_wizard
    from gui.wizard.converse_app import open_converse_wizard
    from gui.wizard.fwd_app import open_fwd_wizard
    from gui.wizard.netrom_app import open_netrom_wizard
    from gui.wizard.node_app import open_node_wizard
    from gui.wizard.port_app import open_port_wizard
    from gui.wizard.tnn_app import open_tnn_wizard
    from tests.test_wizard_tnn import TNB           # the made up start file of the TNN wizard tests
    with open('e2e_test.tnb', 'w') as fh:
        fh.write(TNB)
    pw = 'E2e' + os.urandom(6).hex() + '!9'     # made up for this run, never printed
    runs = [
        ('node', open_node_wizard, {}),
        ('port', open_port_wizard, {'kind': 'telnet', 'tn_port': TN_PORT, 'tn_bind': '127.0.0.1'}),
        ('access', open_access_wizard, {'prp': access_wizard.NEW, 'prp_pw': pw, 'prp_pw2': pw}),
        ('beacon', open_beacon_wizard, {'text': 'MD1ABC Test'}),
        ('aprs', open_aprs_wizard, {'aprs_call': 'MD1ABC', 'locator': 'JO31NF'}),
        ('bbs', open_bbs_wizard, {}),
        ('fwd', open_fwd_wizard, {'dest_call': 'MD2BBS-8', 'regio': '#NRW.DEU.EU', 'axip_host': '192.0.2.10'}),
        ('converse', open_converse_wizard, {'flood': 'strict', 'hostname': 'testhost'}),
        ('netrom', open_netrom_wizard, {'call': 'MD3NOD', 'alias': 'TNOD', 'axip_ip': '192.0.2.11'}),
        ('tnn', open_tnn_wizard, {'tnb': os.path.abspath('e2e_test.tnb'), 'map_1': 0}),
    ]
    OUT['wizards'] = {}

    def conv_now():
        return {'cfg_hostname': POPT_CFG.get_converse_cfg().get('hostname'),
                'cfg_rate_lines': POPT_CFG.get_converse_cfg().get('rate_lines'),
                'core_rate_lines': core.get_loConverse()._engine.limits.get('rate_lines')}
    OUT['conv_before'] = conv_now()
    for name, opener, state in runs:
        win = opener(gui)
        if win is None:
            fail(name, 'menu function gave no window')
            continue
        run = win.run
        if walk(run, state, name):
            run.finish()
            settle(run)
        OUT['wizards'][name] = {'results': results(run), 'polls': poll_all(run, name)}
        win.close()
        if name == 'converse':
            OUT['conv_after'] = conv_now()     # the TNN wizard later takes the host name of its start file
    OUT['bbs_settled'] = _bbs_settled(core)
    OUT['core'] = _core_view(core)
    # counter check 1: a cancelled wizard changes neither the config nor the running core
    before_cfg = copy.deepcopy(POPT_CFG.get_BBS_cfg())
    before_core = copy.deepcopy(core.get_bbs().get_pms_cfg())
    win = open_bbs_wizard(gui)
    run = win.run
    walk(run, {'sysop': 'MD9XYZ'}, 'bbs-cancel')
    run.cancel()
    OUT['cancel'] = {'finish': run.finish(), 'cfg_same': POPT_CFG.get_BBS_cfg() == before_cfg,
                     'core_same': core.get_bbs().get_pms_cfg() == before_core}
    win.close()
    # counter check 2: a wizard without the running core (ctx empty) says 'next start' - the check above that
    # no result says so while the core runs would see a missing core object
    from core.wizard import converse_wizard
    from core.wizard.model import WizardRun
    run = WizardRun(converse_wizard.build(POPT_CFG.get_converse_cfg(), POPT_CFG.get_port_CFGs(),
                                          stations=POPT_CFG.get_stat_CFGs()), ctx={'backup': None})
    if walk(run, {}, 'converse-offline'):
        run.finish()
    OUT['offline_results'] = results(run)
    POPT_CFG.close_saves()


def phase_c():
    OUT['cfg'] = _cfg_view()


def phase_d():
    core = _start_core()
    try:
        OUT['ports_up'] = _ports_up(core, 2)
        OUT['bbs_settled'] = _bbs_settled(core)
        OUT['core'] = _core_view(core)
    finally:
        core.close_popt()


if __name__ == '__main__':
    try:
        {'A': phase_a, 'B': phase_b, 'C': phase_c, 'D': phase_d}[PHASE]()
    except Exception as ex:
        import traceback
        fail('phase', PHASE, repr(ex), traceback.format_exc()[-1500:])
    print('RESULT ' + json.dumps(OUT), flush=True)
    os._exit(0)          # leftover daemon threads of the core must not hold the process
