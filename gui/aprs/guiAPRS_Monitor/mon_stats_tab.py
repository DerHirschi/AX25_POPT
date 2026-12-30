"""
    PoPT - APRS monitor analysis tab (PRIO 23 G5, SKIZZE_APRS_GUI §3.5, M4).

    Shows APRSmonStats (core, Tk-free) for 10 min / 1 h / since start; refresh() is called by the monitor
    once per second while the tab is visible and reads one copy (snapshot). The parser errors (last 100,
    RAW + error text) open below with "show errors".
"""
import tkinter as tk
from datetime import datetime
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.aprs.guiAPRS_Monitor import stats_model
from gui.routing.common import is_dark, palette, theme_background

WINDOW_KEYS = (('10m', 'aprs_ana_w_10m'), ('1h', 'aprs_ana_w_1h'), ('start', 'aprs_ana_w_start'))


def _tr(key):
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def _fmt_time(epoch):
    try:
        return datetime.fromtimestamp(float(epoch)).strftime('%H:%M:%S')
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


class MonStatsFrame(ttk.Frame):
    """ get_stats() -> APRSmonStats or None """

    def __init__(self, master, get_stats):
        super().__init__(master)
        self._get_stats = get_stats
        self._errors_shown = False
        self._error_raws = {}
        self._error_sig = None
        self._shown_lines = None       # R47 A6: lines now in the text widget
        bar = ttk.Frame(self)
        bar.pack(side=tk.TOP, fill=tk.X, pady=2)
        ttk.Label(bar, text=_tr('aprs_ana_window')).pack(side=tk.LEFT, padx=(4, 6))
        self.window_var = tk.StringVar(self, value='10m')
        for value, key in WINDOW_KEYS:
            ttk.Radiobutton(bar, text=_tr(key), value=value, variable=self.window_var,
                            command=self.refresh).pack(side=tk.LEFT, padx=2)
        self.errors_btn = ttk.Button(bar, text=_tr('aprs_ana_show_errors'), command=self.toggle_errors)
        self.errors_btn.pack(side=tk.RIGHT, padx=4)

        self._pw = ttk.PanedWindow(self, orient=tk.VERTICAL)
        self._pw.pack(fill=tk.BOTH, expand=True)
        text_f = ttk.Frame(self._pw)
        self.text = tk.Text(text_f, wrap='none', height=14, borderwidth=0, highlightthickness=0, tabs=('5c',))
        ysb = ttk.Scrollbar(text_f, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=ysb.set)
        ysb.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._pw.add(text_f, weight=3)

        # parser errors (hidden until "show errors")
        self._err_f = ttk.Frame(self._pw)
        cols = ('time', 'port', 'error')
        self.err_tree = ttk.Treeview(self._err_f, columns=cols, show='headings', height=6, selectmode='browse')
        for col, key, width in (('time', 'aprs_ana_e_time', 70), ('port', 'aprs_ana_e_port', 50),
                                ('error', 'aprs_ana_e_error', 360)):
            self.err_tree.heading(col, text=_tr(key))
            self.err_tree.column(col, width=width, stretch=(col == 'error'))
        esb = ttk.Scrollbar(self._err_f, orient=tk.VERTICAL, command=self.err_tree.yview)
        self.err_tree.configure(yscrollcommand=esb.set)
        raw_f = ttk.Frame(self._err_f)
        raw_f.pack(side=tk.BOTTOM, fill=tk.X)
        self.raw_var = tk.StringVar(self, value='')
        ttk.Button(raw_f, text=_tr('aprs_mon_m_copy_raw'), command=self.copy_raw).pack(side=tk.RIGHT, padx=2)
        ttk.Entry(raw_f, textvariable=self.raw_var, state='readonly').pack(side=tk.LEFT, fill=tk.X, expand=True)
        esb.pack(side=tk.RIGHT, fill=tk.Y)
        self.err_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.err_tree.bind('<<TreeviewSelect>>', self._error_selected)
        self._theme()
        self.refresh()

    def _theme(self):
        dark = is_dark(self)
        colors = palette(self)
        bg = theme_background(self) or ('#333333' if dark else '#ffffff')
        fg = '#d0d0d0' if dark else '#202020'
        self.text.configure(background=bg, foreground=fg, insertbackground=fg)
        self.text.tag_configure('label', font=('TkDefaultFont', 9, 'bold'))
        self.text.tag_configure('num', foreground=colors['static'])
        self.text.tag_configure('spark', foreground=colors['wait'])
        self.text.tag_configure('sent', foreground=colors['up'])
        self.text.tag_configure('notsent', foreground=colors['off'])
        self.text.tag_configure('dim', foreground=colors['off'])

    # ---------------------------------------------------------------- data
    def _stats(self):
        try:
            return self._get_stats()
        except Exception:   # noqa: BLE001 - APRS core not there (yet)
            return None

    def refresh(self):
        stats = self._stats()
        self.empty = stats is None          # A15 (R83): no answer yet - the monitor redraws when the first came
        snap = stats.snapshot(self.window_var.get()) if stats is not None else None
        lines = tuple(tuple(line) for line in stats_model.analysis_lines(snap, _tr))
        # R47 A6: rewrite only when a line changed, and not while the user marks text to copy
        if lines != self._shown_lines and not self.text.tag_ranges('sel'):
            self._shown_lines = lines
            top = self.text.yview()[0]
            self.text.configure(state='normal')
            self.text.delete('1.0', tk.END)
            for line in lines:
                for text, tag in line:
                    self.text.insert(tk.END, text, tag or ())
                self.text.insert(tk.END, '\n')
            self.text.configure(state='disabled')
            self.text.yview_moveto(top)
        if self._errors_shown and stats is not None:
            self._fill_errors(stats.parse_errors())

    def _fill_errors(self, errors):
        sig = (len(errors), errors[-1].get('time') if errors else None)
        if sig == self._error_sig:
            return                                      # nothing new
        self._error_sig = sig
        selected = self.err_tree.selection()
        sel_raw = self._error_raws.get(selected[0]) if selected else None
        self.err_tree.delete(*self.err_tree.get_children())
        self._error_raws = {}
        for time_s, port, error, raw in stats_model.error_rows(errors, _fmt_time):
            iid = self.err_tree.insert('', tk.END, values=(time_s, port, error))
            self._error_raws[iid] = raw
            if raw == sel_raw:
                self.err_tree.selection_set(iid)

    def toggle_errors(self):
        self._errors_shown = not self._errors_shown
        if self._errors_shown:
            self._pw.add(self._err_f, weight=2)
            self.errors_btn.configure(text=_tr('aprs_ana_hide_errors'))
            self._error_sig = None
            stats = self._stats()
            self._fill_errors(stats.parse_errors() if stats is not None else [])
        else:
            self._pw.forget(self._err_f)
            self.errors_btn.configure(text=_tr('aprs_ana_show_errors'))

    def _error_selected(self, _event=None):
        sel = self.err_tree.selection()
        self.raw_var.set(self._error_raws.get(sel[0], '') if sel else '')

    def copy_raw(self):
        raw = self.raw_var.get()
        if raw:
            self.clipboard_clear()
            self.clipboard_append(raw)
