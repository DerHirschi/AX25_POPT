"""
Settings tab "GPIO" (K7, only with GPIO): table of the configured pins; pins are edited in the
pin setup window (gui/settings/guiGPIO_PinSetup.py, unchanged), which saves itself and calls
update_gpio_tree(). On "Save"/"OK" the GPIO is re-initialised only if a pin was changed
(before: on every save, and the tab always reported a change).

Rows from the Tk-free model gui/settings/gpio_model.py. Class name, import path and the
methods the pin setup window uses (get_gpio, update_gpio_tree, pin_setup_win) stay.
R56 (KOORDINATION>CONFIG-76): the running GPIO part only over the facade - device, levels and alarm pin errors
from gpio.state, re-init with gpio.reinit (poptGPIO/gpio_ui_port.py); get_gpio() gives the pin setup window
the state (None without a device).
R72 PRIO 106: below the table the frame "Remote GPIO (peer stations)" (gui/settings/gpio_remote_frame.py): the
releases of the pins for remote GPIO and MQTT and the switch prp_cfg.ui_gpio_enabled, saved with the window.
The table is lower for it (no scrolling at 1280 x 720).
"""
import sys
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings import core_link
from gui.settings import gpio_model as model
from gui.settings import live_model
from gui.settings.gpio_remote_frame import RemoteGpioFrame
from gui.settings.guiGPIO_PinSetup import GPIO_pinSetup
from gui.settings.port_settings.common import state_color
from gui.settings.settings_base import SettingsTab
from gui.gui_classes.guiCL_wrap import set_wrap
from poptGPIO.gpio_fnc import is_gpio_init, get_gpio_val, is_gpio_device
from poptGPIO.pinctl_fnc import is_pinctrl_device, get_pinctrl_val


def read_pin(pin: int):
    """ Current value of a pin, None if not readable. """
    if is_pinctrl_device():
        return get_pinctrl_val(pin)
    if is_gpio_device() and is_gpio_init(pin):
        return get_gpio_val(pin)
    return None


# R45 tree fit: the columns sum to 900 px, the list is about 1000 px wide at 1280x720 (+10 % fonts); 'fnc' and
# 'err' stretch, so a wider window gives them the room and a narrower one shrinks them first
COLUMNS = (('pin', 'cfg_gpio_col_pin', 60), ('dir', 'cfg_gpio_col_dir', 85), ('pol', 'cfg_gpio_col_pol', 85),
           ('init', 'cfg_gpio_col_init', 75), ('val', 'cfg_gpio_col_val', 75), ('blink', 'cfg_gpio_col_blink', 75),
           ('hold', 'cfg_gpio_col_hold', 75), ('fnc', 'cfg_gpio_col_fnc', 190), ('err', 'gpio_col_err', 180))
STRETCH = ('fnc', 'err')
HINT_WRAP = 900       # px: first wrap of the hint, then the page's width (GUI-312)
TREE_ROWS = 6         # R72: room for the remote GPIO frame below the table


class GPIOSettings(SettingsTab):
    read_pin = staticmethod(read_pin)       # tests replace it

    def __init__(self, tabctl, root_win=None):
        if not hasattr(root_win, 'gpio_state'):
            raise AttributeError('GPIOSettings needs the settings window (gpio_state)')
        SettingsTab.__init__(self, tabctl, root_win, padding=(14, 8))
        self._root_win_ref = root_win
        self._state = root_win.gpio_state()             # gpio.state of the core ({} without one)
        self._gpio = self._state if self._state.get('device') else None
        self._need_reinit_gpio = False
        self._rev_ent = False
        self.pin_setup_win = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        buttons = ttk.Frame(self)
        buttons.grid(row=0, column=0, sticky='w')
        ttk.Button(buttons, text=self._get('cfg_gpio_update'), command=self.update_gpio_tree_view).grid(row=0, column=0)
        self._setup_btn = ttk.Button(buttons, text=self._get('cfg_gpio_pin_setup'), command=self._open_pin_setup)
        self._setup_btn.grid(row=0, column=1, padx=(6, 0))
        if self._gpio is None:
            # L22: pins set up, but no GPIO device (or not Linux): say why everything is off; pins only shown
            self._setup_btn.state(['disabled'])
            text = self._get(model.no_device_hint(sys.platform)).format(
                n=len(model.configured_pins(self.cfg_view().get_gpio_cfg())))
            hint = ttk.Label(self, text=text, wraplength=HINT_WRAP, justify='left',
                             foreground=state_color(self, 'down'))
        else:
            hint = ttk.Label(self, text=self._get('cfg_gpio_hint'), wraplength=HINT_WRAP, justify='left',
                             foreground=state_color(self, 'off'))
        hint.grid(row=1, column=0, sticky='w', pady=(6, 4))
        self._hint = hint
        # GUI-312 (Mac fit F5): the hint wraps at the page's width - a fixed 1000 px stood 19-26 px out of the
        # page on aqua at +10 % in the long languages
        self.bind('<Configure>', self._wrap_hint, add='+')
        body = ttk.Frame(self)
        body.grid(row=2, column=0, sticky='nsew')
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(body, columns=[c[0] for c in COLUMNS], show='headings', height=TREE_ROWS)
        for col, key, width in COLUMNS:
            self._tree.heading(col, text=self._get(key), command=lambda c=col: self._sort_entry(c))
            self._tree.column(col, width=width, minwidth=40, stretch=col in STRETCH,
                              anchor='w' if col in STRETCH else 'center')
        self._tree.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self._tree.yview)
        scroll.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=scroll.set)
        self._tree.bind('<<TreeviewSelect>>', self._select_entry)
        self._update_data_fm_cfg()
        self.remote_frame = RemoteGpioFrame(self, self, has_device=self._gpio is not None)
        self.remote_frame.grid(row=3, column=0, sticky='ew', pady=(8, 0))
        self._live_after = self.after(live_model.LIVE_MS, self._live_tick)     # R83 GCV-29: follow the core

    def _live_tick(self):
        """ R83: levels and alarm pin errors of gpio.live; the table is redrawn only when they changed """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            if self.winfo_ismapped():
                state = live_model.gpio_merge(self._state, core_link.snapshot(self, 'gpio.live'))
                if state is not None:
                    self._state = state
                    selected = [self._tree.set(i, 'pin') for i in self._tree.selection()]
                    self._update_data_fm_cfg()
                    for item in self._tree.get_children():
                        if self._tree.set(item, 'pin') in selected:
                            self._tree.selection_add(item)
        except Exception:                                # noqa: BLE001 - display only, the next tick tries again
            pass
        self._live_after = self.after(live_model.LIVE_MS, self._live_tick)

    # ------------------------------------------------------------------ table
    def _update_data_fm_cfg(self, event=None):
        self._tree.delete(*self._tree.get_children())
        texts = dict(**{'in': self._get('cfg_gpio_in'), 'out': self._get('cfg_gpio_out'),
                        'high': self._get('cfg_gpio_high'), 'low': self._get('cfg_gpio_low')})
        errors = dict(self._state.get('errors') or {})
        err_text = {kind: self._get('gpio_err_read' if kind == 'read' else 'gpio_err_write') for kind in set(errors.values())}
        read = self._read_value if self._gpio is not None else None      # L22: no device, nothing to read
        for pin, direction, pol, init, value, blink, hold, fnc in model.rows(self.cfg_view().get_gpio_cfg(), read):
            err = err_text.get(errors.get(pin), '')
            self._tree.insert('', tk.END, values=(pin, texts[direction], texts[pol], init, value or '–', blink, hold,
                                                  fnc, err), tags=('gpio_err',) if err else ())
        self._tree.tag_configure('gpio_err', foreground=state_color(self, 'down'))

    def _read_value(self, pin: int):
        """ S1: the level from the snapshot of the GPIO hardware thread (gpio.state: BCM number, right on
        every backend, no hardware access in the GUI); read_pin only for a pin the core did not report """
        levels = self._state.get('levels') or {}
        if pin in levels:
            return levels[pin]
        return self.read_pin(pin)

    def _refresh_state(self):
        # the update button and the pin setup: the levels now (R68: else the kept gpio.state, core_link.KEPT)
        self._state = self._root_win_ref.gpio_state(fresh=True) or self._state     # no answer: the last stays

    def update_gpio_tree_view(self):
        self._refresh_state()
        self._update_data_fm_cfg()

    def _sort_entry(self, col):
        tmp = [(self._tree.set(k, col), k) for k in self._tree.get_children('')]
        tmp.sort(reverse=self._rev_ent)
        self._rev_ent = not self._rev_ent
        for index, (_val, k) in enumerate(tmp):
            self._tree.move(k, '', int(index))

    def _select_entry(self, event=None):
        for selected_item in self._tree.selection():
            record = self._tree.item(selected_item)['values']
            try:
                pin_id = int(record[0])
            except (ValueError, IndexError):
                return
            self.remote_frame.select_bcm(pin_id)       # R72: the remote releases of the same pin
            if self._gpio is None:
                return                      # L22: no device, the pin setup window needs one
            if self.pin_setup_win is None:
                self.pin_setup_win = GPIO_pinSetup(self, pin_id)
                self.pin_setup_win.setup_pin_btn()

    def _wrap_hint(self, event):
        if event.widget is not self:
            return
        wrap = max(200, min(HINT_WRAP, int(event.width) - 12))
        try:
            set_wrap(self._hint, wrap, event.width)     # GUI-2-200: never swings
        except (tk.TclError, ValueError):       # destroyed meanwhile / a screen distance: set it anew
            pass

    def _open_pin_setup(self):
        if self._gpio is None:
            return
        if self.pin_setup_win is None:
            self.pin_setup_win = GPIO_pinSetup(self)

    # ------------------------------------------------------------------ used by the pin setup window
    def get_gpio(self):
        return self._gpio

    def update_gpio_tree(self):
        """ The pin setup window saved a pin: show it and re-initialise on "Save"/"OK". """
        self._refresh_state()
        self._update_data_fm_cfg()
        self._need_reinit_gpio = True

    # ------------------------------------------------------------------ settings window
    def has_changes(self) -> bool:
        # the pin setup window has already written its changes; only the re-init is pending - and the remote frame
        return self.remote_frame.has_changes()

    def save_config(self) -> bool:
        saved = self.remote_frame.save()                # R72: its own reinit goes with its transaction
        self.errors = list(self.remote_frame.errors)
        self.show_errors()
        if self.remote_frame.reinit_sent:
            self._need_reinit_gpio = False              # the frame's transaction re-inits after its cfg.set
        if not self._need_reinit_gpio:
            return saved
        if self._gpio is not None:
            core_link.call(self._root_win_ref, 'gpio.reinit')    # the core takes the stored pins next round
        self._need_reinit_gpio = False
        return True

    def destroy_win(self):
        try:
            self.after_cancel(self._live_after)
        except (tk.TclError, AttributeError, ValueError):
            pass                    # the live tick ran out already or the page never started one
        if hasattr(self.pin_setup_win, 'destroy_win'):
            self.pin_setup_win.destroy_win()
        self.destroy()
