import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class NetRomSettings(ttk.Frame):
    def __init__(self, tabctl, root_win=None):
        super().__init__(tabctl)
        self._root_win = root_win
        self._getTabStr = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._cfg = POPT_CFG.get_CFG_by_key('routing') or {}
        netrom = dict((self._cfg.get('netrom') or {}))
        self._vars = {}

        main = ttk.Frame(self, padding='20 15')
        main.pack(fill='both', expand=True)

        help_frame = ttk.LabelFrame(main, text='Erklärung', padding='10 8')
        help_frame.pack(fill='x', pady=(0, 10))
        help_text = (
            "Node Call: Eigener NetRom-Node-Rufname (Call-SSID). Wird als Quelle für NetRom-L4/Node-Links verwendet. Muss gesetzt sein.\n"
            "Alias: NetRom-Alias (max. 6 Zeichen), wird in NODES-Broadcasts angezeigt/gesendet.\n"
            "Default Quality: Standard-Qualität für lokale Routen/Einträge.\n"
            "Min Quality: Mindest-Qualität; Routen unter diesem Wert werden ignoriert.\n"
            "Obsolescence: Obsoleszenz-Wert für NetRom-Routen (TNN-typischer Lebensdauer/Alterungs-Parameter).\n"
            "TTL: Time-To-Live für NetRom-L4-Pakete (max. Hop-/Lebensdauerbegrenzung).\n"
            "NODES Interval: Standardintervall für NODES-Broadcasts in Sekunden (pro Port überschreibbar).\n"
            "L3 RTT Interval: Intervall für L3RTT-Messungen in Sekunden.\n"
            "Enabled: NetRom global aktivieren/deaktivieren.\n"
            "Auto connect neighbors: Nur explizit konfigurierte Nachbar-Links aus der Neighbor-Liste automatisch verbinden.\n"
            "Use INP3: INP3-Funktionen aktivieren (nur wenn passend unterstützt/konfiguriert).\n"
            "Origin only digipeat: Spezialoption für Digipeat/Origin-Verhalten (nur bei Bedarf aktivieren).\n"
            "Advertise local stations: Lokale Stationen aus der Liste als NetRom-Destinationen teilen.\n"
            "Hidden local calls: Komma-getrennte Rufzeichen als geheime lokale Links behandeln (nicht in NODES broadcasten).\n"
            "Per-Port: NODES send=UI-Broadcast auf diesem Port senden; Quality/Path quality=Port-Qualitätswerte für Routing/NODES; "
            "NODES interval=Port-spezifisches NODES-Intervall (Sekunden, z.B. 300). Ports ohne Haken werden nicht für NODES benutzt."
        )
        ttk.Label(help_frame, text=help_text, justify='left', wraplength=980).pack(anchor='w')

        node_frame = ttk.LabelFrame(main, text='NetRom / Node', padding='10 8')
        node_frame.pack(fill='x', pady=(0, 10))
        self._add_entry(node_frame, 0, 'Node Call (node_call)', 'node_call', netrom.get('node_call', ''), width=12)
        self._add_entry(node_frame, 0, 'Alias', 'alias', netrom.get('alias', ''), width=10, col=2)
        self._add_entry(node_frame, 1, 'Default Quality', 'default_quality', str(netrom.get('default_quality', 255)), width=6)
        self._add_entry(node_frame, 1, 'Min Quality', 'min_quality', str(netrom.get('min_quality', 73)), width=6, col=2)
        self._add_entry(node_frame, 2, 'Obsolescence (hops)', 'obsolescence', str(netrom.get('obsolescence', 6)), width=6)
        self._add_entry(node_frame, 2, 'TTL', 'ttl', str(netrom.get('ttl', 7)), width=6, col=2)
        self._add_entry(node_frame, 3, 'NODES Interval (s)', 'nodes_interval', str(netrom.get('nodes_interval', netrom.get('broadcast_interval', 300))), width=8)
        self._add_entry(node_frame, 3, 'L3 RTT Interval (s)', 'l3rtt_interval', str(netrom.get('l3rtt_interval', 900)), width=8, col=2)

        flags = ttk.LabelFrame(main, text='Behavior', padding='10 8')
        flags.pack(fill='x', pady=(0, 10))
        self._add_check(flags, 0, 0, 'Enabled', 'enabled', bool(netrom.get('enabled', True)))
        self._add_check(flags, 0, 1, 'Auto connect neighbors', 'auto_connect_neighbors', bool(netrom.get('auto_connect_neighbors', True)))
        self._add_check(flags, 0, 2, 'Use INP3', 'use_inp3', bool(netrom.get('use_inp3', False)))
        self._add_check(flags, 1, 0, 'Origin only digipeat', 'origin_only_digipeat', bool(netrom.get('origin_only_digipeat', False)))
        self._add_check(flags, 1, 1, 'Advertise local station calls', 'advertise_local_stations', bool(netrom.get('advertise_local_stations', False)))
        hidden_calls = netrom.get('local_station_hidden', netrom.get('local_stations_hidden', []) or []) or []
        if isinstance(hidden_calls, str):
            hidden_calls = hidden_calls.split(',')
        elif isinstance(hidden_calls, bool):
            hidden_calls = []
        self._add_entry(flags, 2, 'Hidden local calls (comma, not shared)', 'local_station_hidden_csv', ','.join(str(c).strip().upper() for c in hidden_calls if str(c).strip()), width=40, col=0)

        port_frame = ttk.LabelFrame(main, text='Per-Port NetRom Options', padding='10 8')
        port_frame.pack(fill='both', expand=True)

        cols = ('port', 'name', 'typ', 'nodes', 'quality', 'path_quality', 'nodes_interval')
        self._tree = ttk.Treeview(port_frame, columns=cols, show='headings', height=8)
        for c, w in [('port', 50), ('name', 120), ('typ', 90), ('nodes', 80), ('quality', 80), ('path_quality', 90), ('nodes_interval', 100)]:
            self._tree.heading(c, text=c)
            self._tree.column(c, width=w, anchor='w', stretch=(c == 'name'))
        self._tree.pack(fill='both', expand=True, side=tk.LEFT)
        sb = ttk.Scrollbar(port_frame, orient='vertical', command=self._tree.yview)
        self._tree.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill='y')

        edit = ttk.Frame(port_frame)
        edit.pack(fill='x', padx=(8, 0))
        self._p_enabled = tk.BooleanVar(value=True)
        self._p_quality = tk.StringVar(value='255')
        self._p_path_quality = tk.StringVar(value='255')
        self._p_nodes_interval = tk.StringVar(value='300')
        ttk.Checkbutton(edit, text='NODES send on port', variable=self._p_enabled).pack(anchor='w', pady=2)
        ttk.Label(edit, text='Quality').pack(anchor='w')
        ttk.Entry(edit, textvariable=self._p_quality, width=8).pack(anchor='w', pady=(0, 4))
        ttk.Label(edit, text='Path quality').pack(anchor='w')
        ttk.Entry(edit, textvariable=self._p_path_quality, width=8).pack(anchor='w', pady=(0, 4))
        ttk.Label(edit, text='NODES interval (s)').pack(anchor='w')
        ttk.Entry(edit, textvariable=self._p_nodes_interval, width=8).pack(anchor='w', pady=(0, 6))
        ttk.Button(edit, text='Apply to selected port', command=self._apply_port_row).pack(anchor='w')
        ttk.Label(edit, text='(Save settings to persist)\nNODES send steuert, ob auf diesem Port Nodes-Broadcasts gesendet werden.', foreground='#666', justify='left').pack(anchor='w', pady=(8, 0))

        self._port_cfg_cache = {}
        self._tree.bind('<<TreeviewSelect>>', self._on_port_select)
        self._load_ports()

    def _add_entry(self, parent, row, label, key, value, width=10, col=0):
        ttk.Label(parent, text=label).grid(row=row, column=col, sticky='w', padx=(0, 6), pady=2)
        var = tk.StringVar(value=str(value if value is not None else ''))
        ent = ttk.Entry(parent, textvariable=var, width=width)
        ent.grid(row=row, column=col + 1, sticky='w', padx=(0, 16), pady=2)
        self._vars[key] = var
        return var

    def _add_check(self, parent, row, col, label, key, value):
        var = tk.BooleanVar(value=bool(value))
        ttk.Checkbutton(parent, text=label, variable=var).grid(row=row, column=col, sticky='w', padx=(0, 16), pady=2)
        self._vars[key] = var
        return var

    def _load_ports(self):
        port_cfgs = POPT_CFG.get_CFG_by_key('port_cfgs') or {}
        routing = POPT_CFG.get_CFG_by_key('routing') or {}
        nr_ports = dict(((routing.get('netrom') or {}).get('ports') or {}))
        self._port_cfg_cache = {}
        for port_id, pcfg in sorted(port_cfgs.items(), key=lambda x: int(x[0])):
            pnr = dict(nr_ports.get(str(port_id), {}) or nr_ports.get(int(port_id), {}) or {})
            row = {
                'enabled': bool(pnr.get('enabled', True)),
                'quality': int(pnr.get('quality', 255)),
                'path_quality': int(pnr.get('path_quality', pnr.get('quality', 255))),
                'nodes_interval': int(pnr.get('nodes_interval', 300)),
            }
            self._port_cfg_cache[str(port_id)] = row
            self._tree.insert('', 'end', iid=str(port_id), values=(
                port_id,
                pcfg.get('parm_PortName', ''),
                pcfg.get('parm_PortTyp', ''),
                'yes' if row['enabled'] else 'no',
                row['quality'],
                row['path_quality'],
                row['nodes_interval'],
            ))
        children = self._tree.get_children()
        if children:
            self._tree.selection_set(children[0])
            self._on_port_select()

    def _on_port_select(self, _event=None):
        sel = self._tree.selection()
        if not sel:
            return
        row = self._port_cfg_cache.get(sel[0], {})
        self._p_enabled.set(bool(row.get('enabled', True)))
        self._p_quality.set(str(row.get('quality', 255)))
        self._p_path_quality.set(str(row.get('path_quality', 255)))
        self._p_nodes_interval.set(str(row.get('nodes_interval', 300)))

    def _apply_port_row(self):
        sel = self._tree.selection()
        if not sel:
            return
        pid = sel[0]
        try:
            quality = max(0, min(255, int(self._p_quality.get() or 255)))
        except Exception:
            quality = 255
        try:
            pquality = max(0, min(255, int(self._p_path_quality.get() or quality)))
        except Exception:
            pquality = quality
        try:
            nint = max(30, int(self._p_nodes_interval.get() or 300))
        except Exception:
            nint = 300
        row = {
            'enabled': bool(self._p_enabled.get()),
            'quality': quality,
            'path_quality': pquality,
            'nodes_interval': nint,
        }
        self._port_cfg_cache[pid] = row
        vals = list(self._tree.item(pid, 'values'))
        if vals:
            vals[3] = 'yes' if row['enabled'] else 'no'
            vals[4] = row['quality']
            vals[5] = row['path_quality']
            vals[6] = row['nodes_interval']
            self._tree.item(pid, values=vals)

    def save_config(self):
        routing = POPT_CFG.get_CFG_by_key('routing') or {}
        netrom = dict((routing.get('netrom') or {}))
        # text/int
        netrom['node_call'] = str(self._vars['node_call'].get() or '').upper().strip()
        netrom['alias'] = str(self._vars['alias'].get() or '').upper().strip()[:6]
        for key, default, lo, hi in [
            ('default_quality', 255, 0, 255),
            ('min_quality', 73, 0, 255),
            ('obsolescence', 6, 1, 255),
            ('ttl', 7, 1, 63),
            ('nodes_interval', 300, 30, 86400),
            ('l3rtt_interval', 900, 30, 86400),
        ]:
            try:
                netrom[key] = max(lo, min(hi, int(self._vars[key].get() or default)))
            except Exception:
                netrom[key] = default
        # bools
        for key in ['enabled', 'auto_connect_neighbors', 'use_inp3', 'origin_only_digipeat', 'advertise_local_stations']:
            netrom[key] = bool(self._vars[key].get())
        hidden_csv = str(self._vars.get('local_station_hidden_csv', tk.StringVar(value='')).get() or '')
        netrom['local_station_hidden'] = [c.strip().upper() for c in hidden_csv.split(',') if c.strip()]
        # per-port
        # apply selected edits first
        self._apply_port_row()
        ports = {}
        for pid, row in self._port_cfg_cache.items():
            ports[str(pid)] = {
                'enabled': bool(row.get('enabled', True)),
                'quality': int(row.get('quality', 255)),
                'path_quality': int(row.get('path_quality', 255)),
                'nodes_interval': int(row.get('nodes_interval', 300)),
            }
        netrom['ports'] = ports

        routing['netrom'] = netrom
        POPT_CFG.set_CFG_by_key('routing', routing)
        return True

    def update_language(self):
        pass

    def destroy_win(self):
        self.destroy()
