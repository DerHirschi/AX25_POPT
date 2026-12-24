"""Dialog 'Start forward now ...' (menu PMS/BBS, action bbs_auto_fwd, R34).

Preselected: all partners, the former 'Start AutoFWD'. Or single partners from the forward config.
R50 (GUI part of BBS-83): the BBS tells per partner whether the forward started and why not (fwd_start /
fwd_start_all -> (ok, string key)); the dialog and the forward queue window show it in one line per reason,
no message box per partner. Start logic and text are free of Tk (start_selected, result_text) for the tests.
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


def start_selected(bbs, all_partners: bool, calls=()) -> dict:
    """ all_partners (or nothing picked): every partner with outgoing connect (fwd_start_all). Else fwd_start for
        each picked call. -> {call: (ok, reason key)} """
    calls = [c for c in calls if c]
    if all_partners or not calls:
        return dict(bbs.fwd_start_all() or {})
    return {call: bbs.fwd_start(call) for call in calls}


def result_text(results: dict, s) -> str:
    """ {call: (ok, key)} -> one line per reason, started ones first: 'forward started: MD2BBS, MD3BBS'.
        s: key -> text in the GUI language. No partner: the 'no partner BBS' text. """
    if not results:
        return s('bbs_fwd_now_none')
    groups = {}
    for call, (ok, key) in sorted(results.items()):
        groups.setdefault((not ok, str(key)), []).append(call)
    return '\n'.join(f"{s(key)}: {', '.join(calls)}" for (_bad, key), calls in sorted(groups.items()))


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
        self._s = s
        # the answer of the BBS stays in the dialog (one line per reason), the sysop closes it
        self.result_label = ttk.Label(frm, text='', justify=tk.LEFT, wraplength=320)
        self.result_label.pack(anchor='w', fill=tk.X, pady=(8, 0))
        btn = ttk.Frame(frm)
        btn.pack(anchor='e', pady=(10, 0))
        ttk.Button(btn, text=s('bbs_fwd_now_start'), command=self._start).pack(side=tk.LEFT, padx=2)
        self._close_btn = ttk.Button(btn, text=s('bbs_fwd_now_cancel'), command=self.destroy)
        self._close_btn.pack(side=tk.LEFT, padx=2)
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
        results = start_selected(self._bbs, self._all.get(), self.picked_calls())
        self.result_label.configure(text=result_text(results, self._s))
        self._close_btn.configure(text=self._s('close'))
