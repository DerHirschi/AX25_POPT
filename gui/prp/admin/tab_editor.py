"""
Tabs Konfiguration und Benutzer: Baum links, Formular rechts, Änderungen unten.

Gegenüber dem alten Editor-Fenster:
    - läuft über den Admin-Client: Aufträge im Kanalstreifen, Antworten im Cache
      (ein Bereich wird nur einmal übertragen, "Aktualisieren" ist eine bewusste Entscheidung mit Preis)
    - gesendet wird nur, was geändert wurde; die Sendezeit dafür steht am Knopf
    - theme-nativ, keine festen Farben, Texte übersetzt

PRIO 17 P1a (Konfiguration): Beschriftung, Einheit, Bereich und Hilfe aus dem zentralen Schema (dieselben
Texte wie die lokalen Einstellungen), Felder nach Gruppen, unbekannte unter "Weitere (Expertenansicht)", der
Variablenname klein dahinter. Was die Gegenstation ablehnen würde, ist gesperrt (mit Grund im Tooltip).
Vor dem Senden eine Liste Vorher -> Nachher mit Wirkung (sofort / nach Neustart).
Tk-freier Teil: prp/prp_admin/prpAdmin_fields.py.
"""
import copy
import json
import logging
import time
import tkinter as tk
from collections import OrderedDict
from datetime import datetime, timedelta
from tkinter import ttk, messagebox

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.gui_classes.guiCL_tooltip import Tooltip
import prp.prp_admin.prpAdmin_fields as fields
import prp.prp_admin.port_guard_const as port_guard
from prp.prp_const import PRP_VER_STAT_TEXT

from .common import TabBase, dialog_keys
from .port_mask import PortMaskDialog, port_item_of
from .section_mask import SectionMaskDialog, area_of, sections_of, list_tops, moved_paths
from .stat_text_dialog import StatTextDialog
from .theme import tr, palette, theme_bg, fmt_duration
from . import row_menu as rmenu

MODE_CONFIG = 'config'
MODE_USERDB = 'userdb'

_TT = "__t__"
_TV = "v"
MAX_TEXT = 5000
MAX_LIST = 100
# Höchstzahl Formularzeilen: jedes Widget kostet X11-Speicher, ein zu hohes Formular endet in
# "BadAlloc (X_CreatePixmap)" und beendet PoPT (z. B. mh_cfg mit über 1000 DX-Alarm-Einträgen).
MAX_ROWS = 300
ADMIN_REQ_OVERHEAD = 9 + 12      # Frame + JSON-Gerüst eines Set-Requests


def decode_typed(obj):
    if isinstance(obj, dict) and _TT in obj:
        t, v = obj[_TT], obj.get(_TV)
        if t == 't':
            return tuple(decode_typed(x) for x in v)
        if t == 's':
            return set(decode_typed(x) for x in v)
        if t == 'od':
            return OrderedDict((decode_typed(k), decode_typed(x)) for k, x in v)
        if t == 'dt':
            return datetime.fromisoformat(v)
        if t == 'td':
            return timedelta(seconds=v)
        if t == 'b':
            return v.encode('utf-8') if isinstance(v, str) else v
        return v
    if isinstance(obj, dict):
        return {decode_typed(k): decode_typed(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [decode_typed(x) for x in obj]
    return obj


def encode_for_save(value):
    if isinstance(value, tuple):
        return {_TT: 't', _TV: list(value)}
    if isinstance(value, set):
        return {_TT: 's', _TV: sorted(value)}
    if isinstance(value, OrderedDict):
        return {_TT: 'od', _TV: list(value.items())}
    if isinstance(value, datetime):
        return {_TT: 'dt', _TV: value.isoformat()}
    if isinstance(value, timedelta):
        return {_TT: 'td', _TV: value.total_seconds()}
    if isinstance(value, bytes):
        return {_TT: 'b', _TV: value.decode('utf-8', errors='replace')}
    return value


def encode_deep(value):
    """ encode_for_save for a whole dict/list (P3: one port as one value) """
    if isinstance(value, dict) and not isinstance(value, OrderedDict):
        return {k: encode_deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [encode_deep(v) for v in value]
    if isinstance(value, tuple):
        return {_TT: 't', _TV: [encode_deep(v) for v in value]}
    return encode_for_save(value)


# P3: open access port changes per station (base call), kept over a reconnect: {call: {id, deadline, ports}}
PENDING_GUARDS = {}


def _base(call) -> str:
    return str(call or '').upper().split('-')[0]


def port_change_level(paths) -> tuple:
    """ -> (level, {port ids} or None = whole section) of changed config paths (port_guard table) """
    level, pids = port_guard.LEVEL_FREE, set()
    for path in paths:
        parts = str(path).split('.')
        if parts[0] != 'port_cfgs':
            continue
        if len(parts) < 3:
            level = port_guard.LEVEL_DANGER
            if len(parts) < 2:
                pids = None
            elif pids is not None:
                pids.add(parts[1])
            continue
        level = max(level, port_guard.key_level(parts[2]))
        if pids is not None:
            pids.add(parts[1])
    return level, pids


def nested_set(d, parts, value):
    for part in parts[:-1]:
        if not isinstance(d.get(part), dict):
            d[part] = {}
        d = d[part]
    d[parts[-1]] = value


def parse_value(raw, typ):
    """ Eingabetext -> Wert des ursprünglichen Typs; ValueError bei ungültiger Eingabe """
    if typ is bool:
        return bool(raw)
    if typ is int:
        return int(str(raw).strip())
    if typ is float:
        return float(str(raw).strip().replace(',', '.'))
    if typ in (tuple, list):
        items = [x.strip() for x in str(raw).split(',') if x.strip()]
        return tuple(items) if typ is tuple else items
    return raw


_LOCK_TEXT = {fields.LOCK_LOCAL: 'prpa_ed_lock_local', fields.LOCK_RUNTIME: 'prpa_ed_lock_runtime',
              fields.LOCK_ALLOW: 'prpa_ed_lock_allowlist', fields.LOCK_LIST: 'prpa_ed_lock_list'}
_FLAG_TEXT = {fields.FLAG_LIVE: 'prpa_ed_flag_live', fields.FLAG_RESTART: 'prpa_ed_flag_restart',
              fields.FLAG_LOCKED: 'prpa_ed_flag_locked'}


def gui_lang() -> int:
    try:
        return int(POPT_CFG.get_guiCFG_language())
    except (TypeError, ValueError, AttributeError):
        return 1


class EditorTab(TabBase):
    def __init__(self, master, win, mode):
        super().__init__(master, win)
        self.mode = mode
        self._values = {}          # Bereich/Call -> dekodierter Wert (Stand der Gegenstation)
        self._changes = {}         # voller Pfad -> neuer Wert
        self._invalid = set()      # Pfade mit ungültiger Eingabe
        self._form_vars = {}
        self._row_labels = {}      # Pfad -> Beschriftung (geändert = farbig)
        self._errors = {}          # Pfad -> Fehlertext der Prüfung (Schema)
        self._review = None        # offenes Fenster "Änderungen prüfen"
        self._rows_left = MAX_ROWS
        self._current = None
        if mode == MODE_CONFIG:
            self._sub_get, self._sub_set = 'GET_CONFIG', 'SET_CONFIG'
            self._ck_list = ('cfg_list',)
        else:
            self._sub_get, self._sub_set = 'GET_USERDB', 'SET_USERDB'
            self._ck_list = ('udb_list',)

        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        # == Links: Liste
        left = ttk.Frame(self)
        left.grid(row=0, column=0, rowspan=2, sticky='nsew', padx=(0, 16))
        left.rowconfigure(2, weight=1)
        head = ttk.Frame(left)
        head.grid(row=0, column=0, columnspan=2, sticky='ew')
        title = tr('prpa_cfg_sections') if mode == MODE_CONFIG else tr('prpa_udb_calls')
        ttk.Label(head, text=title, style='PRPTitle.TLabel').pack(side=tk.LEFT)
        self._list_btn = ttk.Button(head, text=tr('prpa_load'), command=self._load_list)
        self._list_btn.pack(side=tk.RIGHT)
        self._list_info = ttk.Label(left, style='PRPQuiet.TLabel')
        self._list_info.grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 6))
        self._tree = ttk.Treeview(left, show='tree', selectmode='browse', height=18)
        self._tree.column('#0', width=180)
        self._tree.grid(row=2, column=0, sticky='nsew')
        sb = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self._tree.yview)
        sb.grid(row=2, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=sb.set)
        self._tree.bind('<<TreeviewSelect>>', self._on_select)
        rmenu.attach(self._tree, [rmenu.show_entry(self._tree, 'prpa_rm_open_editor'), rmenu.name_entry(self._tree)])

        # == Rechts: Kopf + Formular
        top = ttk.Frame(self)
        top.grid(row=0, column=1, sticky='ew')
        top.columnconfigure(0, weight=1)
        self._path = ttk.Label(top, style='PRPTitle.TLabel')
        self._path.grid(row=0, column=0, sticky='w')
        self._reload_btn = ttk.Button(top, text=tr('prpa_refresh'), command=self._reload_current, state='disabled')
        self._reload_btn.grid(row=0, column=2, sticky='e')
        # P1b: the local settings form for a port (only config mode, only port_cfgs.<id>)
        self._mask_btn = ttk.Button(top, text=tr('prpa_ed_mask'), command=self._open_mask, state='disabled')
        self._mask_btn.grid(row=0, column=1, sticky='e', padx=(0, 8))
        Tooltip(self._mask_btn, tr('prpa_ed_mask_tip'))
        self._mask = None
        self._mask_item = None
        self._mask_area = None
        self._mask_wait = None
        self._path_info = ttk.Label(top, style='PRPQuiet.TLabel')
        self._path_info.grid(row=1, column=0, columnspan=3, sticky='w', pady=(2, 6))

        form_f = ttk.Frame(self)
        form_f.grid(row=1, column=1, sticky='nsew')
        form_f.columnconfigure(0, weight=1)
        form_f.rowconfigure(0, weight=1)
        self._canvas = tk.Canvas(form_f, highlightthickness=0, bd=0)
        self._canvas.grid(row=0, column=0, sticky='nsew')
        fsb = ttk.Scrollbar(form_f, orient=tk.VERTICAL, command=self._canvas.yview)
        fsb.grid(row=0, column=1, sticky='ns')
        self._canvas.configure(yscrollcommand=fsb.set)
        self._form = ttk.Frame(self._canvas, padding=(0, 0, 8, 0))
        self._form_win = self._canvas.create_window((0, 0), window=self._form, anchor='nw')
        self._form.bind('<Configure>', lambda e: self._canvas.configure(scrollregion=self._canvas.bbox('all')))
        self._canvas.bind('<Configure>', lambda e: self._canvas.itemconfigure(self._form_win, width=e.width))
        # Mausrad über dem Formular: eigener Bindtag statt bind_all (stört keine anderen Fenster)
        self._wheel_tag = f'PRPAWheel{id(self)}'
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            self._canvas.bind_class(self._wheel_tag, seq, self._on_wheel)
        self._add_wheel(self._canvas)
        self._add_wheel(self._form)

        # == Unten: Änderungen
        foot = ttk.Frame(self)
        foot.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(12, 0))
        # Knöpfe zuerst packen: bei wenig Breite wird der Text kürzer, nicht die Knöpfe
        self._send_btn = ttk.Button(foot, text=tr('prpa_ed_send'), command=self._send_changes, state='disabled')
        self._send_btn.pack(side=tk.RIGHT)
        self._discard_btn = ttk.Button(foot, text=tr('prpa_ed_discard'), command=self._discard, state='disabled')
        self._discard_btn.pack(side=tk.RIGHT, padx=(0, 8))
        self._changes_lbl = ttk.Label(foot, style='PRPQuiet.TLabel')
        self._changes_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        # P3: open access port change of this station -> confirm (shown only then)
        self._guard_bar = ttk.Frame(self)
        self._guard_btn = ttk.Button(self._guard_bar, text=tr('prpa_guard_confirm'), command=self._guard_confirm)
        self._guard_btn.pack(side=tk.RIGHT)
        self._guard_lbl = ttk.Label(self._guard_bar, style='PRPAir.TLabel')
        self._guard_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._guard_access = None      # (prp, access port ids or None) from op 'pending'
        self._guard_asked = None       # prp asked once after login
        self._guard_dialog = None

    # ======================================================================
    def _item_key(self, item):
        return ('cfg', item) if self.mode == MODE_CONFIG else ('udb', item)

    def on_station(self):
        pal = palette(self)
        self._canvas.configure(background=theme_bg(self))
        self._tree.tag_configure('dirty', foreground=pal['air'])
        self._tree.tag_configure('cached', foreground='')
        self._tree.tag_configure('remote', foreground=pal['quiet'])
        self._values.clear()
        self._changes.clear()
        self._invalid.clear()
        self._current = None
        self._clear_form()
        self._tree.delete(*self._tree.get_children())
        self._path.configure(text='')
        self._path_info.configure(text='')
        if self.client is None:
            return
        entry = self.client.cached(self._ck_list)
        if entry:
            self._fill_list(entry['value'])
        else:
            self._path.configure(text=tr('prpa_ed_empty_title'))
            self._path_info.configure(text=tr('prpa_ed_empty_cfg' if self.mode == MODE_CONFIG else 'prpa_ed_empty_udb'))
        self._update_footer()

    def tick(self, now):
        if self.client is None:
            return
        if self.mode == MODE_CONFIG:
            self._guard_tick(now)
        entry = self.client.cached(self._ck_list)
        if entry:
            cost = self.cost_text(self._ck_list)
            self._list_btn.configure(text=f"{tr('prpa_refresh')}  {cost}" if cost else tr('prpa_refresh'))
            self._list_info.configure(text=self.age_text(self._ck_list))
        else:
            self._list_btn.configure(text=tr('prpa_load'))
            self._list_info.configure(text=tr('prpa_not_loaded'))
        if self._current is not None:
            key = self._item_key(self._current)
            cost = self.cost_text(key)
            self._reload_btn.configure(text=f"{tr('prpa_refresh')}  {cost}" if cost else tr('prpa_refresh'),
                                       state='normal')
            if self.client.cached(key):
                self._path_info.configure(text=self.age_text(key))

    # ======================================================================
    # Liste
    # ======================================================================
    def _load_list(self):
        self.request(self._sub_get, {'op': 'list'},
                     label=tr('prpa_job_cfg_list' if self.mode == MODE_CONFIG else 'prpa_job_udb_list'),
                     cache_key=self._ck_list, on_done=self._on_list)

    def _on_list(self, job):
        if job.ok:
            self._fill_list(job.result)
        else:
            self.win.report_error(job)

    def _fill_list(self, result):
        items = result.get('keys', []) if self.mode == MODE_CONFIG else result.get('calls', [])
        self._tree.delete(*self._tree.get_children())
        for item in sorted(items, key=str):
            item = str(item)
            tag = 'cached' if self.client.cached(self._item_key(item)) else 'remote'
            self._tree.insert('', 'end', iid=item, text=self._item_text(item), tags=(tag,))
            if item in self._values:
                self._insert_subtree(item, self._values[item])
        if not self._current:
            self._path.configure(text=tr('prpa_ed_pick' if self.mode == MODE_CONFIG else 'prpa_ed_pick_udb'))
            self._path_info.configure(text=tr('prpa_ed_pick_hint'))

    def _item_text(self, item, dirty=False):
        """ P1a: 'MH-Liste und Stations-Alarm (mh_cfg)' statt nur des Schlüssels """
        label = fields.section_label(item, gui_lang()) if self.mode == MODE_CONFIG else ''
        text = f'{label} ({item})' if label else str(item)
        return f'{text}  *' if dirty else text

    def _insert_subtree(self, parent, value):
        for child in self._tree.get_children(parent):
            self._tree.delete(child)
        if not isinstance(value, dict) or len(value) > MAX_LIST:
            return
        for key in sorted(value, key=str):
            sub = value[key]
            if isinstance(sub, dict):
                iid = f'{parent}.{key}'
                if not self._tree.exists(iid):
                    self._tree.insert(parent, 'end', iid=iid, text=str(key))
                    self._insert_subtree(iid, sub)

    # ======================================================================
    # Bereich / Benutzer laden
    # ======================================================================
    def _on_select(self, event=None):
        sel = self._tree.selection()
        if not sel:
            return
        path = sel[0]
        top = path.split('.')[0]
        if top in self._values:
            self._show(path)
            return
        self._current = top
        entry = self.client.cached(self._item_key(top)) if self.client else None
        if entry:
            self._take_value(top, entry['value'])
            self._show(path)
            return
        self._clear_form()
        self._path.configure(text=top)
        self._path_info.configure(text=tr('prpa_ed_loading'))
        self._request_item(top)

    def _request_item(self, top):
        if self.mode == MODE_CONFIG:
            args, label = {'op': 'get', 'key': top}, tr('prpa_job_cfg_get').format(top)
        else:
            args, label = {'op': 'get', 'call': top}, tr('prpa_job_udb_get').format(top)
        self.request(self._sub_get, args, label=label, cache_key=self._item_key(top),
                     on_done=lambda job, t=top: self._on_item(job, t))

    def _reload_current(self):
        if self._current:
            if any(p.split('.')[0] == self._current for p in self._changes):
                self.win.set_status(tr('prpa_ed_reload_dirty'), 'air')
                return
            self._request_item(self._current)

    def _on_item(self, job, top):
        if not job.ok:
            self.win.report_error(job)
            if self._current == top:
                self._path_info.configure(text=tr('prpa_error_reason').format(job.error))
            return
        self._take_value(top, job.result)
        if self._tree.exists(top):
            self._tree.item(top, tags=('cached',))
        wait = getattr(self, '_mask_wait', None)
        if wait is not None and top in sections_of(wait) and all(k in self._values for k in sections_of(wait)):
            self._open_section_mask(wait)
        if self._current == top:
            self._show(top)

    def _take_value(self, top, result):
        raw = result.get('value') if self.mode == MODE_CONFIG else result.get('user', {})
        value = decode_typed(raw)
        self._values[top] = value
        if self._tree.exists(top):
            self._insert_subtree(top, value)

    def _get_path_value(self, path):
        parts = path.split('.')
        value = self._values.get(parts[0])
        for part in parts[1:]:
            if isinstance(value, (list, tuple)) and part.isdigit():
                value = value[int(part)] if int(part) < len(value) else None      # beacon_tasks.0.text
                continue
            if not isinstance(value, dict):
                return None
            value = value.get(part)
        return value

    # ======================================================================
    # Formular
    # ======================================================================
    def _clear_form(self):
        for w in self._form.winfo_children():
            w.destroy()
        self._form_vars.clear()
        self._row_labels.clear()

    def _show(self, path):
        self._current = path.split('.')[0]
        self._clear_form()
        self._path.configure(text=path)
        self._mask_item = port_item_of(path) if self.mode == MODE_CONFIG else None
        if self._mask_item is not None and not isinstance(self._get_path_value(f'port_cfgs.{self._mask_item}'),
                                                          dict):
            self._mask_item = None
        # a whole section with a settings form (Digi, ...), loaded
        self._mask_area = area_of(path) if self.mode == MODE_CONFIG and self._mask_item is None else None
        if self._mask_area is not None and not isinstance(self._values.get(self._current), (dict, list)):
            self._mask_area = None
        has_mask = self._mask_item is not None or self._mask_area is not None
        self._mask_btn.configure(state='normal' if has_mask else 'disabled')
        value = self._get_path_value(path)
        self._rows_left = MAX_ROWS
        start = 0
        if self.mode == MODE_CONFIG and self._current == 'stat_cfgs':
            start = self._stat_text_buttons(path, value)
        if self.mode == MODE_CONFIG and self._current == 'routing':
            # U1: locked for PRP-Admin, but the node CLI sets all of it - say where
            ttk.Label(self._form, text=tr('prpa_ed_routing_cli'), style='PRPQuiet.TLabel', wraplength=520,
                      justify='left').grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 10))
            start = 1
        if isinstance(value, dict):
            row = self._build_rows(value, path, 0, start)
            if self._rows_left <= 0:
                ttk.Label(self._form, text=tr('prpa_ed_rows_cut'), style='PRPQuiet.TLabel').grid(
                    row=row, column=0, columnspan=2, sticky='w', pady=(12, 0))
        else:
            self._build_row(path.split('.')[-1], value, path.rsplit('.', 1)[0] if '.' in path else '', 0, start)
        self._form.columnconfigure(1, weight=1)
        self._form.columnconfigure(3, weight=0)
        self._add_wheel(self._form)
        self._canvas.yview_moveto(0)

    def _stat_text_buttons(self, path, value) -> int:
        """ B3 (R43): the station texts are files over there, edited in their own dialog - one button per
        station of the shown part of stat_cfgs. -> first free row """
        parts = path.split('.')
        if len(parts) == 1 and isinstance(value, dict):
            calls = sorted(str(c) for c in value)
        elif len(parts) == 2:
            calls = [parts[1]]
        else:
            return 0
        if not calls:
            return 0
        if self.client is not None and not self.client.remote_stat_texts():
            # spec c570aeb8 (4): an older station refuses them - say so instead of offering the dialog
            ttk.Label(self._form, text='🔒 ' + tr('prpa_st_old').format(PRP_VER_STAT_TEXT), style='PRPQuiet.TLabel',
                      wraplength=520, justify='left').grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 10))
            return 1
        bar = ttk.Frame(self._form)
        bar.grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 10))
        for i, call in enumerate(calls[:12]):
            ttk.Button(bar, text=tr('prpa_st_btn').format(call),
                       command=lambda c=call: self.open_stat_texts(c)).grid(row=i // 3, column=i % 3, sticky='w',
                                                                           padx=(0, 6), pady=2)
        return 1

    def open_stat_texts(self, call):
        return StatTextDialog(self, call)

    def _build_rows(self, data, base, depth, row):
        # erst einfache Werte, dann Unterbereiche - so stehen zusammengehörige Werte beieinander
        keys = sorted(data, key=str)
        simple = [k for k in keys if not isinstance(data[k], dict)]
        nested = [k for k in keys if isinstance(data[k], dict)]
        if self.mode == MODE_CONFIG:
            groups = fields.order_keys(base, simple, gui_lang())
        else:
            groups = [(fields.EXPERT_GROUP, simple)]
        named = any(label for label, _keys in groups)
        for label, group_keys in groups:
            if named and self._rows_left > 0:
                ttk.Label(self._form, text=label or tr('prpa_ed_expert'), style='PRPQuiet.TLabel').grid(
                    row=row, column=0, columnspan=4, sticky='w', padx=(depth * 18, 0), pady=(10, 2))
                row += 1
            for key in group_keys:
                if self._rows_left <= 0:
                    return row
                self._rows_left -= 1
                row = self._build_row(key, data[key], base, depth, row)
        for key in nested:
            if self._rows_left <= 0:
                return row
            self._rows_left -= 1
            ttk.Label(self._form, text=str(key), style='PRPTitle.TLabel').grid(
                row=row, column=0, columnspan=2, sticky='w', padx=(depth * 18, 0), pady=(12, 2))
            if len(data[key]) > MAX_LIST:
                # Riesige Unterbereiche nicht aufklappen (Werte bleiben unverändert)
                ttk.Label(self._form, text=tr('prpa_ed_too_big').format(len(data[key])),
                          style='PRPQuiet.TLabel').grid(row=row + 1, column=0, columnspan=2, sticky='w',
                                                        padx=((depth + 1) * 18, 0), pady=3)
                row += 2
                continue
            row = self._build_rows(data[key], f'{base}.{key}', depth + 1, row + 1)
        return row

    def _field(self, path):
        """ P1a: Feldbeschreibung; im Benutzer-Modus nur der Name (das Schema beschreibt die Konfiguration) """
        if self.mode == MODE_CONFIG:
            return fields.info(path, gui_lang())
        name = path.rsplit('.', 1)[-1]
        return {'path': path, 'name': name, 'label': name, 'help': '', 'unit': '', 'type': '', 'range': None,
                'choices': [], 'restart': False, 'known': False, 'lock': '', 'secret': False}

    def _build_row(self, key, value, base, depth, row):
        path = f'{base}.{key}' if base else str(key)
        shown = self._changes.get(path, value)
        fi = self._field(path)
        lock_text = tr(_LOCK_TEXT[fi['lock']]) if fi['lock'] else ''
        tip = fields.tip_text(fi, lock_text) if (fi['known'] or lock_text) else ''
        label = ttk.Label(self._form, text=('🔒 ' if fi['lock'] else '') + fi['label'],
                          style='PRPAir.TLabel' if path in self._changes else 'TLabel')
        label.grid(row=row, column=0, sticky='nw', padx=(depth * 18, 16), pady=3)
        self._row_labels[path] = label
        if fi['known']:
            # Variablenname klein dahinter (Fehlersuche), Einheit neben dem Feld
            ttk.Label(self._form, text=fi['name'], style='PRPQuiet.TLabel').grid(
                row=row, column=3, sticky='nw', padx=(8, 0), pady=3)
        if fi['unit']:
            ttk.Label(self._form, text=fi['unit']).grid(row=row, column=2, sticky='nw', padx=(6, 0), pady=3)
        if tip:
            Tooltip(label, tip)
        state = 'disabled' if fi['lock'] else 'normal'
        if isinstance(value, bool):
            var = tk.BooleanVar(self._form, value=bool(shown))
            chk = ttk.Checkbutton(self._form, variable=var, state=state)
            chk.grid(row=row, column=1, sticky='w', pady=3)
            if tip:
                Tooltip(chk, tip)
            var.trace_add('write', lambda *_a, p=path, v=var: self._changed(p, v.get(), bool))
        elif fi['choices'] and not isinstance(value, (list, tuple, dict)) and value is not None:
            texts = [t for _c, t in fi['choices']]
            current = next((t for c, t in fi['choices'] if c == shown), str(shown))
            var = tk.StringVar(self._form, value=current)
            box = ttk.Combobox(self._form, textvariable=var, values=texts,
                               state='disabled' if fi['lock'] else 'readonly')
            box.grid(row=row, column=1, sticky='ew', pady=3)
            if tip:
                Tooltip(box, tip)
            by_text = {t: c for c, t in fi['choices']}
            var.trace_add('write', lambda *_a, p=path, v=var, m=by_text: self._changed(p, m.get(v.get(), v.get()),
                                                                                       None))
        elif isinstance(value, (list, tuple)) and len(value) > MAX_LIST:
            ttk.Label(self._form, text=tr('prpa_ed_too_big').format(len(value)), style='PRPQuiet.TLabel').grid(
                row=row, column=1, sticky='w', pady=3)
            return row + 1
        elif isinstance(value, (list, tuple, int, float, str)) or value is None:
            text = ', '.join(map(str, shown)) if isinstance(shown, (list, tuple)) else ('' if shown is None else str(shown))
            if len(text) > MAX_TEXT:
                ttk.Label(self._form, text=tr('prpa_ed_too_long').format(len(text)), style='PRPQuiet.TLabel').grid(
                    row=row, column=1, sticky='w', pady=3)
                return row + 1
            var = tk.StringVar(self._form, value=text)
            mono = isinstance(value, (int, float))
            ent = ttk.Entry(self._form, textvariable=var, font=self.fonts.mono if mono else None, state=state)
            ent.grid(row=row, column=1, sticky='ew', pady=3)
            if tip:
                Tooltip(ent, tip)
            typ = type(value) if value is not None else str
            var.trace_add('write', lambda *_a, p=path, v=var, t=typ: self._changed(p, v.get(), t))
        else:
            ttk.Label(self._form, text=str(value)[:200], style='PRPQuiet.TLabel').grid(
                row=row, column=1, sticky='w', pady=3)
            return row + 1
        self._form_vars[path] = var
        return row + 1

    def _add_wheel(self, widget):
        tags = widget.bindtags()
        if self._wheel_tag not in tags:
            widget.bindtags((self._wheel_tag,) + tags)
        for child in widget.winfo_children():
            self._add_wheel(child)

    def _on_wheel(self, event):
        delta = -1 if (getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0) else 1
        self._canvas.yview_scroll(delta * 2, 'units')

    # ======================================================================
    # Änderungen
    # ======================================================================
    def _changed(self, path, raw, typ):
        original = self._get_path_value(path)
        try:
            value = parse_value(raw, typ) if typ is not None else raw
        except ValueError:
            self._invalid.add(path)
            self._errors.pop(path, None)
            self._update_footer()
            return
        if self.mode == MODE_CONFIG:
            # P1a: Typ und Bereich wie die lokalen Einstellungen (Schema); die Gegenstation prüft trotzdem
            ok, checked, error = fields.check(path, value, original, gui_lang())
            if not ok:
                self._invalid.add(path)
                self._errors[path] = error
                self.win.set_status(error, 'danger')
                self._update_footer()
                return
            value = checked
        self._invalid.discard(path)
        self._errors.pop(path, None)
        if value == original or (isinstance(original, (list, tuple)) and list(value) == list(original)):
            self._changes.pop(path, None)
        else:
            self._changes[path] = value
        lbl = self._row_labels.get(path)
        if lbl is not None:
            try:
                lbl.configure(style='PRPAir.TLabel' if path in self._changes else 'TLabel')
            except tk.TclError:  # label already destroyed (mask rebuilt): nothing to mark
                pass
        self._mark_tree()
        self._update_footer()

    def _mark_tree(self):
        dirty_tops = {p.split('.')[0] for p in self._changes}
        for item in self._tree.get_children(''):
            tags = ('dirty',) if item in dirty_tops else \
                   (('cached',) if self.client and self.client.cached(self._item_key(item)) else ('remote',))
            self._tree.item(item, tags=tags)
            self._tree.item(item, text=self._item_text(item, item in dirty_tops))

    def _set_requests(self):
        """ -> [(args, label, top, [pfade])] """
        reqs = []
        if self.mode == MODE_CONFIG:
            for path, value in sorted(self._changes.items()):
                reqs.append(({'op': 'set', 'key': path, 'value': encode_for_save(value)},
                             tr('prpa_job_cfg_set').format(path), path.split('.')[0], [path]))
        else:
            by_call = {}
            for path, value in self._changes.items():
                call, _, field = path.partition('.')
                by_call.setdefault(call, {})[field] = value
            for call, fields in sorted(by_call.items()):
                data = {}
                for field, value in fields.items():
                    nested_set(data, field.split('.'), encode_for_save(value))
                reqs.append(({'op': 'set', 'call': call, 'data': data, 'merge': True},
                             tr('prpa_job_udb_set').format(call), call,
                             [f'{call}.{f}' for f in fields]))
        return reqs

    def _update_footer(self):
        n = len(self._changes)
        if self._invalid:
            self._changes_lbl.configure(text=tr('prpa_ed_invalid').format(len(self._invalid)),
                                        style='PRPDanger.TLabel')
        elif n:
            nbytes = sum(len(json.dumps(a, separators=(',', ':'))) + ADMIN_REQ_OVERHEAD
                         for a, _l, _t, _p in self._set_requests())
            secs = self.client.seconds_for(nbytes) if self.client else 0
            self._changes_lbl.configure(text=tr('prpa_ed_changes').format(n), style='PRPAir.TLabel')
            self._send_btn.configure(text=f"{tr('prpa_ed_send')}  {tr('prpa_cost').format(fmt_duration(secs))}")
        else:
            self._changes_lbl.configure(text=tr('prpa_ed_no_changes'), style='PRPQuiet.TLabel')
            self._send_btn.configure(text=tr('prpa_ed_send'))
        state = 'normal' if n and not self._invalid else 'disabled'
        self._send_btn.configure(state=state)
        self._discard_btn.configure(state='normal' if n or self._invalid else 'disabled')

    def _discard(self):
        self._changes.clear()
        self._invalid.clear()
        self._errors.clear()
        self._mark_tree()
        self._update_footer()
        sel = self._tree.selection()
        if sel:
            self._show(sel[0])

    # ------------------------------------------------------------------
    # P1b: settings form (gui/prp/admin/port_mask.py)
    def remote_value(self, top):
        return self._values.get(top)

    def remote_path_value(self, path):
        return self._get_path_value(path)

    def pending_changes(self) -> dict:
        return dict(self._changes)

    def _open_mask(self):
        item = getattr(self, '_mask_item', None)
        area = getattr(self, '_mask_area', None)
        if item is None and area is None:
            return
        if self._mask is not None:
            try:
                self._mask.lift()
                return
            except tk.TclError:
                self._mask = None
        if item is not None:
            self._mask = PortMaskDialog(self, item, self.call, gui_lang())
            return
        self._open_section_mask(area)

    def _open_section_mask(self, area):
        missing = [key for key in sections_of(area) if key not in self._values]
        if missing:
            # the form reads several sections (Allgemein): load them, then open
            self._mask_wait = area
            self.win.set_status(tr('prpa_ed_loading'), 'quiet')
            for key in missing:
                self._request_item(key)
            return
        self._mask_wait = None
        self._mask = SectionMaskDialog(self, area, self.call, gui_lang())

    def take_mask_changes(self, paths: dict, shown=None) -> int:
        """ checked {path: value} of the form -> changes (a value back at the original drops the change) """
        for path, value in paths.items():
            original = self._get_path_value(path)
            if value == original or (isinstance(original, (list, tuple)) and isinstance(value, (list, tuple))
                                     and list(value) == list(original)):
                self._changes.pop(path, None)
            else:
                self._changes[path] = value
            self._invalid.discard(path)
            self._errors.pop(path, None)
        self._mask = None
        self._mark_tree()
        self._update_footer()
        sel = self._tree.selection()
        if shown and self._tree.exists(shown):
            self._show(shown)
        elif sel:
            self._show(sel[0])
        return len(paths)

    def review_rows(self):
        """ P1a: Vorher -> Nachher je Änderung (Tk-frei berechnet) """
        return fields.diff_rows(self._changes, self._get_path_value, gui_lang())

    def _send_changes(self):
        if self.mode != MODE_CONFIG:
            self._do_send()
            return
        if self._review is not None:
            try:
                self._review.lift()
                return
            except tk.TclError:
                self._review = None
        tops = sorted(list_tops(self._changes))
        if tops:
            self._check_lists(tops)
            return
        self._ask_send(self.review_rows(), self._guard_then_send)

    def _check_lists(self, tops):
        """ GUI>PRP-7: fetch list sections changed by index again; send only when every entry is the same """
        top, rest = tops[0], tops[1:]
        self.request(self._sub_get, {'op': 'get', 'key': top}, label=tr('prpa_job_cfg_get').format(top),
                     on_done=lambda job: self._on_list_check(job, top, rest))

    def _on_list_check(self, job, top, rest):
        if not job.ok:
            self.win.report_error(job)
            return
        try:
            fresh = decode_typed(job.result.get('value'))
            moved = moved_paths(top, self._values.get(top), fresh, self._changes)
        except Exception as ex:                       # B-0318: unchecked never goes out
            log_throttled(logger, logging.WARNING, 'prp_admin_list_check',
                          f"PRP-Admin: list check {top} failed ({type(ex).__name__}), not sent")
            moved = [p for p in self._changes if p.split('.')[0] == top]
        if moved:
            messagebox.showerror(tr('prpa_ed_send'), tr('prpa_ed_list_moved').format('\n'.join(moved)), parent=self)
            return
        if rest:
            self._check_lists(rest)
            return
        self._ask_send(self.review_rows(), self._guard_then_send)

    # ------------------------------------------------------------------
    # P3: access port protection (prp/prp_admin/port_guard.py)
    def _logged_in(self):
        try:
            return bool(self.prp is not None and self.prp.get_rem_state_by_key('login_ok'))
        except Exception:  # fail-closed: unknown login state = not logged in (no write offered)
            return False

    def _guard_tick(self, now):
        pend = PENDING_GUARDS.get(_base(self.call))
        if pend and pend['deadline'] < time.time():
            PENDING_GUARDS.pop(_base(self.call), None)
            pend = None
        if pend:
            mins, secs = divmod(max(0, int(pend['deadline'] - time.time())), 60)
            self._guard_lbl.configure(text=tr('prpa_guard_open').format(
                ', '.join(map(str, pend['ports'])), f'{mins}:{secs:02d}'))
            self._guard_btn.configure(state='normal' if self._logged_in() else 'disabled')
            if not self._guard_bar.winfo_manager():
                self._guard_bar.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(8, 0))
        elif self._guard_bar.winfo_manager():
            self._guard_bar.grid_remove()
        # once per connection after the login, while this tab is shown: open changes and the access port
        if self._guard_asked is not self.prp and self._logged_in() and self.winfo_ismapped():
            self._guard_asked = self.prp
            self._guard_query()

    def _guard_query(self, then=None):
        prp = self.prp

        def done(job):
            result = job.result if isinstance(job.result, dict) else {}
            if job.ok:
                access = result.get('access_ports')
                self._guard_access = (prp, set(access) if isinstance(access, list) else None)
                mine = result.get('pending') or []
                if mine:
                    p = mine[0]
                    PENDING_GUARDS[_base(self.call)] = {'id': p['id'], 'ports': p.get('ports', []),
                                                        'deadline': time.time() + p.get('remaining', 0)}
                else:
                    PENDING_GUARDS.pop(_base(self.call), None)
            elif then is not None:
                self._guard_access = (prp, None)     # older station / no answer: every port counts
            if then is not None:
                then()
        job = self.request(self._sub_set, {'op': 'pending'}, label=tr('prpa_guard_job_query'), on_done=done,
                           ask_cost=False)
        if job is None and then is not None:
            then()

    def _guard_then_send(self):
        level, pids = port_change_level(self._changes)
        if level == port_guard.LEVEL_FREE:
            self._do_send()
            return
        known = self._guard_access is not None and self._guard_access[0] is self.prp
        if not known:
            self._guard_query(then=self._guard_decide)
            return
        self._guard_decide()

    def _guard_decide(self):
        level, pids = port_change_level(self._changes)
        access = self._guard_access[1] if self._guard_access and self._guard_access[0] is self.prp else None
        if pids is not None and access is not None and not {int(p) for p in pids if str(p).isdigit()} & access:
            self._do_send()            # not the port this connection runs over
            return
        if pids is None or len(pids) != 1:
            messagebox.showwarning(tr('prpa_guard_title'), tr('prpa_guard_one_port'), parent=self)
            return
        self._ask_guard(level, next(iter(pids)))

    def _ask_guard(self, level, pid):
        """ 'Ändern mit Rückfall' (preselected; required at LEVEL_DANGER), 'Ohne Rückfall' (LEVEL_WARN), Abbrechen """
        win = tk.Toplevel(self)
        win.title(tr('prpa_guard_title'))
        win.transient(self.winfo_toplevel())
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill=tk.BOTH, expand=True)
        text = tr('prpa_guard_text_danger' if level >= port_guard.LEVEL_DANGER else 'prpa_guard_text_warn')
        ttk.Label(frame, text=text.format(pid), wraplength=440, justify='left').pack(anchor='w')
        row = ttk.Frame(frame)
        row.pack(anchor='w', pady=(10, 0))
        ttk.Label(row, text=tr('prpa_guard_minutes')).pack(side=tk.LEFT)
        minutes = tk.IntVar(win, value=port_guard.TIMEOUT_DEFAULT // 60)
        spin = ttk.Spinbox(row, from_=port_guard.TIMEOUT_MIN // 60, to=port_guard.TIMEOUT_MAX // 60, width=4,
                           textvariable=minutes)
        spin.pack(side=tk.LEFT, padx=(6, 0))
        btns = ttk.Frame(frame)
        btns.pack(anchor='e', pady=(14, 0))
        self._guard_dialog = win

        def close():
            self._guard_dialog = None
            try:
                win.destroy()
            except tk.TclError:  # dialog already closed by the window manager
                pass

        def with_guard():
            try:
                mins = int(minutes.get())
            except (tk.TclError, ValueError):
                mins = port_guard.TIMEOUT_DEFAULT // 60
            mins = min(max(mins, port_guard.TIMEOUT_MIN // 60), port_guard.TIMEOUT_MAX // 60)
            close()
            self._do_send(guard={'timeout': mins * 60, 'port': pid})

        def without():
            close()
            self._do_send()
        ttk.Button(btns, text=tr('prpa_cancel'), command=close).pack(side=tk.RIGHT)
        if level < port_guard.LEVEL_DANGER:
            ttk.Button(btns, text=tr('prpa_guard_without'), command=without).pack(side=tk.RIGHT, padx=(0, 8))
        ok = ttk.Button(btns, text=tr('prpa_guard_with'), command=with_guard)
        ok.pack(side=tk.RIGHT, padx=(0, 8))
        win.protocol('WM_DELETE_WINDOW', close)
        dialog_keys(win, spin, with_guard, close)    # R66: minutes first, Enter = with fallback, Esc = cancel

    def _guard_requests(self, guard):
        """ one SET 'port_cfgs.<id>' with the whole port and the guard, the other changes as usual """
        pid = str(guard['port'])
        prefix = f'port_cfgs.{pid}.'
        port_paths = [p for p in self._changes if p.startswith(prefix)]
        port = copy.deepcopy(self._get_path_value(f'port_cfgs.{pid}'))
        if not isinstance(port, dict) or not port_paths:
            return None
        for path in port_paths:
            nested_set(port, path[len(prefix):].split('.'), self._changes[path])
        key = f'port_cfgs.{pid}'
        reqs = [({'op': 'set', 'key': key, 'value': encode_deep(port), 'guard': {'timeout': guard['timeout']}},
                 tr('prpa_job_cfg_set').format(key), 'port_cfgs', port_paths)]
        for args, label, top, paths in self._set_requests():
            if paths[0] not in port_paths:
                reqs.append((args, label, top, paths))
        return reqs

    def _guard_confirm(self):
        pend = PENDING_GUARDS.get(_base(self.call))
        if not pend:
            return

        def done(job):
            if job.ok:
                PENDING_GUARDS.pop(_base(self.call), None)
                self.win.set_status(tr('prpa_guard_confirmed').format(', '.join(map(str, pend['ports']))), 'ready')
            else:
                self.win.report_error(job)
                self._guard_query()
        self.request(self._sub_set, {'op': 'confirm', 'id': pend['id']}, label=tr('prpa_guard_confirm'),
                     on_done=done, ask_cost=False)

    def _ask_send(self, rows, on_ok):
        """ Fenster "Änderungen prüfen": Liste, [Senden] [Abbrechen]. Gesendet wird erst nach dem Blick darauf. """
        pal = palette(self)
        win = tk.Toplevel(self)
        self._review = win
        win.title(tr('prpa_ed_review_title'))
        win.transient(self.winfo_toplevel())
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        ttk.Label(frame, text=tr('prpa_ed_review_hint').format(self.call or '?'), style='PRPTitle.TLabel').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        cols = ('before', 'after', 'effect')
        tree = ttk.Treeview(frame, columns=cols, show='tree headings', height=min(12, max(3, len(rows))))
        tree.heading('#0', text=tr('prpa_ed_col_field'), anchor='w')
        tree.heading('before', text=tr('prpa_ed_col_before'), anchor='w')
        tree.heading('after', text=tr('prpa_ed_col_after'), anchor='w')
        tree.heading('effect', text=tr('prpa_ed_col_effect'), anchor='w')
        tree.column('#0', width=280)
        tree.column('before', width=150)
        tree.column('after', width=150)
        tree.column('effect', width=120)
        tree.tag_configure(fields.FLAG_LOCKED, foreground=pal['danger'])
        tree.tag_configure(fields.FLAG_RESTART, foreground=pal['air'])
        for i, r in enumerate(rows):
            tree.insert('', 'end', iid=str(i), text=r['label'],
                        values=(r['before'], r['after'], tr(_FLAG_TEXT[r['flag']])), tags=(r['flag'],))
        tree.grid(row=1, column=0, sticky='nsew')
        rmenu.attach(tree, [rmenu.name_entry(tree, 'prpa_rm_copy_field')])
        sb = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        sb.grid(row=1, column=1, sticky='ns')
        tree.configure(yscrollcommand=sb.set)
        btns = ttk.Frame(frame)
        btns.grid(row=2, column=0, columnspan=2, sticky='e', pady=(10, 0))

        def close():
            self._review = None
            try:
                win.destroy()
            except tk.TclError:  # dialog already closed by the window manager
                pass

        def ok():
            close()
            on_ok()
        ttk.Button(btns, text=tr('prpa_cancel'), command=close).pack(side=tk.RIGHT)
        send = ttk.Button(btns, text=tr('prpa_ed_send'), command=ok)
        send.pack(side=tk.RIGHT, padx=(0, 8))
        win.protocol('WM_DELETE_WINDOW', close)
        dialog_keys(win, send, ok, close)            # R66: Enter = send (as the focused button), Esc = cancel

    def _do_send(self, guard=None):
        reqs = self._guard_requests(guard) if guard else self._set_requests()
        if reqs is None:
            self.win.set_status(tr('prpa_guard_one_port'), 'danger')
            return
        for args, label, top, paths in reqs:
            values = {p: self._changes[p] for p in paths}
            job = self.request(self._sub_set, args, label=label,
                               on_done=lambda job, t=top, v=values: self._on_set(job, t, v))
            if job is None or (job.is_final and not job.ok):
                # nicht gesendet (nicht angemeldet, abgebrochen, Sendefehler): Änderungen behalten
                continue
            for p in paths:
                self._changes.pop(p, None)
        self._mark_tree()
        self._update_footer()

    def _show_apply(self, job):
        """ P2: does the change work now or only after a restart over there? (older stations: no answer) """
        result = job.result if isinstance(job.result, dict) else {}
        key = {'live': 'prpa_set_live', 'new_connections': 'prpa_set_new_conn',
               'restart': 'prpa_set_restart', 'gui_restart': 'prpa_set_gui_restart'}.get(result.get('apply'))
        if key is None:
            return
        text = tr(key).format(job.args.get('key', job.label))
        if result.get('note') and result['apply'] != 'live':
            text = f"{text} ({result['note']})"
        self.win.set_status(text, 'ready' if result['apply'] == 'live' else 'air')

    def _on_set(self, job, top, values):
        if not job.ok:
            self.win.report_error(job)
            return
        self._show_apply(job)
        info = job.result.get('guard') if isinstance(job.result, dict) else None
        if isinstance(info, dict) and info.get('id'):
            # P3: confirm over a new connection before the time runs out
            ports = sorted({int(p.split('.')[1]) for p in values if p.split('.')[1].isdigit()})
            PENDING_GUARDS[_base(self.call)] = {'id': str(info['id']), 'ports': ports,
                                                'deadline': time.time() + int(info.get('timeout', 0))}
        else:
            info = None
        # Stand der Gegenstation lokal nachziehen (kein erneuter Abruf nötig)
        current = self._values.get(top)
        entry = self.client.cached(self._item_key(top))
        for path, value in values.items():
            parts = path.split('.')[1:]
            if isinstance(current, dict) and parts:
                nested_set(current, parts, value)
            elif not parts:
                self._values[top] = value
            if entry:
                field = 'value' if self.mode == MODE_CONFIG else 'user'
                raw = copy.deepcopy(entry['value'])
                if parts and isinstance(raw.get(field), dict):
                    nested_set(raw[field], parts, encode_for_save(value))
                elif not parts:
                    raw[field] = encode_for_save(value)
                self.client.update_cache(self._item_key(top), raw)
                entry = self.client.cached(self._item_key(top))
        if info:
            self.win.set_status(tr('prpa_guard_pending').format(
                ', '.join(map(str, PENDING_GUARDS[_base(self.call)]['ports'])), int(info.get('timeout', 0)) // 60),
                'air')
        else:
            self.win.set_status(tr('prpa_ed_saved').format(job.label), 'ready')
