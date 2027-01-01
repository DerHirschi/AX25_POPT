"""
Settings page "Network inventory" (PRIO 63, owner DEV-UserDB; Lücken-Audit R42 B7): before, the network
inventory could never be switched on (no field; cfg/net_inventory_cfg.py defaults to off).

Master switch and state line on top (shown whatever inner tab is open), below inner tabs so the page never
scrolls (B-0400): the sources (cfg/net_inventory_cfg.SWITCHES) and, since the gap audit R43 (KOORDINATION>DB-29,
built by DEV-DB), the numbers - polling, positions, load, retention (logic in gui/settings/net_inventory_model.py,
Tk-free). A number outside its range is an error line and nothing is saved. Saving writes the config and lets the
core start, stop or restart the inventory at once (PoPTCore.reload_net_inventory, in the background); the
retention counts from the next night job.
R56 (KOORDINATION>CONFIG-76): state and restart over the facade - netinv.running, netinv.reload
(core/net_inventory/ui_port.py), no core handler.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.net_inventory_cfg import SWITCHES
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx
from gui.settings import net_inventory_model as nm
from gui.settings.port_settings.common import STATE_SYMBOL, show_state, state_color
from gui.settings.settings_base import SettingsTab
from gui.gui_classes.guiCL_wrap import set_wrap

SOURCES = tuple(key for key in SWITCHES if key != 'enabled')
WATCH_MS = (300, 1500, 5000)    # state shown again after a reload (the core starts the inventory in a thread)
WRAP = 520
WRAP_2 = 440             # help text in a tab with two columns
COLUMN_MAX = 3          # fields in one column; more: two columns (retention 8, load 4: KOORDINATION>USERDB-134)
WRAP_WIDE = 990         # page hint and error lines at first; then they wrap at the width they get (follow_width):
                        # a fixed 1030 stood 18 px out on vps (DejaVu, RU +10 %), 990 made FR one line taller in
                        # awdark/awlight (USERDB-138)
ERROR_LINES = 3             # errors shown at once below the tabs (the page must not grow, B-0400)



def follow_width(label):
    """ USERDB-138: the label wraps at the width the grid gives it (never wider, never a line more than needed) """
    def configure(event):
        width = int(event.width) - 4
        if width < 200:
            return                      # not laid out yet (Windows sends 1 px first): keep the wrap it has
        if abs(int(str(label.cget('wraplength')) or 0) - width) > 2:
            set_wrap(label, width, event.width)     # GUI-2-200: never swings
    label.bind('<Configure>', configure, add='+')

class NetInventorySettings(SettingsTab):
    def __init__(self, tabctl, root_win=None):
        SettingsTab.__init__(self, tabctl, root_win, padding=(14, 8))
        cfg = self.cfg_view().get_net_inventory_cfg()
        self._vars = {key: tk.BooleanVar(self, value=bool(cfg[key])) for key in SWITCHES}
        self._num_vars = {key: tk.StringVar(self, value=value) for key, value in nm.form_from_cfg(cfg).items()}
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        ttk.Checkbutton(self, text=self._get('ni_enabled'), variable=self._vars['enabled'],
                        command=self._update_state).grid(row=0, column=0, sticky='w')
        self._state = ttk.Label(self, anchor='w')
        self._state.grid(row=1, column=0, sticky='w', pady=(2, 4))
        hint = ttk.Label(self, text=self._get('ni_hint'), wraplength=WRAP_WIDE, justify='left',
                         foreground=state_color(self, 'off'))
        hint.grid(row=2, column=0, sticky='we', pady=(0, 6))
        follow_width(hint)
        nb = ttk.Notebook(self)
        nb.grid(row=3, column=0, sticky='nsew')
        # tab texts without padding spaces: the tab row was 15-19 px too wide on macOS aqua +10 % (MAC_FIT_R82 F4)
        nb.add(self._build_sources(nb), text=self._get('ni_sources'))
        for tab_key, keys in nm.TABS.items():
            nb.add(self._build_numbers(nb, tab_key, keys), text=self._get(tab_key))
        error_label = ttk.Label(self, wraplength=WRAP_WIDE, justify='left')
        error_label.grid(row=4, column=0, sticky='we', pady=(4, 0))
        follow_width(error_label)
        self.set_error_label(error_label)
        self._update_state()

    # ------------------------------------------------------------------ build
    def _build_sources(self, parent):
        page = ttk.Frame(parent, padding=(10, 8))
        self._src_buttons = []
        for row, key in enumerate(SOURCES):
            button = ttk.Checkbutton(page, text=self._get('ni_' + key), variable=self._vars[key])
            button.grid(row=row, column=0, sticky='w', pady=1)
            self._src_buttons.append(button)
        return page

    def _build_numbers(self, parent, tab_key, keys):
        """ label, spin box with unit and range, help below; more than COLUMN_MAX fields: two columns;
        tight padding: the awthemes draw taller spin boxes (KOORDINATION>USERDB-134) """
        page = ttk.Frame(parent, padding=(10, 4))
        columns = 2 if len(keys) > COLUMN_MAX else 1
        per_column = -(-len(keys) // columns)
        wrap = WRAP if columns == 1 else WRAP_2
        for col in range(columns):
            frame = ttk.Frame(page)
            # the hint goes under the last column only (fewer fields, B18): the others reach down beside it
            frame.grid(row=0, column=col, rowspan=1 if col == columns - 1 else 2, sticky='nw',
                       padx=(0, 16) if col < columns - 1 else 0)
            for row, key in enumerate(keys[col * per_column:(col + 1) * per_column]):
                self._build_number(frame, key, 2 * row, wrap)
        if tab_key == 'ni_tab_keep':
            text = nm.keep_hint(self._lang) + ' ' + self._get('ni_hint_keep')
            ttk.Label(page, text=text, wraplength=wrap, justify='left').grid(row=1, column=columns - 1, sticky='nw',
                                                                             pady=(4, 0))
        return page

    def _build_number(self, frame, key, row, wrap):
        ttk.Label(frame, text=nm.label(key, self._lang) + ':').grid(row=row, column=0, sticky='w', pady=(1, 0))
        cell = ttk.Frame(frame)
        cell.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=(1, 0))
        low, high = nm.limits(key)
        ttk.Spinbox(cell, textvariable=self._num_vars[key], from_=low, to=high, width=7).pack(side='left')
        unit = nm.unit(key)
        ttk.Label(cell, text=f"{unit} ({low}–{high})" if unit else f"({low}–{high})").pack(side='left', padx=(4, 0))
        tip = nm.help_text(key, self._lang).strip()
        if tip:
            ttk.Label(frame, text=tip, wraplength=wrap, justify='left',
                      foreground=state_color(self, 'off')).grid(row=row + 1, column=0, columnspan=2, sticky='w',
                                                                padx=(12, 0))

    def _running(self) -> bool:
        return bool(core_link.query(self, 'netinv.running'))

    def _update_state(self):
        on = self._vars['enabled'].get()
        for button in self._src_buttons:
            button.configure(state='normal' if on else 'disabled')
        running = self._running()
        show_state(self._state, 'up' if running else 'off', self._get('ni_state_on' if running else 'ni_state_off'))

    def _numbers(self) -> dict:
        return {key: var.get() for key, var in self._num_vars.items()}

    def _form(self):
        """ (new cfg, errors): switches of the page, numbers through the model (errors: the old cfg) """
        old = self.cfg_view().get_net_inventory_cfg()
        cfg, errors = nm.collect(self._numbers(), old, self._lang)
        if errors:
            return old, errors
        for key, var in self._vars.items():
            cfg[key] = bool(var.get())
        return cfg, errors

    # ------------------------------------------------------------------ SettingsTab
    def show_errors(self):
        """ like SettingsTab.show_errors, but at most ERROR_LINES lines, then '… (+n)' """
        lines = self.error_lines()
        if not lines:
            self._error_label.configure(text='')
            return
        shown = lines[:ERROR_LINES]
        if len(lines) > ERROR_LINES:
            shown[-1] += f'  … (+{len(lines) - ERROR_LINES})'
        show_state(self._error_label, 'down', ('\n' + STATE_SYMBOL['down'] + ' ').join(shown))

    def has_changes(self) -> bool:
        old = self.cfg_view().get_net_inventory_cfg()
        if nm.has_changes(self._numbers(), old):
            return True
        return any(bool(var.get()) != bool(old[key]) for key, var in self._vars.items())

    def save_config(self) -> bool:
        cfg, self.errors = self._form()
        self.show_errors()
        if self.errors or cfg == self.cfg_view().get_net_inventory_cfg():
            return False
        with cfg_tx(self) as tx:
            tx.set_net_inventory_cfg(cfg)
            tx.on_done(lambda _failed: self._reload())      # the inventory reads the stored config
        return True

    def _reload(self):
        """ the core restarts the inventory with the stored config; the state line follows (WATCH_MS) """
        core_link.call_then(self, 'netinv.reload', self._reloaded)

    def _reloaded(self, ok: bool, error: str):
        if not ok:
            logger.warning(f"Net inventory settings: not reloaded: {error}")
        try:
            for ms in WATCH_MS:
                self.after(ms, self._show_state)
        except tk.TclError:             # page closed with the window (OK): nothing to show
            pass

    def _show_state(self):
        core_link.fresh(self, 'netinv.running')     # after the reload: its state now (R68: kept, core_link.KEPT)
        try:
            self._update_state()
        except tk.TclError:             # page closed with the window (OK)
            pass
