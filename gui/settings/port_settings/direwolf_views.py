"""
Port settings, "Direwolf-Port" view (DEV-Direwolf S4, draft for DEV-GUI review).

Left: program settings (path, conf, arguments, start/restart values) + hints from the conf.
Right: status, details, Start/Stop/Restart and the output of Dire Wolf.

Threads (DEV-Core review R2): nothing here is called from the process manager's threads.
The view polls snapshot()/get_log() every REFRESH_MS with after() in the Tk thread (both only
copy data under a short lock). Start/Stop/Restart may block (stop waits up to stop_timeout),
so they run in a daemon thread; the result shows up with the next refresh. While such a thread
runs, all three buttons stay disabled (no double click). The refresh loop logs any error and
keeps going (GUI>DIREWOLF-3); it ends only with stop() or when the frame is gone.
All decisions and texts come from direwolf_model.py (Tk-free).
"""
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.logger_config import logger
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
        self._last_detail = None
        self._busy = None               # thread of a running Start/Stop/Restart
        self.prog_frame = self._build_prog(left)
        self.prog_frame.grid(row=row_left, column=0, sticky='we', pady=(6, 0))
        self.status_frame = self._build_status(right)
        self.status_frame.grid(row=2, column=0, sticky='nsew', pady=(8, 0))
        self._show_hints()
        self._refresh()

    # ------------------------------------------------------------------ program settings
    def _var(self, frame, name, cls, value):
        var = cls(frame, value=value)
        var.trace_add('write', self._changed)       # typing, ticking and 'browse' alike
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
            var = self._var(frame, key, tk.StringVar, self._form.get(key, ''))
            entry = ttk.Entry(frame, textvariable=var, width=36)
            entry.grid(row=row, column=1, sticky='we', padx=(6, 4), pady=2)
            if key == 'conf':                       # typed by hand: hints on leaving the field / Enter
                self._conf_entry = entry
                entry.bind('<FocusOut>', self._show_hints)
                entry.bind('<Return>', self._show_hints)
            if browse is not None:
                ttk.Button(frame, text=self._get('dw_browse'), width=3, command=browse
                           ).grid(row=row, column=2, sticky='w', pady=2)
            row += 1
        checks = ttk.Frame(frame)
        checks.grid(row=row, column=0, columnspan=3, sticky='w', pady=(4, 2))
        for col, key in enumerate(('autostart', 'restart')):
            ttk.Checkbutton(checks, text=self._get(f'dw_{key}'),
                            variable=self._var(frame, key, tk.BooleanVar, bool(self._form.get(key)))
                            ).grid(row=0, column=col, sticky='w', padx=(0, 18))
        row += 1
        nums = ttk.Frame(frame)
        nums.grid(row=row, column=0, columnspan=3, sticky='w')
        for i, key in enumerate(NUMBER_ROWS):
            r, c = divmod(i, 2)
            ttk.Label(nums, text=self._get(f'dw_{key}') + ':').grid(row=r, column=c * 2, sticky='w', pady=2)
            entry = ttk.Entry(nums, textvariable=self._var(frame, key, tk.StringVar, self._form.get(key, '')),
                              width=14 if key == 'restart_backoff' else 6)
            entry.grid(row=r, column=c * 2 + 1, sticky='w', padx=(6, 16), pady=2)
        row += 1
        self._hint_frame = ttk.Frame(frame)
        self._hint_frame.grid(row=row, column=0, columnspan=3, sticky='we', pady=(4, 0))
        row += 1
        for key in ('dw_hint_save', 'dw_hint_manual', 'dw_hint_local'):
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

    def _changed(self, *_args):
        self._tab.set_need_reinit()

    def _show_hints(self, _event=None):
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
        # only for a Dire Wolf left over from an earlier PoPT run (PID file), local only (KOORDINATION)
        self._leftover_btn = ttk.Button(buttons, text=self._get('dw_btn_end_leftover'), command=self._end_leftover)
        self._leftover_shown = False
        ttk.Label(frame, text=self._get('dw_log') + ':').grid(row=3, column=0, sticky='w', pady=(6, 0))
        log_frame = ttk.Frame(frame)
        log_frame.grid(row=4, column=0, sticky='nsew')
        log_frame.columnconfigure(0, weight=1)
        fg, bg, cursor = text_colors(frame)
        self._log = tk.Text(log_frame, height=10, width=44, wrap='none', fg=fg, bg=bg, insertbackground=cursor,
                            state='disabled')
        scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self._log.yview)
        xscroll = ttk.Scrollbar(log_frame, orient='horizontal', command=self._log.xview)
        self._log.configure(yscrollcommand=scroll.set, xscrollcommand=xscroll.set)
        self._log.grid(row=0, column=0, sticky='nsew')
        scroll.grid(row=0, column=1, sticky='ns')
        xscroll.grid(row=1, column=0, sticky='we')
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
            self._refresh_once()
        except tk.TclError:
            self._alive = False             # widgets gone
        except Exception as ex:
            logger.error(f"Direwolf view: refresh: {ex!r}", exc_info=True)
        finally:
            self._schedule()

    def _schedule(self):
        if not self._alive:
            return
        try:
            if self.prog_frame.winfo_exists():
                self._after = self.prog_frame.after(REFRESH_MS, self._refresh)
                return
        except tk.TclError:
            pass
        self._alive = False

    def _refresh_once(self):
        snap, lines = self._snapshot()
        tag, key, args = dm.status_of(snap)
        show_state(self._state_label, tag, self._get(key).format(*args))
        rows = dm.detail_rows(snap)
        if rows != self._last_detail:
            self._last_detail = rows
            for child in self._detail.winfo_children():
                child.destroy()
            for row, (key, value) in enumerate(rows):
                ttk.Label(self._detail, text=self._get(key) + ':').grid(row=row, column=0, sticky='nw')
                ttk.Label(self._detail, text=value, wraplength=260, justify='left'
                          ).grid(row=row, column=1, sticky='w', padx=(6, 0))
        if self._busy is not None and not self._busy.is_alive():
            self._busy = None
        for key, enabled in dm.buttons_enabled(snap).items():
            enabled = enabled and self._busy is None
            self._buttons[key].configure(state='normal' if enabled else 'disabled')
        show = dm.leftover_pid(snap) is not None
        if show != self._leftover_shown:
            self._leftover_shown = show
            if show:
                self._leftover_btn.grid(row=0, column=3, padx=(0, 6))
            else:
                self._leftover_btn.grid_remove()
        if show:
            self._leftover_btn.configure(state='normal' if self._busy is None else 'disabled')
        if lines != self._last_log:
            self._last_log = lines
            at_end = self._log.yview()[1] >= 0.999
            self._log.configure(state='normal')
            self._log.delete('1.0', 'end')
            self._log.insert('end', '\n'.join(lines))
            self._log.configure(state='disabled')
            if at_end:
                self._log.see('end')

    def _action(self, key: str):
        mgr, name = self._manager(), self._name()
        if mgr is None or not name or self._busy is not None:
            return
        func = dict(start=mgr.start, stop=mgr.stop, restart=mgr.restart)[key]

        def run():
            try:
                func(name)
            except Exception as ex:
                logger.error(f"Direwolf view: {key} '{name}': {ex!r}", exc_info=True)
        for btn in self._buttons.values():
            btn.configure(state='disabled')     # until the next refresh after the thread ended
        self._busy = threading.Thread(target=run, name=f'ExtProc-GUI-{key}', daemon=True)
        self._busy.start()

    def _end_leftover(self):
        mgr, name = self._manager(), self._name()
        if mgr is None or not name or self._busy is not None:
            return
        pid = dm.leftover_pid(self._snapshot()[0])
        if pid is None:
            return
        if not messagebox.askyesno(self._get('dw_btn_end_leftover'), self._get('dw_ask_end_leftover').format(pid),
                                   parent=self.prog_frame):
            return

        def run():
            try:
                mgr.end_leftover(name)          # checks PID, start time and program name again
            except Exception as ex:
                logger.error(f"Direwolf view: end leftover '{name}': {ex!r}", exc_info=True)
        for btn in list(self._buttons.values()) + [self._leftover_btn]:
            btn.configure(state='disabled')
        self._busy = threading.Thread(target=run, name='ExtProc-GUI-end-leftover', daemon=True)
        self._busy.start()

    def stop(self):
        self._alive = False
        if self._after is not None:
            try:
                self.prog_frame.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
