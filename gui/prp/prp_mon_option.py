"""
Haupt-Monitor: wie viel PRP-Inhalt gezeigt wird (Phase 3a).
Werte im Config/StringVar: 'off' (nur Kopfzeilen) / 'short' (Standard) / 'full'.
"""
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from prp.prp_mon_decoder import PRP_DEC_MODES, PRP_DEC_SHORT


def build_prp_mon_option(parent, var, x: int, y: int):
    """ Label + Auswahl in einem place()-Layout; var hält den Schlüssel, die Liste zeigt übersetzte Namen """
    lang = POPT_CFG.get_guiCFG_language()
    names = [get_strTab(f'prpa_mon_dec_{mode}', lang) for mode in PRP_DEC_MODES]
    ttk.Label(parent, text=get_strTab('prpa_mon_dec', lang) + ':').place(x=x, y=y)
    box = ttk.Combobox(parent, width=16, state='readonly', values=names)
    box.place(x=x, y=y + 22)

    def _show(*_):
        mode = var.get() if var.get() in PRP_DEC_MODES else PRP_DEC_SHORT
        box.current(PRP_DEC_MODES.index(mode))

    def _pick(_event=None):
        var.set(PRP_DEC_MODES[box.current()])

    _show()
    box.bind('<<ComboboxSelected>>', _pick)
    var.trace_add('write', _show)
    return box
