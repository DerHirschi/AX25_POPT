"""
Port settings – body of a MESHTASTIC port (DEV-Meshtastic M6). Widgets only; values, checks and saving are in
mesh_model.py. Built by PortSetTab._build_body() for the field group 'mesh'; the connection, station and
color groups are the tab's own builders.
"""
import tkinter as tk
from tkinter import ttk

from ax25.ax25_ports.mesh.config import MESH_LIMITS, CONN_TCP, CONN_SERIAL, DRIVER_BUILTIN, DRIVER_LIBRARY
from gui.gui_classes.guiCL_info import info_icon
from gui.settings import core_link
from gui.settings.port_settings import mesh_model
from gui.settings.port_settings.common import show_state, text_colors

STATUS_MS = 2000


class MeshSettingsView:
    def __init__(self, tab, body, groups, page=None):
        """ page(key) -> frame of a new inner tab (user 22.12., settings without scroll bars): the groups go on
        inner tabs - connection and device, mesh, stations and bridge, monitor; without page the two columns """
        self._tab = tab
        self._get = tab._get
        self._form = tab._form['mesh']
        self._vars = {}
        self._hidden = mesh_model.MESHCORE_HIDDEN if tab._kind() == mesh_model.KIND_MESHCORE else ()
        self._after = None
        if page is not None:
            conn = page('pset_grp_conn')
            tab._build_conn(conn, groups).grid(row=0, column=0, sticky='nwe', pady=(0, 6))
            self._build_device(conn).grid(row=1, column=0, sticky='nwe')
            mesh = page('mesh_grp_mesh')
            self._build_mesh(mesh).grid(row=0, column=0, sticky='nwe', pady=(0, 6))
            self._build_info(mesh).grid(row=1, column=0, sticky='nwe')
            if 'stations' in groups:
                tab._build_stations(page('pset_grp_stations')).grid(row=0, column=0, sticky='nw')
            self._build_bridge(page('mesh_grp_bridge')).grid(row=0, column=0, sticky='nwe')
            if 'colors' in groups:
                tab._build_colors(page('mon_color')).grid(row=0, column=0, sticky='nw')
            self._update_status()
            return
        body.columnconfigure(0, weight=3, uniform='col')
        body.columnconfigure(1, weight=2, uniform='col')
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 8))
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky='nsew')
        left.columnconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)
        tab._build_conn(left, groups).grid(row=0, column=0, sticky='we', pady=(0, 6))
        self._build_device(left).grid(row=1, column=0, sticky='we', pady=(0, 6))
        self._build_mesh(left).grid(row=2, column=0, sticky='we', pady=(0, 6))
        self._build_info(left).grid(row=3, column=0, sticky='we')
        if 'stations' in groups:
            tab._build_stations(right).grid(row=0, column=0, sticky='we', pady=(0, 8))
        self._build_bridge(right).grid(row=1, column=0, sticky='we', pady=(0, 8))
        if 'colors' in groups:
            tab._build_colors(right).grid(row=2, column=0, sticky='we')
        self._update_status()

    # ------------------------------------------------------------------ widgets
    def _var(self, key, cls):
        var = cls(self._tab.tab, value=self._form[key])
        self._vars[key] = var
        return var

    def _limit_rows(self, frame, keys, start_row=0):
        keys = [key for key in keys if key not in self._hidden]
        for row, key in enumerate(keys, start=start_row):
            _default, low, high = MESH_LIMITS[key]
            ttk.Label(frame, text=self._tab._label(f'mesh_{key}')).grid(row=row, column=0, sticky='w', pady=2)
            increment = 0.5 if isinstance(low, float) else 1
            box = ttk.Spinbox(frame, from_=low, to=high, increment=increment, width=8,
                              textvariable=self._var(key, tk.StringVar))
            box.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
            box.bind('<KeyRelease>', self._tab.set_need_reinit)
        return start_row + len(keys)

    def _build_device(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('mesh_grp_device'), padding=(10, 4))
        ttk.Label(frame, text=self._get('mesh_conn')).grid(row=0, column=0, sticky='w', pady=2)
        conn = self._var('conn', tk.StringVar)
        radios = ttk.Frame(frame)
        radios.grid(row=0, column=1, sticky='w', padx=(6, 0))
        for col, (value, key) in enumerate(((CONN_TCP, 'mesh_conn_tcp'), (CONN_SERIAL, 'mesh_conn_serial'))):
            ttk.Radiobutton(radios, text=self._get(key), value=value, variable=conn,
                            command=self._tab.set_need_reinit).grid(row=0, column=col, sticky='w', padx=(0, 12))
        row = 1
        if 'driver' not in self._hidden:
            ttk.Label(frame, text=self._get('mesh_driver')).grid(row=row, column=0, sticky='w', pady=2)
            driver = self._var('driver', tk.StringVar)
            radios = ttk.Frame(frame)
            radios.grid(row=row, column=1, sticky='w', padx=(6, 0))
            for col, (value, key) in enumerate(((DRIVER_LIBRARY, 'mesh_driver_library'),
                                                (DRIVER_BUILTIN, 'mesh_driver_builtin'))):
                ttk.Radiobutton(radios, text=self._get(key), value=value, variable=driver,
                                command=self._on_driver).grid(row=0, column=col, sticky='w', padx=(0, 12))
            row += 1
        self._limit_rows(frame, mesh_model.DEVICE_KEYS, start_row=row)
        return frame

    def _on_driver(self):
        self._tab.set_need_reinit()
        self._update_library_hint()

    def _update_library_hint(self):
        hint = getattr(self, '_library_hint', None)
        if hint is None:
            return
        driver = self._vars['driver'].get() if 'driver' in self._vars else ''
        lib = None
        if mesh_model.library_hint_needed(self._tab._kind(), driver, False):
            lib = core_link.query(self._tab, 'mesh.library')     # the core's Python runs the port (CONFIG-93)
        if isinstance(lib, dict) and not lib.get('available', True):
            show_state(hint, 'down', self._get('mesh_no_library').format(lib.get('install', ''), lib.get('guide', '')))
            hint.grid()
        else:
            hint.configure(text='')
            hint.grid_remove()

    def _build_mesh(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('mesh_grp_mesh'), padding=(10, 4))
        row = self._limit_rows(frame, mesh_model.MESH_KEYS)
        if 'ax25_portnum' not in self._hidden:
            ttk.Label(frame, text=self._get('mesh_ax25_portnum')).grid(row=row, column=0, sticky='w', pady=2)
            portnum = self._var('ax25_portnum', tk.StringVar)
            radios = ttk.Frame(frame)
            radios.grid(row=row, column=1, sticky='w', padx=(6, 0))
            for col, (value, key) in enumerate((('private', 'mesh_portnum_private'),
                                                ('text', 'mesh_portnum_text'))):
                ttk.Radiobutton(radios, text=self._get(key), value=value, variable=portnum,
                                command=self._tab.set_need_reinit).grid(row=0, column=col, sticky='w', padx=(0, 12))
            row += 1
        ttk.Checkbutton(frame, text=self._get('mesh_show_monitor'), variable=self._var('show_monitor', tk.BooleanVar)
                        ).grid(row=row, column=0, columnspan=2, sticky='w', pady=(4, 0))
        return frame

    def _build_bridge(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('mesh_grp_bridge'), padding=(10, 4))
        frame.columnconfigure(1, weight=1)
        flags = [key for key in ('bridge_console', 'bridge_converse') if key not in self._hidden]
        for row, key in enumerate(flags):
            ttk.Checkbutton(frame, text=self._get(f'mesh_{key}'), variable=self._var(key, tk.BooleanVar),
                            command=self._tab.set_need_reinit).grid(row=row, column=0, columnspan=2, sticky='w')
        row = self._limit_rows(frame, mesh_model.BRIDGE_KEYS, start_row=len(flags))
        ttk.Label(frame, text=self._get('mesh_bridge_nodes'), wraplength=380, justify='left'
                  ).grid(row=row, column=0, sticky='w', pady=(6, 2))
        fg, bg, cursor = text_colors(frame)
        self._nodes_text = tk.Text(frame, height=4, width=30, wrap='none', relief='flat', highlightthickness=1,
                                   fg=fg, bg=bg, insertbackground=cursor)
        self._nodes_text.grid(row=row + 1, column=0, columnspan=2, sticky='we')
        self._nodes_text.insert('1.0', self._form['bridge_nodes'])
        self._nodes_text.bind('<KeyRelease>', self._tab.set_need_reinit)
        hint = self._get('mesh_bridge_hint')
        if self._hidden:
            hint = f"{hint}\n{self._get('mesh_meshcore_hint')}"
        # behind ⓘ beside the table title: as text below the table it was cut by 22 px at +10 % fonts (22.12.)
        info_icon(frame, hint).grid(row=row, column=1, sticky='w', padx=(6, 0), pady=(6, 2))
        return frame

    def _build_info(self, parent):
        frame = ttk.Frame(parent)
        frame.columnconfigure(0, weight=1)
        # user 22.12. (settings without scroll bars): the two fixed notes as one ⓘ tooltip (same string keys);
        # the library hint and the live status stay in the form, they change
        note = self._get('mesh_hint_legal') + '\n\n' + \
            self._get('mesh_fixed_hint').format(mesh_model.fixed_hint(self._tab._kind()))
        info_icon(frame, note).grid(row=0, column=0, sticky='w')
        row = 1
        self._library_hint = ttk.Label(frame, wraplength=820, justify='left')     # wide: own inner tab
        self._library_hint.grid(row=row, column=0, sticky='w', pady=(4, 0))
        self._update_library_hint()
        row += 1
        self._status = ttk.Label(frame, wraplength=520, justify='left')
        self._status.grid(row=row, column=0, sticky='w', pady=(4, 0))
        return frame

    # ------------------------------------------------------------------ live status
    def _update_status(self):
        self._after = None
        values = mesh_model.status_values(self._tab._live_port())
        try:
            if values is None:
                show_state(self._status, 'off', self._get('mesh_status_off'))
            else:
                show_state(self._status, 'up' if values[0] == 'connected' else 'down',
                           self._get('mesh_status').format(*values))
            self._after = self._status.after(STATUS_MS, self._update_status)
        except tk.TclError:
            self._after = None

    def stop(self):
        if self._after is not None:
            try:
                self._status.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    # ------------------------------------------------------------------ form
    def sync(self, form_mesh: dict):
        for key, var in self._vars.items():
            try:
                form_mesh[key] = var.get()
            except tk.TclError:
                continue
        try:
            form_mesh['bridge_nodes'] = self._nodes_text.get('1.0', 'end-1c')
        except tk.TclError:
            pass
