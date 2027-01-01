"""
Settings tab "Converse" (DEV-Converse, PRIO 9): flood limit of the local converse and the
conversd host links (TNN permlinks) for replacing a TNN node.

Everything applies on "Save"/"OK" of the settings window: the tab writes POPT_CFG['converse']
and LocalConverse.reload_cfg() takes it over (dials, closes, renames). The host links stay off
by default (host_enabled). Values and checks in the Tk-free model gui/settings/converse_model.py.
The state column is read from the core's converse.state (LocalConverse.link_rows) every 2 s while the
tab exists, the state line from its host status; saving has the core send converse.reload (R56: no direct
core access, gui/settings/core_link.py). Active partners with the master switch off are never silent
(user report R23): a warning beside the switch, 'off (host links off)' in the list and a question
on save.
"""
import tkinter as tk
from collections.abc import Mapping
from tkinter import font as tkfont, messagebox, ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from core.ui_port.plain import thaw
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import converse_model as model
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.port_settings.radio_ports import radio_cfg_ids
from gui.settings.settings_base import SettingsTab
from gui.gui_classes.guiCL_wrap import follow_wrap, set_wrap

_MODES = ('l2', 'l4', 'accept', 'tcp')
_FALLBACKS = ('', 'l2', 'l4')
_REFRESH_MS = 2000
WARN_WRAP = 900          # px: the warning line below the inner tabs
PORT_WIDTH = 26         # chars: the port box never widens the partner row past the room (user 22.12.)


def column_widths(cols, avail: int, least: int = 40) -> list:
    """ widths of cols [(key, width)] scaled to avail px, none below least; pure (tests) """
    total = sum(w for _k, w in cols)
    if avail <= 1 or total <= 0:
        return [w for _k, w in cols]
    widths = [max(least, int(w * avail / total)) for _k, w in cols]
    while sum(widths) > avail and any(w > least for w in widths):
        i = widths.index(max(widths))               # too wide by the minimum widths: take it from the widest
        widths[i] -= min(widths[i] - least, sum(widths) - avail)
    return widths


class ConverseSettings(SettingsTab):
    def __init__(self, tabctl, root_win=None):
        # GUI-2-101: 8 px at the sides, not 14 - the Limits tab (two columns) was 8 px too wide (NL clam, +10 %, vps)
        SettingsTab.__init__(self, tabctl, root_win, padding=(8, 8))
        self._conv_state = None     # converse.state of this refresh round (None: not read yet)
        self._start_cfg = self.cfg_view().get_converse_cfg()
        form = model.form_from_cfg(self._start_cfg)
        self._links = form['links']
        self._edit_name = None
        self._after_id = None
        self._closed = False
        self._conds = []            # LocalConverse.conditions() (warning line)
        port_cfgs = self.cfg_view().get_port_CFGs() or {}
        self._port_ids = radio_cfg_ids(port_cfgs)
        self._port_texts = {pid: self._port_text(pid, port_cfgs.get(pid, {})) for pid in self._port_ids}
        self._mode_texts = {m: self._get('cv_mode_' + m) for m in _MODES}
        if not self._l4_available():
            self._mode_texts['l4'] = self._get('cv_mode_l4_na')     # never silent (CONVERSE-16)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        # user 22.12. (settings without scroll bars): two inner tabs - this node with the host links, and the
        # partners with editor and list; the state and warning line stays visible below both
        self._inner = ttk.Notebook(self)
        self._inner.grid(row=0, column=0, sticky='nsew')
        node_tab = ttk.Frame(self._inner, padding=(4, 6))
        node_tab.columnconfigure(0, weight=1)
        partner_tab = ttk.Frame(self._inner, padding=(4, 6))
        partner_tab.columnconfigure(0, weight=1)
        partner_tab.rowconfigure(1, weight=1)
        self._inner.add(node_tab, text=f" {self._get('cv_local')} ")
        self._inner.add(partner_tab, text=f" {self._get('cv_partner')} ")
        limits_tab = ttk.Frame(self._inner, padding=(4, 6))
        limits_tab.columnconfigure(0, weight=1)
        self._inner.add(limits_tab, text=f" {self._get('cv_limits')} ")

        self._build_local(node_tab, form)
        self._build_hosts(node_tab, form)
        self._build_editor(partner_tab)
        self._build_list(partner_tab)
        self._build_limits(limits_tab, form)
        self._build_status()
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=2, column=0, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)
        self._fill_list()
        self._show_round(read=False)    # PRIO 98: the state read for the build (one wait per open), not again
        self._plan()

    def _state(self) -> dict:
        """ the core's converse.state, read once per refresh round; {} without a running converse or core """
        if self._conv_state is None:
            state = core_link.query(self._settings_win, 'converse.state')
            self._conv_state = state if isinstance(state, dict) else {}
        return self._conv_state

    def _l4_available(self) -> bool:
        """ NET/ROM service there? Without a running converse the plain text is shown """
        return bool(self._state().get('l4_available', True))

    @staticmethod
    def _port_text(port_id, cfg) -> str:
        name = str((cfg or {}).get('parm_PortName', '') or '')
        return 'Port {}: {}'.format(port_id, name) if name else 'Port {}'.format(port_id)

    def _info(self, parent, key) -> ttk.Label:
        """ ⓘ with the hint text of key as tooltip (was a grey paragraph in the form; same key) """
        return info_icon(parent, self._get(key))

    # ------------------------------------------------------------------ widgets
    def _build_local(self, parent, form):
        frame = ttk.LabelFrame(parent, text=self._get('cv_local'), padding=(10, 2))
        frame.grid(row=0, column=0, sticky='we')
        ttk.Label(frame, text=self._get('cv_rate')).grid(row=0, column=0, sticky='w', padx=(0, 6))
        self._rate_lines = tk.StringVar(self, str(form['rate_lines']))
        ttk.Spinbox(frame, from_=0, to=200, width=5, textvariable=self._rate_lines).grid(row=0, column=1)
        ttk.Label(frame, text=self._get('cv_rate_lines')).grid(row=0, column=2, padx=6)
        self._rate_window = tk.StringVar(self, str(form['rate_window']))
        ttk.Spinbox(frame, from_=1, to=120, width=5, textvariable=self._rate_window).grid(row=0, column=3)
        ttk.Label(frame, text=self._get('cv_rate_window')).grid(row=0, column=4, padx=6, sticky='w')

    def _build_hosts(self, parent, form):
        """ one field per row with its hint behind ⓘ: the rows with the hints side by side were 44-368 px too
        wide at 1280x720 with wider fonts (user 22.12.) """
        frame = ttk.LabelFrame(parent, text=self._get('cv_hosts'), padding=(10, 2))
        frame.grid(row=1, column=0, sticky='we', pady=(6, 0))
        frame.columnconfigure(3, weight=1)
        pad = dict(sticky='w', pady=(4, 0))
        # master switch
        switch = ttk.Frame(frame)
        switch.grid(row=0, column=0, columnspan=4, **pad)
        self._host_enabled = tk.BooleanVar(self, form['host_enabled'])
        ttk.Checkbutton(switch, text=self._get('cv_host_enabled'), variable=self._host_enabled,
                        command=self._fill_list).pack(side='left')
        self._info(switch, 'cv_host_enabled_hint').pack(side='left', padx=(6, 0))
        # TCP server (PRIO 56 S2, off by default)
        server = ttk.Frame(frame)
        server.grid(row=1, column=0, columnspan=4, **pad)
        self._tcp_listen = tk.BooleanVar(self, form['tcp_listen'])
        listen = ttk.Checkbutton(server, text=self._get('cv_tcp_server'), variable=self._tcp_listen)
        listen.pack(side='left')
        Tooltip(listen, self._get('cv_tcp_server_hint'))
        self._tcp_bind = tk.StringVar(self, form['tcp_bind'])
        bind = ttk.Entry(server, textvariable=self._tcp_bind, width=13)
        bind.pack(side='left', padx=(6, 0))
        Tooltip(bind, self._get('cv_tcp_server_hint'))
        ttk.Label(server, text=':').pack(side='left')
        self._tcp_port = tk.StringVar(self, str(form['tcp_listen_port']))
        ttk.Entry(server, textvariable=self._tcp_port, width=6).pack(side='left')
        self._info(server, 'cv_tcp_server_hint').pack(side='left', padx=(6, 0))
        # host name and NODES alias of the converse station (U2)
        ttk.Label(frame, text=self._get('cv_hostname')).grid(row=2, column=0, padx=(0, 8), **pad)
        self._hostname = tk.StringVar(self, form['hostname'])
        name_cell = ttk.Frame(frame)
        name_cell.grid(row=2, column=1, **pad)
        ttk.Entry(name_cell, textvariable=self._hostname, width=12).pack(side='left')
        self._info(name_cell, 'cv_hostname_hint').pack(side='left', padx=(6, 0))
        alias_frame = ttk.Frame(frame)
        alias_frame.grid(row=2, column=2, columnspan=2, padx=(24, 0), **pad)
        ttk.Label(alias_frame, text=self._get('cv_nodes_alias')).pack(side='left', padx=(0, 6))
        self._nodes_alias = tk.StringVar(self, form.get('nodes_alias', ''))
        alias = ttk.Entry(alias_frame, textvariable=self._nodes_alias, width=8)
        alias.pack(side='left')
        Tooltip(alias, self._get('cv_nodes_alias_hint'))
        self._info(alias_frame, 'cv_nodes_alias_hint').pack(side='left', padx=(6, 0))
        # SSID, trace
        ttk.Label(frame, text=self._get('cv_ssid')).grid(row=3, column=0, padx=(0, 8), **pad)
        self._ssid = tk.StringVar(self, str(form['host_ssid']))
        ttk.Spinbox(frame, from_=0, to=15, width=4, textvariable=self._ssid).grid(row=3, column=1, **pad)
        self._trace = tk.BooleanVar(self, form['trace'])
        ttk.Checkbutton(frame, text=self._get('cv_trace'), variable=self._trace).grid(
            row=3, column=2, columnspan=2, padx=(24, 0), **pad)
        # own converse station (PRIO 55, station type CONV); first entry = node call with the SSID
        ttk.Label(frame, text=self._get('cv_station')).grid(row=4, column=0, padx=(0, 8), **pad)
        self._station_none = self._get('cv_station_none')
        try:
            from cfg.constant import CLI_TYP_CONVERSE
            conv_calls = self.cfg_view().get_stat_CFGs_by_typ(CLI_TYP_CONVERSE).keys()
        except Exception as ex:
            logger.debug(f"Converse settings: stations not readable: {ex}")
            conv_calls = []
        values = [self._station_none] + model.station_choices(conv_calls, form['station_call'])
        self._station = tk.StringVar(self, form['station_call'] or self._station_none)
        station_cell = ttk.Frame(frame)
        station_cell.grid(row=4, column=1, columnspan=3, **pad)
        station = ttk.Combobox(station_cell, textvariable=self._station, values=values, state='readonly', width=17)
        station.pack(side='left')
        Tooltip(station, self._get('cv_station_hint'))
        # station and AXIP partners (CONVERSE-26) behind one ⓘ (CONVERSE>GUI-2-2)
        info_icon(station_cell, '\n\n'.join((self._get('cv_station_hint'), self._get('cv_axip_hint')))).pack(
            side='left', padx=(6, 0))
        # PRIO 42: web converse users in the host network (default off: they stay on this host)
        self._web_hostnet = tk.BooleanVar(self, form['web_hostnet'])
        ttk.Checkbutton(frame, text=self._get('cv_web_hostnet'), variable=self._web_hostnet).grid(
            row=5, column=0, columnspan=4, pady=(4, 4), sticky='w')

    def _build_limits(self, parent, form):
        """ U7-8: the host link limits (host_limits), each with its built-in value beside it """
        hint = ttk.Label(parent, text=self._get('cv_limits_hint'), anchor='w', justify='left', wraplength=600)
        hint.grid(row=0, column=0, sticky='we')
        follow_wrap(hint, (hint,), lambda w: max(200, w - 8), add=None)
        grid = ttk.Frame(parent)
        grid.grid(row=1, column=0, sticky='w', pady=(6, 0))
        self._limit_vars = {}
        self._lim_grid = grid
        self._lim_names = {0: [], 4: []}        # column -> name labels (GUI-2-131: wrapped only when too narrow)
        # GUI-2-101 (fit in every theme): 12 limits in one column were up to 38 px too high at 1280x720 in
        # awdark/awlight (taller spin boxes) - two columns of 6, the built-in value under a column head
        # ('Default') instead of 'Default: n' in every row, so two columns stay narrow enough
        # (spin box width 8: the largest value, 16777216, has 8 digits)
        half = (len(model.LIMIT_KEYS) + 1) // 2
        for col in (0, 4):
            ttk.Label(grid, text=self._get('cv_lim_default_head')).grid(row=0, column=col + 2, sticky='w',
                                                                        padx=(4, 0))
        for nr, key in enumerate(model.LIMIT_KEYS):
            low, high = model.HOST_LIMIT_RANGES[key]
            row, col = 1 + nr % half, 4 * (nr // half)
            # GUI-2-101: narrow gaps (EN in the settings window was 10 px too wide, clam, +10 %, vps); the names do
            # not wrap - two lines made FR 12-24 px too tall
            name = ttk.Label(grid, text=self._get('cv_lim_' + key), justify='left')
            name.grid(row=row, column=col, sticky='w', padx=(6 if col else 0, 3), pady=1)
            self._lim_names[col].append(name)
            var = tk.StringVar(self, str(form['host_limits'][key]))
            ttk.Spinbox(grid, from_=low, to=high, width=8, textvariable=var).grid(row=row, column=col + 1, sticky='w')
            ttk.Label(grid, text=str(model.limit_default(key))).grid(row=row, column=col + 2, sticky='w', padx=(2, 0))
            self._limit_vars[key] = var
        ttk.Button(grid, text=self._get('cv_lim_reset'), command=self.reset_limits).grid(
            row=half + 1, column=0, columnspan=3, sticky='w', pady=(6, 0))
        self._lim_fitting = False
        # only the tab's size (no loop over the grid)
        parent.bind('<Configure>', lambda _e=None: self._fit_limits(), add='+')

    def _fit_limits(self):
        """ GUI-2-131 (R79 fit at 1200x660, +10 % fonts): the two columns of GUI-2-101 were 13-58 px too wide at the
        factory size (NL, DE, RU, ES, UK) - only then the longest names wrap, both columns by their share of the
        excess; with room enough (1280, 1536) nothing wraps (the height of GUI-2-101 stays). The natural widths
        come from the font (a wrapped label no longer says its own) """
        if self._lim_fitting:
            return
        self._lim_fitting = True
        try:
            self._fit_limits_now()
        finally:
            self._lim_fitting = False

    def _fit_limits_now(self):
        grid = self._lim_grid
        try:
            grid.update_idletasks()
            room = grid.master.winfo_width() - 8
            if room < 200:
                return                  # the inner tab not shown yet (width 1)
            own, now = {}, {}
            for lst in self._lim_names.values():
                for name in lst:
                    font = tkfont.Font(root=name, font=name.cget('font') or ttk.Style(name).lookup('TLabel', 'font')
                                       or 'TkDefaultFont')
                    own[name] = font.measure(name.cget('text')) + 2
                    now[name] = name.winfo_reqwidth()
            widest = {col: max([own[n] for n in lst] or [0]) for col, lst in self._lim_names.items()}
            total = grid.winfo_reqwidth() + sum(widest[col] - max([now[n] for n in lst] or [0])
                                                for col, lst in self._lim_names.items())
            excess = total - room
            share = sum(widest.values()) or 1
            for col, lst in self._lim_names.items():
                limit = max(120, widest[col] - (-(-excess * widest[col] // share)) - 4) if excess > 0 else 0
                for name in lst:
                    wrap = limit if limit and own[name] > limit else 0
                    set_wrap(name, wrap, room)      # GUI-2-200: never swings (0 = no wrap, as before)
        except (tk.TclError, ValueError):
            pass

    def reset_limits(self):
        for key, var in self._limit_vars.items():
            var.set(str(model.limit_default(key)))

    def _build_status(self):
        """ state and warning line below both inner tabs: they change at run time and stay visible
        (master switch, links off the air, TCP server error; CONVERSE-26/27) """
        status = ttk.Frame(self)
        status.grid(row=1, column=0, sticky='we', pady=(4, 0))
        status.columnconfigure(2, weight=1)
        ttk.Label(status, text=self._get('cv_status')).grid(row=0, column=0, sticky='nw', padx=(0, 6))
        self._status = ttk.Label(status, anchor='w')
        self._status.grid(row=0, column=1, sticky='nw')
        self._master_warn = ttk.Label(status, anchor='w', justify='left', wraplength=WARN_WRAP)
        self._master_warn.grid(row=1, column=0, columnspan=4, sticky='w')
        # R73 (user): the stored nicks and texts of the users - a window of their own, below all three tabs; on the
        # state's row only: the warning (WARN_WRAP wide) runs below it, beside it the page was too wide (NL, vps)
        self._store_btn = ttk.Button(status, text=self._get('cus_open'), command=self._open_user_store)
        self._store_btn.grid(row=0, column=3, sticky='e')

    def _open_user_store(self):
        from gui.settings import open_from_page
        open_from_page.open_window(self, 'open_converse_store_win', front='converse_store_win',
                                   what=self._get('cus_title'))

    def _build_editor(self, parent):
        frame = ttk.LabelFrame(parent, text=self._get('cv_partner'), padding=(10, 2))
        frame.grid(row=0, column=0, sticky='we')
        self._e_name = tk.StringVar(self, '')
        self._e_call = tk.StringVar(self, '')
        self._e_mode = tk.StringVar(self, self._mode_texts['l2'])
        port_values = [self._get('cv_port_none')] + [self._port_texts[p] for p in self._port_ids]
        self._e_port = tk.StringVar(self, port_values[1] if len(port_values) > 1 else port_values[0])
        self._e_via = tk.StringVar(self, '')
        self._e_active = tk.BooleanVar(self, False)     # off by default (review R21)
        self._e_host = tk.StringVar(self, '')           # '' = automatic (CONVERSE-21)
        self._e_tcp = tk.StringVar(self, '')            # mode 'tcp': addr[:port] (PRIO 56)
        self._fb_texts = {f: self._get('cv_fallback_' + (f or 'none')) for f in _FALLBACKS}
        self._e_fallback = tk.StringVar(self, self._fb_texts[''])
        self._e_to_radio = tk.BooleanVar(self, False)   # radio boundary: off by default
        cells = (
            ('cv_call', None, ttk.Entry(frame, textvariable=self._e_call, width=11)),
            ('cv_name', 'cv_name_hint', ttk.Entry(frame, textvariable=self._e_name, width=12)),
            ('cv_mode', None, ttk.Combobox(frame, textvariable=self._e_mode, state='readonly', width=24,
                                           values=[self._mode_texts[m] for m in _MODES])),
            ('cv_port', None, ttk.Combobox(frame, textvariable=self._e_port, state='readonly',
                                           width=min(PORT_WIDTH, max(len(v) for v in port_values) + 1),
                                           values=port_values)),
            (None, None, ttk.Checkbutton(frame, text=self._get('cv_active'), variable=self._e_active)),
        )
        # the short fields in one row, their hints behind ⓘ in the label row
        for col, (key, hint, widget) in enumerate(cells):
            if key:
                head = ttk.Frame(frame)
                head.grid(row=0, column=col, sticky='w', padx=(0, 10))
                ttk.Label(head, text=self._get(key)).pack(side='left')
                if hint:
                    self._info(head, hint).pack(side='left', padx=(4, 0))
            widget.grid(row=1, column=col, sticky='w', padx=(0, 10))
        # via and host (CONVERSE-21)
        via = ttk.Frame(frame)
        via.grid(row=2, column=0, columnspan=5, sticky='we', pady=(4, 0))
        ttk.Label(via, text=self._get('cv_via')).pack(side='left', padx=(0, 4))
        ttk.Entry(via, textvariable=self._e_via, width=36).pack(side='left')
        self._info(via, 'cv_via_hint').pack(side='left', padx=(4, 0))
        ttk.Label(via, text=self._get('cv_host_col')).pack(side='left', padx=(16, 4))
        ttk.Entry(via, textvariable=self._e_host, width=14).pack(side='left')
        self._info(via, 'cv_host_hint').pack(side='left', padx=(4, 0))
        # mode 'tcp' (PRIO 56 S1): address, fallback way, radio boundary
        tcp = ttk.Frame(frame)
        tcp.grid(row=3, column=0, columnspan=5, sticky='w', pady=(4, 0))
        ttk.Label(tcp, text=self._get('cv_tcp')).pack(side='left', padx=(0, 4))
        tcp_entry = ttk.Entry(tcp, textvariable=self._e_tcp, width=22)
        tcp_entry.pack(side='left')
        Tooltip(tcp_entry, self._get('cv_tcp_hint'))
        self._info(tcp, 'cv_tcp_hint').pack(side='left', padx=(4, 0))
        ttk.Label(tcp, text=self._get('cv_fallback')).pack(side='left', padx=(16, 4))
        ttk.Combobox(tcp, textvariable=self._e_fallback, state='readonly', width=10,
                     values=[self._fb_texts[f] for f in _FALLBACKS]).pack(side='left')
        radio = ttk.Checkbutton(tcp, text=self._get('cv_to_radio'), variable=self._e_to_radio)
        radio.pack(side='left', padx=(16, 0))
        Tooltip(radio, self._get('cv_to_radio_hint'))
        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, columnspan=5, sticky='w', pady=(6, 2))
        for col, (key, cmd) in enumerate((('cv_set', self.set_from_editor), ('cv_new', self.clear_editor),
                                          ('cv_remove', self.remove_selected),
                                          ('cv_take_host', self.take_announced_host))):
            ttk.Button(buttons, text=self._get(key), command=cmd).grid(row=0, column=col, padx=(0, 6))
        self._unsaved = ttk.Label(buttons, anchor='w')
        self._unsaved.grid(row=0, column=4, padx=(10, 0), sticky='w')

    def _build_list(self, parent):
        frame = ttk.Frame(parent)
        frame.grid(row=1, column=0, sticky='nsew', pady=(6, 0))
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        columns = (('name', 'cv_name', 100), ('call', 'cv_call', 90), ('host', 'cv_host_col', 115),
                   ('mode', 'cv_mode', 175),
                   ('port', 'cv_port', 150), ('via', 'cv_via', 170), ('active', 'cv_active', 80),
                   ('state', 'cv_state', 160))
        self._tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show='headings', height=5,
                                  selectmode='browse')
        for col, key, width in columns:
            self._tree.heading(col, text=self._get(key))
            # the list scrolls, it does not widen the page: only 'via' stretches, all may shrink (user 22.12.)
            self._tree.column(col, width=width, minwidth=40, stretch=col == 'via', anchor='w')
        self._tree.grid(row=0, column=0, sticky='nsew')
        scroll = ttk.Scrollbar(frame, orient='vertical', command=self._tree.yview)
        scroll.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=scroll.set)
        self._tree.bind('<<TreeviewSelect>>', lambda _e=None: self._on_select())
        # the columns share the width of the list: with wider fonts they were 13-34 px wider than the list and
        # the state cut off unseen (GUI-2 tree fit R45)
        base = [(col, width) for col, _key, width in columns]
        self._tree.bind('<Configure>', lambda e: self._fit_columns(base, e.width - 4), add='+')
        self._empty = ttk.Label(frame, text=self._get('cv_empty'), foreground=state_color(self, 'off'))

    def _fit_columns(self, base, width: int):
        try:
            for (col, _w), new in zip(base, column_widths(base, width)):
                self._tree.column(col, width=new)
        except tk.TclError:
            pass                                    # closed meanwhile

    # ------------------------------------------------------------------ list
    def _rows(self) -> dict:
        rows = self._state().get('links') or []
        return {r['name']: r for r in rows if isinstance(r, dict) and 'name' in r}

    def _state_text(self, link, row) -> str:
        if link['enabled'] and not self._host_enabled.get():
            return self._get('cv_state_master_off')       # never just 'off' when the partner is on
        key = model.state_key(row)
        if key == 'cv_state_wrong_host':
            return self._get(key).format(model.wrong_host(row))
        return self._get(key)

    def _values(self, link, row) -> tuple:
        port = self._port_texts.get(link['port_id'], self._get('cv_port_none'))
        mode = self._mode_texts.get(link['mode'], link['mode'])
        if link['mode'] == 'tcp':
            # address in the port column; a fallback way after it (PRIO 56)
            port = model.tcp_text(link)
            fallback = link.get('fallback', '')
            if fallback:
                mode = f"{mode} > {self._fb_texts.get(fallback, fallback)}"
        return (link['name'], link['call'], link.get('host') or self._get('cv_host_auto'),
                mode, port, ' '.join(link['via']),
                self._get('cv_yes') if link['enabled'] else self._get('cv_no'), self._state_text(link, row))

    def _show_master_warning(self):
        """ The warning line: master switch off in the form, else the current host link problems
        (LocalConverse.conditions(), the same the system warning icon shows; CONVERSE-27) """
        count = model.master_off_partners(bool(self._host_enabled.get()), self._links)
        if count:
            show_state(self._master_warn, 'wait', self._get('cv_master_off_warn').format(count))
            return
        line = model.condition_line(self._conds)
        server_error = self._server_state().get('error', '')
        if line is None and server_error:
            show_state(self._master_warn, 'down', self._get('cv_tcp_server_error').format(server_error))
            return
        if line is None:
            off_air = model.off_air_partners(self._links)
            if off_air:
                show_state(self._master_warn, 'wait', self._get('cv_off_air_warn').format(', '.join(off_air)))
            else:
                self._master_warn.configure(text='')
            return
        look, key, params, more = line
        try:
            text = self._get(key).format(*params)
        except (IndexError, KeyError, ValueError):
            text = key
        if more:
            text += self._get('cv_cond_more').format(more)
        show_state(self._master_warn, look, text)

    def _server_state(self) -> dict:
        state = self._state().get('tcp_server')
        return state if isinstance(state, dict) else {}         # CONVERSE>GUI-2-2: only a dict is a state

    def _show_status(self, read: bool = True):
        if read:
            self._conv_state = None                 # the state line is read fresh (every refresh round)
        state = self._state()
        look, key, args = model.summary(state.get('host') or None)     # {}: no host status (old converse)
        show_state(self._status, look, self._get(key).format(*args))
        conds = list(state.get('conditions') or [])
        server_error = self._server_state().get('error', '')
        if conds != self._conds or server_error != getattr(self, '_server_error', ''):
            self._conds = conds
            self._server_error = server_error
            self._show_master_warning()

    def _fill_list(self):
        rows = self._rows()
        sel = self._selected_name()
        self._tree.delete(*self._tree.get_children())
        for link in self._links:
            self._tree.insert('', 'end', iid=link['name'], values=self._values(link, rows.get(link['name'])))
        if sel is not None and self._tree.exists(sel):
            self._tree.selection_set(sel)
        if self._links:
            self._empty.grid_forget()
        else:
            self._empty.grid(row=1, column=0, sticky='w', pady=(4, 0))
        if self.has_changes():
            show_state(self._unsaved, 'wait', self._get('cv_unsaved'))
        else:
            self._unsaved.configure(text='')
        self._show_master_warning()

    def _refresh(self):
        """ the state read now (converse.state, waits), shown; the next round in 2 s """
        self._show_round()
        self._plan()

    def _plan(self):
        self._after_id = self.after(_REFRESH_MS, self._tick)

    def _tick(self):
        """ State column every 2 s (the converse changes it, not the form). PRIO 98: asked over query_async - no
        wait in the Tk thread, the round is shown when the answer came; without query_async read at once """
        self._after_id = None
        if not core_link.query_async(self._settings_win, 'converse.state', self._tick_answer):
            self._refresh()

    def _tick_answer(self, ok, _error, value):
        try:
            if self._closed or not self.winfo_exists():
                return
        except tk.TclError:
            return                      # the settings window closed meanwhile
        self._conv_state = thaw(value) if ok and isinstance(value, Mapping) else {}
        self._show_round(read=False)
        self._plan()

    def _show_round(self, read: bool = True):
        self._show_status(read)                     # reads converse.state once for this round (read=False: came)
        rows = self._rows()
        for link in self._links:
            if self._tree.exists(link['name']):
                self._tree.set(link['name'], 'state', self._state_text(link, rows.get(link['name'])))

    # ------------------------------------------------------------------ editor
    def _mode_of(self, text: str) -> str:
        for mode, mode_text in self._mode_texts.items():
            if mode_text == text:
                return mode
        return ''

    def _fallback_of(self, text: str) -> str:
        for fallback, fb_text in self._fb_texts.items():
            if fb_text == text:
                return fallback
        return ''

    def _port_of(self, text: str):
        for port_id, port_text in self._port_texts.items():
            if port_text == text:
                return port_id
        return None

    def _selected_name(self):
        """ Name of the selected partner or None. CONVERSE-26: older Tk (Debian 12, Pi OS; see GUI-80)
        returns Tcl_Obj items, which never equal a str - the click then loaded nothing, silently. """
        sel = self._tree.selection()
        return str(sel[0]) if sel else None

    def _on_select(self):
        """ <<TreeviewSelect>>: a failure goes to the log, not only to stderr (CONVERSE-26) """
        try:
            self._load_selected()
        except Exception as ex:
            logger.error(f"Converse settings: partner not loaded into the editor: {ex!r}", exc_info=True)

    def _load_selected(self):
        name = self._selected_name()
        link = next((l for l in self._links if name is not None and l['name'] == name), None)
        if link is None:
            return
        self._edit_name = link['name']
        self._e_name.set(link['name'])
        self._e_call.set(link['call'])
        self._e_mode.set(self._mode_texts[link['mode']])
        self._e_port.set(self._port_texts.get(link['port_id'], self._get('cv_port_none')))
        self._e_via.set(' '.join(link['via']))
        self._e_active.set(link['enabled'])
        self._e_host.set(link.get('host', ''))
        self._e_tcp.set(model.tcp_text(link))
        self._e_fallback.set(self._fb_texts.get(link.get('fallback', ''), self._fb_texts['']))
        self._e_to_radio.set(bool(link.get('to_radio', False)))

    def clear_editor(self):
        self._edit_name = None
        self._tree.selection_remove(*self._tree.selection())
        for var in (self._e_name, self._e_call, self._e_via, self._e_host, self._e_tcp):
            var.set('')
        self._e_mode.set(self._mode_texts['l2'])
        self._e_fallback.set(self._fb_texts[''])
        self._e_to_radio.set(False)
        self._e_active.set(False)
        self.errors = []
        self.show_errors()

    def set_from_editor(self):
        entry, self.errors = model.parse_partner(
            self._e_name.get(), self._e_call.get(), self._mode_of(self._e_mode.get()),
            self._port_of(self._e_port.get()), self._e_via.get(), self._e_active.get(), self._port_ids,
            host=self._e_host.get(), tcp=self._e_tcp.get(), fallback=self._fallback_of(self._e_fallback.get()),
            to_radio=bool(self._e_to_radio.get()))
        if not self.errors and model.asks_to_radio(entry, self._link_named(self._edit_name or entry['name'])):
            # backbone partner without 'may go on air': its radio users would not reach ours (never silent)
            if self._ask_to_radio(entry['name']):
                entry['to_radio'] = True
                self._e_to_radio.set(True)
        if not self.errors:
            self._links, self.errors = model.set_partner(self._links, entry, self._edit_name)
        self.show_errors()
        if self.errors:
            return
        self._edit_name = entry['name']
        self._fill_list()
        self._tree.selection_set(entry['name'])

    def take_announced_host(self):
        """ 'Take the name over': the name the selected partner announced when it was refused """
        selected = self._selected_name()
        if selected is None:
            return
        name = model.wrong_host(self._rows().get(selected))
        if not name:
            return
        self._load_selected()
        self._e_host.set(name)
        self.set_from_editor()

    def remove_selected(self):
        name = self._selected_name()
        if name is None:
            return
        self._links = model.remove_partner(self._links, name)
        self.clear_editor()
        self._fill_list()

    # ------------------------------------------------------------------ settings window
    def _form_values(self):
        values, errors = model.parse_main({
            'rate_lines': self._rate_lines.get(), 'rate_window': self._rate_window.get(),
            'host_ssid': self._ssid.get(), 'hostname': self._hostname.get(),
            'station_call': '' if self._station.get() == self._station_none else self._station.get(),
            'host_enabled': bool(self._host_enabled.get()), 'trace': bool(self._trace.get()),
            'web_hostnet': bool(self._web_hostnet.get()), 'nodes_alias': self._nodes_alias.get(),
            'tcp_listen': bool(self._tcp_listen.get()), 'tcp_bind': self._tcp_bind.get(),
            'tcp_listen_port': self._tcp_port.get()})
        values['host_limits'], limit_errors = model.parse_limits({k: v.get() for k, v in self._limit_vars.items()})
        # the field name in front of the range (label keys are translated here, the model has no texts)
        errors += [(field, key, (self._get(args[0]),) + tuple(args[1:])) for field, key, args in limit_errors]
        return values, errors

    def has_changes(self) -> bool:
        values, errors = self._form_values()
        if errors:
            return True
        return not model.same_cfg(model.build_cfg(self._start_cfg, values, self._links), self._start_cfg)

    def save_config(self) -> bool:
        values, self.errors = self._form_values()
        self.show_errors()
        if self.errors:
            return False
        cfg = model.build_cfg(self.cfg_view().get_converse_cfg(), values, self._links)
        if model.same_cfg(cfg, self._start_cfg):
            return False
        count = model.master_off_partners(values['host_enabled'], self._links)
        if count and self._ask_master_on(count):
            values['host_enabled'] = True
            self._host_enabled.set(True)
            cfg = model.build_cfg(self.cfg_view().get_converse_cfg(), values, self._links)
        with cfg_tx(self) as tx:
            tx.set_converse_cfg(cfg)
            self._start_cfg = tx.get_converse_cfg()
            tx.on_done(lambda _failed: self._reload())      # the converse reads the stored config
        return True

    def _reload(self):
        """ the core stored the new config: the running converse takes it (converse.reload), the list shows its
        state again """
        core_link.call(self._settings_win, 'converse.reload')
        self._conv_state = None
        try:
            self._fill_list()
        except tk.TclError:             # window closed with OK meanwhile
            pass

    def _link_named(self, name):
        return next((link for link in self._links if link['name'] == name), None)

    def _ask_to_radio(self, name: str) -> bool:
        return bool(messagebox.askyesno(self._get('cv_ask_to_radio_title'),
                                        self._get('cv_ask_to_radio').format(name), parent=self))

    def _ask_master_on(self, count: int) -> bool:
        """ Active partners, master switch off: ask before saving (never silent) """
        return bool(messagebox.askyesno(self._get('cv_ask_title'), self._get('cv_ask_text').format(count),
                                        parent=self))

    def destroy_win(self):
        self._closed = True                 # an answer of converse.state on its way plans no round any more
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self.destroy()
