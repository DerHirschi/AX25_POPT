"""
PRIO 86 stage B (KOORDINATION>GUI-158, R50): the dialog 'reroute...' of the message center - one waiting forward
queue entry once to another partner (DEV-BBS BbsCenterWrite.reroute, spec bbs_forward.md 3.8). No fixed route
(stage C). The partner list and the reasons come from route_why (gui/msgcenter/way_model); DEV-BBS checks the
partner again and answers with a key, the dialog shows its text and stays open. The call runs in the center's
helper thread. No scrolling: one line per element, the answer wraps.
"""
import tkinter as tk
from tkinter import ttk

from gui.msgcenter import way_model as wy

WRAP = 420


class RerouteDialog(tk.Toplevel):
    def __init__(self, center, row: dict, why: dict):
        super().__init__(center)
        self._center = center
        self._row = dict(row or {})
        tr = self._tr = center._getTabStr
        self.title(tr('mc_rr_title'))
        self.transient(center)
        self.resizable(False, False)
        self.result = None
        current = str(self._row.get('partner') or '').upper()
        self.choices = wy.reroute_choices(why, current, tr)
        page = ttk.Frame(self, padding=10)
        page.pack(fill=tk.BOTH, expand=True)
        ttk.Label(page, text=tr('mc_rr_mail').format(self._row.get('bid', ''), current or '–'),
                  wraplength=WRAP, justify='left').grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Label(page, text=tr('mc_rr_partner')).grid(row=1, column=0, sticky='w', pady=(8, 0))
        self._var = tk.StringVar(self)
        self._box = ttk.Combobox(page, textvariable=self._var, state='readonly', width=40,
                                 values=[label for _p, label in self.choices])
        self._box.grid(row=1, column=1, sticky='w', padx=(6, 0), pady=(8, 0))
        if self.choices:
            self._box.current(0)
        ttk.Label(page, text=tr('mc_rr_once') if self.choices else tr('mc_rr_none'), wraplength=WRAP,
                  justify='left').grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self._answer = ttk.Label(page, text='', wraplength=WRAP, justify='left')
        self._answer.grid(row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
        btns = ttk.Frame(page)
        btns.grid(row=4, column=0, columnspan=2, sticky='e', pady=(10, 0))
        self._do_btn = ttk.Button(btns, text=tr('mc_rr_do'), command=self.do_reroute)
        self._do_btn.pack(side=tk.LEFT, padx=(0, 6))
        self._close_btn = ttk.Button(btns, text=tr('close'), command=self.destroy)
        self._close_btn.pack(side=tk.LEFT)
        if not self.choices:
            self._do_btn.state(['disabled'])
        self.bind('<Escape>', lambda _e: self.destroy())
        # R65 (GUI-2, bug hunt 162): the keyboard stays in the dialog - focus on the partner choice (the close
        # button without choices), Enter = 'reroute' when a partner can be chosen, Enter on a button presses it
        self.bind('<Return>', self._on_return)
        self.bind('<KP_Enter>', self._on_return)
        first = self._box if self.choices else self._close_btn
        self.after_idle(lambda: first.focus_set() if first.winfo_exists() else None)

    def _on_return(self, event):
        widget = event.widget
        if isinstance(widget, (ttk.Button, tk.Button)):
            widget.invoke()
        elif self.choices and 'disabled' not in self._do_btn.state():
            self.do_reroute()
        return 'break'

    def chosen(self) -> str:
        i = self._box.current()
        return self.choices[i][0] if 0 <= i < len(self.choices) else ''

    def do_reroute(self):
        partner = self.chosen()
        writer = self._center._writer()
        if not partner or not callable(getattr(writer, 'reroute', None)):
            return
        self._do_btn.state(['disabled'])
        if getattr(self._center, '_port', False):
            # S2: the command bbs.msg_reroute (center._run_write); its error is the text key, ok has none
            self._center._run_write([('reroute', (self._row.get('fwd_id'), partner))], on_done=self._done)
        else:
            self._center._submit(writer.reroute, self._row.get('fwd_id'), partner, on_done=self._done)

    def _done(self, result, error):
        if not self.winfo_exists():
            return
        ok, key = result if error is None and isinstance(result, tuple) and len(result) == 2 else (False, '')
        self.result = (bool(ok), key)
        self._answer.configure(text=wy.reroute_text(ok, key, self._tr))
        if ok:
            self._center.on_bbsTab_select()     # the mail left this partner's queue
        else:
            self._do_btn.state(['!disabled'])
