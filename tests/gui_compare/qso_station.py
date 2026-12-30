"""
KOORDINATION>GUI-315, process A of tests/test_gui_qso_colours_real_gui315.py (cwd = a fresh work folder): the test
core of PRIO 176 (station.py: seed, real gui listener behind line.SlowLine) with two own stations that have their
own QSO colours, its local main window, and a connection on channel 1 and 2 each whose QSO buffer gets a TX and an
RX line every second. The connections are stand-ins in the core's table (built by the remote account, a plain user
QSO, so the operator may read them - core/ui_port/net_chan.py); stream, snapshots, rights and the net are real.
Environment: GC_ROOT, GC_OUT, GC_LINE_S, GC_ROLE (the remote side's login: the builder of the connections).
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
from cfg.default_config import getNew_station_cfg  # noqa: E402

COLOURS = {seed.STATION: ('#ff0000', '#00ff00', '#000080'), 'MD6ABC': ('#ffff00', '#00ffff', '#400040')}
for _call, (_tx, _rx, _bg) in COLOURS.items():
    _st = dict(POPT_CFG.get_stat_CFG_fm_call(_call) or getNew_station_cfg())
    _st.update(stat_parm_Call=_call, stat_parm_qso_col_text_tx=_tx, stat_parm_qso_col_text_rx=_rx,
               stat_parm_qso_col_bg=_bg)
    assert POPT_CFG.set_stat_CFG_fm_conf(_st)
POPT_CFG.save_MAIN_CFG_to_file()

from core.popt_core import PoPTCore  # noqa: E402
core = PoPTCore(gui_app=True)
from core.ui_port.net.api import GuiApi  # noqa: E402
from web.gui_listener import GuiListener  # noqa: E402
from test_gui_listener_loopback_r66 import Sec  # noqa: E402
from test_gui_net_api_r66 import Accounts, Lock  # noqa: E402
from test_web_server import make_hook  # noqa: E402
from gui_compare.accounts import PW, ROLE_CALLS, login_call  # noqa: E402

sec, acc = Sec(), Accounts()
for _role, _call in ROLE_CALLS.items():
    acc.users[_call] = [_role, PW, 'h9' + _role[0], False]
api = GuiApi(core, get_security=lambda: sec, login_fn=acc.login, account_fn=acc.state, lock=Lock())
from gui_compare.line import SlowLine  # noqa: E402
line = SlowLine(None, delay=float(os.environ.get('GC_LINE_S', '0.1')))
listener = GuiListener(dict(enabled=True, host='127.0.0.1', port=0, head_timeout=5.0, body_timeout=5.0,
                            login_deadline_s=5.0, max_unauth=8, allowed_hosts=[f'127.0.0.1:{line.port}']),
                       core=core, api=api, security=make_hook('gui', sec))
listener.cfg['port'] = 0
assert listener.start() == ''
line.target = ('127.0.0.1', listener.address[1])

from types import SimpleNamespace  # noqa: E402
from classes.CLbuffers import ListBuffer  # noqa: E402
CONNS = {}


def _conn(ch, my, to, uid):
    return SimpleNamespace(ch_index=ch, my_call_str=my, my_call=my.split('-')[0], to_call_str=to, uid=uid,
                           port_id=0, is_link=False, digi_call='', cli_type='USER', noty_bell=False, is_RNR=False,
                           cli=None, LINK_Connection=None, pipe=None, port_name='GCLOOP', is_incoming_conn=False,
                           rx_tx_buf_guiData=ListBuffer(), user_db_ent=None, via_calls=[], time_start=None,
                           built_by_client=f'account:{login_call()}')


_cm = core.connection_manager
_orig = _cm.get_all_connections
_cm.get_all_connections = lambda with_null=False: {**_orig(with_null), **CONNS}
_n = [0]


def talk():
    _n[0] += 1
    if _n[0] == 1:
        CONNS[1] = _conn(1, seed.STATION, 'MD2AAA', 'gc315a')
        CONNS[2] = _conn(2, 'MD6ABC', 'MD2BBB', 'gc315b')
        _cm._ui('channel_changed', what='status')
    for c in CONNS.values():
        c.rx_tx_buf_guiData.buffer_write(('TX', f'tx {c.my_call_str} {_n[0]}\r'.encode()))
        c.rx_tx_buf_guiData.buffer_write(('RX', f'rx {c.to_call_str} {_n[0]}\r'.encode()))
    GUI[0].main_win.after(1000, talk)


with open(os.path.join(OUT, 'port.tmp'), 'w') as fh:
    fh.write(str(line.port))
os.replace(os.path.join(OUT, 'port.tmp'), os.path.join(OUT, 'port'))

import tkinter as tk  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402
GUI = []
_orig_ml = tk.Tk.mainloop


def _mainloop(self, n=0):
    if GUI and not getattr(self, '_gc_started', False):
        self._gc_started = True
        GUI[0].main_win.after(500, talk)
        t0 = time.monotonic()

        def wait():
            if os.path.exists(os.path.join(OUT, 'remote.done')) or time.monotonic() - t0 > 240:
                sys.stdout.flush()
                os._exit(0)
            GUI[0].main_win.after(500, wait)
        wait()
    _orig_ml(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        GUI.append(self)
        super().__init__(c)


Probe(core)
