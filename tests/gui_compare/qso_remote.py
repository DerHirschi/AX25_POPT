"""
KOORDINATION>GUI-315, process B of tests/test_gui_qso_colours_real_gui315.py: the real remote GUI
(remote_start.run_remote) logged in with GC_ROLE; after GC_FIRST_MS it writes to <out>/remote_qso.json what the QSO
window shows - per step (channel 1, channel 2, back to 1): the colours of every TX-/RX- tag, the lines without such
a tag, the stations of the config mirror.
"""
import json
import os
import sys
import time

ROOT = os.environ['GC_ROOT']
OUT = os.environ['GC_OUT']
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]

from cfg.logger_config import setup_logging  # noqa: E402
setup_logging('remote')
from cfg.cfg_fnc import init_dir_struct  # noqa: E402
init_dir_struct()
from gui.remote_connect import remote_start as rs  # noqa: E402
from gui_compare.accounts import PW, login_call  # noqa: E402

with open(os.path.join(OUT, 'port')) as fh:
    port = int(fh.read())
client = rs.net_factory()('127.0.0.1', port, tls=False)
got = []
client.login_async(login_call(), PW, lambda ok, error, info: got.append((ok, error, info)))
end = time.monotonic() + 30
while time.monotonic() < end and not (got and client.state == 'connected'):
    client.poll()
    time.sleep(0.02)
assert got and got[0][0], f'remote login failed: {got}'
profile = {'host': '127.0.0.1', 'port': port, 'tls': False, 'call': login_call()}

import tkinter as tk  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402
from gui.guiMain.ui_access import mirror_of  # noqa: E402

GUI = []
RES = {}


def _qso_tag(names) -> bool:
    return any(str(n).startswith(('TX-', 'RX-')) for n in names)


def dump(step):
    txt = GUI[0].qso_frame._qso_txt
    tags = {}
    for name in txt.tag_names():
        if str(name).startswith(('TX-', 'RX-')):
            tags[str(name)] = [str(txt.tag_cget(name, 'foreground')), str(txt.tag_cget(name, 'background')),
                               bool(txt.tag_ranges(name))]
    last = int(txt.index('end').split('.')[0])
    lines = [(i, txt.get(f'{i}.0', f'{i}.end')) for i in range(1, last)]
    plain = [t for i, t in lines
             if t.strip() and not t.startswith(('***', ' ')) and not _qso_tag(txt.tag_names(f'{i}.1'))]
    try:
        keys = sorted(mirror_of(GUI[0]).get_stat_CFG_keys())
    except Exception as ex:     # noqa: BLE001 - written down, the test decides
        keys = repr(ex)
    RES[step] = {'channel': GUI[0].channel_index, 'tags': tags, 'plain': plain[:6],
                 'lines': [t for _i, t in lines if t.strip()][-6:], 'stations': keys}


def step(i=0):
    g = GUI[0]
    plan = [(int(os.environ.get('GC_FIRST_MS', '9000')), lambda: dump('ch1')), (100, lambda: g.switch_channel(2)),
            (5000, lambda: dump('ch2')), (100, lambda: g.switch_channel(1)), (4000, lambda: dump('ch1_back'))]
    if i >= len(plan):
        with open(os.path.join(OUT, 'remote_qso.json'), 'w') as fh:
            json.dump(RES, fh, indent=1)
        open(os.path.join(OUT, 'remote.done'), 'w').close()
        sys.stdout.flush()
        os._exit(0)
    delay, fn = plan[i]

    def go():
        try:
            fn()
        except Exception as ex:     # noqa: BLE001 - written down, the test decides
            RES[f'error{i}'] = repr(ex)
        step(i + 1)
    g.main_win.after(delay, go)


_orig_ml = tk.Tk.mainloop


def _mainloop(self, n=0):
    if GUI and not getattr(self, '_gc_started', False):
        self._gc_started = True
        step()
    _orig_ml(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, *a, **kw):
        GUI.append(self)
        super().__init__(*a, **kw)


rs.run_remote(got=(client, got[0][2], profile), window=Probe)
