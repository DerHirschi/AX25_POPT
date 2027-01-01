"""Tab 'Debug' (Diagnostics): routing debug log switches and the debug bundle
(core/routing/debug_log.py, core/routing/debug_bundle.py).

Over the S2 facade (NETROM-121): the state comes from the query routing.debug_status, settings go to
routing.debug_set, the bundle to routing.debug_bundle and a sysop mark (like CLI ROUTING DEBUG MARK) to
routing.debug_mark. File size, file count and the status block interval come with their ranges from
DEBUG_LIMITS."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.debug_const import CATEGORIES, ENV_DEBUG, DEBUG_LIMITS
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.common import Tooltip, param_tip
from gui.routing.param_tips import debug_key
from gui.security.widgets import ScrollFrame
from gui.gui_classes.guiCL_wrap import follow_wrap


class DebugTab(ttk.Frame):
    parts = ()

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        # R80 (PRP-100): built with the defaults but "not read" until the core's state came - Apply locked, so no
        # default is ever sent as the state; filled once the answer is there (asked without waiting, again after a
        # refusal / failure / timeout by the window cache's rules)
        self._filled_from = None        # the answer object the fields show
        self._stale = None              # after an own Apply: refill only from an answer newer than this one
        st = dict(window.DEBUG_STATUS_EMPTY) if hasattr(window, 'DEBUG_STATUS_EMPTY') else self._win.debug_status()
        scroll = ScrollFrame(self)                  # small windows (780x460): scroll instead of cutting off
        scroll.pack(fill=tk.BOTH, expand=True)
        self._body = body = scroll.inner

        log_box = ttk.LabelFrame(body, text=s('rt_dbg_log'))
        log_box.pack(fill=tk.X, padx=6, pady=6)
        self._file_var = tk.StringVar(self, value='')
        ttk.Label(log_box, textvariable=self._file_var).pack(anchor='w', padx=6, pady=(4, 2))
        cat_label = ttk.Label(log_box, text=s('rt_dbg_categories'))
        cat_label.pack(anchor='w', padx=6)
        param_tip(debug_key('categories'), cat_label)
        cats = ttk.Frame(log_box)
        cats.pack(fill=tk.X, padx=6)
        self._cat_vars = {}
        for i, cat in enumerate(CATEGORIES):
            var = tk.BooleanVar(self, value=cat in st['categories'])
            self._cat_vars[cat] = var
            ttk.Checkbutton(cats, text=cat, variable=var).grid(row=i // 8, column=i % 8, sticky='w', padx=(0, 14))
        row = ttk.Frame(log_box)
        row.pack(fill=tk.X, padx=6, pady=4)
        self._frames = tk.BooleanVar(self, value=st['frames'])
        frames = ttk.Checkbutton(row, text=s('rt_dbg_frames'), variable=self._frames)
        frames.pack(side=tk.LEFT)
        calls_label = ttk.Label(row, text=s('rt_dbg_frame_calls'))
        calls_label.pack(side=tk.LEFT, padx=(12, 2))
        self._calls = tk.StringVar(self, value=' '.join(st['frame_calls']))
        calls = ttk.Entry(row, textvariable=self._calls, width=30)
        calls.pack(side=tk.LEFT)
        param_tip(debug_key('frames'), frames)
        param_tip(debug_key('frame_calls'), calls_label, calls)
        self._build_limits(log_box)
        row2 = ttk.Frame(log_box)
        row2.pack(fill=tk.X, padx=6, pady=(0, 6))
        self._anon = tk.BooleanVar(self, value=st['anonymize'])
        anon = ttk.Checkbutton(row2, text=s('rt_dbg_anonymize'), variable=self._anon)
        anon.pack(side=tk.LEFT)
        param_tip(debug_key('anonymize'), anon)
        self._apply_btn = ttk.Button(row2, text=s('rt_dbg_apply'), command=self._apply)
        self._apply_btn.pack(side=tk.RIGHT)

        self._build_mark()

        bundle_box = ttk.LabelFrame(body, text=s('rt_dbg_bundle'))
        bundle_box.pack(fill=tk.X, padx=6, pady=6)
        row3 = ttk.Frame(bundle_box)
        row3.pack(fill=tk.X, padx=6, pady=4)
        ttk.Label(row3, text=s('rt_dbg_note')).pack(side=tk.LEFT)
        self._note = tk.StringVar(self, value='')
        ttk.Entry(row3, textvariable=self._note, width=50).pack(side=tk.LEFT, padx=4, fill=tk.X, expand=True)
        self._bundle_btn = ttk.Button(row3, text=s('rt_dbg_make_bundle'), command=self._bundle)
        self._bundle_btn.pack(side=tk.LEFT, padx=4)
        self._bundle_var = tk.StringVar(self, value='')
        ttk.Entry(bundle_box, textvariable=self._bundle_var, state='readonly').pack(fill=tk.X, padx=6, pady=(0, 4))
        hint = ttk.Label(bundle_box, text=s('rt_dbg_bundle_hint'), wraplength=600, justify=tk.LEFT)
        hint.pack(anchor='w', fill=tk.X, padx=6, pady=(0, 6))
        env_hint = ttk.Label(body, text=s('rt_dbg_env_hint').format(env=ENV_DEBUG), wraplength=600,
                             justify=tk.LEFT)
        env_hint.pack(anchor='w', fill=tk.X, padx=12, pady=4)
        for label in (hint, env_hint):          # wrap at the visible width
            follow_wrap(label, (label,), lambda w: max(300, w - 8), add=None)
        self._poll()

    POLL_MS = 500

    def _read(self):
        """ the core's debug state or None while not read (a stand-in window without debug_status_read: the old way)
        """
        read = getattr(self._win, 'debug_status_read', None)
        if not callable(read):
            return self._win.debug_status()
        return read()

    def _poll(self):
        """ fill the fields once the state came (and after an own Apply once a newer one came); until then
        "not read" and Apply locked; looks again every POLL_MS while it waits """
        st = self._read()
        waiting = st is None or st is self._stale
        if not waiting and st is not self._filled_from and (self._filled_from is None or self._stale is not None):
            self._fill(dict(getattr(self._win, 'DEBUG_STATUS_EMPTY', {}), **st))
            self._filled_from, self._stale = st, None
        try:
            self._apply_btn.state(['disabled'] if self._filled_from is None or self._stale is not None
                                  else ['!disabled'])
            self._show_status()
            if self._filled_from is None or self._stale is not None:
                self.after(self.POLL_MS, self._poll)
        except tk.TclError:
            return                  # the window is gone meanwhile

    def _fill(self, st):
        for cat, var in self._cat_vars.items():
            var.set(cat in st['categories'])
        self._frames.set(bool(st['frames']))
        self._calls.set(' '.join(st['frame_calls']))
        self._anon.set(bool(st['anonymize']))
        for key, var in self._lim.items():
            var.set(str(st.get(key, DEBUG_LIMITS[key][0])))

    def _build_limits(self, log_box):
        """File size and file count in one row, below: status block interval and the disk maximum
        (under the file count)."""
        s = self._getTabStr
        st = dict(getattr(self._win, 'DEBUG_STATUS_EMPTY', {})) or self._win.debug_status()  # R80: filled later
        lim = ttk.Frame(log_box)
        lim.pack(fill=tk.X, padx=6, pady=(0, 4))
        self._lim = {}
        self._disk_var = tk.StringVar(self, value='')
        place = dict(log_mb=(0, 0), log_files=(0, 3), status_min=(1, 0))
        for key, (default, low, high) in DEBUG_LIMITS.items():
            row, col = place.get(key, (len(place), 0))
            label = ttk.Label(lim, text=s(f'rt_dbg_{key}'))
            label.grid(row=row, column=col, sticky='w', padx=(24 if col else 0, 0))
            var = tk.StringVar(self, value=str(st.get(key, default)))
            spin = ttk.Spinbox(lim, from_=low, to=high, textvariable=var, width=6)
            spin.grid(row=row, column=col + 1, sticky='w', padx=(6, 0), pady=1)
            param_tip(debug_key(key), label, spin)
            ttk.Label(lim, text=f'{low}…{high}').grid(row=row, column=col + 2, sticky='w', padx=(4, 0))
            self._lim[key] = var
        ttk.Label(lim, textvariable=self._disk_var).grid(row=1, column=3, columnspan=3, sticky='w', padx=(24, 0))
        for key in ('log_mb', 'log_files'):
            trace_owned(self, self._lim[key], 'write', lambda *_a: self._show_disk())
        self._show_disk()

    def _build_mark(self):
        s = self._getTabStr
        mark_box = ttk.LabelFrame(self._body, text=s('rt_dbg_mark'))
        mark_box.pack(fill=tk.X, padx=6, pady=6)
        row = ttk.Frame(mark_box)
        row.pack(fill=tk.X, padx=6, pady=4)
        self._mark_var = tk.StringVar(self, value='')
        entry = ttk.Entry(row, textvariable=self._mark_var, width=60)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        entry.bind('<Return>', lambda _e: self._mark())
        button = ttk.Button(row, text=s('rt_dbg_mark_set'), command=self._mark)
        button.pack(side=tk.LEFT, padx=4)
        for widget in (entry, button):
            Tooltip(widget, s('rt_dbg_mark_tip'))
        self._last_mark = ''
        self._mark_info = tk.StringVar(self, value='')     # last written mark, or why none is written
        ttk.Label(mark_box, textvariable=self._mark_info).pack(anchor='w', padx=6, pady=(0, 4))

    def _limit_value(self, key):
        """Spinbox value clamped to DEBUG_LIMITS; None for input that is no number."""
        _default, low, high = DEBUG_LIMITS[key]
        try:
            value = int(str(self._lim[key].get()).strip())
        except (ValueError, tk.TclError):
            return None
        return max(low, min(high, value))

    def _show_disk(self):
        mb, files = self._limit_value('log_mb'), self._limit_value('log_files')
        self._disk_var.set(self._getTabStr('rt_dbg_disk_max').format(mb=mb * files)
                           if mb is not None and files is not None else '')

    def _load_limits(self):
        """ after routing.debug_set: its new state (PRIO 98, R68), asked without waiting (R80) - the fields are
        filled again from the next answer, Apply locked until then """
        renew = getattr(self._win, 'debug_status_renew', None)
        if not callable(renew):
            st = self._win.debug_status(fresh=True)
            for key, var in self._lim.items():
                var.set(str(st.get(key, DEBUG_LIMITS[key][0])))
            return
        self._stale = self._filled_from
        renew()
        self._poll()

    def _show_status(self):
        s = self._getTabStr
        raw = self._read()
        if raw is None:
            self._file_var.set(s('rt_dbg_not_read'))
            self._mark_info.set(s('rt_dbg_mark_inactive'))
            return
        st = dict(getattr(self._win, 'DEBUG_STATUS_EMPTY', {}), **raw)
        env = f"  env {ENV_DEBUG}: {' '.join(st['env'])}" if st['env'] else ''
        block = s('rt_dbg_status_every').format(n=st['status_min']) if st['status_min'] else s('rt_dbg_status_off')
        self._file_var.set(f"{st['file'] or s('rt_dbg_inactive')}  "
                           f"({st['log_mb']} MB x {st['log_files']}, {block}){env}")
        self._mark_info.set(self._last_mark if st['file'] else s('rt_dbg_mark_inactive'))
        self._bundle_var.set(st['last_bundle'])

    def _apply(self):
        if not self._win.has_routing() or self._filled_from is None:
            return                      # R80: never the defaults as the state (not read yet)
        cats = sorted(c for c, var in self._cat_vars.items() if var.get())
        calls = [c for c in self._calls.get().upper().replace(',', ' ').split() if c]
        limits = {}
        for key in self._lim:
            value = self._limit_value(key)
            if value is not None:               # no number: keep the stored value
                limits[key] = value

        def done(_result, _error):
            self._load_limits()
        self._win.command('routing.debug_set', done_text=self._getTabStr('rt_dbg_applied'), on_done=done,
                          values=dict(limits, categories=cats, frames=bool(self._frames.get()), frame_calls=calls,
                                      anonymize=bool(self._anon.get())))

    def _mark_by(self) -> str:
        snap = getattr(self._win, 'snap', None)
        status = snap.get('status') if isinstance(snap, dict) else None
        call = status.get('node_call', '') if isinstance(status, dict) else ''
        return call or 'GUI'

    def _mark(self):
        text = self._mark_var.get().strip()
        if not text:
            return

        def done(line, error):
            if error is None:
                if self._mark_var.get().strip() == text:
                    self._mark_var.set('')
                self._last_mark = line or ''
                self._show_status()
        self._win.command('routing.debug_mark', on_done=done, text=text, by=self._mark_by())

    def _bundle(self):
        if not self._win.has_routing():
            return
        self._bundle_btn.state(['disabled'])

        def done(path, error):
            self._bundle_btn.state(['!disabled'])
            if error is None:
                self._bundle_var.set(path)
                self._win.set_status(f"{self._getTabStr('rt_dbg_bundle_done')}: {path}", 'up')
        self._win.command('routing.debug_bundle', on_done=done, note=f'GUI: {self._note.get().strip()}'[:100],
                          anonymize=bool(self._anon.get()))

    def update_snapshot(self, snap):
        self._show_status()
