"""Tab 'Route check' (Network, Phase 7; BERICHT_PHASE7.md 3-5, 7.3, 11): switches and limits
of the route check, its budget, the suspect / dead ways with their history, manual locks,
probably failed segments and hints (only learned destinations, unstable routes).

Default: only watching and showing. A dead way is shown as 'dead, ignored' as long as the
effect is off; with the effect on it is 'blocked until HH:MM' (2x, 4x ... with backoff), then
'probation xN until HH:MM' while a released way counts worse; a suspect with a planned
verification shows its time. Flap damping of wobbly links (NETROM-110, off by default): frame next to the budget,
snapshot part check['flap']. Texts and tags: gui/routing/check_model.py. Every action runs in the AdminRunner
thread (config save) or as an NRR request (one frame, counted against the byte budget)."""
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import gui_cfg_merge
from core.routing.config import CHECK_LIMITS, FLAP_DAMP_LIMITS
from fnc.str_fnc import get_strTab
from gui.routing.common import SortableTree, param_tip, fmt_age, fmt_clock, fmt_bytes
from gui.routing.param_tips import check_key
from gui.gui_classes.row_menu_model import call_from_shown
from gui.gui_classes.guiCL_info import info_icon
from gui.routing.check_model import FILTERS, FILTER_DEFAULT, FILTER_CFG_KEY, norm_filter, pair_shown, lock_line
from gui.routing.check_model import SWITCHES, LIMITS, LOCK_SWITCHES, LOCK_LIMITS, state_text, state_tag, recheck_text, \
    until_of, verify_due, fmt_until, collect_limits
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

# R49 (KOORDINATION, old finding of DEV-NetRom): the top band (switches | limits | lock) was up to 1690 px wide
# (RU, +10 %) for 1268 px at 1280x720. Long texts wrap now instead of widening the band: no inner tabs.
WRAP_SWITCH = 250           # checkbuttons of both frames (style option of the label element)
WRAP_LIMIT = 175            # labels of the limits (two columns)
WRAP_LOCK = 205             # labels of the lock values (their range shows the spinbox, no column of its own)
WRAP_FLAP_STATE = 520       # state line of the flap damping (was 330: lines more at +10 %)
SWITCH_STYLE = 'RtCheckWrap.TCheckbutton'
APPLY_STYLE = 'RtCheckApply.TButton'     # less padding: the classic theme made the apply rows ~20 px higher

PAIR_COLUMNS = [('dest', 'rt_col_dest', 90), ('nbr', 'rt_col_link', 90), ('state', 'rt_col_state', 200),
                ('until', 'rt_col_until', 90, tk.CENTER),
                ('fails', 'rt_col_fails', 60, tk.CENTER), ('since', 'rt_col_since', 80, tk.CENTER),
                ('check', 'rt_col_last_check', 90, tk.CENTER), ('last', 'rt_col_last_event', 330)]


FILTER_BOX_CHARS = 13     # NETROM-119: the filter box never pushes the buttons out (ru/uk at 1280 +10 %)


def set_enabled(widgets, on: bool):
    """ user find R83: the settings greyed while the core's values are unknown """
    for widget in widgets:
        try:
            widget.state(['!disabled'] if on else ['disabled'])
        except tk.TclError:             # a widget already gone with the window
            pass


def changed_only(values: dict, stored: dict) -> dict:
    """ user find R83: an apply writes only the fields that differ from the core's stored values """
    out = {}
    for key, value in values.items():
        old = stored.get(key)
        if isinstance(value, bool) or isinstance(old, bool):
            same = bool(value) == bool(old) and key in stored
        else:
            same = key in stored and str(old) == str(value)
        if not same:
            out[key] = value
    return out


class CheckTab(ttk.Frame):
    parts = ('check', 'peers')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        s = self._getTabStr
        self._win = window
        self._snap = {}
        self._cfg_seen = None
        # user find R83 (remote GUI): what the settings write - greyed while the core's stored values are unknown
        # (the part 'check' cut from a net answer, parts_cut), never filled with the factory values
        self._cfg_controls, self._flap_controls = [], []
        self._known = self._flap_known = self._cut = self._said_unknown = False
        # ---- top band: switches | limits (two columns) | lock; long texts wrap (R49)
        ttk.Style(self).configure(SWITCH_STYLE, wraplength=WRAP_SWITCH)
        ttk.Style(self).configure(APPLY_STYLE, padding=(6, 0))
        top = ttk.Frame(self)
        top.pack(fill=tk.X, padx=4, pady=(4, 0))
        sw = ttk.LabelFrame(top, text=s('rt_check_switches'), padding=4)
        sw.pack(side=tk.LEFT, fill=tk.Y)
        self._sw = {}
        for key in SWITCHES:
            var = tk.BooleanVar(self)
            button = ttk.Checkbutton(sw, text=s(f'rt_check_sw_{key}'), variable=var, style=SWITCH_STYLE,
                                     command=lambda k=key: self._switch(k))
            button.pack(anchor='w')
            self._cfg_controls.append(button)
            param_tip(check_key(key), button)
            self._sw[key] = var
        lim = ttk.LabelFrame(top, text=s('rt_check_limits'), padding=4)
        lim.pack(side=tk.LEFT, fill=tk.Y, padx=6)
        self._lim = {}
        half = (len(LIMITS) + 1) // 2
        for index, key in enumerate(LIMITS):
            _default, low, high = CHECK_LIMITS[key]
            row, col = index % half, (index // half) * 2
            label = ttk.Label(lim, text=s(f'rt_check_lim_{key}'), wraplength=WRAP_LIMIT, justify=tk.LEFT)
            label.grid(row=row, column=col, sticky='w', padx=(12 if col else 0, 0))
            var = tk.StringVar(self)
            box = ttk.Spinbox(lim, from_=low, to=high, textvariable=var, width=7)
            box.grid(row=row, column=col + 1, sticky='e', padx=(6, 0), pady=1)
            self._cfg_controls.append(box)
            param_tip(check_key(key), label, box)
            self._lim[key] = var
        # effective recheck gap from the core snapshot (empty with an older core)
        self._recheck_eff = ttk.Label(lim, text='', wraplength=2 * WRAP_LIMIT, justify=tk.LEFT)
        self._recheck_eff.grid(row=half, column=0, columnspan=3, sticky='w', pady=(4, 0))
        apply = ttk.Button(lim, text=s('rt_btn_apply'), style=APPLY_STYLE, command=self._apply)
        apply.grid(row=half, column=3, sticky='e', pady=(4, 0))
        self._cfg_controls.append(apply)
        self._build_lock(top)
        # ---- below: ways, history / hints
        pane = ttk.PanedWindow(self, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        right = ttk.Frame(pane)
        bar = ttk.Frame(right)
        bar.pack(fill=tk.X)
        self._ways_label = ttk.Label(bar, text=s('rt_check_ways'))
        self._ways_label.pack(side=tk.LEFT)
        # NETROM-119: filter all / without ok / locked only, kept over restarts (gui_main_parm)
        self._filter = norm_filter(POPT_CFG.get_guiPARM_main_param_by_key(FILTER_CFG_KEY))
        self._filter_names = [s(f'rt_check_filter_{key}') for key in FILTERS]
        self._filter_box = ttk.Combobox(bar, state='readonly', values=self._filter_names,
                                        width=min(FILTER_BOX_CHARS, max(len(n) for n in self._filter_names) + 1))
        self._filter_box.current(FILTERS.index(self._filter))
        self._filter_box.bind('<<ComboboxSelected>>', lambda _e: self._filter_changed())
        self._filter_box.pack(side=tk.LEFT, padx=(8, 0))
        self._btn_unblock = ttk.Button(bar, text=s('rt_btn_unblock'), command=lambda: self._block(False))
        self._btn_unblock.pack(side=tk.RIGHT, padx=2)
        self._btn_block = ttk.Button(bar, text=s('rt_btn_block'), command=lambda: self._block(True))
        self._btn_block.pack(side=tk.RIGHT, padx=2)
        self._btn_check = ttk.Button(bar, text=s('rt_btn_check_via'), command=self._check)
        self._btn_check.pack(side=tk.RIGHT, padx=2)
        self.pairs = SortableTree(right, PAIR_COLUMNS, height=5)
        self.pairs.row_menu([('copy', 'rt_copy_dest', 'dest', call_from_shown),
                             ('copy', 'rt_copy_link', 'nbr', call_from_shown), ('copy_rows', 'rm_copy_rows')])
        self.pairs.pack(fill=tk.BOTH, expand=True, pady=(2, 0))
        self.pairs.tree.bind('<<TreeviewSelect>>', lambda _e: self._selected_changed())
        bottom = ttk.Frame(pane)
        bud = ttk.LabelFrame(bottom, text=s('rt_check_budget'), padding=4)
        bud.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 0))
        self._budget = ttk.Label(bud, text='', justify=tk.LEFT)
        self._budget.pack(anchor='nw')
        self._build_flap(bottom)
        # NETROM-119: the frame title switches history / lock log (no extra height, no sub tab)
        self._view = tk.StringVar(self, value='history')
        head = ttk.Frame(bottom)
        for value, key in (('history', 'rt_check_view_history'), ('locks', 'rt_check_view_locks')):
            ttk.Radiobutton(head, text=s(key), value=value, variable=self._view,
                            command=lambda: self._show_detail(self._selected())).pack(side=tk.LEFT, padx=(0, 6))
        detail = ttk.LabelFrame(bottom, labelwidget=head, padding=4)
        detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._detail = tk.Text(detail, height=4, wrap=tk.WORD, font='TkFixedFont', borderwidth=0,
                               highlightthickness=0)
        self._detail.pack(fill=tk.BOTH, expand=True)
        self._detail.configure(state=tk.DISABLED)
        try:
            self._detail.configure(background=ttk.Style(self).lookup('TFrame', 'background') or None)
        except tk.TclError:
            pass
        pane.add(right, weight=3)
        pane.add(bottom, weight=1)
        # R49: the lower part (budget, flap damping, detail) keeps the height it asks for, the list of ways above
        # shrinks (at 1280x720 the pane cut the flap frame by up to 40 px); the user may still drag the sash
        self._pane, self._ways_part, self._bottom = pane, right, bottom
        pane.bind('<Configure>', lambda _e: self._keep_bottom(), add='+')
        self._selected_changed()

    MIN_WAYS = 70           # px the list of ways keeps at least (bar, heading, a row; UA +10 % at 1280x720)

    def _keep_bottom(self):
        try:
            height = self._pane.winfo_height()
            need = self._bottom.winfo_reqheight()
            have = self._bottom.winfo_height()
            if height > 1 and have < need:
                sash = max(0, height - self._ways_part.winfo_height() - have)       # the sash itself (theme)
                self._pane.sashpos(0, max(self.MIN_WAYS, height - need - sash))
        except tk.TclError:             # pane gone or not mapped yet
            pass

    def _build_lock(self, top):
        """Lock and probation: verification, backoff, probation factor / step, longest lock
        (they act only with the effect switch; without an alternative way no probation)."""
        s = self._getTabStr
        lock = ttk.LabelFrame(top, text=s('rt_check_lock'), padding=4)
        lock.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6))
        for row, key in enumerate(LOCK_SWITCHES):
            var = tk.BooleanVar(self)
            button = ttk.Checkbutton(lock, text=s(f'rt_check_sw_{key}'), variable=var, style=SWITCH_STYLE,
                                     command=lambda k=key: self._switch(k))
            button.grid(row=row, column=0, columnspan=2, sticky='w')
            self._cfg_controls.append(button)
            param_tip(check_key(key), button)
            self._sw[key] = var
        for index, key in enumerate(LOCK_LIMITS):
            _default, low, high = CHECK_LIMITS[key]
            row = len(LOCK_SWITCHES) + index
            label = ttk.Label(lock, text=s(f'rt_check_lim_{key}'), wraplength=WRAP_LOCK, justify=tk.LEFT)
            label.grid(row=row, column=0, sticky='w')
            var = tk.StringVar(self)
            box = ttk.Spinbox(lock, from_=low, to=high, textvariable=var, width=7)
            box.grid(row=row, column=1, sticky='e', padx=(6, 0), pady=1)
            self._cfg_controls.append(box)
            param_tip(check_key(key), label, box)
            self._lim[key] = var
        row = len(LOCK_SWITCHES) + len(LOCK_LIMITS)
        # the hint as ⓘ with tooltip (R49): as a text it made the band ~100 px higher than 1280x720 allows
        self._lock_hint = info_icon(lock, s('rt_check_lock_hint'))
        self._lock_hint.grid(row=row, column=0, columnspan=2, sticky='w', pady=(4, 0))
        apply = ttk.Button(lock, text=s('rt_btn_apply'), style=APPLY_STYLE, command=self._apply)
        apply.grid(row=row, column=1, sticky='se', pady=(4, 0))
        self._cfg_controls.append(apply)

    FLAP_KEYS = ('flaps', 'window', 'step', 'factor', 'factor_max')

    def _build_flap(self, bottom):
        """NETROM-110: flap damping (switch, five values in two rows, state line); next to the budget"""
        s = self._getTabStr
        frame = ttk.LabelFrame(bottom, text=s('rt_flap_title'), padding=4)
        frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 0))
        self._flap_on = tk.BooleanVar(self)
        button = ttk.Checkbutton(frame, text=s('rt_flap_sw_on'), variable=self._flap_on, command=self._flap_switch)
        button.grid(row=0, column=0, columnspan=6, sticky='w')
        self._flap_controls.append(button)
        param_tip('flap_damp.on', button)
        self._flap_lim = {}
        for index, key in enumerate(self.FLAP_KEYS):
            _default, low, high = FLAP_DAMP_LIMITS[key]
            row, col = 1 + index // 3, (index % 3) * 2
            label = ttk.Label(frame, text=s(f'rt_flap_lim_{key}'))
            label.grid(row=row, column=col, sticky='w', padx=(8 if col else 0, 0))
            var = tk.StringVar(self)
            box = ttk.Spinbox(frame, from_=low, to=high, textvariable=var, width=4)
            box.grid(row=row, column=col + 1, sticky='w', padx=(4, 0), pady=1)
            self._flap_controls.append(box)
            param_tip(f'flap_damp.{key}', label, box)
            self._flap_lim[key] = var
        apply = ttk.Button(frame, text=s('rt_btn_apply'), style=APPLY_STYLE, command=self._flap_apply)
        apply.grid(row=2, column=4, columnspan=2, sticky='e', padx=(8, 0))
        self._flap_controls.append(apply)
        self._flap_state = ttk.Label(frame, text='', wraplength=WRAP_FLAP_STATE, justify=tk.LEFT)
        self._flap_state.grid(row=3, column=0, columnspan=6, sticky='w', pady=(2, 0))
        self._flap_seen = None

    def _flap_update(self, flap: dict):
        s = self._getTabStr
        cfg = flap.get('cfg') or {}
        self._flap_known = bool(cfg)
        set_enabled(self._flap_controls, self._flap_known)
        if not cfg:
            self._flap_seen = None
            self._flap_state.configure(text='–')
            return
        if cfg != self._flap_seen:
            self._flap_seen = dict(cfg)
            self._flap_on.set(bool(cfg.get('on')))
            for key, var in self._flap_lim.items():
                var.set(str(cfg.get(key, FLAP_DAMP_LIMITS[key][0])))
        rows = flap.get('rows') or []
        if not cfg.get('on'):
            text = s('rt_flap_off')
        elif not rows:
            text = s('rt_flap_none')
        else:
            text = s('rt_flap_damped').format(links=', '.join(f"{r['call']} x{r['factor']}" for r in rows[:6])
                                              + (' …' if len(rows) > 6 else ''))
        self._flap_state.configure(text=text)

    def _flap_switch(self):
        if not self._flap_known:
            return

        def done(_result, error):
            if error is not None:
                self._flap_seen = None
        self._win.command('routing.flap_damp_set', done_text=self._getTabStr('rt_done_saved'), on_done=done,
                          values={'on': bool(self._flap_on.get())})

    def _flap_apply(self):
        if not self._flap_known or self._flap_seen is None:
            self._win.set_status(self._getTabStr('rt_check_cfg_unknown'), 'down')
            return
        values = {}
        for key, var in self._flap_lim.items():
            _default, low, high = FLAP_DAMP_LIMITS[key]
            try:
                value = int(str(var.get()).strip())
            except ValueError:
                value = None
            if value is None or not low <= value <= high:
                self._win.set_status(self._getTabStr('rt_check_bad_value').format(
                    name=self._getTabStr(f'rt_flap_lim_{key}'), low=low, high=high), 'down')
                return
            values[key] = value
        values = changed_only(values, self._flap_seen)
        if not values:
            self._win.set_status(self._getTabStr('rt_check_nothing_changed'), 'up')
            return
        self._flap_seen = None
        self._win.command('routing.flap_damp_set', done_text=self._getTabStr('rt_done_saved'), values=values)

    # ------------------------------------------------------------------ snapshot
    def update_snapshot(self, snap):
        s = self._getTabStr
        check = snap.get('check') or {}
        self._snap = check
        self._cut = 'check' in (snap.get('parts_cut') or ())     # cut from a net answer (core _net_form)
        totals = snap.get('lists_total') if isinstance(snap.get('lists_total'), dict) else {}
        self._pairs_total = totals.get('check.pairs')            # GCV-1: ways the core has, the list shorter
        self._flap_update(check.get('flap') or {})
        cfg = check.get('cfg')
        known = isinstance(cfg, dict) and bool(cfg)
        if self._known and not known or not known and not self._said_unknown:
            self._win.set_status(s('rt_check_cfg_unknown'), 'down')     # once; the frames keep their height
        self._said_unknown = self._said_unknown or not known
        self._known = known
        set_enabled(self._cfg_controls, self._known)
        if not self._known:     # the core's values unknown: the fields stay, nothing written from them
            self._cfg_seen = None
            self._recheck_eff.configure(text='')
        elif cfg != self._cfg_seen:                       # only when the stored config changed
            self._cfg_seen = dict(cfg)
            for key, var in self._sw.items():
                var.set(bool(cfg.get(key)))
            for key, var in self._lim.items():
                var.set(str(cfg.get(key, CHECK_LIMITS[key][0])))
        if self._known:
            self._recheck_eff.configure(text=recheck_text(check, s))
        if not check:           # nothing of the part: no '0 B of 0 B', no empty list that looks like the core's
            self._budget.configure(text='–')
            self.pairs.set_rows([])
            self._ways_label.configure(text=f"{s('rt_check_ways')} -")
            self._selected_changed()
            return
        nxt = check.get('next_auto') or 0
        self._budget.configure(text=s('rt_check_budget_text').format(
            used=fmt_bytes(check.get('used', 0)), budget=fmt_bytes(check.get('budget', 0)),
            auto=check.get('sent', {}).get('auto', 0), manual=check.get('sent', {}).get('manual', 0),
            wait=s(f"rt_check_pause_{check.get('pause') or 'none'}"),
            next=fmt_clock(nxt) if nxt else '-')
            + '\n' + s('rt_check_budget_manual').format(used=fmt_bytes(check.get('used_manual', 0))))   # NETROM-116
        rows, total = [], 0
        manual = {tuple(p) for p in check.get('manual', [])}
        due = verify_due(check)
        seen = set()
        for pair in check.get('pairs', []):
            key = (pair['dest'], pair['nbr'])
            seen.add(key)
            pair = dict(pair, manual=key in manual)
            last = pair['events'][-1] if pair['events'] else None
            last_text = ''
            if last:
                last_text = f"{fmt_clock(last['time'])} {'ok' if last['ok'] else s('rt_check_fail')} " \
                            f"{last['source']} {last['detail']}"
            total += 1
            if not pair_shown(pair, self._filter):
                continue
            rows.append((f'{key[0]}|{key[1]}', (
                pair['dest'], pair['nbr'], state_text(s, pair, check), fmt_until(until_of(pair, check, due)),
                pair['fails'] or '',
                fmt_age(pair['since']) if pair['state'] != 'ok' else '',
                fmt_age(pair['last_check']) if pair['last_check'] else '-', last_text), (state_tag(pair),)))
        for dest, nbr in sorted(manual - seen):
            total += 1
            rows.append((f'{dest}|{nbr}', (dest, nbr, s('rt_check_manual'), '', '', '', '-', ''), ('static',)))
        self.pairs.set_rows(rows)
        core_total = getattr(self, '_pairs_total', None)
        if isinstance(core_total, int) and core_total > total - len(manual - seen):
            total = core_total + len(manual - seen)                 # GCV-1: '50 of 240', not '50/50'
            self._ways_label.configure(text=f"{s('rt_check_ways')} " + s('rt_check_ways_of').format(
                shown=len(rows), total=total))
        else:
            self._ways_label.configure(text=f"{s('rt_check_ways')} {len(rows)}/{total}")
        self._selected_changed()

    def select_item(self, key: str) -> bool:
        """ R83 B13 (route audit "take over" N1/N3): the way 'dest|nbr' chosen, or the first way of the
        destination 'dest' (N1 names no neighbour); the "Lock" button gets the focus - pressing it stays with the
        sysop. False when the way is not in the table (filtered or not known yet) """
        tree = self.pairs.tree
        key = str(key or '')
        iid = key if '|' in key and tree.exists(key) else next(
            (i for i in tree.get_children('') if i.split('|', 1)[0] == key), None)
        if not iid:
            return False
        tree.selection_set(iid)
        tree.focus(iid)
        tree.see(iid)
        self._selected_changed()
        if '|' in key:
            try:
                self._btn_block.focus_set()
            except tk.TclError:
                pass                    # window closing: no focus to give
        return True

    def _selected(self):
        iid = self.pairs.selected()
        return tuple(iid.split('|', 1)) if iid and '|' in iid else None

    def _selected_changed(self):
        sel = self._selected()
        manual = {tuple(p) for p in self._snap.get('manual', [])}
        for button, wanted in ((self._btn_block, sel is not None and sel not in manual),
                               (self._btn_unblock, sel is not None and sel in manual),
                               (self._btn_check, sel is not None)):
            button.state(['!disabled'] if wanted else ['disabled'])
        self._show_detail(sel)

    def _filter_changed(self):
        index = self._filter_box.current()
        self._filter = FILTERS[index] if 0 <= index < len(FILTERS) else FILTER_DEFAULT
        gui_cfg_merge(self._win, 'gui_main_parm', {FILTER_CFG_KEY: self._filter})     # GUI config (mirror)
        if self._snap:
            self.update_snapshot(dict(check=self._snap))

    def _show_lock_log(self, sel):
        s = self._getTabStr
        entries = self._snap.get('locklog', [])
        if sel:
            entries = [e for e in entries if (e.get('d'), e.get('l')) == sel]
        lines = [lock_line(s, e) for e in entries] or [s('rt_check_locklog_empty')]
        text = self._detail
        text.configure(state=tk.NORMAL)
        text.delete('1.0', tk.END)
        text.insert(tk.END, '\n'.join(lines))
        text.configure(state=tk.DISABLED)

    def _show_detail(self, sel):
        if self._view.get() == 'locks':
            self._show_lock_log(sel)
            return
        s = self._getTabStr
        lines = []
        pair = next((p for p in self._snap.get('pairs', []) if sel and (p['dest'], p['nbr']) == sel), None)
        if pair is not None:
            if pair.get('level') or pair.get('probes') or pair.get('factor'):
                lines.append(s('rt_check_detail_lock').format(level=pair.get('level', 0),
                                                              probes=pair.get('probes', 0),
                                                              factor=pair.get('factor') or '-'))
            for ev in reversed(pair['events']):
                lines.append(f"{date_fmt.strftime('%d.%m. %H:%M:%S', time.localtime(ev['time']))}  "
                             f"{'ok  ' if ev['ok'] else s('rt_check_fail'):<6} {ev['source']:<10} {ev['detail']}")
        for seg in self._snap.get('segments', []):
            lines.append(s('rt_check_segment').format(a=seg['a'], b=seg['b'], dests=', '.join(seg['dests'])))
        hints = self._snap.get('hints', {})
        if hints.get('learn_only'):
            lines.append(s('rt_check_learn_only').format(calls=' '.join(hints['learn_only'][:20])))
        if hints.get('unstable'):
            lines.append(s('rt_check_unstable').format(calls=' '.join(hints['unstable'][:20])))
        if hints.get('recheck_window'):          # R50-RC-1
            rw = hints['recheck_window']
            lines.append(s('rt_check_recheck_window').format(need=round(rw['need'] / 60), window=round(rw['window'] / 60)))
        if not lines:
            lines.append(s('rt_check_no_detail'))
        if pair is None:
            lines += ['', s('rt_check_help')]
        text = self._detail
        text.configure(state=tk.NORMAL)
        text.delete('1.0', tk.END)
        text.insert(tk.END, '\n'.join(lines))
        text.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------ actions
    def _apply(self):
        if not self._known or self._cfg_seen is None:     # user find R83: never the factory values on a core
            self._win.set_status(self._getTabStr('rt_check_cfg_unknown'), 'down')
            return
        values = {key: bool(var.get()) for key, var in self._sw.items()}
        numbers, bad = collect_limits({key: var.get() for key, var in self._lim.items()}, self._lim)
        if bad:
            _default, low, high = CHECK_LIMITS[bad]
            self._win.set_status(self._getTabStr('rt_check_bad_value').format(
                name=self._getTabStr(f'rt_check_lim_{bad}'), low=low, high=high), 'down')
            return
        values.update(numbers)
        values = changed_only(values, self._cfg_seen)
        if not values:
            self._win.set_status(self._getTabStr('rt_check_nothing_changed'), 'up')
            return
        self._cfg_seen = None
        self._win.command('routing.check_set', done_text=self._getTabStr('rt_done_saved'), values=values)

    def _switch(self, key: str):
        """A switch is saved at once (the apply button belongs to the limits)."""
        value = bool(self._sw[key].get())
        if not self._known:                             # greyed; a click that came through anyway writes nothing
            return

        def done(_result, error):
            if error is not None:                       # show the stored state again
                self._cfg_seen = None
        self._win.command('routing.check_set', done_text=self._getTabStr('rt_done_saved'), on_done=done,
                          values={key: value})

    def _block(self, blocked: bool):
        sel = self._selected()
        if sel is None:
            return
        text = self._getTabStr('rt_done_blocked' if blocked else 'rt_done_unblocked').format(dest=sel[0], nbr=sel[1])
        self._win.command('routing.check_block', done_text=text, dest=sel[0], nbr=sel[1], blocked=bool(blocked))

    def _check(self):
        sel = self._selected()
        if sel is None:
            return

        def done(result, error):
            if error is None and result is not None:
                uid, err = result
                self._win.set_status(err or self._getTabStr('rt_done_nrr_sent').format(dest=sel[0]),
                                     'down' if err else 'up')
        self._win.command('routing.trace', dest=sel[0], via=sel[1], on_done=done)
