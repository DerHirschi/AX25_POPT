"""
Thresholds of the route audit rules (gap audit L4: POPT_CFG 'route_audit_cfg' had 16 values without a field).
Expert group in the route audit window (suggestions area, button 'Thresholds …'). Three columns of groups (the
third: BBS, PRIO 87), no scrolling (fit rules). Values are clamped like
cfg/route_audit_cfg.normalize_route_audit_cfg; the stored hidden
suggestions stay. Saving applies them to the running engine at once.
R67: the core's values (cfg.get 'route_audit_cfg', gui/guiMain/core_cfg_area), saved only with the command
routing.audit_set (it checks, stores and hands them to the engine) - never a local config: with a remote GUI that
was the file of the GUI's computer. The dialog closes when the core took them.
R78 (Lücken-Audit B2): every threshold has a tooltip (the schema help of cfg/schema/route_audit.py, DE or EN, and
its range) and the '?' button shows the help page data/help/<lang>/topics/route_audit.txt.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.route_audit_cfg import CFG_KEY, DEFAULTS, LIMITS, normalize_route_audit_cfg
from gui.guiMain.core_cfg_area import NO_CORE, AreaDialog, _alive
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui.guiMain.ui_access import core_call_result_try

HELP_TOPIC = 'route_audit'      # data/help/<lang>/topics/route_audit.txt

# (group text key, [threshold keys]); text of a threshold: 'ra_th_<key>'
COLUMNS = (
    (('ra_th_g_general', ('window_days',)),
     ('ra_th_g_ax25', ('a1_direct_days', 'a2_min_tries', 'a2_bad_pct', 'a2_good_pct', 'a2_good_min',
                       'a3_dead_days'))),
    (('ra_th_g_netrom', ('n1_changes', 'n3_dead_h', 'n4_changes', 'n4_dests', 'n5_changes', 'n5_diff_pct')),
     ('ra_th_g_aprs', ('p1_max_hops', 'p2_share_pct', 'p2_silent_min'))),
    (('ra_th_g_bbs', ('b1_path_days', 'b1_partner_days', 'b2_max_hops', 'b2_gain', 'b4_err_h', 'b4_bad_pct',
                      'b4_min_tries', 'b5_queue_h', 'b5_tries', 'b5_queue_n', 'b9_slow_h', 'b9_min_n',
                      'b10_wait_h')),),
)
KEYS = tuple(key for column in COLUMNS for _group, keys in column for key in keys)


def gui_lang() -> int:
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except Exception:
        return 1


def tip_text(key: str, lang: int) -> str:
    """ tooltip of a threshold: the schema help (DE for language 0, else EN) and its range """
    try:
        from cfg.schema.route_audit import ENTRIES
        texts = next(e['help'] for e in ENTRIES if e['path'] == 'route_audit_cfg.' + key)
    except (ImportError, StopIteration):
        texts = ()
    text = (texts[0] if lang == 0 else texts[1]) if len(texts) > 1 else ''
    low, high = LIMITS[key]
    return f'{text} ({low}–{high})'.strip()


def help_text(lang: int) -> str:
    try:
        from gui.msgcenter.signature_win import help_text as page
        return page(lang, HELP_TOPIC)
    except ImportError:
        return ''


def load_cfg(stored) -> dict:
    """ the stored section (the core's value) clamped over the factory values """
    try:
        return normalize_route_audit_cfg(stored)
    except Exception:       # a config without the section: factory values
        return normalize_route_audit_cfg(None)


class ThresholdsDialog(AreaDialog, tk.Toplevel):
    def __init__(self, master, tr, on_saved=None, owner=None):
        """ on_saved(stored thresholds) after the core took them; owner: the window that reaches the main
        window's client (default master) """
        super().__init__(master)
        self._owner = owner if owner is not None else master
        self._on_saved = on_saved
        self.title(tr('ra_th_title'))
        self.transient(master)
        self.resizable(False, False)
        cfg = load_cfg(None)
        lang = gui_lang()
        self.tips = {}
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, text=tr('ra_th_hint'), foreground='grey', wraplength=620, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=len(COLUMNS), sticky=tk.W, pady=(0, 6))
        self.vars = {}
        for col, groups in enumerate(COLUMNS):
            holder = ttk.Frame(frame)
            holder.grid(row=1, column=col, sticky=tk.NW, padx=(0 if col == 0 else 8, 0))
            for group_key, keys in groups:
                box = ttk.LabelFrame(holder, text=tr(group_key), padding=(6, 2))
                box.pack(fill=tk.X, pady=(0, 6))
                for row, key in enumerate(keys):
                    low, high = LIMITS[key]
                    label = ttk.Label(box, text=tr(f'ra_th_{key}'))
                    label.grid(row=row, column=0, sticky=tk.W, pady=1)
                    var = tk.StringVar(self, value=str(cfg[key]))
                    spin = ttk.Spinbox(box, from_=low, to=high, textvariable=var, width=6)
                    spin.grid(row=row, column=1, sticky=tk.E, padx=(8, 0), pady=1)
                    tip = tip_text(key, lang)
                    self.tips[key] = (Tooltip(label, tip), Tooltip(spin, tip))
                    self.vars[key] = var
                box.columnconfigure(0, weight=1)
        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=len(COLUMNS), sticky=tk.EW, pady=(4, 0))
        ttk.Button(buttons, text=tr('ra_th_defaults'), command=self.defaults).pack(side=tk.LEFT)
        self.help_btn = HelpButton(buttons, lambda: help_text(lang), title=tr('ra_th_title'))
        self.help_btn.pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(buttons, text=tr('cancel'), command=self.destroy).pack(side=tk.RIGHT)
        save = ttk.Button(buttons, text=tr('save'), command=self.save)
        save.pack(side=tk.RIGHT, padx=(0, 6))
        self.bind('<Escape>', lambda _e: self.destroy())
        self._area_start(self._owner, CFG_KEY, save)

    def _area_fill(self, value):
        cfg = load_cfg(value)
        for key, var in self.vars.items():
            var.set(str(cfg[key]))

    def defaults(self):
        for key, var in self.vars.items():
            var.set(str(DEFAULTS[key]))

    def save(self) -> dict:
        """ the thresholds as sent to the core (routing.audit_set); the dialog closes when the core took them.
        Before the core's values are there nothing is sent (the fields hold factory values then). """
        stored = self.area.value
        raw = dict(stored) if isinstance(stored, dict) else {}
        old = load_cfg(stored)
        for key, var in self.vars.items():
            try:
                raw[key] = int(str(var.get()).strip())
            except ValueError:
                raw[key] = old[key]                 # not a number: the stored value stays
        cfg = normalize_route_audit_cfg(raw)        # clamped; the hidden suggestions stay (the core keeps them)

        def applied(ok, error, result):
            self.save_result = (bool(ok), '' if ok else str(error or NO_CORE))
            if not ok:
                logger.warning(f'Route audit: thresholds not applied: {error or NO_CORE}')
                return
            if self._on_saved is not None:
                self._on_saved(dict(result) if isinstance(result, dict) else cfg)
            if _alive(self):
                self.destroy()
        values = {k: v for k, v in cfg.items() if k in LIMITS}
        if not self.area.ready:
            applied(False, self.area.error or NO_CORE, None)
        else:
            job, why = core_call_result_try(self._owner, 'routing.audit_set', applied, values=values)
            if not job:
                applied(False, why or NO_CORE, None)
        return cfg
