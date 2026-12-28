"""
Report to the sysops of other BBS (PRIO 89 B, core/route_audit/sysop_report.py). Opened from the suggestions area
of the route audit window (button 'Report to sysop …'): preview per box (recipient, language, text), sending only
after a confirmation. Both over the facade (R58, NETROM-128 C): query routeaudit.report_preview and command
routeaudit.report_send, the marked row as only_ids; the core builds and sends the mails in its own job. The automatic report (route_audit_cfg
report_auto/report_days) is set here too - R67: the core's values (cfg.get 'route_audit_cfg', CoreCfgArea), saved
with cfg.set against the version read, never a local config (with a remote GUI that was the GUI computer's file).
No scrolling (fit rules): the list and the text have a fixed size.
PRIO 126 (user 28.12.): the PoPT icon in the title bar; several boxes can be marked and sent ('Send marked');
after sending, the list keeps its place and the mark moves on to the box after the last one sent.
"""
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from cfg.route_audit_cfg import CFG_KEY, REPORT_LIMITS, normalize_route_audit_cfg
from gui.guiMain.ask_again import AskAgain, after_again
from gui.guiMain.core_cfg_area import STALE, CoreCfgArea, _alive, stale_text
from gui.guiMain.ui_access import core_call_then, core_query
from gui.popt_logo import set_window_icon

POLL_MS = 400               # the suggestions are still being computed: ask again after this
POLL_MAX = 75               # ... at most this often (30 s)
WIDTH = 79                  # line length of the reports (core/route_audit/sysop_report.WIDTH)


class ReportDialog(tk.Toplevel):
    def __init__(self, master, tr, chosen_id='', preview=None, send=None, owner=None):
        """ preview(only_ids) -> {value, pending} and send(boxes, only_ids, done(ok, error)): the facade of the
        master window by default (tests hand in their own); owner: the window that reaches the main window's client
        for the automatic report settings (default master) """
        super().__init__(master)
        self._tr = tr
        self._chosen_id = chosen_id
        self.area = CoreCfgArea(owner if owner is not None else master, CFG_KEY)
        self.auto_result = None             # (ok, error) of the last save_auto, once the core answered
        self._ask = preview or (lambda only_ids: core_query(
            master, 'routeaudit.report_preview', **({'only_ids': only_ids} if only_ids else {})))
        self._send = send or (lambda boxes, only_ids, done: core_call_then(
            master, 'routeaudit.report_send', done, boxes=boxes, **({'only_ids': only_ids} if only_ids else {})))
        self._reports = []
        self._pending = False
        self._polls = 0
        self._poll_id = None
        self._busy = False
        self.title(tr('ra_rp_title'))
        set_window_icon(self)
        self.transient(master)
        self.resizable(False, False)
        self._build()
        self._fill()
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.area.read(self._auto_read)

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
        self.box_list = tk.Listbox(left, width=12, height=20, exportselection=False, selectmode=tk.EXTENDED)
        self.box_list.pack(fill=tk.Y, expand=True)
        self.box_list.bind('<<ListboxSelect>>', lambda _e: self._show())
        right = ttk.Frame(main)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))
        self.info = ttk.Label(right, text='', anchor=tk.W)
        self.info.pack(fill=tk.X)
        self.preview = tk.Text(right, width=WIDTH + 2, height=20, wrap=tk.NONE, state=tk.DISABLED)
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
        self.auto_btn = ttk.Button(auto, text=tr('ra_rp_save'), command=self.save_auto)
        self.auto_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.auto_btn.state(['disabled'])                   # until the core's values are there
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
        """ the core's route_audit_cfg (factory values before it was read) """
        try:
            return normalize_route_audit_cfg(self.area.value)
        except Exception:       # noqa: BLE001  config without the section: factory values
            return normalize_route_audit_cfg(None)

    def _auto_read(self, ok):
        if not _alive(self):
            return
        if not ok:
            # NETMAP-LEER (R73): no answer - read again later, the switch stays off until the core's value is there
            if getattr(self, '_auto_again', None) is None:
                self._auto_again = AskAgain()
            after_again(self, self._auto_again, lambda: self.area.read(self._auto_read))
            return
        cfg = self._cfg()
        self.auto_var.set(cfg['report_auto'])
        self.days_var.set(cfg['report_days'])
        self.auto_btn.state(['!disabled'])

    def _only(self):
        return [self._chosen_id] if self.scope_var.get() == 'row' and self._chosen_id else None

    def _fill(self, mark=None):
        """ mark: the boxes to mark after the list is built again (default: the ones marked now), the list keeps
        its scroll place (PRIO 126: it jumped to the top after sending) """
        if mark is None:
            mark = [r['box'] for r in self._marked()]
        top = self.box_list.yview()[0] if self.box_list.size() else 0.0
        got = self._ask(self._only())
        value = got.get('value') if isinstance(got, dict) else None
        self._pending = value is None and isinstance(got, dict) and bool(got.get('pending'))
        self._reports = list(value or [])
        if self._pending and self._poll_id is None and self._polls < POLL_MAX:
            self._polls += 1
            self._poll_id = self.after(POLL_MS, self._again)
        self.box_list.delete(0, tk.END)
        for rep in self._reports:
            self.box_list.insert(tk.END, rep['box'])
        boxes = [rep['box'] for rep in self._reports]
        marked = [boxes.index(b) for b in mark if b in boxes]
        if not marked and self._reports:
            marked = [0]
        for index in marked:
            self.box_list.selection_set(index)
        if marked:
            self.box_list.activate(marked[0])
        self.box_list.yview_moveto(top)
        if marked:
            self.box_list.see(marked[0])
        self._show()

    def _again(self):
        self._poll_id = None
        self._fill()

    def _marked(self) -> list:
        return [self._reports[i] for i in self.box_list.curselection() if i < len(self._reports)]

    def _route_note(self, rep) -> str:
        """ 'via <partner>' / 'no route (reason)' / 'address unknown' (as sysop_report.route_note) """
        if rep.get('route_ok'):
            return self._tr('ra_rp_via').format(partner=rep.get('via') or '?')
        if rep.get('route_reason'):
            return self._tr('ra_rp_no_route').format(reason=rep['route_reason'])
        return self._tr('ra_rp_addr_unknown')

    def _chosen(self):
        """ the box the text shows: the one last clicked if it is marked, else the first marked """
        sel = [i for i in self.box_list.curselection() if i < len(self._reports)]
        if not sel:
            return None
        active = self.box_list.index(tk.ACTIVE)
        return self._reports[active if active in sel else sel[0]]

    def _show(self):
        rep = self._chosen()
        self.preview.configure(state=tk.NORMAL)
        self.preview.delete('1.0', tk.END)
        ready = not self._busy and not self._pending
        if rep is None:
            self.info.configure(text='')
            self.preview.insert('1.0', '…' if self._pending else self._tr('ra_rp_none'))
        else:
            last = rep.get('last')
            when = datetime.fromtimestamp(last).strftime('%Y-%m-%d %H:%M') if last else self._tr('ra_rp_never')
            self.info.configure(text=self._tr('ra_rp_to').format(to=rep['to'], lang=rep['lang'], n=rep['n'],
                                                                 last=when) + ' · ' + self._route_note(rep))
            self.preview.insert('1.0', f"{rep['subject']}\n\n{rep['text']}")
        self.preview.configure(state=tk.DISABLED)
        self.send_one_btn.configure(state=tk.NORMAL if ready and any(r.get('route_ok') for r in self._marked())
                                    else tk.DISABLED)
        self.send_all_btn.configure(state=tk.NORMAL if ready and any(r.get('route_ok') for r in self._reports)
                                    else tk.DISABLED)

    # ---------------------------------------------------------------- actions
    def save_auto(self) -> int:
        """ report_auto / report_days into the core's route_audit_cfg (cfg.set against the version read: the
        hidden suggestions and thresholds stay as the core has them; changed meanwhile -> refused, read again).
        The job id, 0 if nothing was sent (not read yet / no connection) """
        if not self.area.ready:
            self.auto_result = (False, self.area.error)
            return 0
        try:
            days = int(self.days_var.get())
        except (tk.TclError, ValueError):
            days = self._cfg()['report_days']
        cur = dict(self.area.value) if isinstance(self.area.value, dict) else {}
        cur.update(report_auto=bool(self.auto_var.get()), report_days=days)
        cfg = normalize_route_audit_cfg(cur)
        cur.update(report_auto=cfg['report_auto'], report_days=cfg['report_days'])
        self.days_var.set(cfg['report_days'])
        self.auto_btn.state(['disabled'])

        def done(ok, error):
            self.auto_result = (ok, error)
            if not _alive(self):
                return
            if not ok:
                if str(error or '').startswith(STALE):  # CoreCfgArea read the core's values again: shown, said
                    self.status.configure(text=stale_text(self._tr, error)[:200])
                    self._auto_read(self.area.ready)
                    return
                self.status.configure(text=str(error or '?')[:200])
                self.area.read(self._auto_read)     # the core's current values
                return
            self._auto_read(True)
        return self.area.save(cur, done)

    def send(self, all_: bool, confirm=None):
        """ after a confirmation (confirm(text) -> bool, default a message box) as the command
        routeaudit.report_send; the answer comes back in the Tk thread """
        reports = [r for r in (self._reports if all_ else self._marked()) if r is not None and r.get('route_ok')]
        if not reports or self._busy:
            return False
        text = self._tr('ra_rp_confirm').format(n=len(reports), to=', '.join(r['to'] for r in reports))
        ask = confirm or (lambda t: messagebox.askyesno(self._tr('ra_rp_title'), t, parent=self))
        if not ask(text):
            return False
        self._busy = True
        self._show()
        boxes = [r['box'] for r in reports]

        def done(ok, error=''):
            if not self.winfo_exists():
                return
            self._busy = False
            n = len(boxes)
            self.status.configure(text=self._tr('ra_rp_sent').format(ok=n if ok else 0, n=n) +
                                  ('' if ok else '  ' + str(error or '?')[:200]))
            self._fill(mark=self._after_sent(boxes) if ok else None)
        if not self._send(boxes, self._only(), done):
            done(False, 'not sent (no connection to the core)')
        return True

    def _after_sent(self, boxes) -> list:
        """ PRIO 126: the box after the last one sent (in the list as it is), else that one """
        order = [r['box'] for r in self._reports]
        last = max((order.index(b) for b in boxes if b in order), default=-1)
        if last < 0:
            return []
        return [order[min(last + 1, len(order) - 1)]]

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
