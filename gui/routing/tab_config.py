"""
Area 'Configuration': the GUI edits a draft of the routing config (node, links, local
stations, parameters, bridge, IP) and applies it with RoutingAdmin.apply_config() in the
window's runner thread. The draft is checked with config_check.validate() after every
change; errors block saving, warnings are shown. GUI input wins over changes made
meanwhile on the CLI; those are listed after saving.
"""
from __future__ import annotations
import copy
import time
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import client_of as ui_client_of, mirror_of
from core.routing.bridge import CLASSES
from core.routing.config import get_node_stations, get_own_calls, resolve_node_call, normalize_routing_cfg, norm_alias, \
    LOCAL_LINK_TYPES, AUTO_LIMITS, BEACON_LIMITS, get_station_ports, normalize_auto_cfg, getNew_link_cfg, \
    normalize_beacon_cfg
from core.routing.config import CTEXT_HOLD_MAX, ctext_hold_default
from core.routing.config import getNew_axip_share_cfg, normalize_axip_share_cfg
from core.routing.config_check import validate, has_errors, merge_configs, ERROR
import core.routing.param_doc as param_doc   # R78 arch_s2: the allowed form (as gui/routing/param_tips)
from core.routing.constants import PARAM_LIMITS
from core.routing.ip.ip_codec import parse_cidr, int2ip, netmask
from core.routing.ip.ip_config import LIMITS_RANGE, getNew_ip_cfg
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_ask import ask_string
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_bind import trace_owned
from gui.routing.auto_model import mode_texts, collect_auto, link_from_auto, link_off_from_auto, auto_iid, \
    auto_peers_for_config, is_auto_link
from gui.routing.common import SortableTree, Tooltip, palette, param_tip, heading_tips
from gui.routing.link_dialog import LinkDialog
from gui.routing.neighbour_dialog import NeighbourCheckDialog
from gui.routing import audit_model as am
from gui.routing import param_tips as pt
from gui.routing import share_model as sm
from gui.routing import reach_model, stab_model
from gui.routing import ip_servers_model as ism
from gui.gui_classes.guiCL_wrap import follow_wrap

# (key, string key); TNN PARMS number in the text
WRAP_PARAM = 285           # px: long parameter names wrap (FR/ES/PT/UK with wider fonts, all-language fit test);
                           # GUI-2-139: 15 px less, the PoPT box beside it needs them (WRAP_POPT, vps EN/CZ)
PARAM_CUT = 24             # px: the parameter names are that much narrower than their wrap (see _param_label)
WRAP_AUTO = 460            # px: hints below the autorouting filter; 380 cost RU a line too many (PRIO 124 fit)
WRAP_POPT = 250            # px: the PoPT box sits beside the TNN box; PL/RU with 10 % wider fonts were 19 px too wide
                           # on vps (DejaVu Sans) after the L4 parameters joined it (R41 NR-F1, R42 fit check);
                           # GUI-2-139: 240 wrapped 'SABM ...' (RU 244 px) - the column 16 px too high in awthemes
WRAP_AUDIT = 270           # px: route audit threshold names wrap (two group columns beside each other); R79: wider,
                           # fewer wrapped rows (vps DejaVu, awthemes, 10 % fonts: 13 px too high; values of DEV-GUI-2)
WRAP_STAB = 340            # px: stability numbers under the audit groups; wider: fewer wrapped rows (ES/UK, vps)
WRAP_LIMIT = 160           # px: IP > kernel and limits; 49 px too wide in RU/UK/ES with 10 % wider fonts (R40)
LOCAL_TYP_NEXT = {'L': 'L+', 'L+': 'L-', 'L-': 'L'}    # button 'Type L / L+ / L-' of the local stations
WRAP_SERVERS = 300         # px: IP > servers over NET/ROM IP, the warning at least (wider with the section)
WRAP_PORTS = 100           # px: titles in the third column of IP (R79 themes; vps ES awthemes 10 %: 16 px wide)
TELNET_DENSE_FROM = 3      # PRIO 105 (d): from this many TELNET ports their own denser rows
TELNET_PER_ROW = 4
AX25_LABEL = ''          # FILETRANSFER>CORE-5: the switch beside the port, its tooltip says it (width 1280x720)
SERVERS_PER_ROW = 3        # PRIO 105: switch + port, three a row (one a row was 88-174 px too high at 1280x720)
PARAMS = [
    ('min_quality', 'rt_par_min_quality'),
    ('l3_max_lt', 'rt_par_l3_max_lt'),
    ('infocast', 'rt_par_infocast'),
    ('broadcast', 'rt_par_broadcast'),
    ('lifetime', 'rt_par_lifetime'),
    ('t_window', 'rt_par_t_window'),
    ('l4_bsytim', 'rt_par_l4_bsytim'),
    ('l4_retrans', 'rt_par_l4_retrans'),
    ('l4_acktim', 'rt_par_l4_acktim'),
    ('timeout', 'rt_par_timeout'),
    ('l4_timeout', 'rt_par_l4_timeout'),
    ('l3_max_time', 'rt_par_l3_max_time'),
    ('test_ssid', 'rt_par_test_ssid'),
    ('autoipr', 'rt_par_autoipr'),
    ('max_nodes', 'rt_par_max_nodes'),
]
# PoPT-own parameters: a box of their own under the status beacon (NR-F1 R41: 22 rows were 53 px too high)
PARAMS_POPT = [
    ('cir_hang', 'rt_par_cir_hang'),
    ('link_fault', 'rt_par_link_fault'),
    ('link_sabm', 'rt_par_link_sabm'),
    ('link_tries_fast', 'rt_par_link_tries_fast'),
    ('link_pause_max', 'rt_par_link_pause_max'),
    ('l4_l2_queue', 'rt_par_l4_l2_queue'),
    ('l4_irtt', 'rt_par_l4_irtt'),
    ('l4_l2_wait', 'rt_par_l4_l2_wait'),
    ('l4_node_gone', 'rt_par_l4_node_gone'),
]
PARAMS = PARAMS + PARAMS_POPT
LINK_COLUMNS = [
    ('call', 'rt_col_alias_call', 130), ('typ', 'rt_col_type', 40, tk.CENTER), ('port', 'rt_col_port', 45, tk.CENTER),
    ('digis', 'Digis', 100), ('axip', 'AXIP', 160), ('hidden', 'rt_col_hidden', 55, tk.CENTER),
    ('enabled', 'rt_col_enabled', 50, tk.CENTER), ('demand', 'rt_col_on_demand', 70, tk.CENTER),
    ('export', 'rt_col_export_filter', 110), ('transit', 'rt_col_transit_lock', 100), ('info', 'rt_col_info', 150),
]
LOCAL_COLUMNS = [
    ('call', 'rt_col_station', 90), ('alias', 'Alias', 60), ('cli', 'CLI', 70, tk.CENTER),
    ('link', 'rt_col_as_local_link', 110, tk.CENTER),
    ('typ', 'rt_col_type', 40, tk.CENTER), ('hidden', 'rt_col_hidden', 55, tk.CENTER),
]
ROUTE_COLUMNS = [('dest', 'rt_col_dest', 130), ('iface', 'rt_col_iface', 80, tk.CENTER),
                 ('gw', 'Gateway', 110), ('metric', 'Metric', 60, tk.CENTER), ('dyn', 'D', 30, tk.CENTER)]
ARP_COLUMNS = [('ip', 'IP', 110), ('iface', 'rt_col_iface', 80, tk.CENTER), ('call', 'Call', 90),
               ('digis', 'Digis', 100), ('mode', 'Mode', 50, tk.CENTER), ('pub', 'P', 30, tk.CENTER)]
ARP_MODES = ('DG', 'DG', 'VC')


EXTERNAL_CHECK = 1.0        # s: how often the visible tab compares its base with the stored config



def _port_no(pid):
    """ a stored port key as int (JSON gives str); None for anything else """
    try:
        return int(pid)
    except (TypeError, ValueError):
        return None

CHECK_ROOM_AUTO = WRAP_AUTO - 24  # px: text of a check box in the autorouting filter (box + gap beside it): as wide as
                                  # the hints under it; longer (DE locks, wider fonts on pi2/vps: 10-27 px) gets …
LIMIT_LABEL_ROOM = 260     # px: a limit label of the autorouting filter ('max. Entfernung (km, 0 = ohne Grenze)': RU
                           # 359 px made the page 66 px too wide on vps); longer gets …, the tooltip has it whole
AUTO_NOTE_WRAP = 320            # px: the note below the Autorouting ports (beside a port: 102 px too wide at 1280)
MASK = '***'                    # leaks.REDACTED: the core's mark for a value it does not send (GCV-2)
MASKABLE = {'ip': 'ip', 'axip_share': 'share'}          # routing sections the net may get masked -> their page
MASK_TITLES = {'ip': 'rt_cfg_ip', 'axip_share': 'rt_cfg_axip_share'}
MASK_DEFAULTS = {'ip': getNew_ip_cfg, 'axip_share': getNew_axip_share_cfg}


def has_mask(value) -> bool:
    """ GCV-2: the core's mark anywhere in value """
    if isinstance(value, str):
        return value == MASK
    if isinstance(value, dict):
        return any(has_mask(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(has_mask(v) for v in value)
    return False


def shown_ip(value) -> dict:
    """ GCV-2: the IP section as the core sent it, for the locked page only - every entry kept, a masked address
    shown as '***' (routes and ARP entries numbered: a row each), the rest as sent, missing keys as the factory """
    out = getNew_ip_cfg()
    for key, val in value.items():
        if key in out and isinstance(val, type(out[key])):
            out[key] = val                                  # my_ip '***' too: shown as masked, not as unset
        elif key == 'allowed_nets' and val == MASK:
            out[key] = [MASK]
    route0 = dict(dest='', bits=32, iface='NETROM', gateway='', metric=0, dynamic=False)
    arp0 = dict(ip='', iface='NETROM', call='', digis=[], mode=0, publish=False)
    out['routes'] = [dict(route0, **r) for r in out['routes'] if isinstance(r, dict)]
    out['arp'] = [dict(arp0, **a) for a in out['arp'] if isinstance(a, dict)]
    for n, entry in enumerate(out['routes'] + out['arp'], 1):
        for field in ('dest', 'ip'):
            if entry.get(field) == MASK:
                entry[field] = f'{MASK} {n}'
    for entry in out['arp']:
        if not isinstance(entry.get('mode'), int) or not 0 <= entry['mode'] <= 2:
            entry['mode'] = 0
        if not isinstance(entry.get('digis'), list):
            entry['digis'] = []
    out['kernel'] = dict(getNew_ip_cfg()['kernel'], **out['kernel'])
    return out


def unmasked(value):
    """ value without the core's marks: a masked field empty, a masked list element dropped (shown only) """
    if isinstance(value, dict):
        return {k: ('' if v == MASK else unmasked(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [unmasked(v) for v in value if v != MASK]
    return value


def lock_tree(widget, locked: bool):
    """ GCV-2: every input of a page greyed (or free again); labels and frames have no state """
    for child in widget.winfo_children():
        try:
            if hasattr(child, 'state') and child.winfo_class().startswith('T') and child.winfo_class() not in (
                    'TFrame', 'TLabelframe', 'TLabel', 'TNotebook'):
                child.state(['disabled'] if locked else ['!disabled'])
            elif child.winfo_class() in ('Listbox', 'Entry', 'Text', 'Spinbox', 'Checkbutton', 'Button'):
                child.configure(state=tk.DISABLED if locked else tk.NORMAL)
        except tk.TclError:
            pass                        # a widget without that state
        lock_tree(child, locked)


def capped_text(box, text: str, key: str, room: int = 0):
    """ the text of a check box or label of the autorouting filter cut with … to room px (default
    CHECK_ROOM_AUTO; a ttk check box cannot wrap, a wrapped label made the page too high); cut, its tooltip
    starts with the whole text, then the parameter reference (param_tip) """
    import tkinter.font as tkfont
    font = tkfont.nametofont('TkDefaultFont')
    room = room or CHECK_ROOM_AUTO
    shown = text
    if font.measure(text) > room:
        while shown and font.measure(shown + '…') > room:
            shown = shown[:-1]
        shown = shown.rstrip() + '…'
    box.configure(text=shown)
    box.full_text = text
    if shown == text:
        param_tip(key, box)
        return
    Tooltip(box, lambda: '\n'.join(t for t in (text, pt.tip(key, POPT_CFG.get_guiCFG_language())) if t))


class ConfigTab(ttk.Frame):
    parts = ('peers', 'auto')           # automatic links are listed with the configured ones

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        self._mcfg = mirror_of(window)      # config reads: versioned copies over the facade (R63)
        s = self._getTabStr
        self._base = self._mcfg.get_routing_cfg()
        self._cfg = copy.deepcopy(self._base)
        self._unmask()                      # GCV-2: before the pages read the sections
        self._audit_base = am.load(self._mcfg)     # route audit thresholds (own config key, NETROM-92)
        self._dirty = False
        self._loading = False
        self._next_external = 0.0
        self._external_seen = None      # stored config already reported as not mergeable
        self._auto_peers = []           # automatic links of the last snapshot (not in the config)
        self._auto_snap = {}
        # ---- right column: save buttons, state, check list (keeps the full height for the tables) ----
        side = ttk.Frame(self, width=280)
        side.pack(side=tk.RIGHT, fill=tk.Y, padx=4, pady=4)
        btn = ttk.Frame(side)
        btn.pack(side=tk.TOP, fill=tk.X)
        check = ttk.LabelFrame(side, text=s('rt_cfg_check'))
        check.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(6, 0))
        self._check = tk.Text(check, width=26, height=5, wrap=tk.WORD, font='TkFixedFont')
        self._check.pack(fill=tk.BOTH, expand=True)
        colors = palette(self)
        self._check.tag_configure(ERROR, foreground=colors['down'])
        self._check.tag_configure('warning', foreground=colors['wait'])
        self._check.tag_configure('ok', foreground=colors['up'])
        self._check.tag_configure('info', foreground=colors['static'])
        self._save_btn = ttk.Button(btn, text=s('rt_btn_save_apply'), command=self._save)
        self._save_btn.pack(fill=tk.X)
        ttk.Button(btn, text=s('rt_btn_discard'), command=self._reload).pack(fill=tk.X, pady=4)
        self._state = ttk.Label(btn, text='', wraplength=200)
        self._state.pack(fill=tk.X)
        # ---- sections ----
        self._nb = ttk.Notebook(self)
        self._nb.pack(fill=tk.BOTH, expand=True, padx=4, pady=(4, 0))
        node_links = ttk.Frame(self._nb)
        params = ttk.Frame(self._nb)
        bridge = ttk.Frame(self._nb)
        ip = ttk.Frame(self._nb)
        auto = ttk.Frame(self._nb)
        audit = ttk.Frame(self._nb)
        share = ttk.Frame(self._nb)
        # R71 gap audit L1: select_item('ip') shows a section (setup center, routing window show(select=))
        self._pages = {'node_links': node_links, 'auto': auto, 'params': params, 'bridge': bridge, 'ip': ip,
                       'audit': audit, 'share': share}
        self._nb.add(node_links, text=s('rt_cfg_node_links'))
        self._nb.add(auto, text=s('rt_cfg_auto'))
        self._nb.add(params, text=s('rt_cfg_params'))
        self._nb.add(bridge, text=s('rt_cfg_bridge'))
        self._nb.add(ip, text=s('rt_cfg_ip'))
        self._nb.add(audit, text=s('rt_cfg_audit'))
        self._nb.add(share, text=s('rt_cfg_axip_share'))
        self._build_node_links(node_links)
        self._build_params(params)
        self._build_bridge(bridge)
        self._build_ip(ip)
        self._build_auto(auto)
        self._build_audit(audit)
        self._build_share(share)
        self._fill_all()
        self._ports_shown = self._win.port_choices()     # PRP-136: drawn again when routing.ports answers later

    # ================================================================ build
    def _build_node_links(self, frame):
        s = self._getTabStr
        node = ttk.LabelFrame(frame, text='Node', padding=4)
        node.pack(fill=tk.X, padx=4, pady=4)
        self._enabled = tk.BooleanVar(self)
        enabled = ttk.Checkbutton(node, text=s('rt_chk_routing_on'), variable=self._enabled, command=self._mark)
        enabled.grid(row=0, column=0, sticky='w', padx=4)
        param_tip(pt.NODE['enabled'], enabled)
        call_label = ttk.Label(node, text=s('rt_lbl_node_call'))
        call_label.grid(row=0, column=1, padx=(16, 2))
        self._node_call = ttk.Combobox(node, state='readonly', width=10, values=get_node_stations(self._mcfg))
        self._node_call.grid(row=0, column=2)
        param_tip(pt.NODE['node_call'], call_label, self._node_call)
        self._node_call.bind('<<ComboboxSelected>>',
                             lambda _e: (self._mark(), self._fill_local(), self._update_auto_ports()))
        alias_label = ttk.Label(node, text='Alias:')
        alias_label.grid(row=0, column=3, padx=(16, 2))
        self._alias = tk.StringVar(self)
        alias_entry = ttk.Entry(node, textvariable=self._alias, width=8)
        alias_entry.grid(row=0, column=4)
        param_tip(pt.NODE['alias'], alias_label, alias_entry)
        trace_owned(self, self._alias, 'write', lambda *_a: self._mark())
        if not get_node_stations(self._mcfg):
            ttk.Label(node, text=s('rt_hint_no_node_station')).grid(row=1, column=0, columnspan=3, sticky='w')
        if self._cfg.get('migrated_from'):
            ttk.Label(node, text=s('rt_hint_migrated')).grid(row=2, column=0, columnspan=3, sticky='w')

        pane = ttk.PanedWindow(frame, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4)
        links = ttk.LabelFrame(pane, text=s('rt_cfg_links'))
        bar = ttk.Frame(links)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text=s('rt_btn_new_link'), command=self._new_link).pack(side=tk.LEFT, padx=2, pady=2)
        ttk.Button(bar, text=s('rt_btn_edit'), command=self._edit_link).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_delete'), command=self._del_link).pack(side=tk.LEFT, padx=2)
        # PRP-135 (R82): reverse direction (routing.reach, P181) and quarantine / sysop PN (B15) in a dialog of their
        # own - no free height on the pages at 1280x720 (fit test, 6 themes); beside the links it checks
        ttk.Button(bar, text=s('rt_btn_nbcheck'), command=self._neighbour_check).pack(side=tk.RIGHT, padx=2)
        self._links = SortableTree(links, LINK_COLUMNS, height=6)
        self._links.pack(fill=tk.BOTH, expand=True)
        heading_tips(self._links, pt.LINK_COLUMN_KEYS)
        self._links.tree.bind('<Double-1>', lambda _e: self._edit_link())
        self._links.row_menu([('action', 'rt_btn_edit', lambda _iid: self._edit_link()), ('sep',)]
                             + self._links.call_entries(self._win, 'call'))

        # one below the other (not side by side): their button bars do not fit next to each other at 1536 px
        ext = ttk.LabelFrame(pane, text=s('rt_cfg_ext_local'))
        bar = ttk.Frame(ext)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text=s('rt_btn_new_local'), command=lambda: self._new_link(True)
                   ).pack(side=tk.LEFT, padx=2, pady=2)
        ttk.Button(bar, text=s('rt_btn_edit'), command=lambda: self._edit_link(True)).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_delete'), command=lambda: self._del_link(True)).pack(side=tk.LEFT, padx=2)
        self._ext = SortableTree(ext, LINK_COLUMNS, height=3)
        self._ext.pack(fill=tk.BOTH, expand=True)
        heading_tips(self._ext, pt.EXT_COLUMN_KEYS)
        self._ext.tree.bind('<Double-1>', lambda _e: self._edit_link(True))
        self._ext.row_menu([('action', 'rt_btn_edit', lambda _iid: self._edit_link(True)), ('sep',)]
                           + self._ext.call_entries(self._win, 'call'))

        local = ttk.LabelFrame(pane, text=s('rt_cfg_own_local'))
        bar = ttk.Frame(local)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text=s('rt_btn_local_toggle'), command=self._toggle_local).pack(side=tk.LEFT, padx=2, pady=2)
        ttk.Button(bar, text=s('rt_btn_hidden_toggle'), command=self._toggle_local_hidden).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_type_toggle'), command=self._toggle_local_typ).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text='Alias…', command=self._set_local_alias).pack(side=tk.LEFT, padx=2)
        # PRIO 112: requests, known measurers and blocked calls of the quiet link probe (L-), a window of its own
        ttk.Button(bar, text=s('lp_btn_open'), command=self._open_linkprobe).pack(side=tk.LEFT, padx=(12, 2))
        self._local = SortableTree(local, LOCAL_COLUMNS, height=3)
        self._local.pack(fill=tk.BOTH, expand=True)
        heading_tips(self._local, pt.LOCAL_COLUMN_KEYS)
        self._local.tree.bind('<Double-1>', lambda _e: self._set_local_alias())
        pane.add(links, weight=3)
        pane.add(ext, weight=1)
        pane.add(local, weight=1)

    def _build_params(self, frame):
        s = self._getTabStr
        self._params = {}
        # one column group each, the status beacon beside the TNN ones (B-0400, fit check 22.12.)
        # rows without spacing, boxes with less height padding (R79: clam / awthemes spin boxes are 3-5 px higher;
        # RU with 10 % wider fonts was 26 px too high at 1280x720)
        box = ttk.LabelFrame(frame, text=s('rt_cfg_params_tnn'), padding=(6, 2))
        box.grid(row=0, column=0, rowspan=2, sticky='nw', padx=4, pady=4)
        self._param_rows(box, [p for p in PARAMS if p not in PARAMS_POPT])
        box = ttk.LabelFrame(frame, text=s('rt_cfg_params_popt'), padding=(6, 2))
        box.grid(row=1, column=1, sticky='nw', padx=4, pady=(2, 0))     # GUI-2-139: under the beacon, tight
        self._param_rows(box, PARAMS_POPT, WRAP_POPT)
        self._build_beacon(frame)

    def _build_stability(self, frame):
        """ PRIO 96 9.2: routing.stability.mode and .trusted - shown to all, changed by a local admin only (9.4),
        saved with the routing config like the other keys; the other stability keys stay in the parameter list.
        PRIO 124 (user 28.12.): in the Autorouting tab below the filter - in the right column beside the save
        buttons it looked like a part of every sub tab (IP ...); the parameter tab has no free height at 1280x720 """
        s = self._getTabStr
        box = ttk.LabelFrame(frame, text=s('rt_cfg_stab'), padding=(4, 2))
        box.pack(side=tk.TOP, fill=tk.X, pady=(4, 0))     # tight: 10 % wider fonts at 1280x720 (fit test)
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text=s('rt_cfg_stab_mode')).grid(row=0, column=0, sticky='w', padx=2, pady=1)
        self._stab_modes = list(stab_model.MODES)
        self._stab_mode = ttk.Combobox(box, state='readonly', width=12,
                                       values=[s('rt_stab_mode_' + m) for m in self._stab_modes])
        self._stab_mode.grid(row=0, column=1, sticky='w', padx=4)
        self._stab_mode.bind('<<ComboboxSelected>>', lambda _e: self._mark())
        info_icon(box, s('rt_cfg_stab_hint')).grid(row=0, column=2, sticky='e')
        # label and entry on one row: the column below the filter has no height for a third (FR, 10 % fonts)
        ttk.Label(box, text=s('rt_cfg_stab_trusted')).grid(row=1, column=0, sticky='w', padx=2, pady=1)
        self._stab_trusted = tk.StringVar(self)
        trace_owned(self, self._stab_trusted, 'write', lambda *_a: self._mark())
        self._stab_entry = ttk.Entry(box, textvariable=self._stab_trusted, width=20)
        self._stab_entry.grid(row=1, column=1, columnspan=2, sticky='we', padx=4, pady=1)
        self._stab_edit = stab_model.can_edit(ui_client_of(self._win))
        if not self._stab_edit:
            self._stab_mode.state(['disabled'])
            self._stab_entry.state(['readonly'])
            for widget in (self._stab_mode, self._stab_entry):
                Tooltip(widget, s('rt_cfg_stab_ro'))

    def _param_rows(self, box, params, wrap=WRAP_PARAM):
        s = self._getTabStr
        for row, (key, text_key) in enumerate(params):
            low, high = PARAM_LIMITS[key]
            label = ttk.Label(box, wraplength=wrap, justify=tk.LEFT)
            label.grid(row=row, column=0, sticky='w', padx=(2, 2))
            var = tk.StringVar(self)
            trace_owned(self, var, 'write', lambda *_a: self._mark())
            spin = ttk.Spinbox(box, from_=low, to=high, textvariable=var, width=7)
            spin.grid(row=row, column=1, padx=4)
            ttk.Label(box, text=f'{low}…{high}').grid(row=row, column=2, sticky='w')
            self._param_label(label, s(text_key), pt.param_key(key), wrap)
            param_tip(pt.param_key(key), spin)
            self._params[key] = var

    @staticmethod
    def _param_label(label, text: str, key: str, wrap: int):
        """ R83 fit (KOORDINATION>GUI-2-195, vps/pi2 RU/FR +10 %: the parameter page 1-14 px too wide): a name of
        one line is cut with … at wrap - PARAM_CUT px (its tooltip has it whole), a longer one wraps there as before
        (a wrap for the one-line names cost RU height, which has none left) """
        import tkinter.font as tkfont
        room = wrap - PARAM_CUT
        width = tkfont.nametofont('TkDefaultFont').measure(text)
        if width <= room or width > wrap:
            label.configure(text=text, wraplength=room if width > wrap else wrap)
            param_tip(key, label)
        else:
            capped_text(label, text, key, room)

    def _build_audit(self, frame):
        """Route audit thresholds (NETROM-92): connect paths left, NET/ROM and APRS beacons right."""
        s = self._getTabStr
        self._audit = {}                # threshold key -> StringVar
        # GUI-2-139 (R81 fit, awdark/awlight, FR +10 %: 17 px too high): the ⓘ in the title of the first right box -
        # a grid row of its own above the boxes cost a line
        places = ((1, 0, 2), (1, 1, 1), (2, 1, 1))     # (row, column, rowspan) per group
        for index, ((group, keys), (row, col, span)) in enumerate(zip(am.GROUPS, places)):
            # less height padding, rows without spacing (R79, see _build_params; FR/ES/PT/UK were 22-29 px too high)
            if index == 1:
                title = ttk.Frame(frame)
                ttk.Label(title, text=s(group)).pack(side=tk.LEFT)
                info_icon(title, s('rt_audit_hint')).pack(side=tk.LEFT, padx=(4, 0))
                box = ttk.LabelFrame(frame, labelwidget=title, padding=(6, 2))
            else:
                box = ttk.LabelFrame(frame, text=s(group), padding=(6, 2))
            # R79 vps (DejaVu, awthemes, 10 % fonts, NL/PT 9-13 px too high): 2 px above, the last group none
            box.grid(row=row, column=col, rowspan=span, sticky='nw', padx=4,
                     pady=0 if index == len(am.GROUPS) - 1 else (2, 0))
            for line, key in enumerate(keys):
                low, high = am.LIMITS[key]
                label = ttk.Label(box, text=s(am.label_key(key)), wraplength=WRAP_AUDIT, justify=tk.LEFT)
                label.grid(row=line, column=0, sticky='w', padx=(2, 2))
                var = tk.StringVar(self)
                trace_owned(self, var, 'write', lambda *_a: self._mark())
                spin = ttk.Spinbox(box, from_=low, to=high, textvariable=var, width=6)
                spin.grid(row=line, column=1, padx=4)
                ttk.Label(box, text=f'{am.unit(key)} {low}…{high}'.strip()).grid(row=line, column=2, sticky='w')
                for widget in (label, spin):
                    Tooltip(widget, lambda k=key: am.help_text(k, POPT_CFG.get_guiCFG_language()))
                self._audit[key] = var
        self._build_stab_values(frame)

    def _build_stab_values(self, frame):
        """ R78 audit A8: the number settings of routing.stability (were in the config file only), beside the route
        audit thresholds (the audit counts what they limit, 9.3). Like mode / trusted a local admin only (9.4);
        saved with the routing config """
        s = self._getTabStr
        lang = POPT_CFG.get_guiCFG_language()
        box = ttk.LabelFrame(frame, text=s('rt_cfg_stab'), padding=(6, 0))
        # under the threshold groups, two columns of five, rows without spacing (a third group column was too wide
        # at 1280x720; UK with 10 % wider fonts was 9 px too high with the spacing of the groups above)
        box.grid(row=3, column=0, columnspan=2, sticky='nw', padx=4)
        self._stab_values = {}          # stability key -> StringVar
        half = (len(stab_model.AUDIT_VALUES) + 1) // 2
        for index, key in enumerate(stab_model.AUDIT_VALUES):
            line, col = index % half, 3 * (index // half)
            low, high = stab_model.limits(key)
            doc_key = stab_model.doc_key(key)
            label = ttk.Label(box, text=param_doc.title(doc_key, lang), wraplength=WRAP_STAB, justify=tk.LEFT)
            label.grid(row=line, column=col, sticky='w', padx=(2 + 10 * bool(col), 2))
            var = tk.StringVar(self)
            trace_owned(self, var, 'write', lambda *_a: self._mark())
            spin = ttk.Spinbox(box, from_=low, to=high, textvariable=var, width=6)
            spin.grid(row=line, column=col + 1, padx=4)
            ttk.Label(box, text=f'{low}…{high}').grid(row=line, column=col + 2, sticky='w')
            param_tip(doc_key, label, spin)
            if not self._stab_edit:
                spin.state(['disabled'])
                Tooltip(spin, s('rt_cfg_stab_ro'))
            self._stab_values[key] = var

    def _collect_stab_values(self) -> tuple:
        """ ({key: number}, bad keys); nothing to check when the fields are read only """
        if not self._stab_edit or not getattr(self, '_stab_values', None):
            return {}, []
        return stab_model.collect_values({key: var.get() for key, var in self._stab_values.items()})

    def _build_share(self, frame):
        """NETROM-107 (R48): several node programs behind one AXIP address - detection, lock, rechecks."""
        s = self._getTabStr
        ttk.Label(frame, text=s('rt_share_intro'), wraplength=760, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=2, sticky='w', padx=8, pady=(8, 4))
        self._share = {}                # setting -> BooleanVar / StringVar
        switches = ttk.LabelFrame(frame, text=s('rt_share_box_switches'), padding=6)
        switches.grid(row=1, column=0, sticky='nw', padx=4, pady=4)
        for row, key in enumerate(sm.SWITCHES):
            var = tk.BooleanVar(self)
            check = ttk.Checkbutton(switches, text=s(f'rt_share_{key}'), variable=var, command=self._mark)
            check.grid(row=row, column=0, sticky='w', pady=1)
            param_tip(sm.doc_key(key), check)
            self._share[key] = var
        times = ttk.LabelFrame(frame, text=s('rt_share_box_times'), padding=6)
        times.grid(row=1, column=1, rowspan=2, sticky='nw', padx=4, pady=4)
        for row, key in enumerate(sm.VALUES):
            low, high = sm.limits(key)
            label = ttk.Label(times, text=s(f'rt_share_{key}'), wraplength=WRAP_PARAM, justify=tk.LEFT)
            label.grid(row=row, column=0, sticky='w', padx=(2, 2), pady=1)
            var = tk.StringVar(self)
            trace_owned(self, var, 'write', lambda *_a: self._mark())
            spin = ttk.Spinbox(times, from_=low, to=high, textvariable=var, width=6)
            spin.grid(row=row, column=1, padx=4)
            ttk.Label(times, text=f'{low}…{high}').grid(row=row, column=2, sticky='w')
            param_tip(sm.doc_key(key), label, spin)
            self._share[key] = var
        # allowed addresses (AXUDP bridges with several nodes): no warning, no lock there; under the switches (as a
        # third column PT/RU with 10 % wider fonts were 11 px too wide at 1280x720)
        allow = ttk.LabelFrame(frame, text=s('rt_share_box_allow'), padding=6)
        allow.grid(row=2, column=0, sticky='nw', padx=4, pady=4)
        self._share_allow_box = allow           # GCV-2: locked alone when the core masks the addresses
        self._share_allow = tk.Listbox(allow, height=5, width=26, exportselection=False)
        self._share_allow.grid(row=0, column=0, columnspan=2, sticky='we')
        self._share_addr = tk.StringVar(self)
        entry = ttk.Entry(allow, textvariable=self._share_addr, width=26)
        entry.grid(row=1, column=0, columnspan=2, sticky='we', pady=(4, 2))
        entry.bind('<Return>', lambda _e: self._share_allow_add())
        add = ttk.Button(allow, text=s('rt_share_allow_add'), command=self._share_allow_add)
        add.grid(row=2, column=0, sticky='we', padx=(0, 2))
        rem = ttk.Button(allow, text=s('rt_share_allow_del'), command=self._share_allow_del)
        rem.grid(row=2, column=1, sticky='we')
        param_tip(sm.doc_key('allow'), self._share_allow, entry, add, rem)

    def _share_allowed(self) -> list:
        return list(self._share_allow.get(0, tk.END))

    def _share_allow_add(self):
        text = self._share_addr.get().strip()
        if not text:
            return
        allowed, addr = sm.add_allowed(self._share_allowed(), text)
        if not addr:
            self._win.set_status(self._getTabStr('rt_share_allow_bad').format(addr=text), 'down')
            return
        self._share_addr.set('')
        if allowed != self._share_allowed():
            self._share_allow.delete(0, tk.END)
            self._share_allow.insert(tk.END, *allowed)
            self._mark()

    def _share_allow_del(self):
        for index in reversed(self._share_allow.curselection()):
            self._share_allow.delete(index)
            self._mark()

    def _fill_share(self):
        values = sm.form(self._cfg.get('axip_share'))
        self._share_allow.delete(0, tk.END)
        if values['allow']:
            self._share_allow.insert(tk.END, *values.pop('allow'))
        values.pop('allow', None)
        for key, value in values.items():
            self._share[key].set(value)

    def _fill_audit(self):
        for key, text in am.form(self._audit_base).items():
            self._audit[key].set(text)

    def _collect_audit(self) -> tuple:
        return am.collect({key: var.get() for key, var in self._audit.items()}, self._audit_base)

    def _build_beacon(self, frame):
        """Status beacon (like TNN Statusbake): interval and the radio ports it goes out on."""
        s = self._getTabStr
        box = ttk.LabelFrame(frame, text=s('rt_cfg_beacon'), padding=(6, 0))     # GUI-2-139: the right column
        box.grid(row=0, column=1, sticky='nw', padx=4, pady=(4, 0))                # was 16 px too high (RU)
        # the hint behind ⓘ (user 22.12.: the page fits 1280x720 with wider fonts, no scroll bar)
        _default, low, high = BEACON_LIMITS['status_interval']
        label = ttk.Label(box, text=s('rt_beacon_interval'))
        label.grid(row=1, column=0, sticky='w', padx=2, pady=1)
        self._beacon_interval = tk.StringVar(self)
        trace_owned(self, self._beacon_interval, 'write', lambda *_a: self._mark())
        spin = ttk.Spinbox(box, from_=low, to=high, increment=60, textvariable=self._beacon_interval, width=7)
        spin.grid(row=1, column=1, padx=4)
        ttk.Label(box, text=f'{low}…{high}').grid(row=1, column=2, sticky='w')
        param_tip(pt.BEACON_INTERVAL, label, spin)
        ports = ttk.Label(box, text=s('rt_beacon_ports'))
        # the hint behind ⓘ, in a column that is there anyway (user 22.12.: fits 1280x720 with wider fonts)
        self._beacon_head = (ports, info_icon(box, s('rt_hint_beacon')))      # gridded with the port rows
        param_tip(pt.BEACON_PORTS, ports)
        self._beacon_box = box
        self._draw_beacon_ports()

    def _draw_beacon_ports(self):
        """ the beacon's port rows (row 3 on); drawn again when the ports come later (PRP-136) """
        s, box = self._getTabStr, self._beacon_box
        self._drop_port_widgets('beacon')
        made = self._port_widgets.setdefault('beacon', [])
        self._beacon_ports = {}         # port_id -> BooleanVar
        self._metric_ports = {}         # port_id -> BooleanVar (METRIC beacon, TNN BEACON metric 2)
        choices = sorted(self._win.port_choices().items())
        if not choices:
            # PRP-136: named - Tk's automatic names of the rows after a redraw stay those of a window that had the
            # ports at once (P176 compares the widget paths)
            made.append(ttk.Label(box, text=s('rt_auto_no_ports'), name='no_ports'))
            made[-1].grid(row=3, column=0, columnspan=3, sticky='w')
        # GCV-2 fit: from 3 ports two a row - one a row, 4 ports made the page 20 px too high (1280x720, +10 %)
        per_row = 2 if len(choices) > 2 else 1
        label, info = self._beacon_head
        # over the interval label and its box: alone in column 0 the long FR text made the page too wide
        head_y = (6, 1) if per_row == 1 else (1, 0)     # two a row: the head row tight (RU, awthemes 12 px high)
        label.grid(row=2, column=0, columnspan=2, sticky='w', pady=head_y)
        if per_row == 1:
            info.grid(row=2, column=2, sticky='e', pady=head_y)
        else:                               # two a row: 'METRIC' once above each column, not beside every box
            info.grid(row=2, column=3, sticky='w', padx=(8, 0), pady=head_y)
            for col in (2, 5):
                made.append(ttk.Label(box, text='METRIC'))
                made[-1].grid(row=2, column=col, sticky='w', pady=head_y)
        for index, (port_id, (name, typ)) in enumerate(choices):
            row, col = 3 + index // per_row, 3 * (index % per_row)
            var = tk.BooleanVar(self)
            check = ttk.Checkbutton(box, text=f'{port_id}: {name} ({typ})', variable=var, command=self._mark)
            check.grid(row=row, column=col, columnspan=2, sticky='w', padx=(8, 0) if col else 0)
            param_tip(pt.BEACON_PORTS, check)
            self._beacon_ports[port_id] = var
            metric = tk.BooleanVar(self)
            check2 = ttk.Checkbutton(box, text='METRIC' if per_row == 1 else '', variable=metric, command=self._mark)
            check2.grid(row=row, column=col + 2, sticky='w')
            param_tip(pt.BEACON_METRIC, check2)
            self._metric_ports[port_id] = metric
            made += [check, check2]

    def _draw_ip_ports(self):
        """ the IP/ARP rows of the IP page (row 1 on); drawn again when the ports come later (PRP-136) """
        ports = self._ip_ports_box
        self._drop_port_widgets('ip')
        made = self._port_widgets.setdefault('ip', [])
        self._port_vars = {}
        for row, (port_id, (name, _typ)) in enumerate(sorted(self._win.port_choices().items())):
            made.append(ttk.Label(ports, text=f'{port_id}: {name}'))
            made[-1].grid(row=row + 1, column=0, sticky='w')
            ip_var, arp_var = tk.BooleanVar(self), tk.BooleanVar(self)
            for col, (key, var) in enumerate((('ip', ip_var), ('arp', arp_var)), start=1):
                cb = ttk.Checkbutton(ports, variable=var, command=self._mark)
                cb.grid(row=row + 1, column=col)
                param_tip(pt.IP_PORT[key], cb)
                made.append(cb)
            self._port_vars[port_id] = (ip_var, arp_var)

    def _drop_port_widgets(self, block: str):
        if not hasattr(self, '_port_widgets'):
            self._port_widgets = {}
        for widget in self._port_widgets.pop(block, []):
            widget.destroy()

    def _build_bridge(self, frame):
        s = self._getTabStr
        box = ttk.LabelFrame(frame, text=s('rt_cfg_bridge_title'), padding=6)
        box.pack(anchor='nw', padx=4, pady=4)
        ttk.Label(box, text=s('rt_hint_bridge'), wraplength=520, justify=tk.LEFT).grid(
            row=0, column=0, columnspan=3, sticky='w', pady=(0, 6))
        targets = [c for c in CLASSES if c != 'local']
        for col, dst in enumerate(targets):
            ttk.Label(box, text=f'→ {dst}').grid(row=1, column=col + 1, padx=6)
        self._bridge = {}
        for row, src in enumerate(CLASSES):
            ttk.Label(box, text=src).grid(row=row + 2, column=0, sticky='w', padx=2)
            for col, dst in enumerate(targets):
                var = tk.BooleanVar(self)
                cb = ttk.Checkbutton(box, variable=var, command=self._mark)
                cb.grid(row=row + 2, column=col + 1)
                param_tip(pt.bridge_key(src, dst), cb)
                if src == dst:
                    cb.state(['disabled'])
                self._bridge[(src, dst)] = var

    def _build_ip(self, frame):
        s = self._getTabStr
        canvas = ttk.Frame(frame)
        canvas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        left = ttk.Frame(canvas)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        right = ttk.Frame(canvas)
        right.pack(side=tk.LEFT, fill=tk.Y, padx=(4, 0))     # R79: 4 px gaps (vps ES, awthemes)
        third = ttk.Frame(canvas)          # three columns: the page fits low screens without scrolling
        third.pack(side=tk.LEFT, fill=tk.Y, padx=(4, 0))
        own = ttk.LabelFrame(left, text=s('rt_ip_own'), padding=4)
        own.pack(fill=tk.X)
        my_ip_label = ttk.Label(own, text=s('rt_lbl_my_ip'))
        my_ip_label.grid(row=0, column=0, sticky='w')
        self._my_ip = tk.StringVar(self)
        my_ip_entry = ttk.Entry(own, textvariable=self._my_ip, width=20)
        my_ip_entry.grid(row=0, column=1, padx=4)
        param_tip(pt.IP_MY, my_ip_label, my_ip_entry)
        trace_owned(self, self._my_ip, 'write', lambda *_a: self._mark())
        info_icon(own, s('rt_hint_my_ip')).grid(row=0, column=2, sticky='w')      # user 22.12.: hint behind ⓘ

        routes = ttk.LabelFrame(left, text=s('rt_ip_static_routes'), padding=4)
        routes.pack(fill=tk.BOTH, expand=True, pady=4)
        self._ip_routes_box = routes
        bar = ttk.Frame(routes)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text=s('rt_btn_add'), command=self._add_route).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_delete'), command=self._del_route).pack(side=tk.LEFT, padx=2)
        self._routes = SortableTree(routes, ROUTE_COLUMNS, height=3)
        self._routes.pack(fill=tk.BOTH, expand=True)
        heading_tips(self._routes, pt.ROUTE_COLUMN_KEYS)

        arp = ttk.LabelFrame(left, text=s('rt_ip_static_arp'), padding=4)
        arp.pack(fill=tk.BOTH, expand=True)
        bar = ttk.Frame(arp)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text=s('rt_btn_add'), command=self._add_arp).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text=s('rt_btn_delete'), command=self._del_arp).pack(side=tk.LEFT, padx=2)
        self._arp = SortableTree(arp, ARP_COLUMNS, height=3)
        self._arp.pack(fill=tk.BOTH, expand=True)
        heading_tips(self._arp, pt.ARP_COLUMN_KEYS)
        self._build_ip_servers(left)       # PRIO 105: the wide column; three servers a row (low screens)

        kernel = ttk.LabelFrame(right, text=s('rt_ip_kernel'), padding=4)
        kernel.pack(fill=tk.X)
        self._k_enabled = tk.BooleanVar(self)
        # the text wraps beside the box (a ttk.Checkbutton cannot wrap): it was 32 px too wide in UK/ES, R40
        k_row = ttk.Frame(kernel)
        k_row.grid(row=0, column=0, columnspan=2, sticky='w')
        k_on = ttk.Checkbutton(k_row, variable=self._k_enabled, command=self._mark)
        k_on.pack(side=tk.LEFT)
        k_text = ttk.Label(k_row, text=s('rt_chk_kernel_on'), wraplength=WRAP_LIMIT, justify=tk.LEFT)
        k_text.pack(side=tk.LEFT)
        k_text.bind('<Button-1>', lambda _e: k_on.invoke())
        param_tip(pt.ip_kernel_key('enabled'), k_on, k_text)
        self._k_dev, self._k_ip = tk.StringVar(self), tk.StringVar(self)
        for row, (key, text_key, var, width) in enumerate((('dev', 'rt_lbl_kernel_dev', self._k_dev, 10),
                                                           ('ip', 'rt_lbl_kernel_ip', self._k_ip, 15)), start=1):
            label = ttk.Label(kernel, text=s(text_key))
            label.grid(row=row, column=0, sticky='w')
            entry = ttk.Entry(kernel, textvariable=var, width=width)
            entry.grid(row=row, column=1, sticky='w')
            param_tip(pt.ip_kernel_key(key), label, entry)
        for var in (self._k_dev, self._k_ip):
            trace_owned(self, var, 'write', lambda *_a: self._mark())
        ttk.Button(kernel, text=s('rt_btn_kernel_status'),
                   command=lambda: self._win.show('ip', 'ip', select='kernel')).grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))

        limits = ttk.LabelFrame(right, text=s('rt_ip_limits'), padding=4)
        limits.pack(fill=tk.X, pady=4)
        self._limits = {}
        for row, key in enumerate(LIMITS_RANGE):
            low, high = LIMITS_RANGE[key]
            label = ttk.Label(limits, text=s(f'rt_lim_{key}'), wraplength=WRAP_LIMIT, justify=tk.LEFT)
            label.grid(row=row, column=0, sticky='w')
            var = tk.StringVar(self)
            trace_owned(self, var, 'write', lambda *_a: self._mark())
            spin = ttk.Spinbox(limits, from_=low, to=high, textvariable=var, width=6)
            spin.grid(row=row, column=1, padx=4)
            param_tip(pt.ip_limit_key(key), label, spin)
            self._limits[key] = var

        # the title wraps (R79: ES with awthemes and 10 % wider fonts was 21 px too wide at 1280x720; the
        # column has height to spare)
        ports = ttk.LabelFrame(third, padding=4,
                               labelwidget=ttk.Label(third, text=s('rt_ip_ports'), wraplength=WRAP_PORTS))
        ports.pack(fill=tk.X)
        for col, (key, text) in enumerate((('ip', 'IP'), ('arp', 'ARP')), start=1):
            head = ttk.Label(ports, text=text)
            head.grid(row=0, column=col)
            param_tip(pt.IP_PORT[key], head)
        self._ip_ports_box = ports
        self._draw_ip_ports()


        # R79 (measured by DEV-GUI-2 on vps): the title wraps and the list is 12 characters wide, not Tk's 20 (a link
        # call fits) - unwrapped / at 20 they set the column width (DE/PT, awdark, 10 % fonts: 8..31 px too wide)
        noip = ttk.LabelFrame(third, padding=4,
                              labelwidget=ttk.Label(third, text=s('rt_ip_no_ip_links'), wraplength=WRAP_PORTS))
        noip.pack(fill=tk.BOTH, expand=True, pady=4)
        info_icon(noip, s('rt_hint_no_ip_links')).pack(anchor='w')       # user 22.12.: hint behind ⓘ
        self._noip = tk.Listbox(noip, selectmode=tk.MULTIPLE, height=4, width=12, exportselection=False)
        self._noip.pack(fill=tk.BOTH, expand=True)
        param_tip(pt.IP_NO_IP_LINKS, self._noip)
        self._noip.bind('<<ListboxSelect>>', lambda _e: self._mark())

    def _build_ip_servers(self, parent):
        """ PRIO 105 R71: servers also on the NET/ROM IP (host side of popt0) - a switch and a port each, the
        allowed sender nets; plain text over radio (warning), popt0 set up by root (hint) """
        s = self._getTabStr
        # R79 (measured by DEV-GUI-2 on vps): the ⓘ in the title, not in a column of its own (8..31 px too wide)
        title = ttk.Frame(parent)
        ttk.Label(title, text=s('rt_ip_servers')).pack(side=tk.LEFT)
        info_icon(title, s('rt_hint_ip_servers')).pack(side=tk.LEFT, padx=(4, 0))
        box = ttk.LabelFrame(parent, labelwidget=title, padding=4)
        # packed before the two tables, at the bottom (R79, themes clam/awthemes with 10 % wider fonts): when the
        # height is short, pack squeezes the tables (they scroll) instead of cutting this rigid box
        box.pack(side=tk.BOTTOM, fill=tk.X, pady=(4, 0), before=self._ip_routes_box)
        box.columnconfigure(SERVERS_PER_ROW * 2, weight=1)
        self._srv_vars = {}
        self._srv_ax25 = {}         # FILETRANSFER>CORE-5: also over IP over AX.25 (servers[..]['ax25'])
        port_cfgs = self._mcfg.get_port_CFGs()
        names = ism.rows(port_cfgs, self._cfg.get('ip', {}).get('servers'))
        telnet = [n for n, _l in names if n.startswith('telnet.')]
        dense = len(telnet) >= TELNET_DENSE_FROM
        general = [(n, lb) for n, lb in names if not (dense and n in telnet)]
        rows_general = -(-len(general) // SERVERS_PER_ROW)
        tel_frame = None
        self._srv_tel = None
        if dense:                   # KOORDINATION (d): the telnet ports in rows of their own, four a row, 'Tel <id>'
            tel_frame = ttk.Frame(box)
            tel_frame.grid(row=rows_general, column=0, columnspan=SERVERS_PER_ROW * 2, sticky='w')
            self._srv_tel = tel_frame
        for index, (name, label) in enumerate(general + ([(n, 'Tel ' + n.split('.')[1]) for n in telnet]
                                                         if dense else [])):
            parent_box, per = (box, SERVERS_PER_ROW) if index < len(general) else (tel_frame, TELNET_PER_ROW)
            row, col = divmod(index if index < len(general) else index - len(general), per)
            on, port, ax25 = tk.BooleanVar(self), tk.StringVar(self), tk.BooleanVar(self)
            check = ttk.Checkbutton(parent_box, text=label, variable=on, command=self._mark)
            check.grid(row=row, column=col * 2, sticky='w')
            cell = ttk.Frame(parent_box)
            cell.grid(row=row, column=col * 2 + 1, sticky='w', padx=(1, 2))     # the switch: 10 % fonts, 1280
            # an entry, not a spin box: 19 px less a server, the AX.25 switch fits (ES, 10 % fonts, 1280x720)
            spin = ttk.Entry(cell, textvariable=port, width=6)
            spin.pack(side=tk.LEFT)
            way = ttk.Checkbutton(cell, text=AX25_LABEL, variable=ax25, command=self._mark)
            way.pack(side=tk.LEFT)
            Tooltip(way, s('rt_tip_ip_srv_ax25'))
            self._srv_ax25[name] = ax25
            trace_owned(self, port, 'write', lambda *_a: self._mark())
            port_name = ism.telnet_name(port_cfgs, name)
            Tooltip(check, f"{port_name}: {s('rt_tip_ip_srv_on')}" if port_name else s('rt_tip_ip_srv_on'))
            Tooltip(spin, s('rt_tip_ip_srv_port'))
            self._srv_vars[name] = (on, port)
        row = rows_general + 1 if dense else -(-len(names) // SERVERS_PER_ROW)
        span = SERVERS_PER_ROW * 2
        nets_row = ttk.Frame(box)
        nets_row.grid(row=row, column=0, columnspan=span + 1, sticky='we', pady=(2, 0))
        nets_label = ttk.Label(nets_row, text=s('rt_lbl_ip_allowed_nets'))
        nets_label.pack(side=tk.LEFT)
        self._srv_nets = tk.StringVar(self)
        nets = ttk.Entry(nets_row, textvariable=self._srv_nets, width=16)
        nets.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))
        trace_owned(self, self._srv_nets, 'write', lambda *_a: self._mark())
        Tooltip(nets_label, s('rt_tip_ip_allowed_nets'))
        Tooltip(nets, s('rt_tip_ip_allowed_nets'))
        self._srv_warn = ttk.Label(box, text=s('rt_ip_servers_warn'), foreground=palette(self)['down'],
                                   wraplength=WRAP_SERVERS, justify=tk.LEFT)
        follow_wrap(box, (self._srv_warn,), lambda w: max(WRAP_SERVERS, w - 12))
        self._srv_warn.grid(row=row + 1, column=0, columnspan=span + 1, sticky='w', pady=(2, 0))

    def _collect_ip_servers(self) -> tuple:
        """ (servers, allowed_nets, [bad field labels]) of the section; bad: no draft value changed """
        ip_cfg = self._cfg.get('ip', {}) or {}
        form = {name: (on.get(), port.get()) for name, (on, port) in self._srv_vars.items()}
        ax25 = {name: var.get() for name, var in getattr(self, '_srv_ax25', {}).items()}
        servers, bad_ports = ism.collect(ip_cfg.get('servers'), form, ax25)
        nets, bad_nets = ism.parse_nets(self._srv_nets.get())
        if not bad_nets and nets == list(ip_cfg.get('allowed_nets', []) or []):
            nets = ip_cfg.get('allowed_nets', [])       # untouched: as stored
        labels = dict(ism.rows(self._mcfg.get_port_CFGs(), ip_cfg.get('servers')))
        return servers, nets, [labels.get(n, n) for n in bad_ports] + bad_nets

    def _build_auto(self, frame):
        """Autorouting (TNN PORT L4AUTO): mode per port, distance filter and limits."""
        s = self._getTabStr
        # NETROM-97: the global AutoRoute switch (routing['auto']['enabled']), saved with the draft; the engine
        # applies it on the config load like ROUTING AUTO ON|OFF (auto links removed / refused links rechecked)
        self._auto_enabled = tk.BooleanVar(self)
        main = ttk.Checkbutton(frame, text=s('rt_auto_enabled'), variable=self._auto_enabled, command=self._mark)
        # R79 (measured by DEV-GUI-2): tighter spacing - with the stability box (PRIO 124) the page was 6..24 px too
        # high (RU, 10 % wider fonts, clam/classic/awdark/awlight); the hint wraps at the page width, a line less
        main.pack(anchor='w', padx=8, pady=(4, 0))
        param_tip(pt.auto_key('enabled'), main)
        hint = ttk.Label(frame, text=s('rt_hint_auto'), wraplength=760, justify=tk.LEFT)
        hint.pack(fill=tk.X, anchor='w', padx=8, pady=(2, 2))
        follow_wrap(hint, (hint,), lambda w: max(400, w - 4))
        row = ttk.Frame(frame)
        row.pack(fill=tk.X, anchor='nw', padx=4)
        ports = ttk.LabelFrame(row, text=s('rt_auto_ports'), padding=6)
        ports.pack(side=tk.LEFT, anchor='n', fill=tk.Y)
        self._auto_ports_box = ports
        self._draw_auto_ports()
        self._build_auto_rest(row)

    def _draw_auto_ports(self):
        """ the autorouting port rows; drawn again when the ports come later (PRP-136). The box holds only them """
        s, ports = self._getTabStr, self._auto_ports_box
        self._drop_port_widgets('auto')
        for widget in ports.winfo_children():
            widget.destroy()
        self._auto_modes = {}           # port_id -> (combobox, port label: ' *' when the node call is not on it)
        self._auto_holds = {}           # port_id -> StringVar of the C-Text hold ('' = by the port)
        modes = mode_texts(s)
        choices = sorted(self._win.port_choices().items())
        if not choices:
            ttk.Label(ports, text=s('rt_auto_no_ports'), name='no_ports').grid(row=0, column=0, sticky='w')  # PRP-136
        else:
            ttk.Label(ports, text=s('rt_auto_ctext_hold')).grid(row=0, column=2, columnspan=2, sticky='w')
        for number, (port_id, (name, typ)) in enumerate(choices):
            index = number + 1
            # GCV-2 fit: the note 'node call not on this port' once below the ports, a port marked with ' *' -
            # a note beside each port made the page too wide, one below each too high (4 ports, +10 % fonts)
            label = ttk.Label(ports, text=f'{port_id}: {name} ({typ})')
            label.grid(row=index, column=0, sticky='w', pady=1)
            # 12: the longest mode text has 11 characters ('THENET (N-)'); 14 made ES 6 px too wide (awthemes)
            box = ttk.Combobox(ports, state='readonly', width=12, values=modes)
            box.grid(row=index, column=1, padx=6)
            box.bind('<<ComboboxSelected>>', lambda _e: (self._mark(), self._update_auto_ports()))
            param_tip(pt.AUTO_PORT, box)
            self._auto_modes[port_id] = (box, label)
            hold = tk.StringVar(self)
            trace_owned(self, hold, 'write', lambda *_a: self._mark())
            spin = ttk.Spinbox(ports, from_=0, to=CTEXT_HOLD_MAX, textvariable=hold, width=4)
            spin.grid(row=index, column=2, padx=(6, 2))
            std = ctext_hold_default(self._mcfg.get_port_CFG_fm_id(port_id) or {})
            ttk.Label(ports, text=s('rt_auto_ctext_hold_std').format(std)).grid(row=index, column=3, sticky='w')
            param_tip(pt.AUTO_HOLD, spin)
            self._auto_holds[port_id] = hold
        # named: Tk's automatic names of the rows stay those of a tab that had the ports at once (PRP-136, P176)
        self._auto_note = ttk.Label(ports, text='', wraplength=AUTO_NOTE_WRAP, justify=tk.LEFT, name='auto_note')
        self._auto_note.grid(row=len(choices) + 1, column=0, columnspan=4, sticky='w', pady=(2, 0))
        self._auto_note.grid_remove()       # shown while a port is marked (_update_auto_ports)

    def _build_auto_rest(self, row):
        s = self._getTabStr
        column = ttk.Frame(row)
        column.pack(side=tk.LEFT, anchor='n', padx=8)
        limits = ttk.LabelFrame(column, text=s('rt_auto_filter'), padding=(6, 3))
        limits.pack(side=tk.TOP, fill=tk.X)
        self._build_stability(column)       # PRIO 124: routing as a whole, not a part of every sub tab
        self._auto_vals = {}
        for index, key in enumerate(('max_km', 'max_links', 'idle_min')):
            _default, low, high = AUTO_LIMITS[key]
            label = ttk.Label(limits)
            label.grid(row=index, column=0, sticky='w')
            var = tk.StringVar(self)
            trace_owned(self, var, 'write', lambda *_a: self._mark())
            spin = ttk.Spinbox(limits, from_=low, to=high, textvariable=var, width=7)
            spin.grid(row=index, column=1, padx=4)
            capped_text(label, s(f'rt_auto_{key}'), pt.auto_key(key), LIMIT_LABEL_ROOM)
            param_tip(pt.auto_key(key), spin)
            ttk.Label(limits, text=f'{low}…{high}').grid(row=index, column=2, sticky='w')
            self._auto_vals[key] = var
        self._auto_unknown = tk.BooleanVar(self)
        unknown = ttk.Checkbutton(limits, variable=self._auto_unknown, command=self._mark)
        unknown.grid(row=3, column=0, columnspan=3, sticky='w', pady=(2, 0))
        capped_text(unknown, s('rt_auto_unknown'), pt.auto_key('unknown'))
        self._auto_locks = {}           # lock_export / lock_transit -> BooleanVar
        for index, key in enumerate(('lock_export', 'lock_transit')):
            var = tk.BooleanVar(self)
            lock = ttk.Checkbutton(limits, variable=var, command=self._mark)
            lock.grid(row=4 + index, column=0, columnspan=3, sticky='w')
            capped_text(lock, s(f'rt_auto_{key}'), pt.auto_key(key))
            self._auto_locks[key] = var
        ttk.Label(limits, text=s('rt_auto_lock_hint'), wraplength=WRAP_AUTO,
                  justify=tk.LEFT).grid(row=6, column=0, columnspan=3, sticky='w', pady=(2, 0))
        # P172 S5 point 6: a station key - over the mirror (a remote GUI: the station's value)
        locator = self._mcfg.get_guiCFG_locator()
        self._auto_loc = ttk.Label(limits, wraplength=WRAP_AUTO, justify=tk.LEFT,
                                   text=s('rt_auto_locator').format(loc=locator) if locator
                                   else s('rt_auto_no_locator'))
        self._auto_loc.grid(row=7, column=0, columnspan=3, sticky='w', pady=(1, 0))
        if not locator:
            self._auto_loc.configure(foreground=palette(self)['wait'])

    def _update_auto_ports(self):
        """Only ports of the node call are offered; a port that is set elsewhere stays
        changeable (to switch it off) and is marked."""
        s = self._getTabStr
        node_ports = set(get_station_ports(self._mcfg, self._node_call.get()))
        marked = False
        for port_id, (box, label) in self._auto_modes.items():
            mode = box.current()
            text = label.cget('text').rstrip(' *')
            if port_id in node_ports:
                box.state(['!disabled'])
                label.configure(text=text)
            else:
                box.state(['!disabled'] if mode > 0 else ['disabled'])
                label.configure(text=f'{text} *')
                marked = True
        note = getattr(self, '_auto_note', None)
        if note is not None:
            note.configure(text=f"* {s('rt_auto_port_not_node')}" if marked else '')
            if marked:
                note.grid()
            else:
                note.grid_remove()

    def _fill_auto(self):
        auto = normalize_auto_cfg(self._cfg.get('auto', {}))
        for port_id, (box, _note) in self._auto_modes.items():
            box.current(int(auto['ports'].get(port_id, 0)))
        for port_id, var in self._auto_holds.items():
            own = auto['ctext_hold'].get(port_id)
            var.set('' if own is None else str(own))
        for key, var in self._auto_vals.items():
            var.set(str(auto[key]))
        self._auto_enabled.set(auto['enabled'])
        self._auto_unknown.set(auto['unknown'])
        for key, var in self._auto_locks.items():
            var.set(auto[key])
        self._update_auto_ports()

    # ================================================================ fill / collect
    def _unmask(self):
        """ GCV-2 (Testwache, KOORDINATION>GUI-322, remote GUI): the core masks addresses of the routing area
        (leaks, routing place rule): axip_share.allow, the address fields of ip - or a whole section ('***', an older
        core). Shown as stored they read like factory values or no entries, and a save would carry them. A section
        with a mask is locked (ip: any address masked), the allowed addresses alone when only they are masked; the
        draft carries what the core sent back there (the core keeps what is stored). Shown meanwhile: the rest of
        the section as sent, the masked fields empty, greyed. """
        self._masked = {key for key in MASKABLE
                        if key == 'ip' and (has_mask(self._cfg.get(key)) or has_mask(self._base.get(key)))
                        or self._cfg.get(key) == MASK or self._base.get(key) == MASK}
        share = self._cfg.get('axip_share')
        self._allow_masked = 'axip_share' not in self._masked and isinstance(share, dict) and (
            share.get('allow') == MASK or (self._base.get('axip_share') or {}).get('allow') == MASK)
        if self._allow_masked:
            self._cfg['axip_share'] = dict(share, allow=[])
        for key in self._masked:
            value = self._cfg.get(key)
            self._cfg[key] = (shown_ip(value) if key == 'ip' else normalize_axip_share_cfg(
                unmasked(value))) if isinstance(value, dict) else MASK_DEFAULTS[key]()
        if not hasattr(self, '_pages'):     # __init__: the pages come later, _fill_all locks them
            return
        locked = getattr(self, '_locked_pages', set())
        wanted = {MASKABLE[key] for key in self._masked} | ({'share_allow'} if self._allow_masked else set())
        widgets = dict({page: self._pages[page] for page in MASKABLE.values()}, share_allow=self._share_allow_box)
        for name, widget in widgets.items():
            if (name in wanted) != (name in locked):    # only what this locked is freed again
                lock_tree(widget, name in wanted)
                locked ^= {name}
        self._locked_pages = locked
        titles = [self._getTabStr(MASK_TITLES[k]) for k in sorted(self._masked)]
        if self._allow_masked:
            titles.append(self._getTabStr('rt_share_box_allow'))
        if titles:
            self._state.configure(text=self._getTabStr('rt_cfg_masked').format(parts=', '.join(titles)))

    def _fill_all(self):
        self._unmask()
        self._loading = True
        cfg = self._cfg
        ip_cfg = cfg.get('ip') or getNew_ip_cfg()
        self._enabled.set(cfg['enabled'])
        self._node_call.set(resolve_node_call(self._mcfg, cfg) or cfg.get('node_call', ''))
        self._alias.set(cfg['alias'])
        for key, var in self._params.items():
            var.set(str(cfg['params'].get(key, '')))
        stab = cfg.get('stability') or {}
        mode = stab.get('mode') if stab.get('mode') in self._stab_modes else 'observe'
        self._stab_mode.current(self._stab_modes.index(mode))
        self._stab_trusted.set(stab_model.trusted_text(cfg))
        for key, text in stab_model.value_texts(cfg).items():
            if key in self._stab_values:            # BOX_VALUES: not on this page, the stored value stays
                self._stab_values[key].set(text)
        for (src, dst), var in self._bridge.items():
            var.set(cfg['bridge'][src][dst])
        beacon = normalize_beacon_cfg(cfg.get('beacon'))
        self._beacon_interval.set(str(beacon['status_interval']))
        for port_id, var in self._beacon_ports.items():
            var.set(port_id in beacon['status_ports'])
        for port_id, var in self._metric_ports.items():
            var.set(port_id in beacon['metric_ports'])
        self._my_ip.set(f"{ip_cfg['my_ip']}/{ip_cfg['my_bits']}" if ip_cfg['my_ip'] else '')
        kernel = ip_cfg['kernel']
        self._k_enabled.set(kernel['enabled'])
        self._k_dev.set(kernel['dev'])
        self._k_ip.set(f"{kernel['ip']}/{kernel['bits']}" if kernel['ip'] else '')
        for key, var in self._limits.items():
            var.set(str(ip_cfg['limits'][key]))
        for port_id, (ip_var, arp_var) in self._port_vars.items():
            mode = ip_cfg['ports'].get(port_id, {})
            ip_var.set(mode.get('ip', True))
            arp_var.set(mode.get('arp', True))
        for name, (on, port) in ism.form_of(ip_cfg.get('servers'), self._srv_vars).items():
            self._srv_vars[name][0].set(on)
            self._srv_vars[name][1].set(port)
        for name, way in ism.ax25_of(ip_cfg.get('servers'), self._srv_ax25).items():
            self._srv_ax25[name].set(way)
        self._srv_nets.set(ism.nets_text(ip_cfg.get('allowed_nets')))
        self._fill_links()
        self._fill_local()
        self._fill_ip_tables()
        self._fill_auto()
        self._fill_audit()
        self._fill_share()
        self._loading = False
        self._dirty = False
        self._run_check()

    def _fill_links(self):
        s = self._getTabStr
        rows, ext_rows = [], []
        for link in self._cfg['links']:
            axip = f"{link['axip_ip']}:{link['axip_port']}" if link['axip_ip'] else ''
            target = ext_rows if link['typ'] in LOCAL_LINK_TYPES else rows
            target.append((f"{link['call']}|{link['port_id']}", (
                f"{link['alias']}:{link['call']}" if link['alias'] else link['call'], link['typ'], link['port_id'],
                ' '.join(link['digis']), axip, s('rt_yes') if link['hidden'] else '',
                s('rt_yes') if link['enabled'] else s('rt_no'),
                s('rt_yes') if link['typ'] == 'N-' and link.get('constatus', True) else '',
                ' '.join(link.get('no_export_via', [])), ' '.join(link.get('no_transit_with', [])), link['info'],
            ), ('up' if link['enabled'] else 'off',)))
        for peer in auto_peers_for_config(self._auto_snap, self._cfg['links']):
            rows.append((auto_iid(peer), (
                f"{peer['alias']}:{peer['call']}" if peer.get('alias') else peer['call'],
                peer.get('soll_typ') or peer.get('typ', ''), peer['port_id'], ' '.join(peer.get('digis', [])), '',
                '', s('rt_cfg_auto_row'), '', '', '', s('rt_cfg_auto_row_info'),
            ), ('static',)))
        self._links.set_rows(rows)
        self._ext.set_rows(ext_rows)
        calls = sorted({lk['call'] for lk in self._cfg['links']} |
                       set(self._cfg.get('ip', {}).get('no_ip_links', [])))
        selected = set(self._cfg.get('ip', {}).get('no_ip_links', []))
        self._noip.delete(0, tk.END)
        for index, call in enumerate(calls):
            self._noip.insert(tk.END, call)
            if call in selected:
                self._noip.selection_set(index)

    def _fill_local(self):
        s = self._getTabStr
        node_call = self._node_call.get()
        local = {item['call']: item for item in self._cfg['local']}
        rows = []
        for call, stat in sorted(self._mcfg.get_stat_CFGs().items()):
            if call == node_call:
                continue
            item = local.get(call)
            rows.append((call, (
                call, item.get('alias', '') if item else '', stat.get('stat_parm_cli', ''),
                s('rt_yes') if item and item['enabled'] else '-',
                item['typ'] if item else '', s('rt_yes') if item and item['hidden'] else '',
            ), ('up' if item and item['enabled'] else 'off',)))
        self._local.set_rows(rows)

    def _fill_ip_tables(self):
        ip_cfg = self._cfg.setdefault('ip', getNew_ip_cfg())
        self._routes.set_rows([(f"{r['dest']}/{r['bits']}", (
            f"{r['dest']}/{r['bits']}", r['iface'], r['gateway'], r['metric'], '+' if r['dynamic'] else ''),
            ('static',)) for r in ip_cfg['routes']])
        self._arp.set_rows([(f"{a['ip']}@{a['iface']}", (
            a['ip'], a['iface'], a['call'], ' '.join(a['digis']), ARP_MODES[a['mode']], '+' if a['publish'] else ''),
            ('static',)) for a in ip_cfg['arp']])

    def select_item(self, key) -> bool:
        """ bring the section key ('ip', 'params', ...) to the front; False: no such section """
        page = self._pages.get(str(key or ''))
        if page is None:
            return False
        try:
            self._nb.select(page)
        except tk.TclError:
            return False
        return True

    def _collect(self) -> dict:
        """Draft from the widgets (raw values: validate() sees what the user typed)."""
        cfg = copy.deepcopy(self._cfg)
        cfg['enabled'] = self._enabled.get()
        cfg['node_call'] = self._node_call.get()
        cfg['alias'] = self._alias.get().strip().upper()
        for key, var in self._params.items():
            cfg['params'][key] = var.get().strip()
        if self._stab_edit:             # PRIO 96 9.4: an admin only (R80: remote too); else the stored values stay
            stab = cfg.setdefault('stability', {})
            stab['mode'] = self._stab_modes[max(0, self._stab_mode.current())]
            stab['trusted'] = stab_model.trusted_list(self._stab_trusted.get())
            stab.update(self._collect_stab_values()[0])     # a bad value keeps the stored one (save is blocked)
        for (src, dst), var in self._bridge.items():
            cfg['bridge'][src][dst] = bool(var.get())
        beacon = cfg.setdefault('beacon', normalize_beacon_cfg(None))
        beacon['status_interval'] = self._beacon_interval.get().strip()
        offered = set(self._beacon_ports)
        known = normalize_beacon_cfg(beacon)
        beacon['status_ports'] = sorted([p for p in known['status_ports'] if p not in offered] +
                                        [p for p, var in self._beacon_ports.items() if var.get()])
        beacon['metric_ports'] = sorted([p for p in known['metric_ports'] if p not in offered] +
                                        [p for p, var in self._metric_ports.items() if var.get()])
        cfg['local'] = [item for item in cfg['local']
                        if item['enabled'] or item['hidden'] or item['typ'] != 'L' or item.get('alias')]
        ip_cfg = cfg.setdefault('ip', getNew_ip_cfg())
        address, bits = self._split_cidr(self._my_ip.get())
        ip_cfg['my_ip'], ip_cfg['my_bits'] = address, bits
        k_address, k_bits = self._split_cidr(self._k_ip.get())
        ip_cfg['kernel'] = dict(enabled=self._k_enabled.get(), dev=self._k_dev.get().strip() or 'popt0',
                                ip=k_address, bits=k_bits or 32)
        ip_cfg['limits'] = {key: var.get().strip() for key, var in self._limits.items()}
        # PRP-136: a port without a row here (routing.ports not answered yet) keeps its stored IP/ARP switch
        ports = {pid: mode for pid, mode in dict(ip_cfg.get('ports') or {}).items()
                 if _port_no(pid) not in self._port_vars}
        ports.update({pid: dict(ip=ip_var.get(), arp=arp_var.get())
                      for pid, (ip_var, arp_var) in self._port_vars.items() if not (ip_var.get() and arp_var.get())})
        ip_cfg['ports'] = ports
        ip_cfg['no_ip_links'] = [self._noip.get(i) for i in self._noip.curselection()]
        servers, nets, bad = self._collect_ip_servers()
        if not bad:                     # a bad value: the stored ones stay in the draft (the check names it)
            ip_cfg['servers'], ip_cfg['allowed_nets'] = servers, nets
        values = {key: var.get().strip() for key, var in self._auto_vals.items()}
        values['enabled'] = self._auto_enabled.get()
        values['unknown'] = self._auto_unknown.get()
        values.update({key: var.get() for key, var in self._auto_locks.items()})
        # PRP-136: likewise the C-Text hold of a port without a row
        holds = {pid: raw for pid, raw in dict((cfg.get('auto') or {}).get('ctext_hold') or {}).items()
                 if _port_no(pid) not in self._auto_holds}
        holds.update({pid: var.get().strip() for pid, var in self._auto_holds.items()})
        values['ctext_hold'] = holds
        cfg['auto'] = collect_auto(cfg.get('auto'), {pid: max(0, box.current())
                                                     for pid, (box, _n) in self._auto_modes.items()}, values)
        cfg['axip_share'] = sm.collect(dict({key: var.get() for key, var in self._share.items()},
                                            allow=self._share_allowed()))
        for key in getattr(self, '_masked', ()):     # GCV-2: the core's mark - it keeps its stored section
            cfg[key] = MASK         # (the section as sent, its address fields '***', fails validate: Gegenlesung A)
        if getattr(self, '_allow_masked', False):
            cfg['axip_share']['allow'] = MASK
        return cfg

    @staticmethod
    def _split_cidr(text: str):
        text = str(text or '').strip()
        if not text:
            return '', 0
        address, _, bits = text.partition('/')
        return address.strip(), bits.strip() or 32

    # ================================================================ automatic links
    def update_snapshot(self, snap: dict):
        """Only the automatic links are taken from the snapshot; the list is rewritten when
        one appears, goes or changes its type (not on every snapshot)."""
        peers = [p for p in snap.get('peers', []) if is_auto_link(p, snap)]
        if [(p['call'], p['port_id'], p.get('soll_typ'), p.get('alias')) for p in peers] != \
                [(p['call'], p['port_id'], p.get('soll_typ'), p.get('alias')) for p in self._auto_peers]:
            self._auto_peers = peers
            self._auto_snap = dict(peers=peers, auto=snap.get('auto'))
            self._fill_links()

    def _auto_peer(self, iid: str):
        return next((p for p in self._auto_peers if auto_iid(p) == iid), None)

    def _keep_auto(self, peer):
        """Edit on an automatic link: the link dialog prefilled with call, port and type; OK
        puts it into the draft as configured link (it replaces the auto link when saved)."""
        link = dict(getNew_link_cfg(), **link_from_auto(peer))
        LinkDialog(self, self._win.port_choices(), link, self._store_link, self._cfg['links'], self._win.add_win_gc,
                   new=True, link_calls=[lk['call'] for lk in self._cfg['links']
                                         if lk['typ'] not in LOCAL_LINK_TYPES])

    def _auto_off(self, peer):
        """Delete on an automatic link: it cannot be deleted (autorouting would take it again),
        so it goes into the draft as configured, disabled link."""
        if not messagebox.askyesno(self._getTabStr('rt_btn_delete'),
                                   self._getTabStr('rt_ask_auto_off_cfg').format(call=peer['call']), parent=self):
            return
        self._store_link(None, dict(getNew_link_cfg(), **link_off_from_auto(peer)))

    # ================================================================ changes made elsewhere
    def tasker(self) -> bool:
        """Called by the window while this tab is visible: a config saved elsewhere (link
        added in Betrieb › Links / Gehört, route check, CLI) is shown here without reopening."""
        now = time.monotonic()
        if now < self._next_external or 'disabled' in self._save_btn.state():
            return False                # throttled, or our own save is running
        self._next_external = now + EXTERNAL_CHECK
        stored = self._mcfg.get_routing_cfg()
        if stored == self._base or stored == self._external_seen:
            return False
        self._take_external(stored)
        return True

    def ports_came(self) -> bool:
        """ PRP-136: the remote GUI over a slow line built the tab before routing.ports answered ("No ports"; a
        refused first read keeps only the default) - the port rows of beacon, IP and autorouting are drawn again
        once the ports are known or change, and filled from the draft (other input stays as it is). Called by the
        window (RoutingWindow._ports_tick) until the first answer, visible or not """
        ports = self._win.port_choices()
        if ports == getattr(self, '_ports_shown', ports):
            return False
        self._ports_shown = ports
        self._draw_beacon_ports()
        self._draw_ip_ports()
        self._draw_auto_ports()
        self._loading = True
        try:
            cfg = self._cfg
            beacon = normalize_beacon_cfg(cfg.get('beacon'))
            for port_id, var in self._beacon_ports.items():
                var.set(port_id in beacon['status_ports'])
            for port_id, var in self._metric_ports.items():
                var.set(port_id in beacon['metric_ports'])
            ip_ports = (cfg.get('ip') or getNew_ip_cfg()).get('ports') or {}
            for port_id, (ip_var, arp_var) in self._port_vars.items():
                mode = ip_ports.get(port_id, {})
                ip_var.set(mode.get('ip', True))
                arp_var.set(mode.get('arp', True))
            auto = normalize_auto_cfg(cfg.get('auto', {}))
            for port_id, (box, _note) in self._auto_modes.items():
                box.current(int(auto['ports'].get(port_id, 0)))
            for port_id, var in self._auto_holds.items():
                own = auto['ctext_hold'].get(port_id)
                var.set('' if own is None else str(own))
        finally:
            self._loading = False
        self._update_auto_ports()
        if self._dirty:
            self._run_check()
        return True

    def _take_external(self, stored: dict):
        """Unchanged editor: reload. Unsaved input: rebase it onto the stored config (the same
        three-way merge as the save), so both the new entries and the input stay."""
        s = self._getTabStr
        if not self._dirty:
            self._base = stored
            self._cfg = copy.deepcopy(stored)
            self._fill_all()
            self._state.configure(text=s('rt_cfg_ext_reloaded'))
            return
        try:
            merged = normalize_routing_cfg(merge_configs(normalize_routing_cfg(self._base),
                                                         normalize_routing_cfg(self._collect()),
                                                         normalize_routing_cfg(stored)))
        except (ValueError, TypeError, KeyError, AttributeError):
            # input not normalizable (e.g. text in a number field): keep it, the save merges anyway
            self._external_seen = stored
            self._state.configure(text=s('rt_cfg_ext_keep'))
            return
        self._base = stored
        self._cfg = merged
        self._external_seen = None
        self._fill_all()
        self._dirty = True
        self._state.configure(text=s('rt_cfg_ext_merged'))

    # ================================================================ check
    def _mark(self):
        if self._loading:
            return
        self._dirty = True
        self._state.configure(text=self._getTabStr('rt_cfg_unsaved'))
        self._run_check()

    def _run_check(self, extra: list | None = None):
        draft = self._collect()
        problems = validate(draft, ports=set(self._win.port_choices()), node_stations=get_node_stations(self._mcfg),
                            node_ports=get_station_ports(self._mcfg, draft.get('node_call', '')),
                            own_locator=self._mcfg.get_guiCFG_locator(), own_calls=get_own_calls(self._mcfg))
        text = self._check
        text.configure(state=tk.NORMAL)
        text.delete('1.0', tk.END)
        for line, tag in extra or []:
            text.insert(tk.END, line + '\n', tag)
        if not problems:
            text.insert(tk.END, self._getTabStr('rt_cfg_check_ok') + '\n', 'ok')
        for problem in problems:
            text.insert(tk.END, f"{problem.where}: {problem.text(self._getTabStr)}\n", problem.level)
        audit_bad = self._collect_audit()[1] if getattr(self, '_audit', None) else []
        if audit_bad:
            names = ', '.join(self._getTabStr(am.label_key(key)) for key in audit_bad)
            text.insert(tk.END, self._getTabStr('rt_audit_invalid').format(keys=names) + '\n', ERROR)
        stab_bad = self._collect_stab_values()[1]
        if stab_bad:
            names = ', '.join(param_doc.title(stab_model.doc_key(key), POPT_CFG.get_guiCFG_language())
                              for key in stab_bad)
            text.insert(tk.END, self._getTabStr('rt_audit_invalid').format(keys=names) + '\n', ERROR)
        srv_bad = self._collect_ip_servers()[2] if getattr(self, '_srv_vars', None) is not None else []
        if srv_bad:
            text.insert(tk.END, self._getTabStr('rt_ip_servers_invalid').format(keys=', '.join(srv_bad)) + '\n',
                        ERROR)
        text.configure(state=tk.DISABLED)
        self._save_btn.state(['disabled'] if has_errors(problems) or audit_bad or stab_bad or srv_bad
                             else ['!disabled'])
        return problems

    # ================================================================ links
    def _find_link(self, iid: str):
        for link in self._cfg['links']:
            if f"{link['call']}|{link['port_id']}" == iid:
                return link
        return None

    def _store_link(self, orig, link):
        if orig is not None:
            self._cfg['links'] = [lk for lk in self._cfg['links']
                                  if (lk['call'], lk['port_id']) != (orig['call'], orig['port_id'])]
        self._cfg['links'].append(link)
        self._fill_links()
        self._mark()

    def _neighbour_check(self):
        """ PRP-135: the dialog over the page's draft; an admin writes (stab_model.can_edit), else read only """
        return NeighbourCheckDialog(self, self._cfg, self._win.port_choices(), self._store_neighbour_check,
                                    editable=getattr(self, '_stab_edit', False), add_win_gc=self._win.add_win_gc)

    def _store_neighbour_check(self, reach: dict, stab: dict):
        self._cfg['reach'] = reach
        self._cfg.setdefault('stability', {}).update(stab)
        self._mark()

    def _dialog(self, link, local):
        LinkDialog(self, self._win.port_choices(), link, self._store_link, self._cfg['links'], self._win.add_win_gc,
                   local_only=local, link_calls=[lk['call'] for lk in self._cfg['links']
                                                 if lk['typ'] not in LOCAL_LINK_TYPES])

    def _new_link(self, local=False):
        self._dialog(None, local)

    def _edit_link(self, local=False):
        iid = (self._ext if local else self._links).selected()
        link = self._find_link(iid)
        if link is not None:
            self._dialog(link, local)
        elif not local and self._auto_peer(iid) is not None:
            self._keep_auto(self._auto_peer(iid))

    def _del_link(self, local=False):
        iid = (self._ext if local else self._links).selected()
        link = self._find_link(iid)
        if link is None:
            if not local and self._auto_peer(iid) is not None:
                self._auto_off(self._auto_peer(iid))
            return
        if messagebox.askyesno(self._getTabStr('rt_btn_delete'),
                               self._getTabStr('rt_ask_delete_link').format(call=link['call'], port=link['port_id']),
                               parent=self):
            self._cfg['links'].remove(link)
            self._fill_links()
            self._mark()

    # ================================================================ local stations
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

    def _open_linkprobe(self):
        opener = getattr(self._win, 'open_linkprobe', None)
        if callable(opener):
            opener()

    def _toggle_local_typ(self):
        item = self._local_item(create=True)
        if item:
            item['typ'] = LOCAL_TYP_NEXT.get(item['typ'], 'L')      # L -> L+ -> L- (PRIO 112) -> L
            self._fill_local()
            self._mark()

    def _set_local_alias(self):
        item = self._local_item(create=True)
        if not item:
            return
        value = ask_string('Alias', self._getTabStr('rt_ask_local_alias').format(call=item['call']),
                           initialvalue=item.get('alias', ''), parent=self)
        if value is None:
            return
        value = value.strip().upper()
        if value and norm_alias(value) != value.lstrip('#'):
            messagebox.showerror('Alias', self._getTabStr('rt_err_alias'), parent=self)
            return
        item['alias'] = norm_alias(value)
        self._fill_local()
        self._mark()

    # ================================================================ IP tables
    def _ask(self, key: str, initial: str = ''):
        return ask_string(self._getTabStr('rt_cfg_ip'), self._getTabStr(key), initialvalue=initial,
                          parent=self)

    def _add_route(self):
        """Fields like TNN: IPR <dest>/<bits> + [port|K|NETROM] [gateway] [metric]."""
        text = self._ask('rt_ask_route', '10.91.0.0/16 NETROM')
        if not text:
            return
        parts = text.split()
        try:
            address, bits = parse_cidr(parts[0])
        except ValueError:
            messagebox.showerror('IP', self._getTabStr('rt_err_ip').format(ip=parts[0]), parent=self)
            return
        iface = parts[1].upper() if len(parts) > 1 else 'NETROM'
        gateway = parts[2] if len(parts) > 2 else ''
        metric = parts[3] if len(parts) > 3 else 0
        dest = int2ip(address & netmask(bits))
        routes = self._cfg['ip']['routes']
        routes[:] = [r for r in routes if not (r['dest'] == dest and int(r['bits']) == bits)]
        routes.append(dict(dest=dest, bits=bits, iface=iface if iface in ('NETROM', 'K', 'KERNEL') else iface,
                           gateway=gateway, metric=metric, dynamic=False))
        if iface == 'K':
            routes[-1]['iface'] = 'KERNEL'
        self._fill_ip_tables()
        self._mark()

    def _del_route(self):
        iid = self._routes.selected()
        if iid:
            dest, _, bits = iid.partition('/')
            self._cfg['ip']['routes'] = [r for r in self._cfg['ip']['routes']
                                         if not (r['dest'] == dest and str(r['bits']) == bits)]
            self._fill_ip_tables()
            self._mark()

    def _add_arp(self):
        """TNN: ARP <ip> + [port|NETROM] <call> [digis] [DG|VC] [P]."""
        text = self._ask('rt_ask_arp', '10.91.1.1 NETROM TEST01')
        if not text:
            return
        parts = text.split()
        if len(parts) < 3:
            messagebox.showerror('ARP', self._getTabStr('rt_ask_arp'), parent=self)
            return
        address, iface, call = parts[0], parts[1].upper(), parts[2].upper()
        rest = [p.upper() for p in parts[3:]]
        mode = 2 if 'VC' in rest else (1 if 'DG' in rest else 0)
        publish = 'P' in rest
        digis = [p for p in rest if p not in ('VC', 'DG', 'P')][:2]
        entries = self._cfg['ip']['arp']
        entries[:] = [a for a in entries if not (a['ip'] == address and str(a['iface']) == iface)]
        entries.append(dict(ip=address, iface=iface, call=call, digis=digis, mode=mode, publish=publish))
        self._fill_ip_tables()
        self._mark()

    def _del_arp(self):
        iid = self._arp.selected()
        if iid:
            address, _, iface = iid.partition('@')
            self._cfg['ip']['arp'] = [a for a in self._cfg['ip']['arp']
                                      if not (a['ip'] == address and str(a['iface']) == iface)]
            self._fill_ip_tables()
            self._mark()

    # ================================================================ save
    def _save(self):
        if not self._win.has_routing():
            return
        draft = self._collect()
        audit, audit_bad = self._collect_audit()
        if audit_bad or self._collect_stab_values()[1] or self._collect_ip_servers()[2]:
            self._run_check()
            return
        if not self._stab_weaker_ok(draft):
            return
        audit_old = self._audit_base
        self._save_btn.state(['disabled'])
        self._state.configure(text=self._getTabStr('rt_cfg_saving'))

        def done(result, error):
            self._save_btn.state(['!disabled'])
            if error is None and isinstance(result, dict) and not result.get('ok', True):
                error = RuntimeError('invalid configuration')
                error.problems = result.get('problems', [])
            if error is not None:           # the audit thresholds are stored only after the routing config
                problems = getattr(error, 'problems', None)
                if problems is not None:
                    self._state.configure(text=self._getTabStr('rt_cfg_not_saved'))
                    self._run_check()
                else:
                    self._state.configure(text=f"{self._getTabStr('rt_cfg_not_saved')}: {error}")
                return
            self._base = result['cfg']
            self._cfg = copy.deepcopy(self._base)
            if am.changed(audit, audit_old):
                self._save_audit(audit)
            extra = [(self._getTabStr('rt_cfg_saved'), 'ok')]
            if result['overwritten']:
                extra.append((self._getTabStr('rt_cfg_overwritten').format(
                    paths=', '.join(result['overwritten'])), 'info'))
            self._fill_all()
            self._run_check(extra)
            self._state.configure(text=self._getTabStr('rt_cfg_saved'))
        self._win.command('routing.config_apply', on_done=done, draft=draft, base=self._base)

    def _stab_weaker_ok(self, draft: dict) -> bool:
        """ 9.4 (R80, SECURITY>PRP-102): protects routing.stability less than stored - ask, local and remote alike
        (cancel is the default); nothing weaker: no question """
        keys = stab_model.weaker((self._base or {}).get('stability'), draft.get('stability'))
        keys += reach_model.weaker(self._base, draft)        # PRP-135: the reach keys of the dialog
        if not keys:
            return True
        return bool(messagebox.askokcancel(self._getTabStr('rt_cfg_stab_weaker_title'),
                                           self._getTabStr('rt_cfg_stab_weaker').format(keys=', '.join(keys)),
                                           icon='warning', default='cancel', parent=self))

    def _save_audit(self, audit: dict):
        """ the route audit thresholds (command routing.audit_set: stored, written, given to the audit engine) """
        def done(stored, error):
            if error is None:
                self._audit_base = dict(self._audit_base, **stored)
            else:
                self._state.configure(text=f"{self._getTabStr('rt_cfg_not_saved')}: {error}")
        self._win.command('routing.audit_set', on_done=done, values={key: audit[key] for key in am.KEYS})

    def _reload(self):
        self._external_seen = None
        self._base = self._mcfg.get_routing_cfg()
        self._cfg = copy.deepcopy(self._base)
        self._audit_base = am.load(self._mcfg)
        self._fill_all()
        self._state.configure(text='')
