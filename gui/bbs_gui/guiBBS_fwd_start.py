"""Dialog 'Start forward now ...' (menu PMS/BBS, action bbs_auto_fwd, R34).

Preselected: all partners, the former 'Start AutoFWD'. Pressing only Start changes nothing for the user.
Or single partners from the forward config. The start logic is free of Tk (start_selected) for the tests.
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


def partner_calls(bbs) -> list:
    try:
        return list(bbs.get_fwd_partner_calls())
    except Exception:   # list only for the dialog: no list = 'all partners' still works, start logs itself
        return []


def start_selected(bbs, all_partners: bool, calls=()):
    """ all_partners (or nothing picked): like before, every partner (with the 10 s guard of the BBS).
        Else start_autoFwd for each picked call. Returns 'all' or the list of started calls. """
    calls = [c for c in calls if c]
    if all_partners or not calls:
        bbs.start_man_autoFwd()
        return 'all'
    for call in calls:
        bbs.start_autoFwd(call)
    return calls


class FwdStartDialog(tk.Toplevel):
    def __init__(self, master, bbs):
        tk.Toplevel.__init__(self, master=master)
        s = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._bbs = bbs
        self._calls = partner_calls(bbs)
        self.title(s('bbs_fwd_now_title'))
        self.resizable(False, False)
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill=tk.BOTH, expand=True)
        self._all = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(frm, text=s('bbs_fwd_now_all'), variable=self._all,
                        command=self._all_changed).pack(anchor='w')
        if self._calls:
            ttk.Label(frm, text=s('bbs_fwd_now_pick')).pack(anchor='w', pady=(8, 2))
            self._list = tk.Listbox(frm, selectmode=tk.MULTIPLE, exportselection=False,
                                    height=min(10, len(self._calls)), width=24)
            for call in self._calls:
                self._list.insert(tk.END, call)
            self._list.pack(fill=tk.X)
            self._list.bind('<<ListboxSelect>>', self._picked)
        else:
            self._list = None
            ttk.Label(frm, text=s('bbs_fwd_now_none')).pack(anchor='w', pady=(8, 2))
        btn = ttk.Frame(frm)
        btn.pack(anchor='e', pady=(10, 0))
        ttk.Button(btn, text=s('bbs_fwd_now_start'), command=self._start).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn, text=s('bbs_fwd_now_cancel'), command=self.destroy).pack(side=tk.LEFT, padx=2)
        self.bind('<Return>', lambda _e: self._start())
        self.bind('<Escape>', lambda _e: self.destroy())
        self.transient(master)
        self.grab_set()

    def _picked(self, _event=None):
        if self._list is not None and self._list.curselection():
            self._all.set(False)

    def _all_changed(self):
        if self._all.get() and self._list is not None:
            self._list.selection_clear(0, tk.END)

    def picked_calls(self) -> list:
        if self._list is None:
            return []
        return [self._calls[i] for i in self._list.curselection()]

    def _start(self):
        start_selected(self._bbs, self._all.get(), self.picked_calls())
        self.destroy()
