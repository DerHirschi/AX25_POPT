"""
KOORDINATION>DIREWOLF-76 (user 31.12., GUI-330): the divider of the side frames in the REAL main window, run by
tests/test_gui_side_pane_mainwin_r83.py in a fresh work folder (cwd): a real PoPTCore with the PRIO 176 test data,
for each theme (argv: themes), language and size (1280x720, 1536x810) the main window built with fonts +10 %, the
divider dragged to the bottom, the top and the middle; the guard's answer measured from outside: the rest of each
pane below its tab rows (both levels: Post > BBS in the lower, Set > Kanal in the upper frame). One line
'RESULT <json>' per window, then os._exit (the core's threads). Environment: GO_ROOT (code).
In tests/tools: it starts a core and reads argv, discover never loads it (TESTWACHE-184).
"""
import faulthandler
import json
import os
import sys

faulthandler.dump_traceback_later(1500, exit=True)
ROOT = os.environ['GO_ROOT']
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]

import cli  # noqa: F401,E402  (import order)
from cfg.cfg_fnc import init_dir_struct  # noqa: E402
init_dir_struct()
from cfg.popt_config import POPT_CFG  # noqa: E402
POPT_CFG.set_first_setup(True)
from gui_compare import seed  # noqa: E402
seed.seed_cfg()
from core.popt_core import PoPTCore  # noqa: E402
core = PoPTCore(gui_app=True)
if not callable(getattr(core, 'gui_detached', None)):
    def _detached():
        core.set_gui(None)
        core._gui = None
    core.gui_detached = _detached

import tkinter as tk  # noqa: E402
from gui.guiMain.guiMain import PoPT_GUI_Main  # noqa: E402
from gui.gui_classes import guiCL_fit  # noqa: E402

SIZES = ((1280, 720), (1536, 810))
WINDOWS = []
_orig_mainloop = tk.Tk.mainloop
RESULTS = []
STYLE = []


def deepest_page(pane):
    """ the shown page under all tab rows of pane (an inner notebook at the top of a page is its second row) """
    level, page = [pane], None
    for _ in range(6):
        nb = None
        for w in level:
            if w.winfo_class() == 'TNotebook' and w.winfo_ismapped():
                nb = w
                break
        if nb is None:
            nxt = [c for w in level for c in w.winfo_children()]
            if not nxt:
                break
            level = nxt
            continue
        sel = nb.select()
        if not sel:
            break
        page = nb.nametowidget(sel)
        level = [page]
    return page


def rest(pane) -> int:
    """ px of the pane below its tab rows (negative: a tab row cut) """
    page = deepest_page(pane)
    if page is None:
        return -999
    return pane.winfo_rooty() + pane.winfo_height() - page.winfo_rooty()


def measure(win):
    top = win.main_win
    pw = win._side_pw
    win.tabbed_sideFrame.select_page('kanal')        # Set > Kanal: two tab rows
    win.tabbed_sideFrame2.select_page('bbs')         # Post > BBS: two tab rows
    for _ in range(4):
        top.update()
    upper, lower = (pw.nametowidget(n) for n in pw.panes())
    out = {}
    for name, pos in (('bottom', 10 ** 5), ('top', 0), ('middle', None)):
        total = pw.winfo_height()
        pw.sashpos(0, total // 2 if pos is None else pos)
        for _ in range(3):
            top.update()
        win._side_guard()
        for _ in range(3):
            top.update()
        out[name] = {'upper': rest(upper), 'lower': rest(lower), 'upper_h': upper.winfo_height(),
                     'lower_h': lower.winfo_height(), 'total': total}
    return out


def _mainloop(self, n=0):
    if WINDOWS and not getattr(self, '_go_started', False):
        self._go_started = True
        win = WINDOWS[-1]
        STYLE.append(win.style_name)

        def run():
            try:
                RESULTS.append(measure(win))
            except Exception as ex:     # noqa: BLE001 - reported to the test
                RESULTS.append({'error': repr(ex)})
            win.close_gui_only(ask=lambda *_a: True)
        self.after(2500, run)
    _orig_mainloop(self, n)


tk.Tk.mainloop = _mainloop


class Probe(PoPT_GUI_Main):
    def __init__(self, c):
        WINDOWS.append(self)
        super().__init__(c, gui_only='ok')


_orig_tk = tk.Tk.__init__


def _tk_init(self, *a, **kw):
    _orig_tk(self, *a, **kw)
    guiCL_fit.scale_fonts(self, 1.1)            # +10 %, before the window lays out


tk.Tk.__init__ = _tk_init



def main():
    themes = sys.argv[1:] or ['default']
    langs = [int(x) for x in os.environ.get('SP_LANGS', ','.join(str(i) for i in range(11))).split(',')]
    for theme in themes:
        for lang in langs:
            for width, height in SIZES:
                POPT_CFG.set_guiCFG_style_name(theme)
                POPT_CFG.set_guiCFG_language(lang)
                POPT_CFG.set_guiPARM_main({'gui_parm_main_width': width, 'gui_parm_main_height': height})
                RESULTS.clear()
                Probe(core)
                WINDOWS.clear()
                row = {'theme': theme, 'lang': lang, 'size': f'{width}x{height}', 'style': STYLE[-1] if STYLE else '',
                       'got': RESULTS[0] if RESULTS else {'error': 'no measure'}}
                print('RESULT ' + json.dumps(row), flush=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
