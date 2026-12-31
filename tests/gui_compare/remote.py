"""
Process B of PRIO 176 (cwd = a work folder of its own): the real remote GUI as `PoPT.py --remote` builds it
(gui/remote_connect/remote_start.run_remote after the connect dialog) - no core, no area modules in this process -
logged in as admin over a NetClient to process A's slow line (line.SlowLine, 100 ms each way) and listener.
Environment as station.py; the port comes from <out>/port.
"""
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
from cfg.popt_config import POPT_CFG  # noqa: E402
from gui_compare.seed import REMOTE_OWN_FAVS, seed_conn_lists, seed_ports_off  # noqa: E402
seed_conn_lists(POPT_CFG, REMOTE_OWN_FAVS)      # R83: this computer's own lists - the remote GUI must not show them
seed_ports_off(POPT_CFG)        # GCV-22 probe only (GC_PORTS_OFF): this computer's own GUI config
from gui.remote_connect import remote_start as rs  # noqa: E402
from gui_compare.accounts import PW, login_call  # noqa: E402

ADMIN = login_call()     # GC_ROLE: admin (default), operator, viewer

with open(os.path.join(OUT, 'port')) as fh:
    port = int(fh.read())
NetClient = rs.net_factory()
client = NetClient('127.0.0.1', port, tls=False)
got = []
client.login_async(ADMIN, PW, lambda ok, error, info: got.append((ok, error, info)))
end = time.monotonic() + 30
while time.monotonic() < end and not (got and client.state == 'connected'):
    client.poll()
    time.sleep(0.02)
assert got and got[0][0], f'remote login failed: {got}'
profile = {'host': '127.0.0.1', 'port': port, 'tls': False, 'call': ADMIN}

import tkinter as tk  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402
from gui_compare.drive import Drive  # noqa: E402

GUI = []


def _end():
    open(os.path.join(OUT, 'remote.done'), 'w').close()
    sys.stdout.flush()
    os._exit(0)


_orig_mainloop = tk.Tk.mainloop


def _mainloop(self, n=0):
    if GUI and not getattr(self, '_gc_started', False):
        self._gc_started = True
        if os.environ.get('GC_MODE') == 'iface':
            import json
            from gui_compare import iface
            with open(os.path.join(OUT, 'catalog.json'), encoding='utf-8') as fh:
                iface.IfaceDrive(GUI[0], 'remote', OUT, json.load(fh), _end).start()
        else:
            keys = None if os.environ.get('GC_SERVE') else os.environ['GC_WINDOWS'].split(',')
            Drive(GUI[0], 'remote', OUT, keys, _end).start()
    _orig_mainloop(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, *a, **kw):
        GUI.append(self)
        super().__init__(*a, **kw)
        self._gc_ports_at_build = sorted(self.mon_port_on_vars)     # GCV-22 probe: the ports the build knew


rs.run_remote(got=(client, got[0][2], profile), window=Probe)
