"""
PRIO 184 (rest e, sketch DEV-GUI/SKIZZE_P184_REST.md part e): the window 'Plot export' - the scheduler tasks that
draw a plot (port statistics, MH routes, BBS forward paths) as PNG/SVG into data/plots/<name>/ by their plan, also
headless (core/plot_export.py). Config area plot_export_cfg over the mirror (cfg_tx: cfg.set, a remote admin too);
the plan with the scheduler's dialog; 'Export now' is the planner's sched.trigger of a saved task.
"""
import copy
import tkinter as tk
from tkinter import ttk

from cfg.plot_export_cfg import FMTS, KEEP_RANGE, KINDS, PERIODS, PORT_RANGE
from gui.guiMain.ui_access import core_call_then, mirror_of
from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.plot_export import model
from gui.settings.cfg_write import cfg_tx


class PlotExportWindow(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, size=(820, 430), manager_attr='plot_export_win')
        self.title(self._getTabStr('pe_win_title'))
        self.schedule_config = {}           # PoPT_Set_Scheduler reads and writes these two
        self.schedule_win = None
        self._tasks = model.tasks_of(self._read_cfg())
        self._saved = copy.deepcopy(self._tasks)
        self._index = -1
        self._loading = False
        self._alive = True
        self._build()
        self._fill_list(0 if self._tasks else -1)

    def _read_cfg(self) -> dict:
        mirror = mirror_of(self._root_win)
        getter = getattr(mirror, 'get_plot_export_cfg', None)
        return getter() if callable(getter) else {}

    # ================================================================ layout
    def _build(self):
        s = self._getTabStr
        root = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        body = ttk.Frame(root)
        body.pack(fill=tk.BOTH, expand=True)
        # the form first, on the right: the packer gives the list the rest (Mac fit, clam fr +10 %: the form was cut
        # by 7 px when the list came first)
        form = ttk.LabelFrame(body, text=s('pe_task'))
        form.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))
        self._vars = {
            'name': tk.StringVar(self), 'kind': tk.StringVar(self), 'period': tk.StringVar(self),
            'port_id': tk.StringVar(self), 'fmt': tk.StringVar(self), 'keep': tk.StringVar(self),
            'on': tk.BooleanVar(self, value=True)}
        self._kind_texts = [s(model.KIND_KEYS[k]) for k in KINDS]
        self._period_texts = [s(model.PERIOD_KEYS[p]) for p in PERIODS]
        self._widgets = []
        rows = (
            ('pe_c_name', ttk.Entry(form, textvariable=self._vars['name'], width=16)),
            ('pe_c_kind', ttk.Combobox(form, textvariable=self._vars['kind'], state='readonly',
                                       values=self._kind_texts, width=max(len(t) for t in self._kind_texts) + 1)),
            ('pe_c_period', ttk.Combobox(form, textvariable=self._vars['period'], state='readonly',
                                         values=self._period_texts, width=max(len(t) for t in self._period_texts) + 1)),
            ('pe_port', ttk.Spinbox(form, textvariable=self._vars['port_id'], from_=PORT_RANGE[0],
                                    to=PORT_RANGE[1], width=4)),
            ('pe_c_fmt', ttk.Combobox(form, textvariable=self._vars['fmt'], state='readonly',
                                      values=[model.FMT_TEXTS[f] for f in FMTS], width=5)),
            ('pe_c_keep', ttk.Spinbox(form, textvariable=self._vars['keep'], from_=KEEP_RANGE[0],
                                      to=KEEP_RANGE[1], width=4)),
        )
        for r, (key, widget) in enumerate(rows):
            ttk.Label(form, text=s(key)).grid(row=r, column=0, sticky='w', padx=(4, 4), pady=2)
            widget.grid(row=r, column=1, sticky='w', padx=(0, 4), pady=2)
            self._widgets.append(widget)
            for event in ('<KeyRelease>', '<<ComboboxSelected>>', '<<Increment>>', '<<Decrement>>'):
                widget.bind(event, lambda _e: self.after_idle(self._form_changed), add='+')
        Tooltip(rows[3][1], s('pe_port_tip'))
        Tooltip(rows[5][1], s('pe_keep_tip'))
        on = ttk.Checkbutton(form, text=s('pe_c_on'), variable=self._vars['on'], command=self._form_changed)
        on.grid(row=len(rows), column=0, columnspan=2, sticky='w', padx=4, pady=2)
        self._widgets.append(on)
        self._sched_btn = ttk.Button(form, text=s('pe_schedule'), command=self._open_schedule)
        self._sched_btn.grid(row=len(rows) + 1, column=0, columnspan=2, sticky='w', padx=4, pady=(4, 2))
        self._widgets.append(self._sched_btn)
        self._folder = ttk.Label(form, text='', foreground='#707070')
        self._folder.grid(row=len(rows) + 2, column=0, columnspan=2, sticky='w', padx=4, pady=(2, 4))

        left = ttk.Frame(body)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._tree = ttk.Treeview(left, columns=model.COLUMNS, show='headings', selectmode='browse', height=10)
        widths = {'name': 100, 'kind': 110, 'period': 70, 'fmt': 50, 'keep': 50, 'on': 40}   # name, kind grow
        for col in model.COLUMNS:
            self._tree.heading(col, text=s(f'pe_c_{col}'))
            self._tree.column(col, width=widths[col], minwidth=30, stretch=col in ('name', 'kind'), anchor=tk.W)
        self._tree.pack(fill=tk.BOTH, expand=True)
        self._tree.bind('<<TreeviewSelect>>', lambda _e: self._on_select())
        btns = ttk.Frame(left)
        btns.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(btns, text=s('pe_new'), command=self._new).pack(side=tk.LEFT)
        self._del_btn = ttk.Button(btns, text=s('pe_delete'), command=self._delete)
        self._del_btn.pack(side=tk.LEFT, padx=(4, 0))


        foot = ttk.Frame(root)
        foot.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(foot, text=s('close'), command=self.destroy_win).pack(side=tk.RIGHT)
        self._save_btn = ttk.Button(foot, text=s('save'), command=self._save)
        self._save_btn.pack(side=tk.RIGHT, padx=(0, 4))
        self._now_btn = ttk.Button(foot, text=s('pe_now'), command=self._export_now)
        self._now_btn.pack(side=tk.RIGHT, padx=(0, 4))
        Tooltip(self._now_btn, s('pe_now_tip'))
        self._status = ttk.Label(foot, text='', anchor=tk.W)
        self._status.pack(side=tk.LEFT, fill=tk.X, expand=True)

    # ================================================================ list and form
    def _fill_list(self, select: int):
        self._tree.delete(*self._tree.get_children())
        for i, task in enumerate(self._tasks):
            self._tree.insert('', tk.END, iid=str(i), values=model.row(task, self._getTabStr))
        if 0 <= select < len(self._tasks):
            self._tree.selection_set(str(select))
            self._tree.see(str(select))
        self._index = select if 0 <= select < len(self._tasks) else -1
        self._load_form()

    def _on_select(self):
        sel = self._tree.selection()
        index = int(sel[0]) if sel else -1
        if index != self._index:
            self._index = index
            self._load_form()

    def _load_form(self):
        task = self._tasks[self._index] if self._index >= 0 else None
        self._loading = True
        try:
            state = 'normal' if task else 'disabled'
            for widget in self._widgets:
                widget.configure(state='readonly' if task and isinstance(widget, ttk.Combobox) else state)
            self._del_btn.configure(state=state)
            if task is None:
                for name, var in self._vars.items():
                    var.set(True if name == 'on' else '')
                self._folder.configure(text='')
                return
            self._vars['name'].set(task['name'])
            self._vars['kind'].set(self._kind_texts[KINDS.index(task['kind'])])
            self._vars['period'].set(self._period_texts[list(PERIODS).index(task['period'])])
            self._vars['port_id'].set(str(task['port_id']))
            self._vars['fmt'].set(model.FMT_TEXTS[task['fmt']])
            self._vars['keep'].set(str(task['keep']))
            self._vars['on'].set(bool(task['on']))
            self._folder.configure(text=model.FOLDER.format(task['name']))
        finally:
            self._loading = False
            self._check()

    def _form_changed(self):
        if self._loading or self._index < 0 or not self._alive:
            return
        task = self._tasks[self._index]
        kind, period = self._vars['kind'].get(), self._vars['period'].get()
        task['name'] = self._vars['name'].get().strip()
        if kind in self._kind_texts:
            task['kind'] = KINDS[self._kind_texts.index(kind)]
        if period in self._period_texts:
            task['period'] = list(PERIODS)[self._period_texts.index(period)]
        task['port_id'] = self._vars['port_id'].get()
        fmt = self._vars['fmt'].get().lower()
        task['fmt'] = fmt if fmt in FMTS else task['fmt']
        task['keep'] = self._vars['keep'].get()
        task['on'] = bool(self._vars['on'].get())
        self._tree.item(str(self._index), values=model.row(dict(task, keep=task['keep']), self._getTabStr))
        self._folder.configure(text=model.FOLDER.format(task['name']))
        self._check()

    def _new(self):
        index = model.add_task(self._tasks)
        if index < 0:
            self._status.configure(text=self._getTabStr('pe_full'))
            return
        self._fill_list(index)

    def _delete(self):
        if self._index < 0:
            return
        del self._tasks[self._index]
        self._fill_list(min(self._index, len(self._tasks) - 1))

    def _check(self) -> bool:
        errors = model.validate(self._tasks)
        if errors:
            index, key, args = errors[0]
            self._status.configure(text=f"{self._tasks[index].get('name', '')}: {self._getTabStr(key).format(*args)}",
                                   foreground='#c03030')
        else:
            changed = self._tasks != self._saved
            self._status.configure(text=self._getTabStr('pe_unsaved') if changed else '', foreground='')
        self._save_btn.configure(state='disabled' if errors else 'normal')
        saved_names = {t['name'] for t in self._saved}
        task = self._tasks[self._index] if self._index >= 0 else None
        now_ok = bool(task) and task in self._saved and task['name'] in saved_names and task.get('on')
        self._now_btn.configure(state='normal' if now_ok else 'disabled')
        return not errors

    # ================================================================ plan
    def _open_schedule(self):
        if self._index < 0 or self.schedule_win is not None:
            return
        from gui.planner.schedule_dialog import PoPT_Set_Scheduler
        self.schedule_config = dict(self._tasks[self._index]['scheduler_cfg'])
        PoPT_Set_Scheduler(self)

    def scheduler_config_save_task(self):
        """ PoPT_Set_Scheduler: OK """
        if 0 <= self._index < len(self._tasks) and self.schedule_config:
            self._tasks[self._index]['scheduler_cfg'] = dict(self.schedule_config)
            self._check()

    # ================================================================ save / now
    def _save(self):
        if not self._check():
            return
        cfg = model.to_cfg(self._tasks)
        with cfg_tx(self) as tx:
            tx.set_plot_export_cfg(cfg)
            tx.on_done(self._saved_done)
        self._tasks = copy.deepcopy(cfg['tasks'])
        self._saved = copy.deepcopy(self._tasks)
        self._fill_list(self._index)

    def _saved_done(self, failed):
        if not self._alive:
            return
        text = self._getTabStr('pe_save_failed') if failed else self._getTabStr('pe_saved')
        self._status.configure(text=text, foreground='#c03030' if failed else '')

    def _export_now(self):
        if self._index < 0:
            return
        task = self._tasks[self._index]

        def done(ok, error):
            if self._alive:
                self._status.configure(text=self._getTabStr('pe_now_sent') if ok else f'{error}',
                                       foreground='' if ok else '#c03030')
        if not core_call_then(self._root_win, 'sched.trigger', done, eid=model.eid_of(task)):
            self._status.configure(text=self._getTabStr('pe_now_refused'), foreground='#c03030')

    def destroy_win(self):
        self._alive = False
        win = self.schedule_win
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass                # already gone
        super().destroy_win()
