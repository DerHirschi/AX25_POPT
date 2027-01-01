"""
Process A of PRIO 176 (run by tests/test_gui_compare_p176.py, cwd = a fresh work folder): the test core with its
local main window and the real gui listener on 127.0.0.1 behind line.SlowLine (100 ms each way); the line's port goes to <out>/port.
Environment: GC_ROOT (code), GC_OUT (results), GC_WINDOWS (keys, comma), GC_WAIT_S (how long to wait for the
remote side after the local windows).
"""
import os
import sys
import time

ROOT = os.environ['GC_ROOT']
OUT = os.environ['GC_OUT']
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]

import cli  # noqa: F401,E402  (import order)
from cfg.cfg_fnc import init_dir_struct  # noqa: E402
init_dir_struct()
from cfg.popt_config import POPT_CFG  # noqa: E402
POPT_CFG.set_first_setup(True)
from gui_compare import seed  # noqa: E402
seed.seed_cfg()
seed.seed_ports_off(POPT_CFG)        # GCV-22 probe only (GC_PORTS_OFF)
if os.environ.get('GC_SEED') == 'values':      # PRIO 176 value comparison: every field off its default
    from gui_compare import values  # noqa: E402
    values.seed_values()
if os.environ.get('GC_ONEWIRE_FAKE'):       # TESTWACHE-204: a fake w1 bus with faulty sensors (that test only)
    seed.seed_onewire_fake()
if os.environ.get('GC_ONEWIRE_CFG') == 'fake':     # TESTWACHE R83 onewire_view: the fake bus in the sensor manager
    seed.seed_onewire_cfg((seed.W1_GOOD, seed.W1_HOT, seed.W1_GONE, seed.W1_CRC))
elif os.environ.get('GC_ONEWIRE_CFG') == 'real':   # Pi 1: the real sensors, read only
    seed.seed_onewire_cfg(seed.w1_real_devices())
if os.environ.get('GC_SEED_GPIO'):          # CORE-257: gpio_cfg with one pin (that test only)
    seed.seed_gpio()
seed.seed_peer()                            # TESTWACHE-205: GC_PEER - routing / BBS / tracer side of the peer
from core.popt_core import PoPTCore  # noqa: E402
core = PoPTCore(gui_app=True)
if os.environ.get('GC_OPEN_QUERY'):
    # B32 SOLL counter check (SECURITY>KOORDINATION-848): queries opened on purpose for every role and the network -
    # the admin-field check of the role runs must then turn red (test station only, never in the product)
    from core.ui_port.queries import QUERIES  # noqa: E402
    for _name in os.environ['GC_OPEN_QUERY'].split(','):
        QUERIES[_name].role, QUERIES[_name].local_only = 'viewer', False
from gui_compare.values import FORM_FACTOR, form as _form  # noqa: E402
if FORM_FACTOR[_form()]:   # value comparison, forms x1 / x10: MH and UserDB in live form x factor (tw_bloat_p147)
    import tw_bloat_p147 as _bl  # noqa: E402
    _f = FORM_FACTOR[_form()]
    # the MH list only: tw_bloat_p147.attach_mh also puts stubs in place of the UserDB and the APRS tables, which
    # broke the APRS settings' save in x1 / x10 (no finding of the product)
    _mh = _bl.mh_list(_bl.BASE['mh'] * _f)
    core.get_mh = lambda: _mh
    from UserDB.UserDBmain import USER_DB as _udb  # noqa: E402
    for _i in range(_bl.BASE['userdb'] * _f):
        _e = _udb.get_entry(_bl.call(_i, ssid=False), add_new=True)
        _e.Name, _e.QTH, _e.LOC = f'Name{_i % 97}', _bl.SHAPE['qth'], 'JO40AB'
else:
    seed.seed_mh(core)
seed.seed_netrep()
MODE = os.environ.get('GC_MODE', 'windows')
if MODE == 'iface':
    import json  # noqa: E402
    from gui_compare import iface  # noqa: E402
    with open(os.path.join(OUT, 'catalog.json'), 'w', encoding='utf-8') as fh:
        json.dump(iface.catalog(), fh)

from core.ui_port.net.api import GuiApi  # noqa: E402
from web.gui_listener import GuiListener  # noqa: E402
from test_gui_listener_loopback_r66 import Sec  # noqa: E402
from test_gui_net_api_r66 import Accounts, Lock  # noqa: E402
from test_web_server import make_hook  # noqa: E402
from gui_compare.accounts import PW, ROLE_CALLS  # noqa: E402

sec, acc = Sec(), Accounts()
for _role, _call in ROLE_CALLS.items():
    acc.users[_call] = [_role, PW, 'h9' + _role[0], False]
api = GuiApi(core, get_security=lambda: sec, login_fn=acc.login, account_fn=acc.state, lock=Lock())
if os.environ.get('GC_SEED') == 'values':      # value comparison: every write of the core noted (writes.log)
    values.watch_writes(POPT_CFG, api)
from gui_compare.line import SlowLine  # noqa: E402
# the slow line runs here, in front of the listener: its port is the Host the remote GUI names (allowed_hosts)
line = SlowLine(None, delay=float(os.environ.get('GC_LINE_S', '0.1')))     # 0: no delay (TESTWACHE-132)
listener = GuiListener(dict(enabled=True, host='127.0.0.1', port=0, head_timeout=5.0, body_timeout=5.0,
                            login_deadline_s=5.0, max_unauth=8, allowed_hosts=[f'127.0.0.1:{line.port}']),
                       core=core, api=api, security=make_hook('gui', sec))
listener.cfg['port'] = 0
problem = listener.start()
assert problem == '', problem
if os.environ.get('GC_CLEAR_NET'):
    # KOORDINATION>TESTWACHE-145: the home network case (N199 clear_net: outside loopback, no TLS) - the listener stays
    # on 127.0.0.1 here, the api is told the case as gui_listener does for a non-loopback host without TLS
    listener.plain = True
    api.clear_net = True
line.target = ('127.0.0.1', listener.address[1])
with open(os.path.join(OUT, 'port.tmp'), 'w') as fh:
    fh.write(str(line.port))
os.replace(os.path.join(OUT, 'port.tmp'), os.path.join(OUT, 'port'))

import tkinter as tk  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402
from gui_compare.drive import Drive  # noqa: E402

GUI = []
# KOORDINATION>TESTWACHE-200 (CORE-261): the core stays until the remote side is done (run.py writes remote.done
# when process B ends or after RUN_S) - before, it went 300 s after the local end and the remote hunt lost its
# connection (role runs of 6-9 min: 'Lost'). GC_WAIT_S only as a guard; its end is printed, the remote side then
# sees Lost (red in the role tests)
from gui_compare.run import RUN_S  # noqa: E402
WAIT_S = float(os.environ.get('GC_WAIT_S') or RUN_S)


def _end():
    """ local windows done: keep the core running for the remote side, then go """
    t0 = time.monotonic()

    def wait():
        done = os.path.exists(os.path.join(OUT, 'remote.done'))
        if done or time.monotonic() - t0 > WAIT_S:
            if not done:
                print(f'GC176 station: remote side not done {WAIT_S:.0f} s after the local end - the core ends',
                      flush=True)
            open(os.path.join(OUT, 'local.done'), 'w').close()
            sys.stdout.flush()
            os._exit(0)
        GUI[0].main_win.after(500, wait)
    wait()


_orig_mainloop = tk.Tk.mainloop


def _mainloop(self, n=0):
    if GUI and not getattr(self, '_gc_started', False):
        self._gc_started = True
        seed.seed_security(core, GUI[0].main_win.after)
        if os.environ.get('GC_SEED') == 'values':
            values.seed_texts()
            values.effective()
            values.note_leak_keys()
            values.seed_runtime(core, GUI[0].main_win.after)
        if MODE == 'iface':
            with open(os.path.join(OUT, 'catalog.json'), encoding='utf-8') as fh:
                iface.IfaceDrive(GUI[0], 'local', OUT, json.load(fh), _end).start()
        else:
            keys = None if os.environ.get('GC_SERVE') else os.environ['GC_WINDOWS'].split(',')
            Drive(GUI[0], 'local', OUT, keys, _end).start()
    _orig_mainloop(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        GUI.append(self)
        super().__init__(c)
        self._gc_ports_at_build = sorted(self.mon_port_on_vars)     # GCV-22 probe: the ports the build knew


Probe(core)
