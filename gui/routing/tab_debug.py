"""Tab 'Debug' (Diagnostics): routing debug log switches and the debug bundle
(core/routing/debug_log.py, core/routing/debug_bundle.py).

Settings are saved by RoutingAdmin.debug_set() and the bundle is written in the window's
runner thread; the Tk thread only reads LOG.status() (plain values)."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.routing.debug_log import LOG, CATEGORIES, ENV_DEBUG
from fnc.str_fnc import get_strTab


class DebugTab(ttk.Frame):
    parts = ()

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        st = LOG.status()

        log_box = ttk.LabelFrame(self, text=s('rt_dbg_log'))
        log_box.pack(fill=tk.X, padx=6, pady=6)
        self._file_var = tk.StringVar(self, value='')
        ttk.Label(log_box, textvariable=self._file_var).pack(anchor='w', padx=6, pady=(4, 2))
        ttk.Label(log_box, text=s('rt_dbg_categories')).pack(anchor='w', padx=6)
        cats = ttk.Frame(log_box)
        cats.pack(fill=tk.X, padx=6)
        self._cat_vars = {}
        for i, cat in enumerate(CATEGORIES):
            var = tk.BooleanVar(self, value=cat in st['categories'])
            self._cat_vars[cat] = var
            ttk.Checkbutton(cats, text=cat, variable=var).grid(row=i // 6, column=i % 6, sticky='w', padx=(0, 14))
        row = ttk.Frame(log_box)
        row.pack(fill=tk.X, padx=6, pady=4)
        self._frames = tk.BooleanVar(self, value=st['frames'])
        ttk.Checkbutton(row, text=s('rt_dbg_frames'), variable=self._frames).pack(side=tk.LEFT)
        ttk.Label(row, text=s('rt_dbg_frame_calls')).pack(side=tk.LEFT, padx=(12, 2))
        self._calls = tk.StringVar(self, value=' '.join(st['frame_calls']))
        ttk.Entry(row, textvariable=self._calls, width=30).pack(side=tk.LEFT)
        row2 = ttk.Frame(log_box)
        row2.pack(fill=tk.X, padx=6, pady=(0, 6))
        self._anon = tk.BooleanVar(self, value=st['anonymize'])
        ttk.Checkbutton(row2, text=s('rt_dbg_anonymize'), variable=self._anon).pack(side=tk.LEFT)
        ttk.Button(row2, text=s('rt_dbg_apply'), command=self._apply).pack(side=tk.RIGHT)

        bundle_box = ttk.LabelFrame(self, text=s('rt_dbg_bundle'))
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
        ttk.Label(bundle_box, text=s('rt_dbg_bundle_hint'), wraplength=900, justify=tk.LEFT).pack(
            anchor='w', padx=6, pady=(0, 6))
        ttk.Label(self, text=s('rt_dbg_env_hint').format(env=ENV_DEBUG), wraplength=900,
                  justify=tk.LEFT).pack(anchor='w', padx=12, pady=4)
        self._show_status()

    def _show_status(self):
        st = LOG.status()
        env = f"  env {ENV_DEBUG}: {' '.join(st['env'])}" if st['env'] else ''
        self._file_var.set(f"{st['file'] or self._getTabStr('rt_dbg_inactive')}  "
                           f"({st['log_mb']} MB x {st['log_files']}){env}")
        self._bundle_var.set(st['last_bundle'])

    def _apply(self):
        admin = self._win.admin()
        if admin is None:
            return
        cats = sorted(c for c, var in self._cat_vars.items() if var.get())
        calls = [c for c in self._calls.get().upper().replace(',', ' ').split() if c]
        self._win.submit(admin.debug_set, categories=cats, frames=self._frames.get(), frame_calls=calls,
                         anonymize=self._anon.get(), done_text=self._getTabStr('rt_dbg_applied'),
                         on_done=lambda _r, _e: self._show_status())

    def _bundle(self):
        engine = self._win.engine
        if engine is None:
            return
        from core.routing.debug_bundle import create_bundle
        self._bundle_btn.state(['disabled'])

        def done(path, error):
            self._bundle_btn.state(['!disabled'])
            if error is None:
                self._bundle_var.set(path)
                self._win.set_status(f"{self._getTabStr('rt_dbg_bundle_done')}: {path}", 'up')
        self._win.submit(create_bundle, engine, note=f'GUI: {self._note.get().strip()}'[:100],
                         anonymize=self._anon.get(), on_done=done)

    def update_snapshot(self, snap):
        self._show_status()
