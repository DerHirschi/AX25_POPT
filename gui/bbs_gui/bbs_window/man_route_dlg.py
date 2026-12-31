"""
B39 (bbs_forward.md 3.27, KOORDINATION>PLAN-AUTOMATION-57 E3): the dialog 'Fixed routes ...' of the BBS window,
over a button in Coordination > PoPT boxes (no tab of its own). List of the fixed routes (bbs.man_routes), set or
change one (bbs.man_route_set - a value has one partner, set moves it there) and delete one with a question
(bbs.man_route_del). Everything admin; the window itself is admin only (WINDOW_NEEDS), a net admin reaches it.

Nothing waits in the Tk thread (core_query_async, core_call_result); the answers in the status line of the dialog,
with the partners that lost the value (moved_from / removed_from) and the errors of bbs_cfg_check. Rows and checks:
man_route_model.py.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG
from gui.bbs_gui.bbs_settings import bbs_settings_save as bss
from gui.bbs_gui.bbs_window import man_route_model as mm
from gui.guiMain import ui_access
from gui.routing.common import SortableTree

TABLE_H = 10
WRAP = 520


class ManRouteDialog(tk.Toplevel):
    def __init__(self, host):
        """ host: the BBS window (its _root_win, _tr, _wp_partners) """
        super().__init__(host)
        self._host = host
        self._root_win = host._root_win
        tr = self._tr = host._tr
        self.title(tr('mr_title'))
        self.transient(host)
        self._ticket = 0                # the list query out
        self._job = 0                   # a set / del out
        self._closed = False
        frame = ttk.Frame(self, padding=6)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text=tr('mr_intro'), wraplength=WRAP, justify=tk.LEFT).pack(fill=tk.X)
        self._table = SortableTree(frame, [('kind', tr('mr_c_kind'), 90), ('value', tr('mr_c_value'), 110),
                                           ('partner', tr('mr_c_partner'), 110), ('note', tr('mr_c_note'), 220)],
                                   height=TABLE_H, translate=False)
        self._table.pack(fill=tk.BOTH, expand=True, pady=(4, 4))
        self._table.tree.bind('<<TreeviewSelect>>', lambda _e: self._take_row(), add='+')
        form = ttk.Frame(frame)
        form.pack(fill=tk.X)
        ttk.Label(form, text=tr('mr_c_kind')).grid(row=0, column=0, sticky='w')
        self._kinds = mm.kind_choices(tr)
        self._kind = ttk.Combobox(form, state='readonly', width=14, values=[t for _k, t in self._kinds])
        self._kind.current(0)
        self._kind.grid(row=1, column=0, sticky='w', padx=(0, 6))
        ttk.Label(form, text=tr('mr_c_value')).grid(row=0, column=1, sticky='w')
        self._value = ttk.Entry(form, width=14)
        self._value.grid(row=1, column=1, sticky='w', padx=(0, 6))
        ttk.Label(form, text=tr('mr_c_partner')).grid(row=0, column=2, sticky='w')
        self._partner = ttk.Combobox(form, width=14, values=self._partners())
        self._partner.grid(row=1, column=2, sticky='w', padx=(0, 6))
        bar = ttk.Frame(frame)
        bar.pack(fill=tk.X, pady=(6, 0))
        self._set_btn = ttk.Button(bar, text=tr('mr_set'), command=self.set_route)
        self._set_btn.pack(side=tk.LEFT)
        self._del_btn = ttk.Button(bar, text=tr('mr_del'), command=self.del_route)
        self._del_btn.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(bar, text=tr('mr_close'), command=self.close).pack(side=tk.RIGHT)
        self._status = ttk.Label(frame, text='', wraplength=WRAP, justify=tk.LEFT)
        self._status.pack(fill=tk.X, pady=(6, 0))
        self.protocol('WM_DELETE_WINDOW', self.close)
        self._buttons()
        self.load()

    # ------------------------------------------------------------------ PRIO 176
    def busy(self) -> bool:
        return bool(self._ticket) or bool(self._job)

    # ------------------------------------------------------------------ list
    def load(self):
        if self._ticket or self._closed:
            return

        def came(ok, error, value):
            self._ticket = 0
            if self._closed:
                return
            if ok:
                self._table.set_rows(mm.rows(value, self._tr))
                if not self._table.tree.get_children():
                    self._say(self._tr('mr_none'))
            else:
                self._say(self._tr('bw_failed').format(str(error or '')[:120]))
            self._buttons()
        self._ticket = -1               # an answer may come at once
        ticket = ui_access.core_query_async(self._root_win, 'bbs.man_routes', came)
        if not ticket:
            self._ticket = 0
            self._say(self._tr('bw_no_conn'))
        elif self._ticket:
            self._ticket = ticket

    def _partners(self) -> list:
        try:
            return list(self._host._wp_partners())
        except Exception:       # noqa: BLE001 - no snapshot yet: the partner is typed
            return []

    def _take_row(self):
        kind, value, partner = mm.split_iid(self._table.selected())
        if kind in mm.KINDS:
            self._kind.current(mm.KINDS.index(kind))
            self._value.delete(0, tk.END)
            self._value.insert(0, value)
            self._partner.set(partner)
        self._buttons()

    def _buttons(self):
        busy = ['disabled'] if self._job else ['!disabled']
        self._set_btn.state(busy)
        self._del_btn.state(busy if self._table.selected() else ['disabled'])

    def _form(self) -> tuple:
        kind = mm.KINDS[max(0, self._kind.current())]
        return kind, mm.norm_value(kind, self._value.get()), str(self._partner.get() or '').strip().upper()

    def preset(self, kind: str, value: str):
        """ the message center's entry (after BBS-295 / 211, E4): the form filled with to_call or the target box """
        if kind in mm.KINDS:
            self._kind.current(mm.KINDS.index(kind))
        self._value.delete(0, tk.END)
        self._value.insert(0, mm.norm_value(kind, value))

    # ------------------------------------------------------------------ actions
    def set_route(self):
        kind, value, partner = self._form()
        err = mm.check(kind, value, partner, self._partners())
        if err:
            self._say(self._tr(err))
            return False
        return self._send('set', 'bbs.man_route_set', dict(kind=kind, value=value, partner=partner))

    def del_route(self):
        kind, value, _partner = mm.split_iid(self._table.selected())
        if kind not in mm.KINDS or not messagebox.askyesno(self._tr('mr_title'),
                                                           self._tr('mr_del_ask').format(value), parent=self):
            return False
        return self._send('del', 'bbs.man_route_del', dict(kind=kind, value=value))

    def _send(self, action, name, args: dict) -> bool:
        if self._job:
            return False
        value, partner = args['value'], args.get('partner', '')
        lang = POPT_CFG.get_guiCFG_language()

        def done(ok, error, result):
            self._job = 0
            if self._closed:
                return
            if not ok:
                self._say(self._tr('bw_failed').format(str(error or '')[:120]))
            else:
                good, text = mm.result_text(action, value, partner, result, self._tr,
                                            lambda errs: bss.error_lines([bss.wire_error(e) for e in errs], lang))
                self._say(text)
                if good:
                    self.load()
            self._buttons()
        self._job = -1
        job = ui_access.core_call_result(self._root_win, name, done, **args)
        if not job:
            self._job = 0
            self._say(self._tr('bw_no_conn'))
        elif self._job:
            self._job = job
        self._buttons()
        return bool(job)

    def _say(self, text: str):
        try:
            self._status.configure(text=text)
        except tk.TclError:
            pass                        # closed meanwhile

    def close(self):
        self._closed = True
        if self._ticket > 0:
            ui_access.core_query_cancel(self._root_win, self._ticket)
        self._ticket = 0
        if getattr(self._host, '_route_win', None) is self:
            self._host._route_win = None
        try:
            self.destroy()
        except tk.TclError:
            pass                        # already gone with the BBS window
