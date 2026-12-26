"""
N131 M1: a window of a hidden GUI module was asked for (menu, key, row menu or alarm symbol - all go through
ToplevelManager.open_window). Instead of opening it silently or doing nothing: a short hint with 'Show module'.
Showing the module only sets its tick in gui_cfg_modules and rebuilds the GUI (no restart); nothing in the core is
switched on or off (sketch 4).
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui import gui_modules

CFG_KEY = 'gui_cfg_modules'


def modules_cfg():
    """ the stored value (GUI config; missing = 'all') """
    return POPT_CFG.get_guiPARM_main_param_by_key(CFG_KEY)


def show_module(owner, module: str):
    """ store the modules shown with this one added, in the GUI's own config area (never through the core);
    -> the new value """
    on = set(gui_modules.modules_on(modules_cfg())) | {module}
    return store_modules(owner, gui_modules.make_cfg(on))


def store_modules(owner, value: dict) -> dict:
    """ N131 M3: store a gui_cfg_modules value (window 'Modules …', module hint) in the GUI's own config area """
    from gui.guiMain.ui_access import gui_cfg_set
    value = gui_modules.normalize(value)
    data = dict(POPT_CFG.load_guiPARM_main() or {})
    data[CFG_KEY] = value                       # also when an old config has no such key yet
    gui_cfg_set(owner, 'gui_main_parm', data)
    return value


class ModuleHint(tk.Toplevel):
    def __init__(self, root_win, module: str, on_show=None, owner=None):
        super().__init__(root_win)
        self._owner = owner if owner is not None else root_win     # the main window class (its config mirror)
        lang = POPT_CFG.get_guiCFG_language()
        tr = lambda key: get_strTab(key, lang)
        self._module = module
        self._on_show = on_show
        self.title(tr('mod_hidden_title'))
        self.resizable(False, False)
        try:
            self.transient(root_win)
        except tk.TclError:
            pass
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        name = tr('mod_' + module)
        self.text = ttk.Label(frame, text=tr('mod_hidden_text').format(name), wraplength=360, justify=tk.LEFT)
        self.text.pack(anchor=tk.W, pady=(0, 10))
        row = ttk.Frame(frame)
        row.pack(fill=tk.X)
        self.btn_show = ttk.Button(row, text=tr('mod_show'), command=self.show)
        self.btn_show.pack(side=tk.LEFT)
        self.btn_close = ttk.Button(row, text=tr('close'), command=self.destroy)
        self.btn_close.pack(side=tk.RIGHT)
        self.bind('<Escape>', lambda _e: self.destroy())
        self.bind('<Return>', self._enter)
        self.btn_show.focus_set()

    def _enter(self, _event=None):
        """ Enter presses the button with the focus (first: 'Show module') """
        widget = self.focus_get()
        (widget.invoke if hasattr(widget, 'invoke') else self.show)()
        return 'break'

    def show(self):
        show_module(self._owner, self._module)
        self.destroy()
        if self._on_show is not None:
            self._on_show()
