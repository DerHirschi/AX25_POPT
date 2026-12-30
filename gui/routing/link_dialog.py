"""Dialog 'New link' / 'Edit link' (TNN: LINKS + TYP [P] Port ALIAS:CALL Digis), plus the PoPT
fields export filter (no_export_via), transit lock (no_transit_with), "neighbour itself only" for
reports and transit (export_self_only / transit_self_only), N- on demand (constatus) and broadcast to NODES
(bcast_nodes, K1)."""
from __future__ import annotations
import tkinter as tk
from tkinter import ttk, messagebox

from ax25.ax25_netrom.codec import is_valid_call, norm_call
from cfg.popt_config import POPT_CFG
from core.routing.config import getNew_link_cfg, normalize_link, norm_alias, LOCAL_LINK_TYPES, RX_GATE_TYPES, \
    RX_TIMEOUT_RANGE, RX_TIMEOUT_DEFAULT, BCAST_NODES_TYPES
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_info import info_icon
from gui.routing.common import param_tip, param_tip_text
from gui.routing.param_tips import link_key

TYPE_CHOICES = [
    ('L', 'rt_type_L'),
    ('L+', 'rt_type_Lplus'),
    ('L-', 'rt_type_Lminus'),     # PRIO 112: quiet measurement with data probe
    ('N-', 'rt_type_Nminus'),
    ('N', 'rt_type_N'),
    ('N+', 'rt_type_Nplus'),
    ('I', 'rt_type_I'),
    ('F', 'rt_type_F'),
]


FILTER_WRAP = 240           # px: texts in the export / transit boxes (side by side)


WRAP_STYLE = 'RtWrap.TCheckbutton'
RX_MODES = ('ui', 'any')    # PRIO 112 3.5: the choice beside 'measure only after reception' ('ui' preset)


def _wrap(check: ttk.Checkbutton):
    """Long check texts of the filter boxes wrap: ttk.Checkbutton has no wraplength option, its style has
    (set again each time, a theme change drops it)."""
    try:
        ttk.Style(check).configure(WRAP_STYLE, wraplength=FILTER_WRAP)
        check.configure(style=WRAP_STYLE)
    except tk.TclError:
        pass        # style not available: the text stays in one line, the dialog only gets wider


class LinkDialog(tk.Toplevel):
    def __init__(self, master, ports: dict, link: dict | None, on_save, existing: list, add_win_gc=None,
                 local_only=False, new=False, link_calls=None):
        """local_only: dialog for a local station without NET/ROM (TNN: LINKS + L/L+), only
        the types L, L+ and L- are offered. new: `link` only pre-fills a new link.
        link_calls: calls of the configured links (choices of the export filter)."""
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        s = self._getTabStr
        self._choices = [t for t in TYPE_CHOICES if t[0] in LOCAL_LINK_TYPES] if local_only else \
            [t for t in TYPE_CHOICES if t[0] not in LOCAL_LINK_TYPES]
        self._add_win_gc = add_win_gc
        self.is_destroyed = False
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        if local_only:
            self.title(s('rt_dlg_local_edit') if link and not new else s('rt_dlg_local_new'))
        else:
            self.title(s('rt_dlg_link_edit') if link and not new else s('rt_dlg_link_new'))
        self.resizable(False, False)
        self.transient(master)
        self._ports = ports                 # {port_id: (name, typ)}
        self._on_save = on_save
        self._existing = existing
        self._orig = dict(link) if link and not new else None
        data = dict(getNew_link_cfg(), **(link or {}))
        if not link and local_only:
            data['typ'] = 'L'
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill=tk.BOTH, expand=True)
        row = 0

        def label(text):
            nonlocal row
            widget = ttk.Label(frm, text=text)
            widget.grid(row=row, column=0, sticky='w', pady=2, padx=(0, 8))
            return widget

        def tip(field, *widgets):
            param_tip(link_key(field, local_only), *widgets)

        lbl = label(s('rt_lbl_call'))
        self._call = tk.StringVar(self, value=data['call'])
        entry = ttk.Entry(frm, textvariable=self._call, width=12)
        entry.grid(row=row, column=1, sticky='w')
        tip('call', lbl, entry)
        row += 1
        lbl = label('Alias:')
        self._alias = tk.StringVar(self, value=data['alias'])
        entry = ttk.Entry(frm, textvariable=self._alias, width=8)
        entry.grid(row=row, column=1, sticky='w')
        tip('alias', lbl, entry)
        row += 1
        lbl = label(s('rt_lbl_type'))
        self._typ = ttk.Combobox(frm, state='readonly', width=44, values=[s(t[1]) for t in self._choices])
        codes = [t[0] for t in self._choices]
        default = codes.index('N') if 'N' in codes else 0
        self._typ.current(codes.index(data['typ']) if data['typ'] in codes else default)
        self._typ.grid(row=row, column=1, columnspan=3, sticky='w')
        self._typ.bind('<<ComboboxSelected>>', lambda _e: self._update_state())
        tip('typ', lbl, self._typ)
        row += 1
        lbl = label('Port:')
        port_values = [f'{pid}: {name} ({typ})' for pid, (name, typ) in sorted(ports.items())]
        self._port = ttk.Combobox(frm, state='readonly', width=30, values=port_values)
        ids = sorted(ports)
        if data['port_id'] in ids:
            self._port.current(ids.index(data['port_id']))
        elif ids:
            self._port.current(0)
        self._port.grid(row=row, column=1, columnspan=3, sticky='w')
        self._port.bind('<<ComboboxSelected>>', lambda _e: self._update_state())
        tip('port_id', lbl, self._port)
        row += 1
        lbl = label(s('rt_lbl_digis'))
        self._digis = tk.StringVar(self, value=' '.join(data['digis']))
        entry = ttk.Entry(frm, textvariable=self._digis, width=20)
        entry.grid(row=row, column=1, columnspan=2, sticky='w')
        tip('digis', lbl, entry)
        row += 1
        self._axip_frame = ttk.LabelFrame(frm, text=s('rt_lbl_axip'), padding=4)
        self._axip_frame.grid(row=row, column=0, columnspan=4, sticky='ew', pady=4)
        lbl = ttk.Label(self._axip_frame, text=s('rt_lbl_axip_host'))
        lbl.grid(row=0, column=0, padx=2)
        self._axip_ip = tk.StringVar(self, value=data['axip_ip'])
        self._axip_ip_entry = ttk.Entry(self._axip_frame, textvariable=self._axip_ip, width=22)
        self._axip_ip_entry.grid(row=0, column=1, padx=2)
        tip('axip_ip', lbl, self._axip_ip_entry)
        lbl = ttk.Label(self._axip_frame, text=s('rt_lbl_axip_port'))
        lbl.grid(row=0, column=2, padx=2)
        self._axip_port = tk.StringVar(self, value=str(data['axip_port'] or ''))
        self._axip_port_entry = ttk.Entry(self._axip_frame, textvariable=self._axip_port, width=7)
        self._axip_port_entry.grid(row=0, column=3, padx=2)
        tip('axip_port', lbl, self._axip_port_entry)
        info_icon(self._axip_frame, s('rt_hint_axip_empty')).grid(row=0, column=4, padx=2)    # GUI-2: fit 1280x720
        row += 1
        self._hidden = tk.BooleanVar(self, value=data['hidden'])
        # K1 (interop R82): 'broadcast to NODES' in the row of 'hidden' - no row of its own (the dialog has no
        # height left at 1280x720, see rx_gate below)
        flags = ttk.Frame(frm)
        flags.grid(row=row, column=0, columnspan=4, sticky='w')
        hidden = ttk.Checkbutton(flags, text=s('rt_chk_hidden'), variable=self._hidden)
        hidden.grid(row=0, column=0, sticky='w')
        tip('hidden', hidden)
        self._bcast_nodes = tk.BooleanVar(self, value=bool(data.get('bcast_nodes', False)))
        self._bcast_nodes_cb = ttk.Checkbutton(flags, text=s('rt_chk_bcast_nodes'), variable=self._bcast_nodes)
        self._bcast_nodes_cb.grid(row=0, column=1, sticky='w', padx=(12, 0))
        tip('bcast_nodes', self._bcast_nodes_cb)
        icon = info_icon(flags, lambda: param_tip_text(link_key('bcast_nodes'), POPT_CFG.get_guiCFG_language()))
        icon.grid(row=0, column=2, sticky='w', padx=2)
        row += 1
        self._constatus = tk.BooleanVar(self, value=data.get('constatus', True))
        self._constatus_cb = ttk.Checkbutton(frm, text=s('rt_chk_constatus'), variable=self._constatus)
        self._constatus_cb.grid(row=row, column=0, columnspan=4, sticky='w')
        tip('constatus', self._constatus_cb)
        row += 1
        self._enabled = tk.BooleanVar(self, value=data['enabled'])
        enabled = ttk.Checkbutton(frm, text=s('rt_chk_enabled'), variable=self._enabled)
        enabled.grid(row=row, column=0, sticky='w')
        tip('enabled', enabled)
        # PRIO 112 (linkprobe_lmin.md 3.5): L+ / L- measure only after a frame of the peer was heard - in the row
        # of 'enabled' (a row of its own made the dialog 20 px higher than 1280x720 with 10 % wider fonts)
        rx = ttk.Frame(frm)
        rx.grid(row=row, column=1, columnspan=3, sticky='w')
        gate = str(data.get('rx_gate') or '')
        self._rx_on = tk.BooleanVar(self, value=gate in RX_MODES)
        self._rx_cb = ttk.Checkbutton(rx, text=s('lp_rx_gate'), variable=self._rx_on, command=self._update_state)
        self._rx_cb.pack(side=tk.LEFT)
        self._rx_mode = ttk.Combobox(rx, state='readonly', width=18,
                                     values=[s(f'lp_rx_{mode}') for mode in RX_MODES])
        self._rx_mode.current(RX_MODES.index(gate) if gate in RX_MODES else 0)
        self._rx_mode.pack(side=tk.LEFT, padx=(6, 6))
        rx_lbl = ttk.Label(rx, text=s('lp_rx_timeout'))
        rx_lbl.pack(side=tk.LEFT)
        self._rx_timeout = tk.StringVar(self, value=str(data.get('rx_timeout_min') or RX_TIMEOUT_DEFAULT))
        self._rx_timeout_box = ttk.Spinbox(rx, from_=RX_TIMEOUT_RANGE[0], to=RX_TIMEOUT_RANGE[1], increment=10,
                                           width=6, textvariable=self._rx_timeout)
        self._rx_timeout_box.pack(side=tk.LEFT, padx=(4, 0))
        tip('rx_gate', self._rx_cb, self._rx_mode)
        tip('rx_timeout_min', rx_lbl, self._rx_timeout_box)
        row += 1
        lbl = label('Info:')
        self._info = tk.StringVar(self, value=data['info'])
        entry = ttk.Entry(frm, textvariable=self._info, width=44)
        entry.grid(row=row, column=1, columnspan=3, sticky='w')
        tip('info', lbl, entry)
        row += 1
        # export filter and transit lock side by side, their hints behind ⓘ (GUI-2>NETROM-8: the dialog was up to
        # 240 px higher than 1280x720 and not resizable)
        filters = ttk.Frame(frm)
        filters.grid(row=row, column=0, columnspan=4, sticky='ew', pady=4)
        filters.columnconfigure((0, 1), weight=1, uniform='filter')
        # export filter: links whose destinations are never announced on this link
        exp = ttk.LabelFrame(filters, text=s('rt_lbl_export_filter'), padding=4)
        exp.grid(row=0, column=0, sticky='nsew', padx=(0, 4))
        info_icon(exp, s('rt_hint_export_filter')).pack(anchor='e')
        calls = sorted({c for c in (link_calls or []) if c != data['call']} | set(data.get('no_export_via', [])))
        self._export_calls = calls
        self._export = tk.Listbox(exp, selectmode=tk.MULTIPLE, height=min(6, max(2, len(calls))),
                                  exportselection=False, width=14)
        for index, call in enumerate(calls):
            self._export.insert(tk.END, call)
            if call in data.get('no_export_via', []):
                self._export.selection_set(index)
        self._export.pack(fill=tk.X, pady=2)
        tip('no_export_via', self._export)
        if not calls:
            ttk.Label(exp, text=s('rt_hint_export_no_links'), wraplength=FILTER_WRAP, justify=tk.LEFT).pack(anchor='w')
        # of everything learned over this link only the neighbour itself is announced on other links
        self._export_self = tk.BooleanVar(self, value=bool(data.get('export_self_only', False)))
        self._export_self_cb = ttk.Checkbutton(exp, text=s('rt_chk_export_self_only'), variable=self._export_self)
        _wrap(self._export_self_cb)
        self._export_self_cb.pack(anchor='w')
        tip('export_self_only', self._export_self_cb)
        # PoPT transit lock (no forwarding between this link and the marked links)
        tra = ttk.LabelFrame(filters, text=s('rt_lbl_transit_lock'), padding=4)
        tra.grid(row=0, column=1, sticky='nsew', padx=(4, 0))
        info_icon(tra, s('rt_hint_transit_lock')).pack(anchor='e')
        t_calls = sorted({c for c in (link_calls or []) if c != data['call']} | set(data.get('no_transit_with', [])))
        self._transit_calls = t_calls
        self._transit = tk.Listbox(tra, selectmode=tk.MULTIPLE, height=min(6, max(2, len(t_calls))),
                                   exportselection=False, width=14)
        for index, call in enumerate(t_calls):
            self._transit.insert(tk.END, call)
            if call in data.get('no_transit_with', []):
                self._transit.selection_set(index)
        self._transit.pack(fill=tk.X, pady=2)
        tip('no_transit_with', self._transit)
        if not t_calls:
            ttk.Label(tra, text=s('rt_hint_export_no_links'), wraplength=FILTER_WRAP, justify=tk.LEFT).pack(anchor='w')
        # transit between this link and other links only to / from the neighbour itself
        self._transit_self = tk.BooleanVar(self, value=bool(data.get('transit_self_only', False)))
        self._transit_self_cb = ttk.Checkbutton(tra, text=s('rt_chk_transit_self_only'), variable=self._transit_self)
        _wrap(self._transit_self_cb)
        self._transit_self_cb.pack(anchor='w')
        tip('transit_self_only', self._transit_self_cb)
        row += 1
        info_icon(frm, s('rt_hint_self_only_test')).grid(row=row, column=0, sticky='sw', pady=(8, 0))
        btn = ttk.Frame(frm)
        btn.grid(row=row, column=1, columnspan=3, sticky='e', pady=(8, 0))
        ttk.Button(btn, text=s('rt_btn_apply'), command=self._save).pack(side=tk.LEFT, padx=2)
        ttk.Button(btn, text=s('rt_btn_cancel'), command=self.destroy).pack(side=tk.LEFT, padx=2)
        self._update_state()
        self.bind('<Escape>', lambda _e: self.destroy())
        self.grab_set()

    def _selected_port(self) -> int:
        ids = sorted(self._ports)
        index = self._port.current()
        return ids[index] if 0 <= index < len(ids) else 0

    def _selected_type(self) -> str:
        return self._choices[self._typ.current()][0]

    def _update_state(self):
        is_axip = self._ports.get(self._selected_port(), ('', ''))[1] == 'AXIP'
        state = tk.NORMAL if is_axip else tk.DISABLED
        self._axip_ip_entry.configure(state=state)
        self._axip_port_entry.configure(state=state)
        self._constatus_cb.state(['!disabled'] if self._selected_type() == 'N-' else ['disabled'])
        self._bcast_nodes_cb.state(['!disabled'] if self._selected_type() in BCAST_NODES_TYPES else ['disabled'])
        # both switches have no effect on local stations (L/L+): locked there (config_check warns)
        local = ['disabled'] if self._selected_type() in LOCAL_LINK_TYPES else ['!disabled']
        self._export_self_cb.state(local)
        self._transit_self_cb.state(local)
        # PRIO 112 3.5: only L+ / L-; mode and time-out only with the tick
        gated = self._selected_type() in RX_GATE_TYPES
        self._rx_cb.state(['!disabled'] if gated else ['disabled'])
        on = ['!disabled'] if gated and self._rx_on.get() else ['disabled']
        self._rx_mode.state(on)                     # 'readonly' stays a flag of its own
        self._rx_timeout_box.state(on)

    def _rx_values(self):
        """ (rx_gate, rx_timeout_min) for the link; None if the time-out is out of range """
        low, high = RX_TIMEOUT_RANGE
        try:
            minutes = int(str(self._rx_timeout.get()).strip())
        except ValueError:
            return None
        if not low <= minutes <= high:
            return None
        gate = ''
        if self._selected_type() in RX_GATE_TYPES and self._rx_on.get():
            gate = RX_MODES[max(0, self._rx_mode.current())]
        return gate, minutes

    def _error(self, key: str, **args):
        messagebox.showerror('Link', self._getTabStr(key).format(**args), parent=self)

    def _save(self):
        call = norm_call(self._call.get())
        if not is_valid_call(call):
            return self._error('rt_err_call', call=call)
        digis = [norm_call(c) for c in self._digis.get().replace(',', ' ').split() if c.strip()]
        if len(digis) > 2 or not all(is_valid_call(d) for d in digis):
            return self._error('rt_err_digis')
        port_id = self._selected_port()
        is_axip = self._ports.get(port_id, ('', ''))[1] == 'AXIP'
        try:
            axip_port = int(self._axip_port.get() or 0) if is_axip else 0
        except ValueError:
            return self._error('rt_err_udp_port')
        if is_axip and self._axip_ip.get().strip() and not 0 < axip_port < 65536:
            return self._error('rt_err_udp_port')
        orig_key = (self._orig['call'], self._orig['port_id']) if self._orig else None
        for item in self._existing:
            if (item['call'], item['port_id']) == (call, port_id) and (call, port_id) != orig_key:
                return self._error('rt_err_link_exists', call=call, port=port_id)
        alias = self._alias.get().strip().upper()
        if alias and norm_alias(alias) != alias.lstrip('#'):
            return self._error('rt_err_alias')
        rx = self._rx_values()
        if rx is None:
            return self._error('lp_rx_err_timeout', low=RX_TIMEOUT_RANGE[0], high=RX_TIMEOUT_RANGE[1])
        link = normalize_link(dict(
            call=call, alias=alias, typ=self._selected_type(), port_id=port_id,
            digis=digis, hidden=self._hidden.get(), enabled=self._enabled.get(),
            axip_ip=self._axip_ip.get().strip() if is_axip else '', axip_port=axip_port, info=self._info.get(),
            constatus=self._constatus.get(), bcast_nodes=bool(self._bcast_nodes.get()),
            no_export_via=[self._export_calls[i] for i in self._export.curselection()],
            no_transit_with=[self._transit_calls[i] for i in self._transit.curselection()],
            export_self_only=bool(self._export_self.get()),
            transit_self_only=bool(self._transit_self.get()),
            rx_gate=rx[0], rx_timeout_min=rx[1],
        ))
        if link is None:
            return self._error('rt_err_link_data')
        self._on_save(self._orig, link)
        self.destroy()

    def destroy(self):
        if self.is_destroyed:
            return
        self.is_destroyed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        super().destroy()
        if self._add_win_gc is not None:
            self._add_win_gc(self)      # released by guiMain's win_gc in the Tk thread

    @staticmethod
    def all_dead() -> bool:
        return True
