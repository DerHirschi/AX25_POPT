"""
Settings tab "Monitor colours" (DEV-GUI G6b): own foreground colour per frame category in the monitor,
on top of the port colours. Per category: on/off, colour (#rrggbb, typed or chosen).

Values and checks in the Tk-free model gui/guiMain/mon_color_model.py; stored in gui_main_parm under
mon_color_model.CFG_KEY. After saving, the main window reloads the colours (PoPT_GUI_Main.load_mon_colors).
Registered in gui/settings/guiSettingsMain.py (agreed with DEV-Config, CONFIG>GUI-7); texts cfg_monc_* in
cfg/string_tab_config.py (block _DE_EN_G6).
"""
import tkinter as tk
from tkinter import ttk, colorchooser

from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx
from gui.gui_classes.guiCL_bind import trace_owned
from gui.guiMain import mon_color_model as model
from gui.settings.settings_base import SettingsTab
from gui.gui_classes.guiCL_wrap import follow_wrap

SAMPLE_BG = '#000000'
CAT_KEYS = {                    # written out: tests/test_cfg_transfer_gui.py finds used keys by regex
    'pms':    'cfg_monc_cat_pms',
    'prp':    'cfg_monc_cat_prp',
    'netrom': 'cfg_monc_cat_netrom',
    'aprs':   'cfg_monc_cat_aprs',
}


class MonColorSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win, padding=(14, 8))
        self._start = self._stored()
        self._on_vars = {}
        self._fg_vars = {}
        self._samples = {}
        self.columnconfigure(3, weight=1)
        hint = ttk.Label(self, text=self._get('cfg_monc_hint'), wraplength=600, justify='left')
        hint.grid(row=0, column=0, columnspan=4, sticky='we', pady=(0, 10))
        follow_wrap(self, (hint,), lambda w: max(200, w - 40))
        for row, cat in enumerate(model.CATEGORIES, start=1):
            self._build_row(row, cat)
        pms = model.base_call(self.cfg_view().get_BBS_cfg().get('user', ''))
        pms_text = pms if pms and pms != 'NOCALL' else '-'
        ttk.Label(self, text=self._get('cfg_monc_pms_call').format(pms_text)).grid(
            row=len(model.CATEGORIES) + 1, column=0, columnspan=4, sticky='w', pady=(10, 0))
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=len(model.CATEGORIES) + 2, column=0, columnspan=4, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)

    # ------------------------------------------------------------------ widgets
    def _build_row(self, row: int, cat: str):
        ent = self._start[cat]
        on_var = tk.BooleanVar(self, value=ent['on'])
        fg_var = tk.StringVar(self, value=ent['fg'])
        self._on_vars[cat] = on_var
        self._fg_vars[cat] = fg_var
        ttk.Checkbutton(self, text=self._get(CAT_KEYS[cat]), variable=on_var).grid(
            row=row, column=0, sticky='w', pady=2)
        entry = ttk.Entry(self, textvariable=fg_var, width=9)
        entry.grid(row=row, column=1, sticky='w', padx=(10, 4))
        ttk.Button(self, text=self._get('cfg_monc_choose'), command=lambda c=cat: self._choose(c)).grid(
            row=row, column=2, sticky='w', padx=4)
        sample = tk.Label(self, text=f' {self._get(CAT_KEYS[cat])} ', background=SAMPLE_BG,
                          font=('Courier', 10))
        sample.grid(row=row, column=3, sticky='w', padx=(10, 0))
        self._samples[cat] = sample
        trace_owned(self, fg_var, 'write', lambda *_a, c=cat: self._update_sample(c))
        self._update_sample(cat)

    def _update_sample(self, cat: str):
        fg = model.clean_color(self._fg_vars[cat].get(), '')
        try:
            self._samples[cat].configure(foreground=fg or 'grey')
        except tk.TclError:
            pass

    def _choose(self, cat: str):
        initial = model.clean_color(self._fg_vars[cat].get(), model.DEFAULT_FG[cat])
        _rgb, hex_col = colorchooser.askcolor(color=initial, parent=self,
                                              title=self._get(CAT_KEYS[cat]))
        if hex_col:
            self._fg_vars[cat].set(hex_col)

    # ------------------------------------------------------------------ values
    @staticmethod
    def _stored() -> dict:
        return model.normalize(POPT_CFG.load_guiPARM_main().get(model.CFG_KEY, {}))

    def form(self) -> dict:
        return {cat: {'on': bool(self._on_vars[cat].get()), 'fg': self._fg_vars[cat].get().strip()}
                for cat in model.CATEGORIES}

    def has_changes(self) -> bool:
        return model.normalize(self.form()) != self._stored()

    def save_config(self) -> bool:
        form = self.form()
        self.errors = [(cat, 'cfg_monc_bad_color', (CAT_KEYS[cat], val))      # cfg_ args: translated
                       for cat, val in model.check(form)]
        self.show_errors()
        if self.errors:
            return False
        new = model.normalize(form)
        with cfg_tx(self) as tx:
            gui_cfg = tx.load_guiPARM_main()
            if model.normalize(gui_cfg.get(model.CFG_KEY, {})) == new:
                return False
            gui_cfg[model.CFG_KEY] = new
            tx.save_guiPARM_main(gui_cfg)
            root = self._settings_win.get_root_gui() if hasattr(self._settings_win, 'get_root_gui') else None
            if hasattr(root, 'load_mon_colors'):
                tx.on_done(lambda _failed: root.load_mon_colors())     # reads the stored colours
        self._start = new
        return True
