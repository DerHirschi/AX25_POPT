"""
Settings tab "1-Wire" (K7, only with a 1-Wire bus): text variables $1wire-<n> for temperature
sensors and the read interval.

Values and checks in the Tk-free model gui/settings/onewire_model.py. The sensors are read in a
worker thread that touches no widget; the Tk thread polls for the result (thread rule of
gui/guiToplevelBase.py). Writes only through POPT_CFG.set_1wire_sensor_cfg / set_1wire_loop_timer
and only when the assignment or the interval changed. Class name and import path stay.
"""
import threading
import tkinter as tk
from tkinter import ttk

from cfg.constant import ONE_WIRE_MAP
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings.cfg_write import cfg_tx
from cfg.units import fmt_temperature
from fnc.one_wire_fnc import is_1wire_device, get_all_1wire_paths, get_1wire_temperature, get_max_1wire
from gui.settings import onewire_model as model
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.settings_base import SettingsTab
from gui import fonts

POLL_MS = 150


def read_bus():
    """ Worker thread: ({device path: °C as str or None}, max sensors). No Tk here. """
    if not is_1wire_device():
        return {}, 0
    readings = {}
    for path in get_all_1wire_paths():
        try:
            readings[path] = str(get_1wire_temperature(path)[0])
        except (IndexError, TypeError):
            readings[path] = None
    return readings, int(get_max_1wire())


def read_result(read) -> tuple:
    """ Worker thread: (readings, max sensors, error text). A failing read (no rights on the bus, module
    missing) gives its reason - shown in the tab and logged once per read - instead of looking like
    "no sensor" (AP-10 B9). """
    try:
        readings, max_sensors = read()
    except Exception as ex:
        error = f'{type(ex).__name__}: {ex}'
        logger.warning(f'1-Wire settings: reading the bus failed: {error}')
        return {}, 0, error
    return readings, max_sensors, ''


class OneWireSettings(SettingsTab):
    read_bus = staticmethod(read_bus)       # tests replace it

    def __init__(self, tabctl, root_win=None):
        SettingsTab.__init__(self, tabctl, root_win, padding=(14, 8))
        self._sensors = model.merge_sensors(self.cfg_view().get_1wire_sensor_cfg(), {})
        self._readings = {}
        self._max_sensors = 0
        self._result = None
        self._thread = None
        self._after_id = None
        self._start = (model.mapping(self._sensors), str(self.cfg_view().get_1wire_loop_timer()))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky='we')
        top.columnconfigure(1, weight=1)
        opts = ttk.LabelFrame(top, text=self._get('cfg_ow_title'), padding=(10, 4))
        opts.grid(row=0, column=0, sticky='nw')
        ttk.Label(opts, text=self._get('cfg_ow_timer')).grid(row=0, column=0, sticky='w', padx=(0, 8))
        self._timer_var = tk.StringVar(self, self._start[1])
        ttk.Combobox(opts, textvariable=self._timer_var, values=[str(x) for x in model.LOOP_TIMER_CHOICES],
                     width=6).grid(row=0, column=1, sticky='w')
        buttons = ttk.Frame(opts)
        buttons.grid(row=1, column=0, columnspan=2, sticky='w', pady=(8, 0))
        self._read_btn = ttk.Button(buttons, text=self._get('cfg_ow_read'), command=self.start_read)
        self._read_btn.grid(row=0, column=0)
        ttk.Button(buttons, text=self._get('cfg_ow_remove_missing'), command=self.remove_missing).grid(
            row=0, column=1, padx=(6, 0))
        self._state = ttk.Label(opts, anchor='w')
        self._state.grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        ttk.Label(top, text=ONE_WIRE_MAP, font=fonts.mono(top, 9), justify='left').grid(row=0, column=1, sticky='n',
                                                                                         padx=10)

        ttk.Label(self, text=self._get('cfg_ow_hint'), wraplength=900, justify='left',
                  foreground=state_color(self, 'off')).grid(row=1, column=0, sticky='w', pady=(6, 4))
        body = ttk.Frame(self)
        body.grid(row=2, column=0, sticky='nsew')
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        columns = ('var', 'path', 'value', 'state')
        self._tree = ttk.Treeview(body, columns=columns, show='headings', height=8)
        for col, key, width in (('var', 'cfg_ow_col_var', 140), ('path', 'cfg_ow_col_path', 220),
                                ('value', 'cfg_ow_col_value', 120), ('state', 'cfg_ow_col_state', 160)):
            self._tree.heading(col, text=self._get(key))
            self._tree.column(col, width=width, stretch=col == 'path', anchor='w')
        self._tree.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self._tree.yview)
        scroll.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=scroll.set)
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=3, column=0, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)
        self._fill()
        self.start_read()

    # ------------------------------------------------------------------ reading (thread + poll)
    def start_read(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._result = None
        show_state(self._state, 'wait', self._get('cfg_ow_reading'))
        self._read_btn.configure(state='disabled')
        self._thread = threading.Thread(target=self._read_worker, name='1wire settings read', daemon=True)
        self._thread.start()
        self._after_id = self.after(POLL_MS, self._poll)

    def _read_worker(self):
        self._result = read_result(self.read_bus)

    def _poll(self):
        self._after_id = None
        if self._result is None:
            self._after_id = self.after(POLL_MS, self._poll)
            return
        self._readings, self._max_sensors, error = self._result
        self._sensors = model.merge_sensors(self._sensors, self._readings, self._max_sensors)
        self._read_btn.configure(state='normal')
        if error:               # AP-10 B9: the reason (rights on the bus, module missing), not "no sensor"
            show_state(self._state, 'error', self._get('cfg_ow_read_error').format(error))
        elif not self._readings:
            show_state(self._state, 'off', self._get('cfg_ow_no_sensor'))
        else:
            max_text = str(self._max_sensors) if self._max_sensors else '?'
            show_state(self._state, 'up', self._get('cfg_ow_found').format(len(self._readings), max_text))
        self._fill()

    def destroy(self):
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        SettingsTab.destroy(self)

    # ------------------------------------------------------------------ table
    def _fill(self):
        self._tree.delete(*self._tree.get_children())
        for var, path, value, found in model.rows(self._sensors, self._readings):
            if value is None:
                value_text = ''
            else:
                try:
                    value_text = fmt_temperature(float(value))
                except ValueError:
                    value_text = str(value)
            state = self._get('cfg_ow_found_yes') if found else self._get('cfg_ow_missing')
            self._tree.insert('', tk.END, values=(var, path, value_text, state))

    def remove_missing(self):
        self._sensors = model.remove_missing(self._sensors, self._readings)
        self._fill()

    # ------------------------------------------------------------------ settings window
    def has_changes(self) -> bool:
        return (model.mapping(self._sensors), self._timer_var.get().strip()) != self._start

    def save_config(self) -> bool:
        timer, self.errors = model.check_timer(self._timer_var.get())
        self.show_errors()
        if self.errors:
            return False
        changed = False
        with cfg_tx(self) as tx:
            if model.mapping(self._sensors) != model.mapping(self.cfg_view().get_1wire_sensor_cfg()):
                tx.set_1wire_sensor_cfg(model.merge_sensors(self._sensors, {}))
                changed = True
            if timer != self.cfg_view().get_1wire_loop_timer():
                tx.set_1wire_loop_timer(timer)
                changed = True
        self._start = (model.mapping(self._sensors), str(timer))
        self._timer_var.set(str(timer))
        return changed
