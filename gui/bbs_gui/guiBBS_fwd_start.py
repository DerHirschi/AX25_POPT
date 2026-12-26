"""Dialog 'Start forward now ...' (menu PMS/BBS, action bbs_auto_fwd, R34).

Preselected: all partners, the former 'Start AutoFWD'. Or single partners from the forward config.
R50 (GUI part of BBS-83): the BBS tells per partner whether the forward started and why not (fwd_start /
fwd_start_all -> (ok, string key)); the dialog and the forward queue window show it in one line per reason,
no message box per partner. Start logic and text are free of Tk (start_selected, result_text) for the tests.
Fern-GUI S2 order 6: the dialog reaches the BBS only through the window's UiClient - the snapshot bbs.fwd_partners
and one command bbs.fwd_start per partner; the answers come as job_done of its own subscription (StartJobs).
StartWatch does the same for the forward queue window. start_selected / partner_calls (direct on a BBS object)
remain for callers outside the GUI windows.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.ui_subscribe import subscribe_or_none
from gui.guiMain import ui_access

ANSWER_WAIT_S = 10.0        # no job_done by then: the partner shows as 'failed'
FAILED = 'bbs_fwd_start_failed'
OK = 'bbs_fwd_start_ok'
NO_CORE = 'bbs_fwd_start_no_core'     # R66 (GUI-2>BBS-12 find 1): no client or it is closed - nothing was sent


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


def partner_rows(owner) -> list:
    """ [{call, connect}] from the snapshot bbs.fwd_partners; [] without answer """
    rows = ui_access.snapshot(owner, 'bbs.fwd_partners') or ()
    return [dict(r) for r in rows if hasattr(r, 'get') and r.get('call')]       # rows come frozen (mappingproxy)


def pick_calls(rows, all_partners: bool, picked=()) -> list:
    """ all_partners (or nothing picked): every partner with outgoing connect, as BBS.fwd_start_all. Else the
        picked ones """
    picked = [c for c in picked if c]
    if all_partners or not picked:
        return [r['call'] for r in rows if r.get('connect', True)]
    return picked


class StartJobs:
    """ one bbs.fwd_start per call; collects the job_done answers into {call: (ok, key)} (Tk-free) """

    def __init__(self, owner, calls, clock=time.monotonic):
        self.results = {}
        self.pending = {}
        self._clock = clock
        self._t0 = clock()
        for call in calls:
            job = ui_access.core_call(owner, 'bbs.fwd_start', call=call)
            if job:
                self.pending[job] = call
            else:
                self.results[call] = (False, FAILED)

    def on_event(self, kind, fields):
        if kind != 'job_done' or fields.get('id') not in self.pending:
            return
        call = self.pending.pop(fields['id'])
        ok = bool(fields.get('ok'))
        self.results[call] = (ok, OK if ok else (str(fields.get('error') or '') or FAILED))

    def done(self) -> bool:
        if self.pending and self._clock() - self._t0 > ANSWER_WAIT_S:
            for call in self.pending.values():
                self.results[call] = (False, FAILED)
            self.pending.clear()
        return not self.pending


class StartWatch:
    """ for a window with start buttons (forward queue window): start(calls, on_done) sends the bbs.fwd_start jobs,
        watches their job_done in the window's Tk loop and calls on_done({call: (ok, key)}); one start at a time """

    def __init__(self, widget, owner):
        self._widget = widget
        self._owner = owner
        self._sub = None
        self._jobs = None
        self._on_done = None

    def start(self, calls, on_done) -> bool:
        if self._jobs is not None:
            return False
        # R66 (GUI-2>BBS-12 find 1): a closed client raised RuntimeError out of subscribe into the Tk callback
        if self._sub is None:       # before the calls: no answer lost
            self._sub = subscribe_or_none(ui_access.client_of(self._owner), self._on_event, {'job_done'},
                                          'bbs_fwd_start')
        if self._sub is None:
            on_done(None)                               # no core: nothing sent (result_text says so)
            return False
        self._on_done = on_done
        self._jobs = StartJobs(self._owner, calls)
        self.poll()
        return True

    def _on_event(self, kind, fields):
        if self._jobs is not None:
            self._jobs.on_event(kind, fields)

    def poll(self):
        if self._sub is not None:
            self._sub.drain()
        if self._jobs is None:
            return
        if not self._jobs.done():
            self._widget.after(100, self.poll)
            return
        results, self._jobs = self._jobs.results, None
        self._on_done(results)

    def close(self):
        client = ui_access.client_of(self._owner)
        if self._sub is not None and client is not None:
            client.unsubscribe(self._sub)
        self._sub = self._jobs = None


def result_text(results, s) -> str:
    """ {call: (ok, key)} -> one line per reason, started ones first: 'forward started: MD2BBS, MD3BBS'.
        s: key -> text in the GUI language. No partner: the 'no partner BBS' text; None: no connection to the core
        (nothing was sent) """
    if results is None:
        return s(NO_CORE)
    if not results:
        return s('bbs_fwd_now_none')
    groups = {}
    for call, (ok, key) in sorted(results.items()):
        groups.setdefault((not ok, str(key)), []).append(call)
    return '\n'.join(f"{s(key)}: {', '.join(calls)}" for (_bad, key), calls in sorted(groups.items()))


class FwdStartDialog(tk.Toplevel):
    def __init__(self, master, owner):
        """ owner: the main window (or an object ui_access finds its UiClient through) """
        tk.Toplevel.__init__(self, master=master)
        s = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._owner = owner
        self._jobs = None
        self._sub = None
        self._rows = partner_rows(owner)
        self._calls = [r['call'] for r in self._rows]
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
        self.bind('<Destroy>', self._closed, add='+')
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
        if self._jobs is not None:
            return                                      # still waiting for the answers of the last start
        if self._sub is None:       # before the calls: no answer lost; R66: a closed client raised here
            self._sub = subscribe_or_none(ui_access.client_of(self._owner), self._on_event, {'job_done'},
                                          'bbs_fwd_start_dlg')
        if self._sub is None:
            self._show(None)
            return
        self._jobs = StartJobs(self._owner, pick_calls(self._rows, self._all.get(), self.picked_calls()))
        self._wait()

    def _on_event(self, kind, fields):
        if self._jobs is not None:
            self._jobs.on_event(kind, fields)

    def _wait(self):
        if self._sub is not None:
            self._sub.drain()
        if self._jobs is None:
            return
        if not self._jobs.done():
            self.after(100, self._wait)
            return
        results, self._jobs = self._jobs.results, None
        self._show(results)

    def _show(self, results: dict):
        self.result_label.configure(text=result_text(results, self._s))
        self._close_btn.configure(text=self._s('close'))

    def _closed(self, event=None):
        if event is not None and event.widget is not self:
            return
        client = ui_access.client_of(self._owner)
        if self._sub is not None and client is not None:
            client.unsubscribe(self._sub)
        self._sub = self._jobs = None
