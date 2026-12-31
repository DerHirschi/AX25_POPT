"""
R72 PRIO 106 (sketch SKIZZE_FERN_GPIO.md 1 and 7, PRP_GPIO.md 5 and 6): frame "Remote GPIO (peer stations)" on the
settings page GPIO (gui/settings/guiGPIO_Settings.py). Logic and checks: the Tk-free gui/settings/gpio_remote_model.py.

- "Allow remote GPIO" = prp_cfg['ui_gpio_enabled'] (off by default), a warning question before it goes on.
- One pin at a time (a pin chooser, no table: no scrolling at 1280 x 720): read / switch remotely, the limits, the
  name, and the same for MQTT; next to it that the start value is the rest value.
- Why remote_set / mqtt_switch cannot be ticked: remote_gpio.release_problems with the inputs of the core's computer
  from the facade - gpio.pin_live per pin and ext.dw_gpio_pins, both slow queries, asked asynchronously
  (core_link.query_then; test_gui_slow_query_async). Until they answered the line says not checked yet, and only the
  reasons already known refuse a tick.
- 'unknown' (pin state not readable) can be confirmed at the core's computer: "Release anyway ..." with a clear
  warning, stronger for the usual bus pins (remote_gpio.USUAL_BUS_PINS); saved as taken_despite 'unknown'
  (remote_gpio.confirm_unknown). R74 L3: taken back with remote_set off on saving, or with "Take confirmation
  back" (remote_gpio.withdraw_unknown), both only there. taken_despite is otherwise kept exactly as stored.
- From the remote GUI only closing (core rule net_admin.gpio_local_only_hits): what is off stays greyed, limits may
  only go down; the one-line reason says so.
- Sensors (R72 list check #6/D3): one sensor at a time in the last row of the pin grid - the chooser, "read
  remotely" and for 1-Wire the BCM pin of its bus, with its value and how many of NSENS_MAX are released. Names,
  kinds and values come from the facade query gpio.remote_sensors (admin, local only; the GUI never reads the
  sensor store, S2); without its answer (remote GUI, no core) only the released ones of the config, which can be
  withdrawn there. Saved into gpio_cfg['remote_sensors'] (True / {'remote_read': True, 'pin': n} / False).
- Keys and rights stay where they are: buttons to Settings > PRP ("PRP over UI") and to the
  UserDB tab "Remote Rights" (the only place for gpio.read / gpio.set; not the level editor).
Saved with the settings window (save, OK) through the window's config transaction (cfg_tx).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.logger_config import logger
from gui.guiMain.ask_again import AskAgain, after_again
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import core_link
from gui.settings import gpio_remote_model as model
from gui.settings.cfg_write import cfg_tx
from gui.settings.port_settings.common import state_color

STATUS_WRAP = 900
ENTRY_NUM = 7
ENTRY_NAME = 8          # 8 bytes at most (NAME_MAX)
GAP = 4                 # between the columns of the pin grid (Ukrainian in the narrow room, vps fonts; GUI-2-101:
#                         UK in awdark with 10 % wider fonts was 10 px too wide at 5, with side padding 8)


class RemoteGpioFrame(ttk.LabelFrame):
    def __init__(self, parent, tab, has_device=True):
        self._tab = tab
        self._get = tab._get
        ttk.LabelFrame.__init__(self, parent, text=self._get('rg_s_frame'), padding=(4, 4))
        self._has_device = bool(has_device)
        self._remote = self._is_remote()
        self._forms = {}                    # entry name -> form (the pins the user looked at)
        self._confirmed = set()             # entry names released despite 'unknown' in this window
        self._withdrawn = set()             # R74 L3: entry names whose stored 'unknown' goes on saving
        self._live = {}                     # BCM -> answer of gpio.pin_live or model.LIVE_PENDING
        self._dw_report = None
        self._current = ''
        self.errors = []
        self.reinit_sent = False
        cfg = tab.cfg_view()
        self._gpio_cfg = dict(cfg.get_gpio_cfg() or {})
        self._prp_cfg = dict(cfg.prp_cfg or {})
        self._pins = model.pins(self._gpio_cfg)
        self._labels = {f'BCM {bcm}' + ('' if [b for _n, b in self._pins].count(bcm) == 1 else f' ({name})'): name
                        for name, bcm in self._pins}
        self._onewire = () if self._remote else self._read_onewire()
        self._sens_rows, self._sens_max, self._sens_one, self._sens_complete = \
            model.sensor_rows(None, self._gpio_cfg.get(model.SENSORS_KEY))
        self._sens_forms = {}               # sensor name -> (released, pin) as changed in this window
        self._sens_current = ''
        self._sens_note = ''
        self._build()
        self._ask_dw_report()
        self._ask_sensors()
        if self._pins:
            self._pin_box.current(0)
            self._load(self._pins[0][0])
        self._show_status()

    # ------------------------------------------------------------------ build
    def _build(self):
        get = self._get
        self.columnconfigure(0, weight=1)
        top = ttk.Frame(self)
        top.grid(row=0, column=0, sticky='ew')
        self._enable_var = tk.BooleanVar(value=self._prp_cfg.get('ui_gpio_enabled') is True)
        self._enable_chk = ttk.Checkbutton(top, text=get('rg_s_enable'), variable=self._enable_var,
                                           command=self._enable_clicked)
        self._enable_chk.grid(row=0, column=0, sticky='w')
        ttk.Button(top, text=get('rg_s_keys'), command=self._open_keys).grid(row=0, column=1, padx=(12, 0))
        ttk.Button(top, text=get('rg_s_rights'), command=self._open_rights).grid(row=0, column=2, padx=(6, 0))
        self._ui_off = ttk.Label(self, text='', foreground=state_color(self, 'wait'), wraplength=STATUS_WRAP,
                                 justify='left')
        if self._prp_cfg.get('ui_enabled') is not True:
            self._ui_off.configure(text=get('rg_s_ui_off'))
            self._ui_off.grid(row=7, column=0, sticky='w')

        grid = ttk.Frame(self)
        grid.grid(row=1, column=0, sticky='w', pady=(4, 0))
        self._vars = {key: tk.BooleanVar(value=False) for key in model.SWITCHES}
        self._vars.update({key: tk.StringVar(value='') for key in model.NUMBERS + model.NAMES})
        ttk.Label(grid, text=get('rg_s_pin')).grid(row=0, column=0, sticky='w')
        self._pin_box = ttk.Combobox(grid, values=list(self._labels), state='readonly', width=8)
        self._pin_box.grid(row=0, column=1, sticky='w', padx=(4, GAP))
        self._pin_box.bind('<<ComboboxSelected>>', self._pin_chosen)
        self._checks = {}
        self._entries = {}
        for col, (key, text) in enumerate((('remote_read', 'rg_s_read'), ('remote_set', 'rg_s_set'))):
            self._checks[key] = ttk.Checkbutton(grid, text=get(text), variable=self._vars[key],
                                                command=lambda k=key: self._switch_clicked(k))
            self._checks[key].grid(row=0, column=2 + col, sticky='w', padx=(0, GAP))
        self._field(grid, 0, 4, 'remote_name', ENTRY_NAME)
        self._field(grid, 1, 0, 'remote_max_s', ENTRY_NUM)
        self._field(grid, 1, 2, 'remote_pulse_ms', ENTRY_NUM)
        for col, (key, text) in enumerate((('mqtt_read', 'rg_s_mqtt_read'), ('mqtt_switch', 'rg_s_mqtt_switch'))):
            self._checks[key] = ttk.Checkbutton(grid, text=get(text), variable=self._vars[key],
                                                command=lambda k=key: self._switch_clicked(k))
            self._checks[key].grid(row=2, column=col, sticky='w', padx=(0, GAP), columnspan=1 + (1 - col))
        self._field(grid, 2, 2, 'mqtt_max_s', ENTRY_NUM)
        self._field(grid, 2, 4, 'mqtt_name', ENTRY_NAME)
        self._build_sensors(grid, 3)

        self._rest = ttk.Label(self, text='', wraplength=STATUS_WRAP, justify='left')
        self._rest.grid(row=2, column=0, sticky='w', pady=(4, 0))
        ttk.Label(self, text=get('rg_s_zero_hint'), wraplength=STATUS_WRAP, justify='left',
                  foreground=state_color(self, 'off')).grid(row=3, column=0, sticky='w')
        bottom = ttk.Frame(self)
        bottom.grid(row=4, column=0, sticky='ew', pady=(2, 0))
        bottom.columnconfigure(0, weight=1)
        self._status = ttk.Label(bottom, text='', wraplength=STATUS_WRAP - 180, justify='left')
        self._status.grid(row=0, column=0, sticky='w')
        self._confirm_btn = ttk.Button(bottom, text=get('rg_s_confirm'), command=self._confirm_unknown)
        self._confirm_btn.grid(row=0, column=1, sticky='e', padx=(8, 0))
        self._withdraw_btn = ttk.Button(bottom, text=get('rg_s_withdraw'), command=self._withdraw_unknown)
        self._withdraw_btn.grid(row=0, column=2, sticky='e', padx=(8, 0))
        self._errors = ttk.Label(self, text='', wraplength=STATUS_WRAP, justify='left')
        self._errors.grid(row=5, column=0, sticky='w')
        self._tab.set_error_label(self._errors)
        if self._remote:
            ttk.Label(self, text=get('rg_s_remote'), wraplength=STATUS_WRAP, justify='left',
                      foreground=state_color(self, 'wait')).grid(row=6, column=0, sticky='w')
        if not self._pins:
            self._pin_box.configure(values=[get('rg_s_no_pins')])
            self._pin_box.current(0)
            for widget in list(self._checks.values()) + list(self._entries.values()) + [self._pin_box]:
                widget.state(['disabled'])
        self._add_tips()
        self._greys()

    # R74 H1 (GUI audit R72): what each switch and field does, in a tooltip (cfg/string_tab_remote_gpio_tips.py)
    TIPS = (('remote_read', 'rg_t_read'), ('remote_set', 'rg_t_set'), ('remote_name', 'rg_t_name'),
            ('remote_max_s', 'rg_t_max_on'), ('remote_pulse_ms', 'rg_t_max_pulse'), ('mqtt_read', 'rg_t_mqtt_read'),
            ('mqtt_switch', 'rg_t_mqtt_switch'), ('mqtt_max_s', 'rg_t_mqtt_max'), ('mqtt_name', 'rg_t_mqtt_name'))

    def _add_tips(self):
        self._tips = {}
        widgets = dict(self._checks, **self._entries)
        for key, text in self.TIPS:
            self._tips[key] = Tooltip(widgets[key], self._get(text))
        for key, widget, text in (('enable', self._enable_chk, 'rg_t_enable'),
                                  ('sensor', self._sens_box, 'rg_t_sensor'),
                                  ('sens_read', self._sens_chk, 'rg_t_sens_read'),
                                  ('sens_pin', self._sens_pin, 'rg_t_sens_pin'),
                                  ('confirm', self._confirm_btn, 'rg_t_confirm')):
            self._tips[key] = Tooltip(widget, self._get(text))

    def _build_sensors(self, grid, row):
        """ #6/D3: sensor chooser, release, 1-Wire pin, value and count - one row of the pin grid (no scroll) """
        get = self._get
        ttk.Label(grid, text=get('rg_s_sensor')).grid(row=row, column=0, sticky='w', pady=(4, 0))
        # the chooser over two columns: a 1-Wire name has 21 characters (1wire-28-000000000001)
        self._sens_box = ttk.Combobox(grid, values=[], state='readonly', width=21)
        self._sens_box.grid(row=row, column=1, columnspan=2, sticky='w', padx=(4, GAP), pady=(4, 0))
        self._sens_box.bind('<<ComboboxSelected>>', self._sens_chosen)
        self._sens_var = tk.BooleanVar(value=False)
        self._sens_chk = ttk.Checkbutton(grid, text=get('rg_s_read'), variable=self._sens_var,
                                         command=self._sens_clicked)
        self._sens_chk.grid(row=row, column=3, sticky='w', padx=(0, GAP), pady=(4, 0))
        pin = ttk.Frame(grid)
        pin.grid(row=row, column=4, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Label(pin, text=get('rg_s_sens_pin')).pack(side='left')
        self._sens_pin = ttk.Combobox(pin, values=[], state='readonly', width=4)
        self._sens_pin.pack(side='left', padx=(4, 0))
        self._sens_pin.bind('<<ComboboxSelected>>', lambda _e=None: self._sens_pin_chosen())
        # value, count and note on a line of their own (wraps; the row above keeps the width of the pin grid)
        self._sens_info = ttk.Label(grid, text='', wraplength=STATUS_WRAP - 100, justify='left')
        self._sens_info.grid(row=row + 1, column=0, columnspan=6, sticky='w')
        # R73 R6: the short "released ones only" in the line, why in the tooltip
        self._sens_tip = Tooltip(self._sens_info, lambda: '' if self._sens_complete else self._get(
            'rg_s_sens_partial_tip'))
        self._fill_sensors()

    def _field(self, grid, row, col, key, width):
        ttk.Label(grid, text=self._get(model.FIELD_KEY[key])).grid(row=row, column=col, sticky='w')
        entry = ttk.Entry(grid, textvariable=self._vars[key], width=width)
        entry.grid(row=row, column=col + 1, sticky='w', padx=(4, GAP), pady=1)
        entry.bind('<FocusOut>', lambda _e=None: self._show_status())
        self._entries[key] = entry

    def _greys(self):
        """ remote GUI: what is off cannot be switched on (the core refuses it); the global switch the same """
        if not self._remote:
            return
        if not self._enable_var.get():
            self._enable_chk.state(['disabled'])
        if self._pins:
            for key in model.SWITCHES:
                self._checks[key].state(['disabled'] if not self._vars[key].get() else ['!disabled'])
        self._confirm_btn.state(['disabled'])

    # ------------------------------------------------------------------ core's computer
    def _is_remote(self) -> bool:
        try:
            return bool(core_link.remote(self._tab))
        except Exception:       # noqa: BLE001 - no client: this computer
            return False

    @staticmethod
    def _read_onewire():
        """ the 1-Wire pins of this computer (the GUI runs at the core's); not readable: None = every pin unknown """
        try:
            from poptGPIO.remote_gpio import onewire_pins
            return onewire_pins()
        except Exception as ex:     # noqa: BLE001 - fail closed: 'unknown'
            logger.warning(f'GPIO settings: 1-Wire pins not read ({type(ex).__name__})')
            return None

    def _ask_dw_report(self):
        """ ext.dw_gpio_pins, a slow query: asynchronously (its answer is job_done.result) """
        def done(ok, error, answer=None):
            got = ok and answer is not None and hasattr(answer, 'get')
            self._dw_report = answer if got else str(error or core_link.NO_CORE)
            self._show_status()
            self._again_for('dw', got, self._ask_dw_report)     # NETMAP-LEER (R73): no answer - asked again
        if not core_link.query_then(self._tab, 'ext.dw_gpio_pins', done):
            self._dw_report = core_link.NO_CORE

    def _ask_sensors(self):
        """ gpio.remote_sensors (admin, read only, R83 GCV-29: also in the remote GUI): the names, kinds and values
        of the store - the same list on both sides; releasing stays at the core's computer (core rule) """

        def done(ok, _error, answer=None):
            got = ok and hasattr(answer, 'get')
            if got:
                self._sens_rows, self._sens_max, self._sens_one, self._sens_complete = \
                    model.sensor_rows(answer, self._gpio_cfg.get(model.SENSORS_KEY))
            self._fill_sensors()
            self._again_for('sensors', got, self._ask_sensors)  # NETMAP-LEER (R73): no answer - asked again
        core_link.query_then(self._tab, 'gpio.remote_sensors', done)

    def _ask_live(self, bcm):
        """ gpio.pin_live, a slow query: once per pin, asynchronously; no answer = not known ('unknown') """
        if bcm in self._live:
            return
        self._live[bcm] = model.LIVE_PENDING

        def done(ok, _error, answer=None):
            got = ok and isinstance(answer, str)
            self._live[bcm] = answer if got else None
            self._show_status()
            self._again_for(('live', bcm), got, lambda: self._ask_live_again(bcm))
        if not core_link.query_then(self._tab, 'gpio.pin_live', done, pin=bcm):
            self._live[bcm] = None

    def _again_for(self, key, answered: bool, ask):
        """ NETMAP-LEER (R73): a query without answer is 'unknown' (shown so) and asked again after a growing
            wait; an answer ends it """
        agains = self.__dict__.setdefault('_agains', {})
        again = agains.setdefault(key, AskAgain())
        if answered:
            again.answered()
        else:
            after_again(self, again, ask)

    def _ask_live_again(self, bcm):
        if self._live.get(bcm) is None:     # still unknown (an answer in between ends it)
            self._live.pop(bcm, None)
            self._ask_live(bcm)

    # ------------------------------------------------------------------ pins
    def _bcm(self, name):
        return dict(self._pins).get(name)

    def _stored(self, name) -> dict:
        conf = self._gpio_cfg.get(name)
        return dict(conf) if hasattr(conf, 'get') else {}

    def _conf(self, name) -> dict:
        """ the entry as it would be saved: with the confirmation of this window, or without the stored one
            (R74 L3) """
        from poptGPIO.remote_gpio import confirm_unknown, withdraw_unknown
        conf = self._stored(name)
        if name in self._withdrawn:
            return withdraw_unknown(conf)
        return confirm_unknown(conf) if name in self._confirmed else conf

    def _read_form(self) -> dict:
        return {key: var.get() for key, var in self._vars.items()}

    def _load(self, name):
        self._current = name
        form = self._forms.get(name) or model.form_of(self._stored(name))
        for key, var in self._vars.items():
            var.set(form.get(key, model.DEFAULTS.get(key)))
        self._ask_live(self._bcm(name))
        self._rest.configure(text=self._get(model.rest_key(self._stored(name))))
        self._greys()

    def _keep(self):
        if self._current:
            self._forms[self._current] = self._read_form()

    def _pin_chosen(self, _event=None):
        name = self._labels.get(self._pin_box.get())
        if not name or name == self._current:
            return
        self._keep()
        self._load(name)
        self._show_status()

    def select_bcm(self, bcm):
        """ the page's table selected a pin: show it here too """
        for label, name in self._labels.items():
            if self._bcm(name) == bcm:
                self._pin_box.set(label)
                self._pin_chosen()
                return

    # ------------------------------------------------------------------ sensors
    def _sens_row(self, name):
        return next((r for r in self._sens_rows if r['name'] == name), None)

    def _sens_form(self, name):
        row = self._sens_row(name) or {}
        return self._sens_forms.get(name, (bool(row.get('released')), row.get('pin', model.PIN_NONE)))

    def _fill_sensors(self):
        names = [r['name'] for r in self._sens_rows]
        if not names:
            self._sens_box.configure(values=[self._get('rg_s_sens_none')])
            self._sens_box.current(0)
            self._sens_current = ''
        else:
            self._sens_box.configure(values=names)
            current = self._sens_current if self._sens_current in names else names[0]
            self._sens_box.set(current)
            self._sens_current = ''
            self._sens_load(current)
        self._sens_show()

    def _sens_load(self, name):
        self._sens_current = name
        released, _pin = self._sens_form(name)
        self._sens_var.set(released)
        self._sens_note = ''

    def _sens_chosen(self, _event=None):
        name = self._sens_box.get()
        if self._sens_row(name) is not None and name != self._sens_current:
            self._sens_load(name)
            self._sens_show()

    def _sens_clicked(self):
        """ release or withdraw the sensor shown; more than max (NSENS_MAX) is refused at once """
        name = self._sens_current
        if not name:
            self._sens_var.set(False)
            return
        want = bool(self._sens_var.get())
        _was, pin = self._sens_form(name)
        self._sens_note = ''
        if want and model.released_count(self._sens_rows, dict(self._sens_forms, **{name: (False, pin)})) \
                >= self._sens_max:
            self._sens_var.set(False)
            self._sens_note = self._get('rg_s_sens_full').format(self._sens_max)
        else:
            self._sens_forms[name] = (want, pin)
        self._sens_show()

    def _sens_pin_chosen(self):
        name = self._sens_current
        text = self._sens_pin.get()
        if name:
            released, _pin = self._sens_form(name)
            self._sens_forms[name] = (released, int(text) if text.isdigit() else model.PIN_NONE)
            self._sens_show()

    def _sens_show(self):
        """ the pin chooser (1-Wire only), the value and the count; the remote GUI can only withdraw """
        row = self._sens_row(self._sens_current)
        released, pin = self._sens_form(self._sens_current) if row else (False, model.PIN_NONE)
        choices = model.pin_choices(row, self._sens_one) if row else []
        self._sens_pin.configure(values=['-'] + [str(p) for p in choices])
        self._sens_pin.set(str(pin) if pin != model.PIN_NONE else '-')
        self._sens_pin.state(['!disabled' if choices and not self._remote else 'disabled'])
        if row is None or (self._remote and not released):
            self._sens_chk.state(['disabled'])
        else:
            self._sens_chk.state(['!disabled'])
        self._sens_box.state(['!disabled' if self._sens_rows else 'disabled'])
        parts = []
        if row is not None and row.get('value') is not None:
            parts.append(self._get('rg_s_sens_value').format(row['value']))
        parts.append(self._get('rg_s_sens_count').format(
            model.released_count(self._sens_rows, self._sens_forms), self._sens_max))
        if not self._sens_complete:     # R73 (gap audit R6): without the core's answer only the released ones
            parts.append(self._get('rg_s_sens_partial'))
        if self._sens_note:
            parts.append(self._sens_note)
        self._sens_info.configure(text='  '.join(parts),
                                  foreground=state_color(self, 'down' if self._sens_note else 'off'))

    def _sensors_new(self, stored_gpio):
        return model.sensors_new((stored_gpio or {}).get(model.SENSORS_KEY), self._sens_forms)

    # ------------------------------------------------------------------ checks
    def _problems(self):
        """ (pending, remote reasons, mqtt reasons) of the pin shown, as the form has it now """
        name = self._current
        values = {key: bool(self._vars[key].get()) for key in model.SWITCHES}
        cfg = self._tab.cfg_view()
        gpio_cfg = dict(self._gpio_cfg)
        gpio_cfg[name] = model.merged(self._conf(name), values)
        try:
            return model.problems(self._conf(name), values, gpio_cfg, cfg.get_automation_rules_cfg(),
                                  cfg.get_port_CFGs(), cfg.get_ext_process_cfg(), self._dw_report,
                                  self._live.get(self._bcm(name), model.LIVE_PENDING), self._onewire)
        except Exception as ex:     # noqa: BLE001 - a config not readable: the GPIO side checks again
            logger.warning(f'GPIO settings: remote release not checked: {ex!r}')
            return True, [], []

    def _switch_clicked(self, key):
        """ a release ticked: refused at once for a known reason; switch needs read (and is cleared with it) """
        var = self._vars[key]
        pair = {'remote_read': 'remote_set', 'mqtt_read': 'mqtt_switch'}
        if key in pair and not var.get():
            self._vars[pair[key]].set(False)
        if key in ('remote_set', 'mqtt_switch') and var.get():
            need = {'remote_set': 'remote_read', 'mqtt_switch': 'mqtt_read'}[key]
            had = self._vars[need].get()
            self._vars[need].set(True)
            _pending, why, mqtt = self._problems()
            if why if key == 'remote_set' else [w for w in mqtt if w != 'mqtt_no_read']:
                var.set(False)                  # a known reason: not ticked (the line below says why)
                self._vars[need].set(had)
        self._show_status()

    def _show_status(self):
        if not self._pins or not self._current:
            self._status.configure(text='')
            self._confirm_btn.grid_remove()
            self._withdraw_btn.grid_remove()
            return
        pending, why, mqtt = self._problems()
        lines = []
        if why:
            lines.append(self._get('rg_s_why').format(model.why_text(why, self._get)))
        else:
            lines.append(self._get('rg_s_free'))
        if self._vars['mqtt_read'].get() and [w for w in mqtt if w != 'mqtt_no_read']:
            lines.append(self._get('rg_s_why_mqtt').format(model.why_text(mqtt, self._get)))
        if self._current in self._confirmed:
            lines.append(self._get('rg_s_confirmed'))
        if self._current in self._withdrawn:
            lines.append(self._get('rg_s_withdrawn'))
        if pending:
            lines.append(self._get('rg_s_wait'))
        self._status.configure(text='  '.join(lines),
                               foreground=state_color(self, 'down' if why else ('wait' if pending else 'up')))
        if 'unknown' in why and not self._remote:
            self._confirm_btn.grid()
        else:
            self._confirm_btn.grid_remove()
        self._show_withdraw()

    def _show_withdraw(self):
        """ R74 L3: the button only at the core's computer and only while 'unknown' is stored for the pin """
        name = self._current
        if name and not self._remote and model.taken_unknown(self._stored(name)) and name not in self._withdrawn:
            self._withdraw_btn.grid()
        else:
            self._withdraw_btn.grid_remove()

    def _withdraw_unknown(self):
        """ R74 L3 (b): the stored "release anyway" goes on saving (remote_gpio.withdraw_unknown); switching from
            remote goes off with it - without the confirmation the pin is not released """
        name = self._current
        if self._remote or not name or not model.taken_unknown(self._stored(name)):
            return
        self._confirmed.discard(name)
        self._withdrawn.add(name)
        self._vars['remote_set'].set(False)
        self._show_status()

    def _confirm_unknown(self):
        """ the sysop releases the pin although its state cannot be read (only here, at the core's computer) """
        name, bcm = self._current, self._bcm(self._current)
        if self._remote or not name:
            return
        text = self._get('rg_s_confirm_warn').format(pin=bcm)
        bus = model.bus_of(bcm)
        if bus:
            text = self._get('rg_s_confirm_bus').format(pin=bcm, bus=bus) + '\n\n' + text
        if not self._ask(text, icon='warning'):
            return
        self._confirmed.add(name)
        self._withdrawn.discard(name)
        self._show_status()

    def _enable_clicked(self):
        if self._enable_var.get() and self._prp_cfg.get('ui_gpio_enabled') is not True:
            if not self._ask(self._get('rg_s_enable_warn'), icon='warning'):
                self._enable_var.set(False)

    def _ask(self, text, icon='question') -> bool:
        try:
            return bool(messagebox.askyesno(self._get('rg_s_frame'), text, icon=icon, parent=self))
        except tk.TclError:
            return False

    # ------------------------------------------------------------------ elsewhere
    def _open_keys(self):
        """ the pair keys of PRP over UI: Settings > PRP (no second key store) """
        win = getattr(self._tab, '_root_win_ref', None)
        show = getattr(win, 'show_tab', None)
        if callable(show):
            show('prp_settings')

    def _open_rights(self):
        """ gpio.read / gpio.set: the UserDB tab "Remote Rights" (they are explicit rights per call, the level
        editor has none of them - list check R72 #4/D2); no second list of rights """
        # R73: in front of the settings window, a reason instead of a silent button (gui/settings/open_from_page)
        from gui.settings import open_from_page
        open_from_page.open_window(self._tab, 'open_user_db_win', tab='rights', front='userdb_win',
                                   what=self._get('rg_s_rights').rstrip(' …'))

    # ------------------------------------------------------------------ save
    def _all_forms(self) -> dict:
        self._keep()
        return dict(self._forms)

    def has_changes(self) -> bool:
        if bool(self._enable_var.get()) != (self._prp_cfg.get('ui_gpio_enabled') is True):
            return True
        if self._confirmed or self._withdrawn or self._sensors_new(self._gpio_cfg) is not None:
            return True
        for name, form in self._all_forms().items():
            values, _errors = model.check(form, self._bcm(name), self._stored(name), self._remote)
            if model.changed(self._stored(name), {k: v for k, v in values.items() if v is not None}):
                return True
        return False

    def errors_of(self, stored_gpio) -> tuple:
        """ ({entry name: new entry}, errors) of every pin the user looked at, against the stored entries """
        new, errors = {}, []
        for name, form in self._all_forms().items():
            bcm = self._bcm(name)
            old = stored_gpio.get(name) if hasattr(stored_gpio.get(name), 'get') else {}
            values, errs = model.check(form, bcm, old, self._remote)
            errors += errs
            if errs:
                continue
            before = model.form_of(old)
            conf = self._conf(name)
            if not self._remote and not values['remote_set'] and model.taken_unknown(conf) \
                    and name not in self._confirmed:
                # R74 L3 (a): remote switching off - a stored confirmation goes with it, next time it is asked
                # again; one given in this window (the sysop just said so) stays
                from poptGPIO.remote_gpio import withdraw_unknown
                conf = withdraw_unknown(conf)
            taken_changed = conf.get('taken_despite') != (old.get('taken_despite') if hasattr(old, 'get') else None)
            if (values['remote_set'] and not before['remote_set']) or \
                    (values['mqtt_switch'] and not before['mqtt_switch']) or name in self._confirmed:
                gpio_cfg = dict(stored_gpio)
                gpio_cfg[name] = model.merged(conf, values)
                cfg = self._tab.cfg_view()
                _pending, why, mqtt = model.problems(
                    conf, values, gpio_cfg, cfg.get_automation_rules_cfg(), cfg.get_port_CFGs(),
                    cfg.get_ext_process_cfg(), self._dw_report, self._live.get(bcm, model.LIVE_PENDING),
                    self._onewire)
                block = (why if values['remote_set'] and not before['remote_set'] else []) + \
                        ([w for w in mqtt if w != 'mqtt_no_read'] if values['mqtt_switch'] and
                         not before['mqtt_switch'] else [])
                if block:
                    errors.append(('remote_set', 'rg_s_err_why', (bcm, model.why_text(
                        sorted(set(block), key=block.index), self._get))))
                    continue
            if model.changed(old, values) or taken_changed:
                new[name] = model.merged(conf if taken_changed else old, values)
        return new, errors

    def save(self) -> bool:
        """ writes the releases and the switch into the window's transaction; False: nothing changed or errors
            (self.errors, shown on the page) """
        self.errors = []
        self.reinit_sent = False
        with cfg_tx(self._tab) as tx:
            stored_gpio = dict(tx.get_gpio_cfg() or {})
            new, errors = self.errors_of(stored_gpio)
            for name, conf in new.items():
                if model.unlimited_question(stored_gpio.get(name), conf) and not self._ask(
                        self._get('rg_s_unlimited').format(pin=self._bcm(name)), icon='warning'):
                    errors.append(('remote_max_s', 'rg_s_err_unlimited', (self._bcm(name),)))
            if errors:
                self.errors = errors
                return False
            saved = False
            prp = dict(tx.prp_cfg or {})
            want = bool(self._enable_var.get())
            if (prp.get('ui_gpio_enabled') is True) != want:
                prp['ui_gpio_enabled'] = want
                tx.set_prp_cfg(prp)
                saved = True
            sensors = self._sensors_new(stored_gpio)
            if sensors is not None:
                stored_gpio[model.SENSORS_KEY] = sensors     # the PRP layout follows by itself (its crc), no reinit
            if new:
                stored_gpio.update(new)
            if new or sensors is not None:
                tx.set_gpio_cfg(stored_gpio)
                saved = True
            if new and self._has_device:
                tx.call('gpio.reinit')              # the GPIO part reads its pins at the (re)init
                self.reinit_sent = True
        if saved:
            self._after_save(stored_gpio, prp)
        return saved

    def _after_save(self, gpio_cfg, prp_cfg):
        """ the saved state is the new base (the mirror has it once the core answered): nothing pending, the
            confirmations are in the entries now """
        self._gpio_cfg = dict(gpio_cfg)
        self._prp_cfg = dict(prp_cfg)
        self._forms.clear()
        self._confirmed.clear()
        self._withdrawn.clear()
        for row in self._sens_rows:                 # the saved releases are the rows' state now
            if row['name'] in self._sens_forms:
                row['released'], row['pin'] = self._sens_forms[row['name']]
        self._sens_forms.clear()
        self._sens_show()
        if self._current:
            self._load(self._current)
        self._show_status()
