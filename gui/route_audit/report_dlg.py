"""
Report to the sysops of other BBS (PRIO 89 B, core/route_audit/sysop_report.py). Opened from the suggestions area
of the route audit window (button 'Report to sysop …'): preview per box (recipient, language, text), sending only
after a confirmation, in its own thread (the BBS stores the mail). The automatic report (route_audit_cfg
report_auto/report_days) is set here too. No scrolling (fit rules): the list and the text have a fixed size.
"""
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from cfg.route_audit_cfg import CFG_KEY, REPORT_LIMITS, normalize_route_audit_cfg
from core.route_audit import sysop_report as sr

POLL_MS = 200


class ReportDialog(tk.Toplevel):
    def __init__(self, master, tr, suggestions, chosen_id='', bbs=None, userdb=None, popt_cfg=None,
                 store=None):
        super().__init__(master)
        self._tr = tr
        self._sugs = list(suggestions or [])
        self._chosen_id = chosen_id
        self._bbs = bbs
        self._own = sr.own_call(bbs)
        self._lang_of = sr.userdb_lang(userdb)
        self._popt_cfg = popt_cfg
        self._store = store or sr.default_store()
        self._reports = []
        self._results = queue.SimpleQueue()
        self._poll_id = None
        self._busy = False
        self.title(tr('ra_rp_title'))
        self.transient(master)
        self.resizable(False, False)
        self._build()
        self._fill()
        self.protocol('WM_DELETE_WINDOW', self.close)

    # ---------------------------------------------------------------- layout
    def _build(self):
        tr = self._tr
        body = ttk.Frame(self, padding=8)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=tr('ra_rp_help'), wraplength=820, justify=tk.LEFT).pack(fill=tk.X)
        scope = ttk.Frame(body)
        scope.pack(fill=tk.X, pady=(6, 0))
        self.scope_var = tk.StringVar(self, value='row' if self._chosen_id else 'all')
        self._row_rb = ttk.Radiobutton(scope, text=tr('ra_rp_scope_row'), value='row', variable=self.scope_var,
                                       command=self._fill, state=tk.NORMAL if self._chosen_id else tk.DISABLED)
        self._row_rb.pack(side=tk.LEFT)
        ttk.Radiobutton(scope, text=tr('ra_rp_scope_all'), value='all', variable=self.scope_var,
                        command=self._fill).pack(side=tk.LEFT, padx=(12, 0))
        main = ttk.Frame(body)
        main.pack(fill=tk.BOTH, expand=True, pady=6)
        left = ttk.Frame(main)
        left.pack(side=tk.LEFT, fill=tk.Y)
        ttk.Label(left, text=tr('ra_rp_box')).pack(anchor=tk.W)
        self.box_list = tk.Listbox(left, width=12, height=20, exportselection=False)
        self.box_list.pack(fill=tk.Y, expand=True)
        self.box_list.bind('<<ListboxSelect>>', lambda _e: self._show())
        right = ttk.Frame(main)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))
        self.info = ttk.Label(right, text='', anchor=tk.W)
        self.info.pack(fill=tk.X)
        self.preview = tk.Text(right, width=sr.WIDTH + 2, height=20, wrap=tk.NONE, state=tk.DISABLED)
        self.preview.pack(fill=tk.BOTH, expand=True)
        auto = ttk.Frame(body)
        auto.pack(fill=tk.X)
        cfg = self._cfg()
        self.auto_var = tk.BooleanVar(self, value=cfg['report_auto'])
        self.days_var = tk.IntVar(self, value=cfg['report_days'])
        low, high = REPORT_LIMITS['report_days']
        ttk.Checkbutton(auto, text=tr('ra_rp_auto'), variable=self.auto_var).pack(side=tk.LEFT)
        ttk.Spinbox(auto, from_=low, to=high, width=5, textvariable=self.days_var).pack(side=tk.LEFT, padx=4)
        ttk.Label(auto, text=tr('ra_rp_days')).pack(side=tk.LEFT)
        ttk.Button(auto, text=tr('ra_rp_save'), command=self.save_auto).pack(side=tk.LEFT, padx=(8, 0))
        bottom = ttk.Frame(body)
        bottom.pack(fill=tk.X, pady=(6, 0))
        self.status = ttk.Label(bottom, text='', anchor=tk.W, wraplength=520)
        self.status.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(bottom, text=tr('ra_rp_close'), command=self.close).pack(side=tk.RIGHT)
        self.send_all_btn = ttk.Button(bottom, text=tr('ra_rp_send_all'), command=lambda: self.send(all_=True))
        self.send_all_btn.pack(side=tk.RIGHT, padx=4)
        self.send_one_btn = ttk.Button(bottom, text=tr('ra_rp_send_one'), command=lambda: self.send(all_=False))
        self.send_one_btn.pack(side=tk.RIGHT)

    # ---------------------------------------------------------------- content
    def _cfg(self) -> dict:
        try:
            raw = self._popt_cfg.get_CFG_by_key(CFG_KEY) if self._popt_cfg is not None else None
        except Exception:       # noqa: BLE001  config without the section: factory values
            raw = None
        return normalize_route_audit_cfg(raw)

    def _fill(self):
        only = {self._chosen_id} if self.scope_var.get() == 'row' and self._chosen_id else None
        self._reports = sr.add_routes(self._bbs, sr.build(self._sugs, self._own, self._lang_of, only_ids=only))
        self.box_list.delete(0, tk.END)
        for rep in self._reports:
            self.box_list.insert(tk.END, rep['box'])
        if self._reports:
            self.box_list.selection_set(0)
        self._show()

    def _chosen(self):
        sel = self.box_list.curselection()
        return self._reports[sel[0]] if sel and sel[0] < len(self._reports) else None

    def _show(self):
        rep = self._chosen()
        self.preview.configure(state=tk.NORMAL)
        self.preview.delete('1.0', tk.END)
        ready = bool(self._own) and not self._busy
        if rep is None:
            self.info.configure(text='')
            self.preview.insert('1.0', self._tr('ra_rp_none') if self._own else self._tr('ra_rp_no_bbs'))
        else:
            last = self._store.last(rep['box'])
            when = datetime.fromtimestamp(last[0]).strftime('%Y-%m-%d %H:%M') if last else self._tr('ra_rp_never')
            self.info.configure(text=self._tr('ra_rp_to').format(to=rep['to'], lang=rep['lang'], n=rep['n'],
                                                                 last=when) + ' · ' + sr.route_note(rep, self._tr))
            self.preview.insert('1.0', f"{rep['subject']}\n\n{rep['text']}")
        self.preview.configure(state=tk.DISABLED)
        self.send_one_btn.configure(state=tk.NORMAL if ready and rep is not None and sr.sendable(rep)
                                    else tk.DISABLED)
        self.send_all_btn.configure(state=tk.NORMAL if ready and any(map(sr.sendable, self._reports))
                                    else tk.DISABLED)

    # ---------------------------------------------------------------- actions
    def save_auto(self):
        if self._popt_cfg is None:
            return
        try:
            days = int(self.days_var.get())
        except (tk.TclError, ValueError):
            days = self._cfg()['report_days']
        cur = dict(self._popt_cfg.get_CFG_by_key(CFG_KEY) or {})
        cur.update(report_auto=bool(self.auto_var.get()), report_days=days)
        cfg = normalize_route_audit_cfg(cur)
        cur.update(report_auto=cfg['report_auto'], report_days=cfg['report_days'])
        self._popt_cfg.set_CFG_by_key(CFG_KEY, cur)
        self.days_var.set(cfg['report_days'])

    def send(self, all_: bool, confirm=None):
        """ after a confirmation (confirm(text) -> bool, default a message box) in a thread of its own """
        reports = [r for r in (self._reports if all_ else [self._chosen()]) if r is not None and sr.sendable(r)]
        if not reports or self._busy or not self._own:
            return False
        text = self._tr('ra_rp_confirm').format(n=len(reports), to=', '.join(r['to'] for r in reports))
        ask = confirm or (lambda t: messagebox.askyesno(self._tr('ra_rp_title'), t, parent=self))
        if not ask(text):
            return False
        self._busy = True
        self._show()
        bbs, store, results = self._bbs, self._store, self._results

        def job():
            try:
                results.put(sr.send_all(bbs, reports, store, 'manual'))
            except Exception as ex:     # noqa: BLE001  shown in the status line, the dialog stays usable
                results.put([('', {'ok': False, 'error': repr(ex)})])
        threading.Thread(target=job, name='RouteAuditReport', daemon=True).start()
        self._poll_id = self.after(POLL_MS, self._poll)
        return True

    def _poll(self):
        self._poll_id = None
        try:
            done = self._results.get_nowait()
        except queue.Empty:
            self._poll_id = self.after(POLL_MS, self._poll)
            return
        self._busy = False
        ok = sum(1 for _box, res in done if res.get('ok'))
        errors = [f"{box}: {res.get('error')}" for box, res in done if not res.get('ok')]
        self.status.configure(text=self._tr('ra_rp_sent').format(ok=ok, n=len(done), path=self._store.path) +
                              ('  ' + '; '.join(errors[:3]) if errors else ''))
        self._show()

    def close(self):
        self.destroy()

    def destroy(self):
        """ also when the route audit window closes with the dialog open: no poll left behind """
        if self._poll_id is not None:
            try:
                self.after_cancel(self._poll_id)
            except tk.TclError:     # window already gone
                pass
            self._poll_id = None
        super().destroy()
