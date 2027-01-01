"""
Port settings, TNC2 emulator (port type TNC2-EMU, DEV-TNC T8) - Tk part.

Tnc2EmuView builds the two field groups (connection of the terminal program, TNC) into a parent frame and
moves values between the widgets and the form dict of tnc2emu_model. The tab (tab.py) creates it when the
port type is TNC2-EMU, calls sync() before it reads the form and set_errors() after collect.
Only the fields of the chosen connection are shown; hints follow the choices at once.
"""
import tkinter as tk
from tkinter import ttk

from ax25.ax25_ports.tnc_emu.config import START_MODES, RADIO_PARAMS, KISS_MODES, SER_BAUDS
from gui.gui_classes.guiCL_bind import trace_owned
from gui.gui_classes.guiCL_info import info_icon
from gui.settings.port_settings import tnc2emu_model as m
from gui.settings.port_settings.common import show_state

TRANSPORT_KEYS = {'tcp': 't2e_tr_tcp', 'pty': 't2e_tr_pty', 'serial': 't2e_tr_serial'}
START_KEYS = {'terminal': 't2e_mode_terminal', 'host': 't2e_mode_host', 'kiss': 't2e_mode_kiss',
              'tapr': 't2e_mode_tapr'}
RP_KEYS = {'virtual': 't2e_rp_virtual', 'port': 't2e_rp_port'}
KISS_KEYS = {'bridge': 't2e_km_bridge', 'virtual': 't2e_km_virtual'}
FIELD_LABELS = dict(transport='t2e_transport', tcp_bind='t2e_tcp_bind', tcp_port='t2e_tcp_port',
                    pty_link='t2e_pty_link', ser_dev='t2e_ser_dev', ser_baud='t2e_ser_baud',
                    ser_format='t2e_ser_format', radio_port='t2e_radio_port', channels='t2e_channels',
                    mycalls='t2e_mycalls', resync_timeout='t2e_resync', tf_text='t2e_tf_text')


class Tnc2EmuView:
    def __init__(self, parent, form: dict, get_text, radio_choices, on_change=None, on_terminal=None,
                 tnc_parent=None, live=('', '')):
        """ on_terminal: opens the TNC terminal window on this port (PRIO 35); no button without it.
        tnc_parent: frame of its own inner tab for the TNC group (user 22.12., settings without scroll bars) """
        self._form = form
        self._get = get_text
        self._on_change = on_change
        self._live = tuple(live or ('', ''))     # L15: (device of the running port, problem)
        self._vars = {}
        self._choice_maps = {}
        self.frame = ttk.Frame(parent)
        self.frame.columnconfigure(0, weight=1)
        self._build_client(self.frame).grid(row=0, column=0, sticky='we', pady=(0, 6))
        tnc_host = self.frame if tnc_parent is None else tnc_parent
        self._build_tnc(tnc_host, radio_choices).grid(row=1 if tnc_parent is None else 0, column=0, sticky='nwe')
        if on_terminal is not None:
            ttk.Button(self.frame, text=self._get('t2e_term_open'), command=on_terminal
                       ).grid(row=2, column=0, sticky='w', pady=(6, 0))
        self._show_transport()
        self._show_kiss_hint()

    # ------------------------------------------------------------------ helpers
    def _label(self, key: str) -> str:
        text = self._get(key)
        return text if text.endswith(':') else f'{text}:'

    def _changed(self, *_args):
        if self._on_change is not None:
            self._on_change()

    def _entry(self, parent, name, row, col, width):
        var = tk.StringVar(parent, value=self._form.get(name, ''))
        self._vars[name] = var
        ttk.Label(parent, text=self._label(FIELD_LABELS[name])).grid(row=row, column=col, sticky='w', pady=3)
        entry = ttk.Entry(parent, textvariable=var, width=width)
        entry.grid(row=row, column=col + 1, sticky='w', padx=(6, 18), pady=3)
        trace_owned(parent, var, 'write', self._changed)
        return entry

    def _combo(self, parent, name, values, keys, row, col, label_key, command=None):
        """ Combobox with translated texts for fixed values; the form keeps the value. """
        texts = [self._get(keys[value]) for value in values]
        self._choice_maps[name] = dict(zip(texts, values))
        var = tk.StringVar(parent, value=self._get(keys.get(self._form.get(name), keys[values[0]])))
        self._vars[name] = var
        ttk.Label(parent, text=self._label(label_key)).grid(row=row, column=col, sticky='w', pady=3)
        box = ttk.Combobox(parent, textvariable=var, values=texts, state='readonly', width=24)
        box.grid(row=row, column=col + 1, sticky='w', padx=(6, 18), pady=3)
        box.bind('<<ComboboxSelected>>', lambda _e=None: (self._changed(), command and command()))
        return box

    def _value(self, name):
        var = self._vars[name]
        value = var.get()
        mapping = self._choice_maps.get(name)
        return mapping.get(value, value) if mapping else value

    # ------------------------------------------------------------------ groups
    def _build_client(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('t2e_grp_client'), padding=(10, 4))
        self._combo(frame, 'transport', m.transports_offered(self._form.get('transport'),
                                                       m.core_env(self._form).get('pty_available')), TRANSPORT_KEYS, 0, 0,
                    't2e_transport',
                    command=self._show_transport)
        self._tr_frames = {}
        tcp = ttk.Frame(frame)
        self._entry(tcp, 'tcp_bind', 0, 0, 18)
        self._entry(tcp, 'tcp_port', 0, 2, 7)
        trace_owned(self.frame, self._vars['tcp_bind'], 'write', lambda *_a: self._show_transport())
        pty = ttk.Frame(frame)
        self._entry(pty, 'pty_link', 0, 0, 30)
        ser = ttk.Frame(frame)
        self._entry(ser, 'ser_dev', 0, 0, 16)
        var = tk.StringVar(ser, value=self._form.get('ser_baud', '9600'))
        self._vars['ser_baud'] = var
        ttk.Label(ser, text=self._label('t2e_ser_baud')).grid(row=0, column=2, sticky='w')
        ttk.Combobox(ser, textvariable=var, values=[str(b) for b in SER_BAUDS], width=7, state='readonly'
                     ).grid(row=0, column=3, sticky='w', padx=(6, 18))
        self._entry(ser, 'ser_format', 1, 0, 5)
        rtscts = tk.BooleanVar(ser, value=bool(self._form.get('ser_rtscts')))
        self._vars['ser_rtscts'] = rtscts
        ttk.Checkbutton(ser, text=self._get('t2e_ser_rtscts'), variable=rtscts).grid(row=1, column=2, sticky='w')
        self._tr_frames = {'tcp': tcp, 'pty': pty, 'serial': ser}
        self._transport_hint = ttk.Label(frame, wraplength=460, justify='left')
        self._transport_hint.grid(row=2, column=0, columnspan=4, sticky='w', pady=(4, 2))
        device, problem = self._live
        if device or problem:
            # L15: what the running port really uses (the pty name changes with every start) and what fails
            live = ttk.Label(frame, wraplength=460, justify='left')
            live.grid(row=3, column=0, columnspan=4, sticky='w', pady=(0, 2))
            if problem:
                show_state(live, 'down', self._get('t2e_live_problem').format(problem))
            else:
                show_state(live, 'up', self._get('t2e_live_device').format(device))
        return frame

    def _build_tnc(self, parent, radio_choices):
        frame = ttk.LabelFrame(parent, text=self._get('t2e_grp_tnc'), padding=(10, 4))
        var = tk.StringVar(frame, value=m.match_choice(self._form.get('radio_port', ''), radio_choices))
        self._vars['radio_port'] = var
        ttk.Label(frame, text=self._label('t2e_radio_port')).grid(row=0, column=0, sticky='w', pady=3)
        box = ttk.Combobox(frame, textvariable=var, values=list(radio_choices), state='readonly', width=22)
        box.grid(row=0, column=1, sticky='w', padx=(6, 18), pady=3)
        box.bind('<<ComboboxSelected>>', lambda _e=None: (self._changed(), self._show_radio_hint()))
        self._entry(frame, 'channels', 0, 2, 4)
        self._radio_choices = list(radio_choices)
        self._radio_hint = ttk.Label(frame, wraplength=460, justify='left')
        self._radio_hint.grid(row=1, column=0, columnspan=4, sticky='w', pady=(0, 2))
        self._show_radio_hint()
        # GUI-2>TNC-1: the hint as an ⓘ tooltip beside the field, one row less (DE was 10-20 px too tall)
        self._entry(frame, 'mycalls', 2, 0, 30).grid(columnspan=2)
        info_icon(frame, self._get('t2e_mycalls_hint')).grid(row=2, column=3, sticky='e', padx=(4, 0))
        self._combo(frame, 'start_mode', START_MODES, START_KEYS, 4, 0, 't2e_start_mode')
        self._entry(frame, 'resync_timeout', 4, 2, 5)
        self._combo(frame, 'radio_params', RADIO_PARAMS, RP_KEYS, 5, 0, 't2e_radio_params')
        self._build_tf_text(frame, 5, 2)
        self._combo(frame, 'kiss_mode', KISS_MODES, KISS_KEYS, 6, 0, 't2e_kiss_mode', command=self._show_kiss_hint)
        self._kiss_hint = ttk.Label(frame, wraplength=460, justify='left')
        self._kiss_hint.grid(row=7, column=0, columnspan=4, sticky='w', pady=(2, 2))
        self._error_label = ttk.Label(frame, wraplength=460, justify='left')
        self._error_label.grid(row=8, column=0, columnspan=4, sticky='w', pady=(2, 0))
        return frame

    def _build_tf_text(self, frame, row, col):
        """ E1: TF start values; beside the radio parameters, the help as an ⓘ tooltip (no extra row: the
        tab must fit without scrolling, test_gui_port_settings_scroll) """
        var = tk.StringVar(frame, value=self._form.get('tf_text', ''))
        self._vars['tf_text'] = var
        ttk.Label(frame, text=self._label(FIELD_LABELS['tf_text'])).grid(row=row, column=col, sticky='w', pady=3)
        cell = ttk.Frame(frame)
        cell.grid(row=row, column=col + 1, sticky='w', padx=(6, 18), pady=3)
        ttk.Entry(cell, textvariable=var, width=12).grid(row=0, column=0, sticky='w')     # GUI-2>TNC-1: FR/IT width
        info_icon(cell, self._get('t2e_tf_hint')).grid(row=0, column=1, sticky='w', padx=(4, 0))
        trace_owned(frame, var, 'write', self._changed)

    def _show_transport(self):
        transport = self._value('transport')
        for name, frame in self._tr_frames.items():
            if name == transport:
                frame.grid(row=1, column=0, columnspan=4, sticky='w')
            else:
                frame.grid_remove()
        state, key = m.transport_hint({'transport': transport, 'tcp_bind': self._vars['tcp_bind'].get()})
        show_state(self._transport_hint, state, self._get(key))

    def _show_radio_hint(self):
        state, key = m.radio_hint(self._radio_choices, self._vars['radio_port'].get())
        show_state(self._radio_hint, state, self._get(key))

    def _show_kiss_hint(self):
        state, key = m.kiss_hint({'kiss_mode': self._value('kiss_mode')})
        show_state(self._kiss_hint, state, self._get(key))

    # ------------------------------------------------------------------ tab API
    def sync(self) -> dict:
        """ Widgets -> form (the dict given to __init__) """
        for name in m.FORM_TEXT:
            if name in self._vars:
                self._form[name] = self._value(name)
        for name in m.FORM_BOOL:
            self._form[name] = bool(self._vars[name].get())
        return self._form

    def set_errors(self, errors):
        """ errors: [(field, key, args)] of tnc2emu_model """
        radio_key = m.radio_error_key(getattr(self, '_radio_choices', ()))
        lines = [f"{self._get(FIELD_LABELS.get(field, 't2e_grp_tnc')).rstrip(':')}: "
                 f"{self._get(radio_key if key == 't2e_err_radio' else key).format(*args)}"
                 for field, key, args in errors]
        show_state(self._error_label, 'down' if lines else 'off', '  '.join(lines))
        return lines
