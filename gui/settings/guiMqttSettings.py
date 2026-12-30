"""
Settings page "MQTT / Home Assistant" (R72 PRIO 107 step 6, user decision N195; DEV-Web/berichte/SKIZZE_MQTT_HA.md).
GUI module auto, navigation group services after the notifications.

Logic in gui/settings/mqtt_model.py (Tk-free); texts from cfg/string_tab_mqtt.py (11 languages), config from
cfg/mqtt_cfg.py. Like the notification page: the master switch on top, three inner tabs (connection, Home Assistant,
commands), the long texts as ⓘ tooltips, no scroll bar (KOORDINATION round 40).
* The password is never shown: only "set" / "not set"; a new one is typed in a dialog with hidden input and taken
  over when saving (gui/settings/notify: the bot token).
* Remote GUI: 'MQTT on' and 'Accept commands' can only be switched off there (core rule
  core/ui_port/net_admin.OPEN_LOCAL_ONLY): while off they are grey, a line says why.
* Switching commands on asks first (whoever reaches the broker can then switch released GPIO outputs).
Saved with cfg_tx (cfg.set of the area mqtt_cfg); the MQTT service reloads on the change by itself.
"""
import copy
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.gui_classes.guiCL_ask import ask_string
from gui.gui_classes.guiCL_bind import trace_owned
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import core_link
from gui.settings import mqtt_model as mm
from gui.settings.cfg_write import cfg_tx
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.settings_base import SettingsTab

WRAP = 760
ENTRY_LONG = 32
ENTRY_MID = 24
ENTRY_SHORT = 7
GAP = 16


class MqttSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = self.cfg_view().get_mqtt_cfg()
        self._form = mm.form_from_cfg(self._cfg)
        self._password = mm.KEEP
        self._tooltips = []
        self._vars = {}
        self._widgets = {}
        self._remote_gui = self._is_remote()
        self._build()
        self._show_password()
        self._greys()
        self._show_hints()
        self._ask_paho()

    # ------------------------------------------------------------------ build
    def _build(self):
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill='x')
        self._check(top, 'enabled', command=self._changed).grid(row=0, column=0, sticky='w')
        info_icon(top, self._get('mqtt_s_note')).grid(row=0, column=1, sticky='w', padx=(6, 0))
        self._remote_label = ttk.Label(top, text='', wraplength=WRAP, justify='left',
                                       foreground=state_color(self, 'wait'))
        if self._remote_gui:
            # R5 (GUI-2>KOORDINATION-246): also the step-up and the CA file, in the same label (no new row)
            self._remote_label.configure(text=self._get('mqtt_s_remote') + ' ' + self._get('mqtt_s_remote_net'))
            self._remote_label.grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 0))
        # R83 (user decision: paho-mqtt optional, offered by the installer): the core says whether its Python has
        # paho (mqtt.paho) - without it MQTT cannot start; the line names the pip command for the core's venv
        self._paho_label = ttk.Label(top, text='', wraplength=WRAP, justify='left')
        self._paho_label.grid(row=2, column=0, columnspan=2, sticky='w', pady=(2, 0))
        self._paho_label.grid_remove()

        error_label = ttk.Label(self, wraplength=WRAP, justify='left', padding=(10, 4))
        error_label.pack(side='bottom', fill='x')
        self.set_error_label(error_label)
        self._inner = ttk.Notebook(self)
        self._inner.pack(fill='both', expand=True, padx=10)
        self._inner_pages = {}
        for key, build in (('mqtt_s_tab_conn', self._build_connection), ('mqtt_s_tab_ha', self._build_ha),
                           ('mqtt_s_tab_cmd', self._build_commands)):
            page = ttk.Frame(self._inner, padding=(8, 6))
            self._inner.add(page, text=self._get(key))
            self._inner_pages[key] = page
            build(page)

    def _build_connection(self, parent):
        grid = ttk.Frame(parent)
        grid.grid(row=0, column=0, sticky='nw')
        self._entry(grid, 0, 0, 'host', ENTRY_LONG)
        port_row = ttk.Frame(grid)                  # port and TLS together: TLS changes the usual port
        port_row.grid(row=0, column=3, columnspan=2, sticky='w', padx=(4, 0))
        self._entry(grid, 0, 2, 'port', ENTRY_SHORT, holder=port_row)
        self._check(port_row, 'tls', command=self._tls_clicked).pack(side='left', padx=(GAP, 0))
        self._entry(grid, 1, 0, 'tls_ca', ENTRY_LONG)
        self._entry(grid, 2, 0, 'user', ENTRY_MID)
        lbl = ttk.Label(grid, text=self._get('mqtt_s_mqtt_pass') + ':')
        lbl.grid(row=2, column=2, sticky='w')
        self._tip(lbl, self._get_optional('mqtt_s_mqtt_pass_help'))          # H3
        pw = ttk.Frame(grid)
        pw.grid(row=2, column=3, columnspan=2, sticky='w', padx=(4, 0))
        self._pass_label = ttk.Label(pw)
        self._pass_label.pack(side='left')
        self._pass_change = ttk.Button(pw, text=self._get('mqtt_s_pass_change'), command=self._change_password)
        self._pass_change.pack(side='left', padx=(8, 0))
        self._pass_delete = ttk.Button(pw, text=self._get('mqtt_s_pass_delete'), command=self._delete_password)
        self._pass_delete.pack(side='left', padx=(4, 0))
        self._entry(grid, 3, 0, 'client_id', ENTRY_MID)
        self._entry(grid, 3, 2, 'prefix', ENTRY_MID, span=2)
        self._warn_label = ttk.Label(parent, text='', wraplength=WRAP, justify='left',
                                     foreground=state_color(self, 'wait'))
        self._warn_label.grid(row=1, column=0, sticky='w', pady=(6, 0))
        self._prefix_label = ttk.Label(parent, text='', wraplength=WRAP, justify='left')
        self._prefix_label.grid(row=2, column=0, sticky='w')

    def _build_ha(self, parent):
        row = ttk.Frame(parent)
        row.grid(row=0, column=0, sticky='w')
        self._check(row, 'discovery', command=self._changed).grid(row=0, column=0, sticky='w', padx=(0, GAP))
        self._entry(row, 0, 1, 'discovery_prefix', ENTRY_MID)
        self._entry(row, 0, 3, 'publish_interval_s', ENTRY_SHORT)
        ttk.Label(row, text='s').grid(row=0, column=5, sticky='w')
        frame = ttk.LabelFrame(parent, text=self._get('mqtt_s_entities'), padding=(10, 4))
        frame.grid(row=1, column=0, sticky='w', pady=(8, 0))
        half = (len(mm.ENTITIES) + 1) // 2
        for i, name in enumerate(mm.ENTITIES):
            var = tk.BooleanVar(self, value=self._form['entities'][name])
            self._vars[('entities', name)] = var
            field = f'entities.{name}'
            chk = ttk.Checkbutton(frame, text=self._get(mm.label_key(field)), variable=var, command=self._changed)
            chk.grid(row=i % half, column=i // half, sticky='w', padx=(0, GAP))
            self._tip(chk, self._get_optional(mm.help_key(field)))

    def _build_commands(self, parent):
        chk = self._check(parent, 'commands', command=self._commands_clicked)
        chk.grid(row=0, column=0, sticky='w')
        ttk.Label(parent, text=self._get('mqtt_s_cmd_what'), wraplength=WRAP, justify='left').grid(
            row=1, column=0, sticky='w', pady=(6, 0))
        # OPEN_LOCAL_ONLY (core/ui_port/net_admin): on only at the PoPT computer, from afar grey while off
        ttk.Label(parent, text=self._get('mqtt_s_cmd_local'), wraplength=WRAP, justify='left',
                  foreground=state_color(self, 'wait')).grid(row=2, column=0, sticky='w', pady=(6, 0))

    def _check(self, parent, name, command):
        var = tk.BooleanVar(self, value=self._form[name])
        self._vars[name] = var
        chk = ttk.Checkbutton(parent, text=self._get(mm.label_key(name)), variable=var, command=command)
        self._widgets[name] = chk
        self._tip(chk, self._get_optional(mm.help_key(name)))
        return chk

    def _entry(self, parent, row, col, name, width, span=1, holder=None):
        """ label in (row, col) of parent, the entry right of it - or packed into holder (a frame already in
        the grid, for a field with a neighbour) """
        lbl = ttk.Label(parent, text=self._get(mm.label_key(name)) + ':')
        lbl.grid(row=row, column=col, sticky='w', padx=(GAP if col else 0, 0))
        var = tk.StringVar(self, value=self._form[name])
        self._vars[name] = var
        if holder is not None:
            ent = ttk.Entry(holder, textvariable=var, width=width)
            ent.pack(side='left', pady=1)
        else:
            ent = ttk.Entry(parent, textvariable=var, width=width)
            ent.grid(row=row, column=col + 1, columnspan=span, sticky='w', padx=(4, 0), pady=1)
        self._widgets[name] = ent
        help_txt = self._get_optional(mm.help_key(name))
        if name == 'tls_ca' and self._remote_gui:       # R5: a path - from afar only with system access
            help_txt = ' '.join(t for t in (help_txt, self._get('mqtt_s_tls_ca_remote')) if t)
        self._tip(lbl, help_txt)
        self._tip(ent, help_txt)
        trace_owned(self, var, 'write', lambda *_a: self._changed())
        return ent

    def _tip(self, widget, text):
        if text:
            self._tooltips.append(Tooltip(widget, text))

    # ------------------------------------------------------------------ remote GUI
    def _ask_paho(self):
        """ mqtt.paho of the core (local and remote: the core's venv counts); no answer: no line """
        try:
            core_link.query_then(self, 'mqtt.paho', self._paho_answer)
        except Exception:       # noqa: BLE001 - no main window / no client (tests): nothing to show
            return

    def _paho_answer(self, ok, _error=None, answer=None):
        key = mm.paho_note(ok, answer)
        try:
            if not key:
                self._paho_label.grid_remove()
                return
            show_state(self._paho_label, 'down', self._get(key).format(mm.paho_pip(answer)))
            self._paho_label.grid()
        except tk.TclError:     # the page closed before the answer: nothing to show
            pass

    def _is_remote(self) -> bool:
        try:
            return bool(core_link.remote(self))
        except Exception:               # no main window (tests): the local case
            return False

    def _greys(self):
        """ remote GUI: a switch of OPEN_LOCAL_ONLY that is off cannot be switched on (the core refuses it) """
        locked = mm.locked_on(self._cfg, self._remote_gui)
        for name in mm.OPEN_LOCAL_ONLY:
            self._widgets[name].state(['disabled'] if name in locked else ['!disabled'])

    # ------------------------------------------------------------------ form
    def _form_now(self) -> dict:
        form = {name: bool(self._vars[name].get()) for name in mm.BOOL_FIELDS}
        form.update({name: self._vars[name].get() for name in mm.TEXT_FIELDS})
        form['entities'] = {name: bool(self._vars[('entities', name)].get()) for name in mm.ENTITIES}
        return form

    def _changed(self):
        self._show_hints()

    def _show_hints(self):
        call = (self.cfg_view().get_stat_CFG_keys() or [''])[0]
        texts = {key: self._get(key).format(*args) for key, args in mm.hints(self._cfg, self._form_now(),
                                                                             self._password, call)}
        self._warn_label.configure(text=texts.get('mqtt_s_plain_warn', ''))
        self._prefix_label.configure(text=texts.get('mqtt_s_prefix_now', ''))

    def _tls_clicked(self):
        port = self._vars['port'].get()
        new = mm.port_for_tls(port, bool(self._vars['tls'].get()))
        if new != port:
            self._vars['port'].set(new)
        self._changed()

    def _commands_clicked(self):
        if mm.needs_confirm_commands(self._cfg, self._form_now()) and not self._confirm_commands():
            self._vars['commands'].set(False)
        self._changed()

    def _confirm_commands(self) -> bool:
        try:
            return bool(messagebox.askyesno(self._get('mqtt_s_commands'), self._get('mqtt_s_cmd_confirm'),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    # ------------------------------------------------------------------ password (never shown)
    def _show_password(self):
        if self._password is mm.KEEP:
            key = 'mqtt_s_pass_set' if mm.password_set(self._cfg) else 'mqtt_s_pass_unset'
        elif self._password == mm.DELETE:
            key = 'mqtt_s_pass_gone'
        else:
            key = 'mqtt_s_pass_new'
        self._pass_label.configure(text=self._get(key))

    def _change_password(self):
        try:
            value = ask_string(self._get('mqtt_s_mqtt_pass'), self._get('mqtt_s_pass_prompt'), show='*',
                               parent=self)
        except tk.TclError:
            return
        if value:                       # taken as typed: spaces may belong to a password
            self._password = value
            self._show_password()
            self._changed()

    def _delete_password(self):
        if not mm.password_set(self._cfg) and self._password is mm.KEEP:
            return
        try:
            ok = messagebox.askyesno(self._get('mqtt_s_mqtt_pass'), self._get('mqtt_s_pass_delete_confirm'),
                                     icon='warning', default='no', parent=self)
        except tk.TclError:
            return
        if ok:
            self._password = mm.DELETE
            self._show_password()
            self._changed()

    # ------------------------------------------------------------------ SettingsTab
    def error_lines(self) -> list:
        """ "<label>: <text>"; the missing broker is a sentence of its own """
        lines = []
        for field, key, args in self.errors:
            text = self._get(key).format(*args)
            lines.append(text if key == 'mqtt_s_err_no_host' else f"{self._get(mm.label_key(field))}: {text}")
        return lines

    def has_changes(self) -> bool:
        return self._password is not mm.KEEP or mm.has_changes(self.cfg_view().get_mqtt_cfg(), self._form_now())

    def save_config(self) -> bool:
        old = self.cfg_view().get_mqtt_cfg()
        form = self._form_now()
        new, self.errors = mm.collect(old, form, password=self._password)
        self.show_errors()
        if self.errors:
            return False
        if new == old:
            self._password = mm.KEEP
            self._show_password()
            return False
        with cfg_tx(self) as tx:
            tx.set_mqtt_cfg(new)
            self._cfg = copy.deepcopy(tx.get_mqtt_cfg())       # the stored spelling (normalized on the copy)
        self._form = mm.form_from_cfg(self._cfg)
        for name in mm.TEXT_FIELDS:                             # else the page keeps reporting a change
            if self._vars[name].get() != self._form[name]:
                self._vars[name].set(self._form[name])
        self._password = mm.KEEP
        self._show_password()
        self._greys()
        self._show_hints()
        return True
