"""
Security window: rules and settings.

Edits a copy of the security config; "Save" merges three-way (model.merge_cfg) against the
config of that moment in the core (security.cfg_set, R63 C) and applies it through SecurityAdmin.set_cfg
(validation there; nothing changes on errors). Protection list entries and whitelist nets
are edited in the same copy.
"""
import copy
import tkinter as tk
from tkinter import ttk

from core.security.config import parse_net, proxy_net_problem, proxy_net_wide
from cfg.constant import MAX_PORTS
from core.security.own_calls import GUARD_RANGES, SSID_MAPS, normalize_guard_cfg
from core.security.rules import MODES, KNOWN_SERVICES, RULE_DEFS
from gui.routing.common import SortableTree, Tooltip
from gui.security import row_menus as rmenu
from gui.security import model
from gui.security.model import tr
from gui.security.widgets import danger_frame, apply_tags
from gui.gui_classes.guiCL_wrap import set_wrap

GENERAL = (     # key, type, label key
    ('ban_base_min', int), ('ban_factor', float), ('ban_max_min', int), ('ban_forget_days', int),
    ('ban_permanent_after', int), ('retention_days', int), ('notice_keep_days', int),
)


HELP_MIN_WRAP = 240    # px: the rule help wraps at least here, else at the width the editor leaves it
SUB_TABS = ('rules', 'protect', 'system')     # sub tabs of the rules tab (B-0400: no scrolling main frame)



# gap audit r53: the time windows of the own call guard (core/security/own_calls.GUARD_RANGES) and their steps
OC_TIMES = (('startup_grace_s', 'sec_cfg_oc_startup'), ('echo_window_s', 'sec_cfg_oc_echo'),
            ('count_window_s', 'sec_cfg_oc_count'))
OC_STEP = {'startup_grace_s': 30, 'echo_window_s': 10, 'count_window_s': 60}


def parse_ports(text):
    """ '1, 3' -> [1, 3] (port numbers 0..MAX_PORTS-1, no doubles); None for anything else """
    out = []
    for item in str(text or '').replace(';', ',').replace(' ', ',').split(','):
        item = item.strip()
        if not item:
            continue
        if not item.isdigit() or int(item) >= MAX_PORTS:
            return None
        if int(item) not in out:
            out.append(int(item))
    return out

class RulesTab(ttk.Frame):
    def __init__(self, master, win):
        super().__init__(master, padding=8)
        # the main frame does not scroll (GUI rule B-0400): three sub tabs share one Save/Discard bar
        body = self
        self._win = win
        self.pending_select = ''
        self._base = None           # config as loaded
        self._edit = None           # edited copy
        self._cfg_gen = 0           # +1 after each save (R63): an older security.cfg answer is not loaded
        self._snap = {}
        top = ttk.Frame(body)
        top.pack(fill=tk.X)
        # wraplength 560 -> 760: one line less above the sub tabs (R42 fit, RU with ws fonts +10 %)
        self._state = ttk.Label(top, text=tr('sec_rules_intro'), wraplength=760, justify=tk.LEFT)
        self._state.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(top, text=tr('sec_btn_discard'), command=self._load).pack(side=tk.RIGHT)
        ttk.Button(top, text=tr('sec_btn_save'), command=self._save).pack(side=tk.RIGHT, padx=6)
        self._sub = ttk.Notebook(body)
        self._sub.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self._pages = {}
        for key in SUB_TABS:
            page = ttk.Frame(self._sub, padding=8)
            self._sub.add(page, text=tr(f'sec_rules_sub_{key}'))
            self._pages[key] = page
        # page 1: rule list | ban time in one column; the rule editor below both over the full width.
        # R42 fit (DEV-GUI-2): ban time in two columns beside list and editor was 36-109 px too wide (FR/RU/UA),
        # below them 54 px too high (themes classic/clam, +10 % fonts); beside the list alone it fits both ways.
        lists = ttk.Frame(self._pages['rules'])
        lists.pack(side=tk.TOP, fill=tk.X)
        left = ttk.Frame(lists)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, anchor='n')
        ban_col = ttk.Frame(lists)
        ban_col.pack(side=tk.LEFT, anchor='n', padx=(12, 0))
        # page 2: protection list | whitelist and proxies
        right = ttk.Frame(self._pages['protect'])
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 10))
        right2 = ttk.Frame(self._pages['protect'])
        right2.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # page 3: own calls, switch on/off
        system = self._pages['system']
        # ---- rules table + editor
        ttk.Label(left, text=tr('sec_rules')).pack(anchor='w')
        self._rules = SortableTree(left, [
            ('rule', tr('sec_col_rule'), 200), ('mode', tr('sec_col_mode'), 110),
            ('limit', tr('sec_col_limit'), 170),
        ], height=7, translate=False)      # 7 rows: as high as the ban time column beside it
        apply_tags(self._rules.tree, self)
        self._rules.pack(fill=tk.X)
        self._rules.tree.bind('<<TreeviewSelect>>', lambda _e: self._rule_selected())
        self._rules.row_menu([rmenu.events_of_service(win, self._rules, 'rule', of_iid=self._rule_service)])
        # R42 fit (ws fonts +10 %): editor and service row on the left, the help of the chosen rule beside them;
        # below the editor it took a line even when empty and grew by several lines with a rule chosen
        form_row = ttk.Frame(self._pages['rules'])
        form_row.pack(side=tk.TOP, fill=tk.X, pady=(8, 0))
        form = ttk.Frame(form_row)
        form.pack(side=tk.LEFT, anchor='n')
        ed = ttk.Frame(form)
        ed.pack(fill=tk.X)
        self._mode = tk.StringVar(self)
        self._rule_vars = {k: tk.StringVar(self) for k in ('count', 'window', 'pps', 'pps_window')}
        ttk.Label(ed, text=tr('sec_col_mode')).grid(row=0, column=0, sticky='w')
        mode_box = ttk.Frame(ed)
        mode_box.grid(row=0, column=1, columnspan=5, sticky='w')
        for mode in MODES:
            ttk.Radiobutton(mode_box, text=tr(f'sec_mode_{mode}'), value=mode, variable=self._mode).pack(
                side=tk.LEFT, padx=(0, 8))
        self._rule_entries = {}
        for idx, key in enumerate(('count', 'window', 'pps', 'pps_window')):
            lab = ttk.Label(ed, text=tr(f'sec_param_{key}'))
            ent = ttk.Entry(ed, textvariable=self._rule_vars[key], width=8, font='TkFixedFont')
            lab.grid(row=1 + idx // 2, column=(idx % 2) * 2, sticky='w', pady=2)
            ent.grid(row=1 + idx // 2, column=(idx % 2) * 2 + 1, sticky='w', padx=(4, 14), pady=2)
            self._rule_entries[key] = (lab, ent)
        ttk.Button(ed, text=tr('sec_btn_apply_rule'), command=self._apply_rule).grid(row=3, column=3, sticky='e')
        # own values of one service (A3)
        svc = ttk.Frame(form)
        svc.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(svc, text=tr('sec_rule_service')).pack(side=tk.LEFT)
        self._svc = tk.StringVar(self, value='web_sys')
        ttk.Combobox(svc, textvariable=self._svc, values=KNOWN_SERVICES, width=11).pack(side=tk.LEFT, padx=4)
        ttk.Button(svc, text=tr('sec_btn_rule_service_add'), command=self._service_add).pack(side=tk.LEFT)
        ttk.Button(svc, text=tr('sec_btn_rule_service_drop'), command=self._service_drop).pack(side=tk.LEFT, padx=4)
        Tooltip(svc, tr('sec_rule_service_hint'))
        # the help takes the room the editor leaves (a fixed 540 px was 55 px too wide in UA, theme classic)
        self._rule_help = ttk.Label(form_row, text='', wraplength=HELP_MIN_WRAP, justify=tk.LEFT)
        self._rule_help.pack(side=tk.LEFT, anchor='n', fill=tk.X, expand=True, padx=(16, 0))
        self._rule_help.bind('<Configure>', self._fit_help_wrap)
        # ---- ban time
        inc = ttk.LabelFrame(ban_col, text=tr('sec_bantime'), padding=6)
        inc.pack(fill=tk.X)
        self._general = {}
        for idx, (key, _typ) in enumerate(GENERAL):
            var = tk.StringVar(self)
            self._general[key] = var
            lab = ttk.Label(inc, text=tr(f'sec_cfg_{key}'))
            lab.grid(row=idx, column=0, sticky='w', pady=1)
            ttk.Entry(inc, textvariable=var, width=8, font='TkFixedFont').grid(
                row=idx, column=1, sticky='w', padx=(4, 0), pady=1)
            Tooltip(lab, tr(f'sec_help_{key}'))
        self._f2b = tk.BooleanVar(self)
        self._f2b_widget = ttk.Checkbutton(inc, text=tr('sec_cfg_f2b_log'), variable=self._f2b)
        self._f2b_widget.grid(row=len(GENERAL), column=0, columnspan=2, sticky='w', pady=(2, 0))
        # ---- protection list
        ttk.Label(right, text=tr('sec_protect')).pack(anchor='w')
        self._protect = SortableTree(right, [('net', tr('sec_col_net'), 170), ('kind', tr('sec_col_source'), 90),
                                             ('note', tr('sec_col_note'), 160)], height=10, translate=False)
        self._protect.row_menu([rmenu.events_of_ip(win, self._protect, 'net')])
        apply_tags(self._protect.tree, self)
        self._protect.pack(fill=tk.X)
        prow = ttk.Frame(right)
        prow.pack(fill=tk.X, pady=(4, 0))
        self._p_net, self._p_note = tk.StringVar(self), tk.StringVar(self)
        ttk.Entry(prow, textvariable=self._p_net, width=20, font='TkFixedFont').pack(side=tk.LEFT)
        ttk.Entry(prow, textvariable=self._p_note, width=16).pack(side=tk.LEFT, padx=4)
        ttk.Button(prow, text=tr('sec_btn_add'), command=self._protect_add).pack(side=tk.LEFT)
        ttk.Button(prow, text=tr('sec_btn_remove'), command=self._protect_remove).pack(side=tk.LEFT, padx=4)
        flags = ttk.Frame(right)
        flags.pack(fill=tk.X, pady=(4, 0))
        self._auto_protect, self._protect_private = tk.BooleanVar(self), tk.BooleanVar(self)
        ttk.Checkbutton(flags, text=tr('sec_cfg_auto_protect'), variable=self._auto_protect).pack(anchor='w')
        ttk.Checkbutton(flags, text=tr('sec_cfg_protect_private'), variable=self._protect_private).pack(anchor='w')
        # ---- whitelist
        wl = ttk.LabelFrame(right2, text=tr('sec_whitelist'), padding=6)
        wl.pack(fill=tk.X)
        self._wl_service = tk.StringVar(self, value=model.WHITELIST_SERVICES[0])
        self._wl_enabled = tk.BooleanVar(self)
        box = ttk.Combobox(wl, textvariable=self._wl_service, values=model.WHITELIST_SERVICES, state='readonly',
                           width=10)
        box.grid(row=0, column=0, sticky='w')
        box.bind('<<ComboboxSelected>>', lambda _e: self._wl_show())
        ttk.Checkbutton(wl, text=tr('sec_wl_enabled'), variable=self._wl_enabled,
                        command=self._wl_store).grid(row=0, column=1, sticky='w', padx=8)
        self._wl_text = tk.Text(wl, height=3, width=36, font='TkFixedFont')
        self._wl_text.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(4, 0))
        self._wl_text.bind('<FocusOut>', lambda _e: self._wl_store())
        ttk.Label(wl, text=tr('sec_wl_hint'), wraplength=360, justify=tk.LEFT).grid(row=2, column=0, columnspan=2,
                                                                                    sticky='w')
        # ---- trusted reverse proxies (A4): only for the web services
        px = ttk.LabelFrame(right2, text=tr('sec_proxies'), padding=6)
        px.pack(fill=tk.X, pady=(10, 0))
        self._px_service = tk.StringVar(self, value=model.PROXY_SERVICES[0])
        self._px_shown = self._px_service.get()
        pbox = ttk.Combobox(px, textvariable=self._px_service, values=model.PROXY_SERVICES, state='readonly', width=10)
        pbox.grid(row=0, column=0, sticky='w')
        pbox.bind('<<ComboboxSelected>>', lambda _e: self._px_switch())
        self._px_text = tk.Text(px, height=2, width=36, font='TkFixedFont')
        self._px_text.grid(row=1, column=0, sticky='ew', pady=(4, 0))
        self._px_text.bind('<FocusOut>', lambda _e: self._px_store())
        ttk.Label(px, text=tr('sec_proxies_hint'), wraplength=360, justify=tk.LEFT).grid(row=2, column=0, sticky='w')
        # ---- own calls used by foreign stations (O1: measuring only, log and counters)
        oc = ttk.LabelFrame(system, text=tr('sec_own_call'), padding=6)
        oc.pack(fill=tk.X)
        self._oc_measure = tk.BooleanVar(self)
        ttk.Checkbutton(oc, text=tr('sec_cfg_own_call_measure'), variable=self._oc_measure).pack(anchor='w')
        self._oc_warn = tk.BooleanVar(self)         # O2: notices in the Security Center (no popup, no ban)
        ttk.Checkbutton(oc, text=tr('sec_cfg_own_call_warn'), variable=self._oc_warn).pack(anchor='w')
        # N4 (gap audit R42 follow-up): SSID rewrite of the nodes and grace of own sessions, one row
        oc_row = ttk.Frame(oc)
        oc_row.pack(anchor='w', pady=(2, 0))
        ttk.Label(oc_row, text=tr('sec_cfg_own_call_ssid_map')).pack(side=tk.LEFT)
        self._oc_map = tk.StringVar(self)
        self._oc_map_box = ttk.Combobox(oc_row, textvariable=self._oc_map, values=self._oc_map_labels(),
                                        state='readonly', width=16)
        self._oc_map_box.pack(side=tk.LEFT, padx=(4, 12))
        ttk.Label(oc_row, text=tr('sec_cfg_own_call_grace')).pack(side=tk.LEFT)
        self._oc_grace = tk.StringVar(self)
        self._oc_grace_box = ttk.Spinbox(oc_row, textvariable=self._oc_grace, from_=0,
                                         to=GUARD_RANGES['own_session_grace_s'][1], increment=60, width=6)
        self._oc_grace_box.pack(side=tk.LEFT, padx=(4, 0))
        # gap audit r53 (KOORDINATION>GUI-2-66 point 3): the windows of the guard, foreign SSIDs, shared ports
        oc_row2 = ttk.Frame(oc)
        oc_row2.pack(anchor='w', pady=(2, 0))
        self._oc_times = {}
        for n, (key, label) in enumerate(OC_TIMES):
            low, high = GUARD_RANGES[key]
            lab = ttk.Label(oc_row2, text=tr(label))
            lab.pack(side=tk.LEFT, padx=(12 if n else 0, 0))
            var = tk.StringVar(self)
            box = ttk.Spinbox(oc_row2, textvariable=var, from_=low, to=high, increment=OC_STEP[key], width=6)
            box.pack(side=tk.LEFT, padx=(4, 0))
            for widget in (lab, box):
                Tooltip(widget, tr(label + '_tip').format(low, high))
            self._oc_times[key] = var
        oc_row3 = ttk.Frame(oc)
        oc_row3.pack(anchor='w', pady=(2, 0))
        self._oc_foreign = tk.BooleanVar(self)
        box = ttk.Checkbutton(oc_row3, text=tr('sec_cfg_oc_foreign_ssid'), variable=self._oc_foreign)
        box.pack(side=tk.LEFT)
        Tooltip(box, tr('sec_cfg_oc_foreign_ssid_tip'))
        lab = ttk.Label(oc_row3, text=tr('sec_cfg_oc_shared'))
        lab.pack(side=tk.LEFT, padx=(12, 0))
        self._oc_shared = tk.StringVar(self)
        entry = ttk.Entry(oc_row3, textvariable=self._oc_shared, width=12)
        entry.pack(side=tk.LEFT, padx=(4, 0))
        for widget in (lab, entry):
            Tooltip(widget, tr('sec_cfg_oc_shared_tip').format(MAX_PORTS - 1))
        ttk.Label(oc, text=tr('sec_own_call_hint'), wraplength=560, justify=tk.LEFT).pack(anchor='w')
        # ---- dangerous
        danger = danger_frame(system, tr('sec_danger'))
        danger.pack(fill=tk.X, pady=(10, 0))
        self._enabled, self._tx_block = tk.BooleanVar(self), tk.BooleanVar(self)
        ttk.Checkbutton(danger, text=tr('sec_cfg_enabled'), variable=self._enabled).pack(anchor='w')
        ttk.Checkbutton(danger, text=tr('sec_cfg_tx_block'), variable=self._tx_block).pack(anchor='w')
        self._loaded = False

    @staticmethod
    def _oc_map_labels() -> list:
        """ shown labels in the order of own_calls.SSID_MAPS ('both', '15-n', 'n+1', 'off') """
        return [tr('sec_oc_map_both'), '15−n', 'n+1', tr('sec_oc_map_off')]

    def _fit_help_wrap(self, event):
        width = max(HELP_MIN_WRAP, event.width - 4)
        try:
            now = int(float(str(self._rule_help.cget('wraplength'))))
        except (ValueError, tk.TclError):
            now = 0
        if abs(now - width) > 2:
            set_wrap(self._rule_help, width, event.width)       # GUI-2-200: never swings

    def show_sub(self, key: str):
        """ select a sub tab: 'rules', 'protect' or 'system' (own calls, protection on/off) """
        page = self._pages.get(key)
        if page is not None:
            self._sub.select(page)

    def select_item(self, key: str) -> bool:
        """ window.show('rules', select=rule_id) (PRIO 67: rule of an event); False while not shown yet """
        if not self._rules.tree.exists(key):
            return False
        self.show_sub('rules')
        self._rules.tree.selection_set(key)
        self._rules.tree.see(key)
        return True

    def prefill(self, section: str = '', service: str = '', **_kw):
        """ window.show('rules', section='system'); service: the whitelist of this TCP service chosen (N202: the
            Remote GUI page opens the one of 'gui') """
        if section:
            self.show_sub(section)
        if service in model.WHITELIST_SERVICES:
            self._wl_service.set(service)
            if self._edit is not None:
                self._wl_show()

    # ---- load / show
    def update_snapshot(self, snap: dict):
        self._snap = snap
        if not self._loaded:
            self._load()
        elif self._edit is not None:
            self._show_protect_edit()

    def _load(self):
        """ R63: the config comes from the core (query security.cfg), the form fills when it is there """
        gen = self._cfg_gen
        self._win.query_then('security.cfg', once=True, on_done=lambda result, error: self._got_cfg(result, error, gen))

    def _got_cfg(self, result, error, gen=None):
        if error is not None or self._loaded or (gen is not None and gen != self._cfg_gen):
            return                      # an answer asked before the last save: the next one comes
        cfg = (result or {}).get('cfg')
        if not isinstance(cfg, dict):
            self._state.configure(text=tr('sec_state_down'))
            return
        self._base = cfg
        self._edit = copy.deepcopy(self._base)
        self._loaded = True
        cfg = self._edit
        for key, _typ in GENERAL:
            self._general[key].set(str(cfg.get(key, '')))
        for var, key in ((self._f2b, 'f2b_log'), (self._auto_protect, 'auto_protect'),
                         (self._protect_private, 'protect_private'), (self._enabled, 'enabled'),
                         (self._tx_block, 'tx_block')):
            var.set(bool(cfg.get(key)))
        self._oc_measure.set(bool((cfg.get('own_call_guard') or {}).get('measure')))
        self._oc_warn.set(bool((cfg.get('own_call_guard') or {}).get('warn')))
        guard = normalize_guard_cfg(cfg.get('own_call_guard'))
        self._oc_map.set(self._oc_map_labels()[SSID_MAPS.index(guard['ssid_map'])])
        self._oc_grace.set(str(guard['own_session_grace_s']))
        for key, var in self._oc_times.items():
            var.set(str(guard[key]))
        self._oc_foreign.set(bool(guard['foreign_ssid']))
        self._oc_shared.set(', '.join(str(p) for p in guard['shared_ports']))
        self._show_rules()
        self._show_protect()
        self._wl_show()
        self._px_show()
        self._state.configure(text=tr('sec_rules_intro'))

    def _show_rules(self, select: str = ''):
        rows = model.rule_rows(self._edit)
        self._rules.set_rows(rows)
        if not self._rules._sort[0]:            # new service rows below their rule, not at the end
            for idx, (iid, _values, _tags) in enumerate(rows):
                self._rules.tree.move(iid, '', idx)
        if select and self._rules.tree.exists(select):
            self._rules.tree.selection_set(select)
            self._rules.tree.see(select)

    @staticmethod
    def _rule_service(iid: str) -> str:
        """ PRIO 67: the service of a rule row ('rule@service'); a rule of one service: that one """
        rule_id, _sep, service = str(iid).partition('@')
        if service:
            return service
        services = RULE_DEFS.get(rule_id, {}).get('services') or ()
        return services[0] if len(services) == 1 else ''

    def _selected_rule(self):
        """ (rule_id, service) of the selected row; service '' for the rule itself. """
        iid = self._rules.selected() or ''
        rule_id, _sep, service = iid.partition('@')
        return rule_id, service

    def _show_protect(self):
        if self._edit is not None:
            self._protect.set_rows(model.protect_rows(self._snap, self._edit))

    def _rule_selected(self):
        rule_id, service = self._selected_rule()
        if not rule_id or self._edit is None:
            return
        ent = model.rule_values(self._edit, rule_id, service)
        self._mode.set(ent.get('mode', 'off'))
        params = model.rule_params(rule_id)
        for key, var in self._rule_vars.items():
            var.set(str(ent.get(key, '')) if key in params else '')
            lab, entry = self._rule_entries[key]
            entry.configure(state=tk.NORMAL if key in params else tk.DISABLED)
        if service:
            self._svc.set(service)
        self._rule_help.configure(text=tr(f'sec_rule_help_{rule_id}'))

    def _apply_rule(self):
        rule_id, service = self._selected_rule()
        if not rule_id:
            self._win.set_status(tr('sec_select_rule'), 'knock')
            return
        try:
            values = {key: int(self._rule_vars[key].get()) for key in model.rule_params(rule_id)}
        except ValueError:
            self._win.set_status(tr('sec_err_number'), 'login')
            return
        values['mode'] = self._mode.get()
        ent = self._edit['rules'][rule_id]
        if service:
            model.set_rule_service_values(ent, service, values)
        else:
            ent.update(values)
        self._show_rules(select=f'{rule_id}@{service}' if service else rule_id)
        self._win.set_status(tr('sec_rule_changed'), 'garbage')

    def _service_add(self):
        rule_id, _service = self._selected_rule()
        service = self._svc.get().strip().lower()
        if not rule_id or not service:
            self._win.set_status(tr('sec_select_rule'), 'knock')
            return
        per = self._edit['rules'][rule_id].setdefault('per_service', {})
        if service in per:
            self._win.set_status(tr('sec_rule_service_exists'), 'knock')
        else:
            per[service] = {}
            self._win.set_status(tr('sec_rule_changed'), 'garbage')
        self._show_rules(select=f'{rule_id}@{service}')
        self._rule_selected()

    def _service_drop(self):
        rule_id, service = self._selected_rule()
        if not service:
            self._win.set_status(tr('sec_rule_service_none'), 'knock')
            return
        self._edit['rules'][rule_id].get('per_service', {}).pop(service, None)
        self._show_rules(select=rule_id)
        self._win.set_status(tr('sec_rule_changed'), 'garbage')

    # ---- protection list / whitelist (edit copy)
    def _protect_locked(self) -> bool:
        """ TESTWACHE-145: the manual protection list came in another form (masked '***'): hint, no change """
        if model.net_list(self._edit.get('protect')) is not None:
            return False
        self._win.set_status(tr('sec_masked_group').format('protect'), 'login')
        return True

    def _protect_add(self):
        if self._protect_locked():
            return
        net = model.net_or_token(self._p_net.get())
        if net is None:
            self._net_error(self._p_net.get())
            return
        lst = [e for e in self._edit['protect'] if e['net'] != str(net)]
        lst.append({'net': str(net), 'note': self._p_note.get().strip()})
        self._edit['protect'] = lst
        self._p_net.set('')
        self._p_note.set('')
        self._win.set_status(tr('sec_rule_changed'), 'garbage')
        self._show_protect_edit()

    def _protect_remove(self):
        if self._protect_locked():
            return
        net = self._protect.selected()
        new = [e for e in self._edit['protect'] if model.norm_net(e['net']) != net]
        if len(new) == len(self._edit['protect']):
            self._win.set_status(tr('sec_protect_auto_hint'), 'knock')
            return
        self._edit['protect'] = new
        self._win.set_status(tr('sec_rule_changed'), 'garbage')
        self._show_protect_edit()

    def _show_protect_edit(self):
        """ Snapshot shows only applied entries: add the edited manual ones until saved. """
        snap = dict(self._snap)
        base = {model.norm_net(p['net']) for p in model.net_list(self._base.get('protect')) or []}
        auto = [e for e in model.net_list(snap.get('protect', [])) or [] if model.norm_net(e['net']) not in base]
        snap['protect'] = list(model.net_list(self._edit.get('protect')) or []) + auto
        self._protect.set_rows(model.protect_rows(snap, self._edit))

    def _wl_show(self):
        svc = self._wl_service.get()
        groups = self._edit.get('whitelist')
        group = model.net_group(groups.get(svc) if isinstance(groups, dict) else '***')
        self._show_nets(self._wl_text, svc, None if group is None else group[1])
        self._wl_enabled.set(bool(group and group[0]))

    def _show_nets(self, text, name, nets):
        """ a net list into its text field; TESTWACHE-145: None (another form, '***' from the core) - empty, read
            only, the hint in the status line (before: AttributeError in _wl_show) """
        try:
            text.configure(state='normal')
        except (tk.TclError, AttributeError):
            pass
        text.delete('1.0', tk.END)
        if nets is None:
            self._win.set_status(tr('sec_masked_group').format(name), 'login')
            try:
                text.configure(state='disabled')
            except (tk.TclError, AttributeError):
                pass
            return
        text.insert('1.0', '\n'.join(n['net'] + (f"  {n['note']}" if n.get('note') else '') for n in nets))

    def _wl_store(self):
        groups = self._edit.get('whitelist')
        svc = self._wl_service.get()
        if not isinstance(groups, dict) or model.net_group(groups.get(svc)) is None:
            return True                 # TESTWACHE-145: shown as hidden - Save leaves it as it came
        nets = []
        for line in self._wl_text.get('1.0', tk.END).splitlines():
            parts = line.strip().split(None, 1)
            if not parts:
                continue
            net = model.net_or_token(parts[0])
            if net is None:
                self._net_error(parts[0])
                return False
            nets.append({'net': net, 'note': parts[1] if len(parts) > 1 else ''})
        svc = self._wl_service.get()
        old = self._edit['whitelist'].get(svc)
        new = {'enabled': bool(self._wl_enabled.get()), 'nets': nets}
        if old is None and not new['enabled'] and not nets:
            return True
        if old != new:
            self._edit['whitelist'][svc] = new
        return True

    def _px_show(self):
        self._px_shown = self._px_service.get()
        proxies = self._edit.setdefault('trusted_proxies', {})
        self._show_nets(self._px_text, self._px_shown,
                        model.net_list(proxies.get(self._px_shown, [])) if isinstance(proxies, dict) else None)

    def _px_switch(self):
        new = self._px_service.get()
        self._px_service.set(self._px_shown)            # store the text under the service it was shown for
        if self._px_store():
            self._px_service.set(new)
            self._px_show()

    def _px_store(self) -> bool:
        """ Text -> edit copy. Networks wider than a proxy can be are refused (review R18 S2). """
        proxies = self._edit.get('trusted_proxies', {})
        if not isinstance(proxies, dict) or model.net_list(proxies.get(self._px_shown, [])) is None:
            return True                 # TESTWACHE-145: shown as hidden - Save leaves it as it came
        nets, wide = [], []
        for line in self._px_text.get('1.0', tk.END).splitlines():
            parts = line.strip().split(None, 1)
            if not parts:
                continue
            if model.is_token(parts[0]):        # R80: a masked proxy net as read - unchanged, the core resolves it
                nets.append({'net': parts[0], 'note': parts[1] if len(parts) > 1 else ''})
                continue
            if '***' in parts[0]:
                self._net_error(parts[0])
                return False
            problem = proxy_net_problem(parts[0])
            if problem:
                self._win.set_status(tr('sec_err_proxy_net').format(parts[0]), 'login')
                return False
            net = str(parse_net(parts[0]))
            if proxy_net_wide(net):
                wide.append(net)
            nets.append({'net': net, 'note': parts[1] if len(parts) > 1 else ''})
        proxies = self._edit.setdefault('trusted_proxies', {})
        if nets != proxies.get(self._px_shown, []):
            if nets:
                proxies[self._px_shown] = nets
            else:
                proxies.pop(self._px_shown, None)
            self._win.set_status(tr('sec_proxy_wide').format(', '.join(wide)) if wide else tr('sec_rule_changed'),
                                 'knock' if wide else 'garbage')
        return True

    def _net_error(self, text):
        """ a bad entry of a net list: an edited token or a bare '***' gets its own text (R80) """
        key = 'sec_err_masked' if '***' in str(text) else 'sec_err_net'
        self._win.set_status(tr(key).format(text), 'login')

    # ---- save
    def _collect(self) -> bool:
        try:
            for key, typ in GENERAL:
                self._edit[key] = typ(self._general[key].get().strip().replace(',', '.'))
        except ValueError:
            self._win.set_status(tr('sec_err_number'), 'login')
            return False
        for var, key in ((self._f2b, 'f2b_log'), (self._auto_protect, 'auto_protect'),
                         (self._protect_private, 'protect_private'), (self._enabled, 'enabled'),
                         (self._tx_block, 'tx_block')):
            self._edit[key] = bool(var.get())
        low, high = GUARD_RANGES['own_session_grace_s']
        try:
            grace = int(self._oc_grace.get().strip())
        except ValueError:
            grace = None
        if grace is None or not low <= grace <= high:
            self._win.set_status(tr('sec_err_oc_grace').format(high), 'login')
            return False
        times = {}
        for key, label in OC_TIMES:
            value, (low, high) = self._oc_times[key].get().strip(), GUARD_RANGES[key]
            if not value.isdigit() or not low <= int(value) <= high:
                self._win.set_status(tr('sec_err_oc_range').format(tr(label).rstrip(': '), low, high), 'login')
                return False
            times[key] = int(value)
        shared = parse_ports(self._oc_shared.get())
        if shared is None:
            self._win.set_status(tr('sec_err_oc_ports').format(MAX_PORTS - 1), 'login')
            return False
        labels = self._oc_map_labels()
        guard = dict(self._edit.get('own_call_guard') or {})
        guard.update(times)
        guard['foreign_ssid'] = bool(self._oc_foreign.get())
        guard['shared_ports'] = shared
        guard['measure'] = bool(self._oc_measure.get())
        guard['warn'] = bool(self._oc_warn.get())
        if self._oc_map.get() in labels:
            guard['ssid_map'] = SSID_MAPS[labels.index(self._oc_map.get())]
        guard['own_session_grace_s'] = grace
        self._edit['own_call_guard'] = guard
        return self._wl_store() and self._px_store()

    def _save(self):
        if self._edit is None or not self._collect():
            return
        base, edit = copy.deepcopy(self._base), copy.deepcopy(self._edit)

        def done(result, error):
            if error is not None:
                return
            errors, overwritten = list(result.get('errors') or []), list(result.get('overwritten') or [])
            if errors:
                self._win.set_status(tr('sec_err_cfg').format('; '.join(f'{p}: {m}' for p, m in errors)), 'login')
                return
            self._loaded = False            # reload on the next snapshot
            self._cfg_gen += 1              # R63: from an answer asked after the save
            text = tr('sec_done_save')
            if overwritten:
                text += ' ' + tr('sec_overwritten').format(', '.join(overwritten))
            self._win.set_status(text, 'ok')

        self._win.do('security.cfg_set', base=base, edit=edit, on_done=done)     # merged in the core (R63 C)
