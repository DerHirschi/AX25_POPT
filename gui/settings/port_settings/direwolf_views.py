"""
Port settings, "Direwolf-Port" view (DEV-Direwolf S4, draft for DEV-GUI review).

Left: program settings (path, conf, arguments, start/restart values) + hints from the conf.
Right: status, details, Start/Stop/Restart and the output of Dire Wolf.

Threads (DEV-Core review R2): nothing here is called from the process manager's threads.
The view polls snapshot()/get_log() every REFRESH_MS with after() in the Tk thread (both only
copy data under a short lock). Start/Stop/Restart may block (stop waits up to stop_timeout),
so they run in a daemon thread; the result shows up with the next refresh.
All decisions and texts come from direwolf_model.py (Tk-free).
"""
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from gui.settings.port_settings import direwolf_model as dm
from gui.settings.port_settings.common import show_state, text_colors

REFRESH_MS = 1000
LOG_LINES = 300

NUMBER_ROWS = ('ready_timeout', 'restart_backoff', 'restart_max', 'restart_window', 'stop_timeout')


class DirewolfView:
    def __init__(self, tab, left, right, row_left: int, form: dict):
        self._tab = tab
        self._get = tab._get
        self._form = form
        self._vars = {}
        self._alive = True
        self._after = None
        self._last_log = None
        self.prog_frame = self._build_prog(left)
        self.prog_frame.grid(row=row_left, column=0, sticky='we', pady=(6, 0))
        self.status_frame = self._build_status(right)
        self.status_frame.grid(row=2, column=0, sticky='nsew', pady=(8, 0))
        self._show_hints()
        self._refresh()

    # ------------------------------------------------------------------ program settings
    def _var(self, name, cls, value):
        var = cls(self.prog_frame if hasattr(self, 'prog_frame') else None, value=value)
        self._vars[name] = var
        return var

    def _build_prog(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('dw_grp_prog'), padding=(10, 4))
        self.prog_frame = frame
        frame.columnconfigure(1, weight=1)
        row = 0
        for key, browse in (('name', None), ('exe', self._browse_exe), ('conf', self._browse_conf),
                            ('extra_args', None)):
            ttk.Label(frame, text=self._get(f'dw_{key}') + ':').grid(row=row, column=0, sticky='w', pady=2)
            var = self._var(key, tk.StringVar, self._form.get(key, ''))
            entry = ttk.Entry(frame, textvariable=var, width=36)
            entry.grid(row=row, column=1, sticky='we', padx=(6, 4), pady=2)
            entry.bind('<KeyRelease>', self._changed)
            if browse is not None:
                ttk.Button(frame, text=self._get('dw_browse'), width=3, command=browse
                           ).grid(row=row, column=2, sticky='w', pady=2)
            row += 1
        checks = ttk.Frame(frame)
        checks.grid(row=row, column=0, columnspan=3, sticky='w', pady=(4, 2))
        for col, key in enumerate(('autostart', 'restart')):
            ttk.Checkbutton(checks, text=self._get(f'dw_{key}'),
                            variable=self._var(key, tk.BooleanVar, bool(self._form.get(key))),
                            command=self._changed).grid(row=0, column=col, sticky='w', padx=(0, 18))
        row += 1
        nums = ttk.Frame(frame)
        nums.grid(row=row, column=0, columnspan=3, sticky='w')
        for i, key in enumerate(NUMBER_ROWS):
            r, c = divmod(i, 2)
            ttk.Label(nums, text=self._get(f'dw_{key}') + ':').grid(row=r, column=c * 2, sticky='w', pady=2)
            entry = ttk.Entry(nums, textvariable=self._var(key, tk.StringVar, self._form.get(key, '')),
                              width=14 if key == 'restart_backoff' else 6)
            entry.grid(row=r, column=c * 2 + 1, sticky='w', padx=(6, 16), pady=2)
            entry.bind('<KeyRelease>', self._changed)
        row += 1
        self._hint_frame = ttk.Frame(frame)
        self._hint_frame.grid(row=row, column=0, columnspan=3, sticky='we', pady=(4, 0))
        row += 1
        for key in ('dw_hint_save', 'dw_hint_local'):
            ttk.Label(frame, text=self._get(key), wraplength=460, justify='left'
                      ).grid(row=row, column=0, columnspan=3, sticky='w', pady=(2, 0))
            row += 1
        return frame

    def _browse_exe(self):
        self._browse('exe', [('direwolf', 'direwolf*'), ('*', '*')])

    def _browse_conf(self):
        self._browse('conf', [('conf', '*.conf'), ('*', '*')])
        self._show_hints()

    def _browse(self, key, filetypes):
        try:
            path = filedialog.askopenfilename(parent=self.prog_frame, filetypes=filetypes)
        except tk.TclError:
            return
        if path:
            self._vars[key].set(path)
            self._changed()

    def _changed(self, _event=None):
        self._tab.set_need_reinit()

    def _show_hints(self):
        for child in self._hint_frame.winfo_children():
            child.destroy()
        form = {'conf': self._vars['conf'].get()}
        for row, (tag, key, args) in enumerate(dm.conf_hints(form)):
            label = ttk.Label(self._hint_frame, wraplength=460, justify='left')
            label.grid(row=row, column=0, sticky='w')
            show_state(label, tag, self._get(key).format(*args))

    def sync(self, form: dict):
        """ widgets -> form['direwolf'] (called from PortSetTab._sync_form) """
        for key, var in self._vars.items():
            form[key] = var.get()

    # ------------------------------------------------------------------ status + log
    def _build_status(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('dw_grp_status'), padding=(10, 4))
        frame.columnconfigure(0, weight=1)
        self._state_label = ttk.Label(frame, wraplength=320, justify='left')
        self._state_label.grid(row=0, column=0, sticky='w')
        self._detail = ttk.Frame(frame)
        self._detail.grid(row=1, column=0, sticky='w', pady=(4, 4))
        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, sticky='w')
        self._buttons = {}
        for col, key in enumerate(('start', 'stop', 'restart')):
            btn = ttk.Button(buttons, text=self._get(f'dw_btn_{key}'), command=lambda k=key: self._action(k))
            btn.grid(row=0, column=col, padx=(0, 6))
            self._buttons[key] = btn
        ttk.Label(frame, text=self._get('dw_log') + ':').grid(row=3, column=0, sticky='w', pady=(6, 0))
        log_frame = ttk.Frame(frame)
        log_frame.grid(row=4, column=0, sticky='nsew')
        log_frame.columnconfigure(0, weight=1)
        fg, bg, cursor = text_colors(frame)
        self._log = tk.Text(log_frame, height=10, width=44, wrap='none', fg=fg, bg=bg, insertbackground=cursor,
                            state='disabled')
        scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self._log.yview)
        self._log.configure(yscrollcommand=scroll.set)
        self._log.grid(row=0, column=0, sticky='nsew')
        scroll.grid(row=0, column=1, sticky='ns')
        return frame

    def _manager(self):
        get = getattr(self._tab._popt_handler, 'get_ext_process', None)
        return get() if callable(get) else None

    def _name(self) -> str:
        return self._tab.port_setting.get('parm_ext_instance', '') or ''

    def _snapshot(self):
        mgr, name = self._manager(), self._name()
        inst = mgr.get_instance(name) if (mgr is not None and name) else None
        return (inst.snapshot(), inst.get_log(LOG_LINES)) if inst is not None else (None, [])

    def _refresh(self):
        if not self._alive:
            return
        try:
            snap, lines = self._snapshot()
            tag, key, args = dm.status_of(snap)
            show_state(self._state_label, tag, self._get(key).format(*args))
            for child in self._detail.winfo_children():
                child.destroy()
            for row, (key, value) in enumerate(dm.detail_rows(snap)):
                ttk.Label(self._detail, text=self._get(key) + ':').grid(row=row, column=0, sticky='nw')
                ttk.Label(self._detail, text=value, wraplength=260, justify='left'
                          ).grid(row=row, column=1, sticky='w', padx=(6, 0))
            for key, enabled in dm.buttons_enabled(snap).items():
                self._buttons[key].configure(state='normal' if enabled else 'disabled')
            if lines != self._last_log:
                self._last_log = lines
                at_end = self._log.yview()[1] >= 0.999
                self._log.configure(state='normal')
                self._log.delete('1.0', 'end')
                self._log.insert('end', '\n'.join(lines))
                self._log.configure(state='disabled')
                if at_end:
                    self._log.see('end')
            self._after = self.prog_frame.after(REFRESH_MS, self._refresh)
        except tk.TclError:
            self._alive = False

    def _action(self, key: str):
        mgr, name = self._manager(), self._name()
        if mgr is None or not name:
            return
        func = dict(start=mgr.start, stop=mgr.stop, restart=mgr.restart)[key]
        threading.Thread(target=func, args=(name,), name=f'ExtProc-GUI-{key}', daemon=True).start()

    def stop(self):
        self._alive = False
        if self._after is not None:
            try:
                self.prog_frame.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
