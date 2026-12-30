"""
BBS settings, tab "Routing" (PRIO 68 BS4): routing lists and switches of one forward partner.
View of gui/bbs_gui/bbs_settings/routing_model.py (DEV-BBS); replaces the old tab with one sub-tab per partner,
one tree per list and the 'add rule' window (BS0 F1/F2: rules lost or mixed up).

- Left the partners (routing_calls), right two groups side by side: personal mail and bulletins. In each group a
  row per kind (BBS behind it, H routing, calls / distributors, topics), a column 'forward' and one 'block'; a
  small text field per list (one entry per line, comma or space work too) with the line 'empty = ...' under it.
- The forms are kept per partner (TESTMATRIX 4.4): switching the partner never loses input. A partner's form goes
  into the window's config when the window saves (save_config) or before the partner tab changes the partner list
  (flush_routing); a form with errors stays, nothing is dropped.
- Errors and the warning 'in both lists: blocked wins' (4.3) are shown while typing; warnings never block saving.
- Bulletins (PRIO 58d): under the lists the partner's bulletin group (one entry field, greyed with bl_fwd off)
  and the button 'Bulletin groups ...': a dialog with one tick per group; only ticked groups work
  (fwd_bl_groups_ok, global). Model and texts: routing_model / bbs/bbs_bl_group.py (DEV-BBS).
- Time windows (Block A S2, sketch DEV-GUI/berichte/SKIZZE_BLOCK_A_S2_ZEITFENSTER.md): one line per window with
  its text ('22:00-06:00 MO,FR' / 'always') and 'Change ...' - PN and bulletin window in their group, the call
  window under both groups with the state 'waiting for window' (get_partner_states, every 2 s while shown).
  The small dialog has from / to and seven day ticks, checked by rm.check_window; OK puts the window into the
  partner's form (4.4 like the lists), not into the config.
- Switched off personal mail or bulletins grey their lists (field_states). Forward off (PMS only): a hint, the
  fields stay editable (sketch).
User rule: no main-frame scrolling at 1280x720; only the list and the text fields scroll.
"""
import copy
import time
import tkinter as tk
from gui.gui_classes.text_colors import hint_fg, keep_theme, set_enabled
from tkinter import ttk

from cfg.logger_config import logger
from gui.bbs_gui.bbs_settings import draft_model as dm
from gui.bbs_gui.bbs_settings import routing_model as rm
from gui.bbs_gui.bbs_settings.bbs_link import link_of
from gui.bbs_gui.bbs_settings.bbs_settings_save import ROUTE_COLS, ROUTE_LAYOUT, error_line
# one Tk style for the switches of both tabs: the same wrap value (the last tab built would set it)
from gui.bbs_gui.bbs_settings.guiBBS_Partner_Settings import HINT_WRAP as WRAP, WRAP_STYLE
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.settings.port_settings.common import STATE_SYMBOL, show_state
from gui.settings.settings_base import SettingsTab
from fnc.str_fnc import get_strTab

REFRESH_MS = 2000                   # window state, like the partner tab
PAIRED = (('pn_prio', 'pn_back_route'),)     # PRIO 154 T2: switches sharing one row (see _build_group)
PAIR_WRAP = 180                     # px, each of a pair: 170..190 fit (11 languages, +10 %), 210 is 13-27 px too wide
PAIR_STYLE = 'BBSRoutePair.TCheckbutton'
STATE_WRAP = 280                    # px, state line of the window box (U10 sentence wraps)
WINDOW_FIELDS = tuple(getattr(rm, 'WINDOW_FIELDS', ()))

TEXT_HEIGHT = 2                     # the lists scroll inside; 3 lines made the tab up to 45 px too high (r42, 58d + windows)
TEXT_WIDTH = 16
GROUP_WIDTH = 8                     # the BL group entry: a group name, it widens with its column
HINT_WRAP = 150
ROW_WRAP = 110


class BBSRoutingSettings(SettingsTab):
    def __init__(self, tabctl, root_win, source=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source)
        self._root_win = root_win
        self._pms_cfg: dict = root_win.get_root_pms_cfg()
        self._call = ''                 # partner shown
        self._forms = {}                # call -> form with input not yet in the config (4.4)
        self._form0 = {}                # form of the shown partner as loaded
        self._base = self._routing_now()
        self._texts = {}                # list field -> tk.Text
        self._vars = {}                 # switch -> BooleanVar
        self._widgets = {}              # field -> widget (show_field, field_states)
        self._entries = {}              # text field -> StringVar (fwd_bl_group, PRIO 58d)
        self._windows = {}              # window field -> window dict of the shown form (Block A S2)
        self._win_text = {}             # window field -> label with its text
        self._win_dialog = None
        self._after_id = None
        self._link = link_of(root_win)       # BBS-116: the BBS only through the facade
        self._groups_ok0 = self._groups_ok()
        self._tips = []
        self._loading = False
        self._build()
        self._fill_list()
        if WINDOW_FIELDS:
            self._after_id = self.after(REFRESH_MS, self._refresh_tick)

    # ------------------------------------------------------------------ helpers
    def _routing_now(self) -> dict:
        """ the routing fields of every partner in the window's config (has_changes) """
        partners = self._pms_cfg.get('fwd_bbs_cfg') or {}
        fields = tuple(rm.FIELDS) + rm.K1_FIELDS + tuple(f for f in WINDOW_FIELDS if f not in rm.FIELDS)
        return {c: {f: copy.deepcopy(p.get(f)) for f in fields}
                for c, p in partners.items() if isinstance(p, dict)}

    def _groups_ok(self) -> list:
        return list(self._pms_cfg.get(rm.bl_group.GROUPS_OK_KEY) or [])

    def _tip(self, widget, key):
        text = self._get_optional(key)
        if text:
            self._tips.append(attach_texts(widget, text))

    def _label(self, key: str) -> str:
        return self._get(key).strip().rstrip(':').strip()

    # ------------------------------------------------------------------ build
    def _build(self):
        ttk.Style(self).configure(WRAP_STYLE, wraplength=WRAP)
        ttk.Style(self).configure(PAIR_STYLE, wraplength=PAIR_WRAP)
        page = ttk.Frame(self, padding=(8, 6))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(1, weight=1)
        page.rowconfigure(0, weight=1)
        left = ttk.Frame(page)
        left.grid(row=0, column=0, sticky='ns')
        left.rowconfigure(0, weight=1)
        tree = ttk.Treeview(left, columns=('call',), show='headings', selectmode='browse', height=14)
        tree.heading('call', text=self._get('bbs_p_col_call'))
        tree.column('call', width=110, minwidth=60, stretch=False)
        bar = ttk.Scrollbar(left, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=0, column=0, sticky='ns')
        bar.grid(row=0, column=1, sticky='ns')
        tree.bind('<<TreeviewSelect>>', self._on_tree_select)
        self._tree = tree

        ed = ttk.Frame(page)
        ed.grid(row=0, column=1, sticky='nsew', padx=(10, 0))
        ed.columnconfigure((0, 1), weight=1, uniform='bbs_route')
        self._editor = ed
        self._call_label = ttk.Label(ed, font=('TkDefaultFont', 12, 'bold'))
        self._call_label.grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 4))
        self._pms_label = ttk.Label(ed, justify='left', wraplength=700)
        self._pms_label.grid(row=1, column=0, columnspan=2, sticky='w')
        for col, (group, switch, rows, more) in enumerate(ROUTE_LAYOUT):
            self._build_group(ed, col, group, switch, rows, more)
        self._warn_label = ttk.Label(ed, justify='left', wraplength=700)
        if 'conn_window' in WINDOW_FIELDS:
            # in the head line right of the call: a row of its own made the tab 21 px too high (UA, 1280x720)
            conn = ttk.Frame(ed)
            conn.grid(row=0, column=0, columnspan=2, sticky='e', pady=(0, 4))
            # wraps: the U10 sentence (wait > 24 h) must not widen the tab (fit 1280x720)
            self._win_state = ttk.Label(conn, wraplength=STATE_WRAP, justify=tk.RIGHT)
            self._win_state.grid(row=0, column=0, sticky='e', padx=(0, 10))
            self._build_window_row(conn, 0, 'conn_window', col=1)
        self._warn_label.grid(row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self._err_label = ttk.Label(ed, justify='left', wraplength=700)
        self._err_label.grid(row=4, column=0, columnspan=2, sticky='w')
        # the long lines wrap at the editor's width (no fixed width, DEV-GUI NIT on BS2)
        ed.bind('<Configure>', lambda e: [lbl.configure(wraplength=max(200, e.width - 16))
                                          for lbl in (self._pms_label, self._warn_label, self._err_label)],
                add='+')
        self._none_label = ttk.Label(page, text=self._get('bbs_route_none'))

    def _build_group(self, ed, col, group, switch, rows, more):
        frame = ttk.LabelFrame(ed, text=self._get(group), padding=(8, 4))
        frame.grid(row=2, column=col, sticky='nsew', padx=(0, 6) if col == 0 else 0)
        frame.columnconfigure((1, 2), weight=1, uniform=f'bbs_route_{col}')
        r = 0
        # PRIO 154 T2: a fourth switch one under the others made the tab 16-25 px too high at 1280x720 (NL..UA),
        # all of them two a row 78-136 px too wide. The pairs in PAIRED share one row in a box, each wrapping at
        # PAIR_WRAP; every other switch stays on a row of its own in the group frame
        paired = {k: pair for pair in PAIRED for k in pair}
        boxes = {}
        for key in (switch,) + tuple(more):
            var = tk.BooleanVar(self)
            pair = paired.get(key)
            if pair and all(k in (switch,) + tuple(more) for k in pair):
                if pair not in boxes:
                    boxes[pair] = ttk.Frame(frame)
                    boxes[pair].grid(row=r, column=0, columnspan=3, sticky='w')
                    r += 1
                check = ttk.Checkbutton(boxes[pair], text=self._get(f'bbs_lbl_{key}'), variable=var,
                                        style=PAIR_STYLE, command=self._changed)
                check.grid(row=0, column=pair.index(key), sticky='nw', pady=1, padx=(0, 8))
            else:
                check = ttk.Checkbutton(frame, text=self._get(f'bbs_lbl_{key}'), variable=var, style=WRAP_STYLE,
                                        command=self._changed)
                check.grid(row=r, column=0, columnspan=3, sticky='w', pady=1)
                r += 1
            self._vars[key], self._widgets[key] = var, check
            self._tip(check, f'bbs_tip_{key}')
        for n, col_key in enumerate(ROUTE_COLS):
            ttk.Label(frame, text=self._get(col_key), font=('TkDefaultFont', 9, 'bold')) \
                .grid(row=r, column=n + 1, sticky='w', pady=(4, 0))
        r += 1
        # the hint ('empty = all' / 'empty = nothing blocked') depends on the column only: once under its head,
        # not under every list (R40 fit: the PN group was up to 31 px too high at 1280x720, RU/UA)
        for n, field in enumerate(rows[0][1:]):
            hint = rm.LIST_HINT[field]
            label = ttk.Label(frame, text=self._get(hint), foreground=hint_fg(frame), wraplength=HINT_WRAP,
                              justify='left')
            label.grid(row=r, column=n + 1, sticky='nw')
            if hint in rm.LIST_TIP:                 # BBS-267 1: the condition of 'empty = all *'
                self._tips.append(attach_texts(label, self._get(rm.LIST_TIP[hint])))
        r += 1
        for row_key, *fields in rows:
            label = ttk.Label(frame, text=self._label(row_key), wraplength=ROW_WRAP, justify='left')
            label.grid(row=r, column=0, sticky='nw', padx=(0, 6), pady=(2, 0))
            self._tip(label, row_key.replace('bbs_route_row_', 'bbs_tip_route_'))
            for n, field in enumerate(fields):
                self._build_list_field(frame, r, n + 1, field)
            r += 1
        win_field = {'pn_fwd': 'pn_window', 'bl_fwd': 'bl_window'}.get(switch)
        if win_field in WINDOW_FIELDS:
            self._build_window_row(frame, r, win_field)
            r += 1
        if switch == 'bl_fwd':
            self._build_bl_group(frame, r)

    def _build_list_field(self, frame, row, col, field):
        box = ttk.Frame(frame)
        box.grid(row=row, column=col, sticky='nsew', padx=(0, 4), pady=(2, 0))
        box.columnconfigure(0, weight=1)
        text = tk.Text(box, height=TEXT_HEIGHT, width=TEXT_WIDTH, wrap='none', undo=True)
        keep_theme(text)            # KOORDINATION>GUI-2-65: the theme's colours, no fixed white
        bar = ttk.Scrollbar(box, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=bar.set)
        text.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        text.bind('<KeyRelease>', lambda _e: self._changed())
        text.bind('<<Paste>>', lambda _e: self.after_idle(self._changed))
        text.bind('<<Cut>>', lambda _e: self.after_idle(self._changed))
        self._texts[field], self._widgets[field] = text, text

    def _build_bl_group(self, frame, row):
        """ PRIO 58d: the partner's bulletin group and the button to the confirm dialog (BL group, no new row
            in the higher PN group: the tab keeps its height) """
        label = ttk.Label(frame, text=self._label('bbs_lbl_fwd_bl_group'), wraplength=ROW_WRAP, justify='left')
        label.grid(row=row, column=0, sticky='w', padx=(0, 6), pady=(6, 0))
        self._tip(label, 'bbs_tip_fwd_bl_group')
        var = tk.StringVar(self)
        # GROUP_WIDTH, not TEXT_WIDTH: the entry asks for less and fills its column ('ew'); with 16 the BL block was
        # 10-11 px too wide at 1280x720 with the wider font of vps (ru, es; R51 soak report)
        entry = ttk.Entry(frame, textvariable=var, width=GROUP_WIDTH)
        entry.grid(row=row, column=1, sticky='ew', padx=(0, 4), pady=(6, 0))
        entry.bind('<KeyRelease>', lambda _e: self._changed())
        self._tip(entry, 'bbs_tip_fwd_bl_group')
        self._entries['fwd_bl_group'], self._widgets['fwd_bl_group'] = var, entry
        btn = ttk.Button(frame, text=self._get('bbs_bl_group_confirm_title') + ' …', command=self._open_bl_groups)
        # own row over all columns: in column 2 the long text widened both uniform columns (fit 1280x720)
        btn.grid(row=row + 1, column=0, columnspan=3, sticky='w', pady=(4, 0))
        self._bl_groups_btn = btn

    def _build_window_row(self, frame, row, field, col=0):
        """ Block A S2: label, the window as text, 'Change ...', (i) with the long explanation """
        ttk.Label(frame, text=self._label(f'bbs_lbl_{field}'), wraplength=ROW_WRAP, justify='left') \
            .grid(row=row, column=col, sticky='w', padx=(0, 6), pady=(4, 0))
        text = ttk.Label(frame)
        text.grid(row=row, column=col + 1, sticky='w', pady=(4, 0))
        cell = ttk.Frame(frame)
        cell.grid(row=row, column=col + 2, sticky='w', pady=(4, 0))
        btn = ttk.Button(cell, text=self._get('gtab_win_change'), command=lambda f=field: self._open_window_dialog(f))
        btn.pack(side=tk.LEFT)
        mark = ttk.Label(cell, text='ⓘ')
        mark.pack(side=tk.LEFT, padx=(4, 0))
        self._tip(mark, 'bbs_tip_fwd_window')
        self._tip(btn, f'bbs_lbl_{field}')
        self._win_text[field], self._widgets[field] = text, btn

    def _window_shown(self, win) -> str:
        return rm.window_text(win) or self._get('bbs_window_always')

    def _show_windows(self):
        for field, label in self._win_text.items():
            label.configure(text=self._window_shown(self._windows.get(field)))

    # ------------------------------------------------------------------ time window dialog (Block A S2)
    def _day_names(self) -> list:
        names = get_strTab('stx_weekdays', self._lang, warning=False).split()
        return names if len(names) == 7 else ['MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO']

    def _open_window_dialog(self, field: str):
        old = self._win_dialog
        if old is not None and old.winfo_exists():         # one dialog at a time
            old.lift()
            return old
        win0, _err = rm.check_window(self._windows.get(field))
        dlg = tk.Toplevel(self)
        dlg.title(f"{self._call} · {self._label(f'bbs_lbl_{field}')}")
        dlg.transient(self.winfo_toplevel())
        body = ttk.Frame(dlg, padding=10)
        body.pack(fill=tk.BOTH, expand=True)
        times = ttk.Frame(body)
        times.pack(anchor='w')
        v_from = tk.StringVar(dlg, value=win0.get('window_from', ''))
        v_to = tk.StringVar(dlg, value=win0.get('window_to', ''))
        ttk.Label(times, text=self._label('bbs_lbl_window_from')).pack(side=tk.LEFT)
        e_from = ttk.Entry(times, textvariable=v_from, width=6)
        e_from.pack(side=tk.LEFT, padx=(4, 10))
        ttk.Label(times, text=self._label('bbs_lbl_window_to')).pack(side=tk.LEFT)
        e_to = ttk.Entry(times, textvariable=v_to, width=6)
        e_to.pack(side=tk.LEFT, padx=(4, 0))
        ttk.Label(body, text=self._label('bbs_lbl_window_days')).pack(anchor='w', pady=(8, 0))
        days = ttk.Frame(body)
        days.pack(anchor='w')
        day_vars = []
        for n, name in enumerate(self._day_names()):
            var = tk.BooleanVar(dlg, value=n in (win0.get('window_days') or []))
            ttk.Checkbutton(days, text=name, variable=var, command=lambda: check()).pack(side=tk.LEFT)
            day_vars.append(var)
        err = ttk.Label(body, justify='left', wraplength=360)
        err.pack(anchor='w', pady=(6, 0))

        def value() -> dict:
            return {'window_from': v_from.get().strip(), 'window_to': v_to.get().strip(),
                    'window_days': [n for n, var in enumerate(day_vars) if var.get()]}

        def check() -> tuple:
            win, key = rm.check_window(value())
            if key:
                show_state(err, 'down', self._get(key).format(rm.window_text(value()) or
                                                               f"{v_from.get()}-{v_to.get()}"))
            else:
                show_state(err, 'up', self._window_shown(win))
            return win, key

        def always():
            v_from.set('')
            v_to.set('')
            for var in day_vars:
                var.set(False)
            check()

        def ok():
            win, key = check()
            if key:
                return
            self._windows[field] = win
            self._show_windows()
            self._changed()
            dlg.destroy()
        for entry in (e_from, e_to):
            entry.bind('<FocusOut>', lambda _e: check())
            entry.bind('<Return>', lambda _e: ok())
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(10, 0))
        ttk.Button(foot, text=self._get('bbs_window_always'), command=always).pack(side=tk.LEFT)
        ttk.Button(foot, text=self._get('cancel'), command=dlg.destroy).pack(side=tk.RIGHT)
        ttk.Button(foot, text='OK', command=ok).pack(side=tk.RIGHT, padx=(0, 6))
        check()
        dlg.check, dlg.ok, dlg.always = check, ok, always              # tests
        dlg.v_from, dlg.v_to, dlg.day_vars = v_from, v_to, day_vars
        self._win_dialog = dlg
        try:
            dlg.grab_set()
        except tk.TclError:
            pass                        # not viewable yet
        return dlg

    # ------------------------------------------------------------------ window state (get_partner_states)
    def _states(self) -> dict:
        return self._link.partner_states()      # bbs.partner_states: {} without an answer

    def _when(self, epoch) -> str:
        tm = time.localtime(epoch)
        day = self._day_names()[tm.tm_wday] if time.localtime().tm_yday != tm.tm_yday else ''
        return ' '.join(x for x in (day, time.strftime('%H:%M', tm)) if x)

    def refresh_window_state(self):
        label = getattr(self, '_win_state', None)
        if label is None or not self._call:
            return
        states = self._states()
        st = states.get(self._call) if isinstance(states, dict) else None
        st = st if isinstance(st, dict) else {}
        kind, key, nxt = rm.window_wait_state(st, time.time())
        if not kind:
            label.configure(text='')
        elif key == 'bbs_window_old':           # U10: waits longer than 24 h, was only in the BBS log
            show_state(label, kind, self._get(key).format(self._call))
        else:
            show_state(label, kind, self._get(key).format(self._when(nxt) if nxt else '?'))

    def _refresh_tick(self):
        self._after_id = None
        try:
            if self.winfo_ismapped():
                self.refresh_window_state()
            self._after_id = self.after(REFRESH_MS, self._refresh_tick)
        except tk.TclError:
            self._after_id = None       # tab gone

    # ------------------------------------------------------------------ bulletin groups (PRIO 58d)
    def _preview_cfg(self) -> dict:
        """ the config with every partner form that has no errors (unsaved group names count in the dialog) """
        self._store()
        cfg = self._pms_cfg
        for call, form in self._forms.items():
            new, errors = rm.collect(cfg, call, form)
            if not errors:
                cfg = new
        return cfg

    def _open_bl_groups(self):
        old = getattr(self, '_bl_groups_win', None)
        if old is not None and old.winfo_exists():      # one dialog only (DEV-BBS NIT)
            old.lift()
            return old
        groups = rm.bl_groups(self._preview_cfg())
        win = tk.Toplevel(self)
        win.title(self._get('bbs_bl_group_confirm_title'))
        win.transient(self.winfo_toplevel())
        body = ttk.Frame(win, padding=10)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text=self._get('bbs_bl_group_confirm_text'), wraplength=420, justify='left') \
            .pack(anchor='w', pady=(0, 8))
        ticks = {}
        if not groups:
            ttk.Label(body, text='—').pack(anchor='w')
        for group in groups:
            var = tk.BooleanVar(win, value=bool(group['confirmed']))
            ticks[group['name']] = var
            text = f"{group['name']}: {', '.join(group['members'])}"
            ttk.Checkbutton(body, text=text, variable=var).pack(anchor='w')
            if len(group['members']) < 2:
                hint = ttk.Label(body, justify='left', wraplength=420)
                show_state(hint, 'wait', self._get('bbs_bl_group_single').format(group['name']))
                hint.pack(anchor='w', padx=(20, 0))
        foot = ttk.Frame(body)
        foot.pack(fill=tk.X, pady=(10, 0))

        def ok():
            self._confirm_bl_groups([name for name, var in ticks.items() if var.get()])
            win.destroy()
        ttk.Button(foot, text=self._get('cancel'), command=win.destroy).pack(side=tk.RIGHT)
        ttk.Button(foot, text='OK', command=ok).pack(side=tk.RIGHT, padx=(0, 6))
        self._bl_groups_win = win
        try:
            win.grab_set()              # modal to the settings window
        except tk.TclError:
            pass                        # not viewable yet (tests, slow window manager)
        return win

    def _confirm_bl_groups(self, names):
        """ OK of the dialog: fwd_bl_groups_ok into the window's config (in place, like save_config) """
        new = rm.confirm_bl_groups(self._pms_cfg, names)
        self._pms_cfg[rm.bl_group.GROUPS_OK_KEY] = new[rm.bl_group.GROUPS_OK_KEY]

    # ------------------------------------------------------------------ list
    def _fill_list(self):
        calls = rm.routing_calls(self._pms_cfg)
        self._tree.delete(*self._tree.get_children())
        for call in calls:
            self._tree.insert('', tk.END, iid=call, values=(call,))
        if not calls:
            self._editor.grid_remove()
            self._none_label.grid(row=0, column=1, sticky='nw', padx=(10, 0))
            self._call, self._form0 = '', {}
            return
        self._none_label.grid_remove()
        self._editor.grid()
        self._select(self._call if self._call in calls else calls[0])

    def _select(self, call: str):
        if call != self._call:
            self._store()               # 4.4: the shown form is kept, whoever changes the partner
        self._loading = True
        try:
            if self._tree.exists(call):
                self._tree.selection_set(call)
                self._tree.focus(call)
                self._tree.see(call)
            self.update_idletasks()     # the select event comes now, while _loading holds it
        finally:
            self._loading = False
        self._load(call)

    def _on_tree_select(self, _event=None):
        if self._loading:
            return
        sel = self._tree.selection()
        if sel and sel[0] != self._call:
            self._store()
            self._load(sel[0])

    def partners_changed(self):
        """ the partner tab added/removed/renamed a partner (after flush_routing): forms of gone partners go
            (their input is in the config already, except one with errors), the list follows """
        self._store()
        calls = set(rm.routing_calls(self._pms_cfg))
        for call in list(self._forms):
            if call not in calls:
                logger.info(f"BBS routing: input of the removed partner {call} dropped")
                self._forms.pop(call)
        now = self._routing_now()
        base = {c: v for c, v in self._base.items() if c in calls}
        base.update({c: v for c, v in now.items() if c not in self._base})
        self._base = base
        if self._call not in calls:
            self._call = ''             # its form went above; _select must not store the shown one again
        self._fill_list()

    def reach_taken_over(self, call: str):
        """ PRIO 158 (GUI-300): the call window of call came from the core (the settings window had no unsaved
            input) - its 'unchanged' state and, if shown, the form follow """
        now = self._routing_now()
        if call in now:
            self._base[call] = now[call]
        self._forms.pop(call, None)
        if call == self._call:
            self._load(call)

    # ------------------------------------------------------------------ form
    def form_now(self) -> dict:
        form = {f: text.get('1.0', 'end-1c') for f, text in self._texts.items()}
        form.update({f: bool(var.get()) for f, var in self._vars.items()})
        form.update({f: var.get() for f, var in self._entries.items()})
        form.update({f: copy.deepcopy(w) for f, w in self._windows.items()})
        return form

    def _form_from_cfg(self, call: str) -> dict:
        form = rm.form_from_cfg(self._pms_cfg, call)
        form['fwd_bl_group'] = rm.bl_group_from_cfg(self._pms_cfg, call)
        if WINDOW_FIELDS:
            form.update(rm.windows_from_cfg(self._pms_cfg, call))
        return form

    def _put(self, form: dict):
        for field, text in self._texts.items():
            text.configure(state='normal')
            text.delete('1.0', tk.END)
            text.insert('1.0', form.get(field, ''))
            text.edit_reset()
        for field, var in self._vars.items():
            var.set(bool(form.get(field, False)))
        for field, var in self._entries.items():
            var.set(str(form.get(field, '') or ''))
        self._windows = {f: copy.deepcopy(form.get(f)) for f in WINDOW_FIELDS if f in form}
        self._show_windows()

    def _load(self, call: str):
        self._call = call
        self._form0 = self._form_from_cfg(call)
        self._put(self._forms.get(call) or self._form0)
        self._call_label.configure(text=call)
        self.refresh_window_state()
        if self._pms_cfg.get('enable_fwd', True):
            self._pms_label.configure(text='')
            self._pms_label.grid_remove()           # no empty line above the groups
        else:
            show_state(self._pms_label, 'off', self._get('bbs_route_pms_hint'))
            self._pms_label.grid()
        self._changed()

    def _store(self):
        """ the shown form into self._forms (only if it differs from the config) """
        if not self._call:
            return
        form = self.form_now()
        if form != self._form0:
            self._forms[self._call] = form
        else:
            self._forms.pop(self._call, None)

    def _changed(self):
        """ grey per field_states, errors and warnings of the shown partner while typing """
        if not self._call:
            return
        form = self.form_now()
        for field, enabled in rm.field_states(form).items():
            widget = self._widgets.get(field)
            if isinstance(widget, tk.Text):
                set_enabled(widget, enabled)
            elif widget is not None:
                widget.state(['!disabled'] if enabled else ['disabled'])
        new, errors = rm.collect(self._pms_cfg, self._call, form)
        self._show_lines(self._err_label, 'down', errors)
        self._show_lines(self._warn_label, 'wait', rm.warnings(new, self._call))

    def _show_lines(self, label, state: str, items):
        """ one line per item, symbol on each; without 'CALL · ' in front: the partner is the one shown """
        prefix = f"{self._call} · "
        lines = [line[len(prefix):] if line.startswith(prefix) else line
                 for line in (error_line(item, self._lang) for item in items)]
        if lines:
            show_state(label, state, ('\n' + STATE_SYMBOL[state] + ' ').join(lines))
        else:
            label.configure(text='')

    def show_field(self, field: str):
        """ window error path: 'CALL.field' -> that partner and the field """
        call, _sep, name = str(field).partition('.')
        if call and self._tree.exists(call) and call != self._call:
            self._select(call)
        widget = self._widgets.get(name)
        if widget is not None:
            try:
                widget.focus_set()
            except tk.TclError:
                pass                    # greyed or gone

    def take_draft(self, draft: dict) -> tuple:
        """ PRIO 87 R7: the route audit's routing rule 'dest -> partner' into the form of that partner
            (draft_model.route_form: known BBS behind it, out of its 'not' list, PN forward on). Nothing is
            saved; the sysop saves with the window or drops it with Cancel. -> (ok, reason key) """
        call, dest = draft.get('partner', ''), draft.get('dest', '')
        if not self._tree.exists(call):
            return False, dm.UNKNOWN
        if call != self._call and self._call and rm.collect(self._pms_cfg, self._call, self.form_now())[1]:
            # as the partner tab (Security-364 KANN): the shown partner has input errors - it stays shown with
            # them (its error line), the draft is not taken
            return False, 'bbs_draft_form_errors'
        if call != self._call:
            self._select(call)
        form, changed = dm.route_form(self.form_now(), dest)
        self._put(form)
        self._store()
        self._changed()
        return True, '' if changed else 'bbs_draft_already'

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        self._store()
        return bool(self._forms) or self._routing_now() != self._base or self._groups_ok() != self._groups_ok0

    def save_config(self) -> bool:
        """ every partner form into the window's config; a form with errors stays and is not taken """
        self._store()
        self.errors = []
        for call in list(self._forms):
            new, errors = rm.collect(self._pms_cfg, call, self._forms[call])
            if errors:
                self.errors += errors
                continue
            self._pms_cfg.clear()       # the window and the other tabs hold this dict: change it in place
            self._pms_cfg.update(new)
            self._forms.pop(call)
        if self._call:
            self._form0 = self._form_from_cfg(self._call)
            if self._call not in self._forms:
                self._put(self._form0)
            self._changed()
        return bool(self._forms) or self._routing_now() != self._base or self._groups_ok() != self._groups_ok0

    def saved(self):
        self._base = self._routing_now()
        self._groups_ok0 = self._groups_ok()

    def error_lines(self) -> list:
        return [error_line(err, self._lang) for err in self.errors]

    def destroy_win(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:     # window already gone: nothing left to cancel
                pass
            self._after_id = None
        self.destroy()
