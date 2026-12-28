"""
Settings of the running audit export into a file (B9, Lücken-Audit R42: 'stat_audit_export.enabled' could not be
switched on anywhere). core/statistics/audit_export writes the event list and the log ring to
data/logs/audit_export.log; this dialog edits POPT_CFG 'stat_audit_export' (local only, never imported) and
restarts the export through the hub. Small dialog, no scrolling.
R67: read from and written to the core (gui/guiMain/core_cfg_area: cfg.get / cfg.set), never a local config -
with a remote GUI that was the file of the GUI's computer; the restart follows only when the core took it.
R78 (Lücken-Audit B3): every field has a tooltip (the schema help of cfg/schema/stat_audit.py, DE or EN, numbers
with their range), the '?' button shows data/help/<lang>/topics/stat_audit_export.txt.
"""
import os
import tkinter as tk
from tkinter import ttk

from cfg.stat_audit_export_cfg import CFG_KEY, LIMITS, SEVERITIES, getNew_stat_audit_export_cfg
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui.guiMain.core_cfg_area import AreaDialog

HELP_TOPIC = 'stat_audit_export'    # data/help/<lang>/topics/stat_audit_export.txt


def gui_lang() -> int:
    try:
        from cfg.popt_config import POPT_CFG
        return int(POPT_CFG.get_guiCFG_language())
    except Exception:
        return 1


def tip_text(key: str, lang: int) -> str:
    """ tooltip of a field: the schema help (DE for language 0, else EN), numbers with their range """
    try:
        from cfg.schema.stat_audit import ENTRIES
        texts = next(e['help'] for e in ENTRIES if e['path'] == 'stat_audit_export.' + key)
    except (ImportError, StopIteration):
        texts = ()
    text = (texts[0] if lang == 0 else texts[1]) if len(texts) > 1 else ''
    if key in LIMITS:
        low, high = LIMITS[key]
        text = f'{text} ({low}–{high})'.strip()
    return text


def help_text(lang: int) -> str:
    try:
        from gui.msgcenter.signature_win import help_text as page
        return page(lang, HELP_TOPIC)
    except ImportError:
        return ''


def load_cfg(stored) -> dict:
    """ stored settings (the core's value) over the factory values (old configs without the key or with missing
    keys) """
    cfg = getNew_stat_audit_export_cfg()
    if isinstance(stored, dict):
        cfg.update({k: v for k, v in stored.items() if k in cfg})
    return cfg


def clean_cfg(values: dict) -> dict:
    """ dialog values -> settings: numbers into LIMITS (bad input: factory value), at least one severity """
    cfg = getNew_stat_audit_export_cfg()
    cfg['enabled'] = bool(values.get('enabled'))
    cfg['log'] = bool(values.get('log'))
    for key, (low, high) in LIMITS.items():
        try:
            cfg[key] = min(high, max(low, int(str(values.get(key)).strip())))
        except (TypeError, ValueError):
            pass                        # not a number: the factory value stays
    sev = [s for s in SEVERITIES if s in (values.get('severities') or ())]
    if sev:
        cfg['severities'] = sev
    return cfg


class AuditExportDialog(AreaDialog, tk.Toplevel):
    def __init__(self, master, tr, hub, path: str = '', owner=None):
        """ owner: the window that reaches the main window's client (default master) """
        super().__init__(master)
        self._tr = tr
        self._hub = hub
        self.title(tr('stat_aexp_title'))
        self.transient(master)
        self.resizable(False, False)
        cfg = load_cfg(None)
        lang = gui_lang()
        self.tips = {}
        frame = ttk.Frame(self, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        self.enabled = tk.BooleanVar(self, value=bool(cfg['enabled']))
        check = ttk.Checkbutton(frame, text=tr('stat_aexp_enabled'), variable=self.enabled)
        check.grid(row=0, column=0, columnspan=2, sticky=tk.W)
        self.tips['enabled'] = (Tooltip(check, tip_text('enabled', lang)),)
        if path:
            ttk.Label(frame, text=os.path.normpath(path), foreground='grey').grid(
                row=1, column=0, columnspan=2, sticky=tk.W, padx=(22, 0), pady=(0, 6))
        self.nums = {}
        for row, key in enumerate(('period_s', 'max_kb', 'backups'), start=2):
            low, high = LIMITS[key]
            label = ttk.Label(frame, text=tr(f'stat_aexp_{key}'))
            label.grid(row=row, column=0, sticky=tk.W, pady=2)
            var = tk.StringVar(self, value=str(cfg[key]))
            spin = ttk.Spinbox(frame, from_=low, to=high, textvariable=var, width=8)
            spin.grid(row=row, column=1, sticky=tk.W, padx=(8, 0), pady=2)
            tip = tip_text(key, lang)
            self.tips[key] = (Tooltip(label, tip), Tooltip(spin, tip))
            self.nums[key] = var
        sev_label = ttk.Label(frame, text=tr('stat_aexp_severities'))
        sev_label.grid(row=5, column=0, sticky=tk.W, pady=(6, 2))
        self.tips['severities'] = (Tooltip(sev_label, tip_text('severities', lang)),)
        sev_box = ttk.Frame(frame)
        sev_box.grid(row=5, column=1, sticky=tk.W, padx=(8, 0), pady=(6, 2))
        self.sev = {}
        for sev in SEVERITIES:
            var = tk.BooleanVar(self, value=sev in cfg['severities'])
            ttk.Checkbutton(sev_box, text=tr(f'stat_audit_sev_{sev}'), variable=var).pack(side=tk.LEFT, padx=(0, 6))
            self.sev[sev] = var
        self.log = tk.BooleanVar(self, value=bool(cfg['log']))
        log_check = ttk.Checkbutton(frame, text=tr('stat_aexp_log'), variable=self.log)
        log_check.grid(row=6, column=0, columnspan=2, sticky=tk.W, pady=(2, 8))
        self.tips['log'] = (Tooltip(log_check, tip_text('log', lang)),)
        self.help_btn = HelpButton(frame, lambda: help_text(lang), title=tr('stat_aexp_title'))
        self.help_btn.grid(row=7, column=0, sticky=tk.W)
        buttons = ttk.Frame(frame)
        buttons.grid(row=7, column=1, sticky=tk.E)
        save = ttk.Button(buttons, text=tr('save'), command=self.save)
        save.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(buttons, text=tr('cancel'), command=self.destroy).pack(side=tk.LEFT)
        self.bind('<Escape>', lambda _e: self.destroy())
        self._area_start(owner if owner is not None else master, CFG_KEY, save, tr)

    def _area_fill(self, value):
        cfg = load_cfg(value)
        self.enabled.set(bool(cfg['enabled']))
        self.log.set(bool(cfg['log']))
        for key, var in self.nums.items():
            var.set(str(cfg[key]))
        for sev, var in self.sev.items():
            var.set(sev in cfg['severities'])

    def values(self) -> dict:
        out = {'enabled': self.enabled.get(), 'log': self.log.get(),
               'severities': [s for s, var in self.sev.items() if var.get()]}
        out.update({key: var.get() for key, var in self.nums.items()})
        return out

    def save(self) -> dict:
        """ the settings as sent to the core (cfg.set); when the core took them the export restarts and the
        dialog closes """
        cfg = clean_cfg(self.values())
        self._area_save(cfg, after=self._restart)
        return cfg

    def _restart(self):
        restart = getattr(self._hub, 'restart_audit_export', None)
        if callable(restart):
            restart()
