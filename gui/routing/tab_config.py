"""Tab 'Konfiguration': node, links, local stations (own PoPT stations and external
stations without NET/ROM), parameters, routing bridge."""
import copy
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

from cfg.popt_config import POPT_CFG
from core.routing.bridge import CLASSES
from core.routing.config import get_node_stations, resolve_node_call, normalize_routing_cfg, norm_alias, \
    LOCAL_LINK_TYPES
from core.routing.constants import PARAM_LIMITS
from gui.routing.common import SortableTree
from gui.routing.link_dialog import LinkDialog

PARAM_TEXT = [
    ('min_quality', '17 Min-Quality (NET/ROM)'),
    ('l3_max_lt', '18 L3-MaxLT (Hops)'),
    ('infocast', '19 Infocast (x10 s, N+)'),
    ('broadcast', '20 Broadcast (min, N-)'),
    ('lifetime', '21 Lifetime (TTL)'),
    ('t_window', '22 T-Window (L4)'),
    ('l4_bsytim', '23 L4-Bsytim'),
    ('l4_retrans', '24 L4-Retrans'),
    ('l4_acktim', '25 L4-Acktim'),
    ('timeout', '13 Timeout (L4, s)'),
    ('l4_timeout', 'L4-Timeout (s, N- bei Bedarf)'),
    ('l3_max_time', '02 L3-MaxTime (x10 ms, 0=aus)'),
    ('test_ssid', '10 TestSSID (L+)'),
    ('max_nodes', 'Max. Ziele'),
]
LINK_COLUMNS = [
    ('call', 'Alias:Call', 130), ('typ', 'Typ', 40, tk.CENTER), ('port', 'Port', 45, tk.CENTER),
    ('digis', 'Digis', 100), ('axip', 'AXIP', 170), ('hidden', 'Geheim', 55, tk.CENTER),
    ('enabled', 'Aktiv', 45, tk.CENTER), ('info', 'Info', 150),
]
LOCAL_COLUMNS = [
    ('call', 'Station', 90), ('alias', 'Alias', 60), ('cli', 'CLI', 70, tk.CENTER),
    ('link', 'als lokaler Link', 110, tk.CENTER),
    ('typ', 'Typ', 40, tk.CENTER), ('hidden', 'Geheim', 55, tk.CENTER),
]


class ConfigTab(ttk.Frame):
    def __init__(self, master, window):
        super().__init__(master)
        self._win = window
        self._cfg = POPT_CFG.get_routing_cfg()
        self._dirty = False
        canvas_frame = ttk.Frame(self)
        canvas_frame.pack(fill=tk.BOTH, expand=True)
        left = ttk.Frame(canvas_frame)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=4, pady=4)
        right = ttk.Frame(canvas_frame)
        right.pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=4)

        # --- node ---
        node = ttk.LabelFrame(left, text='Node')
        node.pack(fill=tk.X)
        self._enabled = tk.BooleanVar(value=self._cfg['enabled'])
        ttk.Checkbutton(node, text='Routing aktiv', variable=self._enabled,
                        command=self._mark).grid(row=0, column=0, sticky='w', padx=4)
        ttk.Label(node, text='Node-Call (Station mit CLI NODE):').grid(row=0, column=1, padx=(16, 2))
        self._node_call = ttk.Combobox(node, state='readonly', width=10, values=get_node_stations(POPT_CFG))
        self._node_call.set(resolve_node_call(POPT_CFG, self._cfg) or self._cfg.get('node_call', ''))
        self._node_call.grid(row=0, column=2)
        self._node_call.bind('<<ComboboxSelected>>', lambda _e: (self._mark(), self._fill_local()))
        ttk.Label(node, text='Alias:').grid(row=0, column=3, padx=(16, 2))
        self._alias = tk.StringVar(value=self._cfg['alias'])
        ttk.Entry(node, textvariable=self._alias, width=8).grid(row=0, column=4)
        self._alias.trace_add('write', lambda *_a: self._mark())
        if not get_node_stations(POPT_CFG):
            ttk.Label(node, text='Keine Station mit CLI-Typ NODE vorhanden – bitte in den Stations-Einstellungen '
                                 'anlegen.', foreground='#b00000').grid(row=1, column=0, columnspan=5, sticky='w')
        if self._cfg.get('migrated_from'):
            ttk.Label(node, text='Hinweis: Links wurden aus der alten Konfiguration übernommen und deaktiviert. '
                                 'Bitte prüfen und aktivieren.', foreground='#a06a00'
                      ).grid(row=2, column=0, columnspan=5, sticky='w')

        # --- links ---
        links = ttk.LabelFrame(left, text='Links (Nachbarn: NET/ROM, INP, FlexNet)')
        links.pack(fill=tk.BOTH, expand=True, pady=4)
        bar = ttk.Frame(links)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text='Neuer Link', command=self._new_link).pack(side=tk.LEFT, padx=2, pady=2)
        ttk.Button(bar, text='Bearbeiten', command=self._edit_link).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text='Löschen', command=self._del_link).pack(side=tk.LEFT, padx=2)
        self._links = SortableTree(links, LINK_COLUMNS, height=6)
        self._links.pack(fill=tk.BOTH, expand=True)
        self._links.tree.bind('<Double-1>', lambda _e: self._edit_link())

        # --- external local stations (TNN: LINKS + L/L+ Port ALIAS:CALL Digis) ---
        ext = ttk.LabelFrame(left, text='Lokale Stationen ohne NET/ROM (werden als Ziel gemeldet, wie TNN L/L+)')
        ext.pack(fill=tk.BOTH, expand=True, pady=4)
        bar = ttk.Frame(ext)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text='Neue lokale Station', command=lambda: self._new_link(True)
                   ).pack(side=tk.LEFT, padx=2, pady=2)
        ttk.Button(bar, text='Bearbeiten', command=lambda: self._edit_link(True)).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text='Löschen', command=lambda: self._del_link(True)).pack(side=tk.LEFT, padx=2)
        self._ext = SortableTree(ext, LINK_COLUMNS, height=4)
        self._ext.pack(fill=tk.BOTH, expand=True)
        self._ext.tree.bind('<Double-1>', lambda _e: self._edit_link(True))

        # --- local stations ---
        local = ttk.LabelFrame(left, text='Eigene PoPT-Stationen als lokale Links')
        local.pack(fill=tk.BOTH, expand=True, pady=4)
        bar = ttk.Frame(local)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text='Als Link an/aus', command=self._toggle_local).pack(side=tk.LEFT, padx=2, pady=2)
        ttk.Button(bar, text='Geheim an/aus', command=self._toggle_local_hidden).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text='Typ L / L+', command=self._toggle_local_typ).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text='Alias…', command=self._set_local_alias).pack(side=tk.LEFT, padx=2)
        self._local = SortableTree(local, LOCAL_COLUMNS, height=4)
        self._local.pack(fill=tk.BOTH, expand=True)
        self._local.tree.bind('<Double-1>', lambda _e: self._set_local_alias())

        # --- params ---
        params = ttk.LabelFrame(right, text='Parameter (wie TNN PARMS)')
        params.pack(fill=tk.X)
        self._params = {}
        for index, (key, text) in enumerate(PARAM_TEXT):
            ttk.Label(params, text=text).grid(row=index, column=0, sticky='w', padx=2)
            low, high = PARAM_LIMITS[key]
            var = tk.StringVar(value=str(self._cfg['params'][key]))
            var.trace_add('write', lambda *_a: self._mark())
            ttk.Spinbox(params, from_=low, to=high, textvariable=var, width=7).grid(row=index, column=1, padx=2)
            self._params[key] = var

        # --- bridge ---
        bridge = ttk.LabelFrame(right, text='Routing-Bridge: Ziele von → melden an')
        bridge.pack(fill=tk.X, pady=6)
        targets = [c for c in CLASSES if c != 'local']
        for col, dst in enumerate(targets):
            ttk.Label(bridge, text=dst).grid(row=0, column=col + 1, padx=2)
        self._bridge = {}
        for row, src in enumerate(CLASSES):
            ttk.Label(bridge, text=src).grid(row=row + 1, column=0, sticky='w', padx=2)
            for col, dst in enumerate(targets):
                var = tk.BooleanVar(value=self._cfg['bridge'][src][dst])
                cb = ttk.Checkbutton(bridge, variable=var, command=self._mark)
                cb.grid(row=row + 1, column=col + 1)
                if src == dst:
                    cb.state(['disabled'])
                self._bridge[(src, dst)] = var

        btn = ttk.Frame(right)
        btn.pack(fill=tk.X, pady=8)
        self._save_btn = ttk.Button(btn, text='Speichern & anwenden', command=self._save)
        self._save_btn.pack(fill=tk.X)
        ttk.Button(btn, text='Verwerfen', command=self._reload).pack(fill=tk.X, pady=2)
        self._state = ttk.Label(btn, text='')
        self._state.pack(fill=tk.X)
        self._fill_links()
        self._fill_local()

    # ---- helpers ------------------------------------------------------------
    def _mark(self):
        self._dirty = True
        self._state.configure(text='ungespeicherte Änderungen', foreground='#b00000')

    @staticmethod
    def ports() -> dict:
        result = {}
        for port_id, cfg in POPT_CFG.get_port_CFGs().items():
            if cfg:
                result[int(port_id)] = (cfg.get('parm_PortName', ''), cfg.get('parm_PortTyp', ''))
        return result

    def _fill_links(self):
        rows, ext_rows = [], []
        for link in self._cfg['links']:
            axip = f"{link['axip_ip']}:{link['axip_port']}" if link['axip_ip'] else ''
            target = ext_rows if link['typ'] in LOCAL_LINK_TYPES else rows
            target.append((f"{link['call']}|{link['port_id']}", (
                f"{link['alias']}:{link['call']}" if link['alias'] else link['call'], link['typ'], link['port_id'],
                ' '.join(link['digis']), axip, 'J' if link['hidden'] else '', 'J' if link['enabled'] else 'nein',
                link['info'],
            ), ('up' if link['enabled'] else 'off',)))
        self._links.set_rows(rows)
        self._ext.set_rows(ext_rows)

    def _fill_local(self):
        node_call = self._node_call.get()
        local = {item['call']: item for item in self._cfg['local']}
        rows = []
        for call, stat in sorted(POPT_CFG.get_stat_CFGs().items()):
            if call == node_call:
                continue
            item = local.get(call)
            rows.append((call, (
                call, item.get('alias', '') if item else '', stat.get('stat_parm_cli', ''), 'ja' if item and item['enabled'] else '-',
                item['typ'] if item else '', 'J' if item and item['hidden'] else '',
            ), ('up' if item and item['enabled'] else 'off',)))
        self._local.set_rows(rows)

    def _find_link(self, iid: str):
        for link in self._cfg['links']:
            if f"{link['call']}|{link['port_id']}" == iid:
                return link
        return None

    # ---- links ----------------------------------------------------------------
    def _store_link(self, orig, link):
        if orig is not None:
            self._cfg['links'] = [lk for lk in self._cfg['links']
                                  if (lk['call'], lk['port_id']) != (orig['call'], orig['port_id'])]
        self._cfg['links'].append(link)
        self._fill_links()
        self._mark()

    def _new_link(self, local=False):
        LinkDialog(self, self.ports(), None, self._store_link, self._cfg['links'], self._win.add_win_gc,
                   local_only=local)

    def _edit_link(self, local=False):
        link = self._find_link((self._ext if local else self._links).selected())
        if link is not None:
            LinkDialog(self, self.ports(), link, self._store_link, self._cfg['links'], self._win.add_win_gc,
                       local_only=local)

    def _del_link(self, local=False):
        link = self._find_link((self._ext if local else self._links).selected())
        if link is None:
            return
        if messagebox.askyesno('Link löschen', f"Link {link['call']} (Port {link['port_id']}) löschen?", parent=self):
            self._cfg['links'].remove(link)
            self._fill_links()
            self._mark()

    # ---- local stations ---------------------------------------------------------
    def _local_item(self, create=False):
        call = self._local.selected()
        if not call:
            return None
        for item in self._cfg['local']:
            if item['call'] == call:
                return item
        if create:
            item = dict(call=call, alias='', typ='L', hidden=False, enabled=False)
            self._cfg['local'].append(item)
            return item
        return None

    def _toggle_local(self):
        item = self._local_item(create=True)
        if item:
            item['enabled'] = not item['enabled']
            self._fill_local()
            self._mark()

    def _toggle_local_hidden(self):
        item = self._local_item(create=True)
        if item:
            item['hidden'] = not item['hidden']
            self._fill_local()
            self._mark()

    def _toggle_local_typ(self):
        item = self._local_item(create=True)
        if item:
            item['typ'] = 'L+' if item['typ'] == 'L' else 'L'
            self._fill_local()
            self._mark()

    def _set_local_alias(self):
        item = self._local_item(create=True)
        if not item:
            return
        value = simpledialog.askstring('Alias', f"Alias für {item['call']} (max. 6 Zeichen, leer = keiner):",
                                       initialvalue=item.get('alias', ''), parent=self)
        if value is None:
            return
        value = value.strip().upper()
        if value and norm_alias(value) != value.lstrip('#'):
            messagebox.showerror('Alias', 'Alias: max. 6 Zeichen, nur A-Z, 0-9, - und _', parent=self)
            return
        item['alias'] = norm_alias(value)
        self._fill_local()
        self._mark()

    # ---- save -----------------------------------------------------------------------
    def _collect(self) -> dict:
        cfg = copy.deepcopy(self._cfg)
        cfg['enabled'] = self._enabled.get()
        cfg['node_call'] = self._node_call.get()
        cfg['alias'] = self._alias.get().strip().upper()[:6]
        for key, var in self._params.items():
            try:
                cfg['params'][key] = int(var.get())
            except ValueError:
                pass
        for (src, dst), var in self._bridge.items():
            cfg['bridge'][src][dst] = bool(var.get())
        cfg['local'] = [item for item in cfg['local']
                        if item['enabled'] or item['hidden'] or item['typ'] != 'L' or item.get('alias')]
        cfg.pop('migrated_from', None)
        return normalize_routing_cfg(cfg)

    def _save(self):
        cfg = self._collect()
        if cfg['enabled'] and not cfg['node_call']:
            messagebox.showerror('Routing', 'Ohne Node-Call (Station mit CLI NODE) kann Routing nicht aktiv sein.',
                                 parent=self)
            return
        POPT_CFG.set_routing_cfg(cfg)
        try:
            POPT_CFG.save_MAIN_CFG_to_file()
        except Exception as ex:
            messagebox.showerror('Routing', f'Speichern fehlgeschlagen: {ex}', parent=self)
            return
        self._cfg = POPT_CFG.get_routing_cfg()
        self._win.engine_reload()
        self._dirty = False
        self._state.configure(text='gespeichert und angewendet', foreground='#0a7d00')

    def _reload(self):
        self._cfg = POPT_CFG.get_routing_cfg()
        self._enabled.set(self._cfg['enabled'])
        self._alias.set(self._cfg['alias'])
        for key, var in self._params.items():
            var.set(str(self._cfg['params'][key]))
        for (src, dst), var in self._bridge.items():
            var.set(self._cfg['bridge'][src][dst])
        self._fill_links()
        self._fill_local()
        self._dirty = False
        self._state.configure(text='')
