"""
Settings tab "Web" (PRIO 21, B-0155, KOORDINATION>GUI-75): one sub-tab each for BBS-Web and System-Web.

Built from the central schema (cfg/schema/web.py): every field with label, unit and help (tooltip).
Logic in gui/settings/web_model.py (Tk-free). Local only: no remote path writes this section.
allow_plain (N51): off by default; for the System-Web a confirmation and a lasting red warning.
"""
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG  # noqa: F401  (the local mirror reads this module's POPT_CFG)
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx
from cfg.web_cfg import AREAS
from gui.gui_classes.guiCL_bind import trace_owned
from gui.gui_classes.guiCL_info import info_icon
from gui.routing.common import Tooltip
from gui.settings import web_model as wm
from gui.settings.port_settings.common import show_state
from gui.settings.settings_base import SettingsTab

ENTRY_WIDTH = {'host': 22, 'path': 28, 'list': 28, 'int': 8, 'float': 8, 'str': 22}
WRAP = 480                       # px: room for 10 % wider fonts at 1280x720 (user 22.12.)
# BBS web: what the web page offers, on an inner tab of its own, so the connection fits at 1280x720 with 10 %
# wider fonts and the plain text warning shown (user 22.12., settings without scroll bars)
FUNC_KEYS = ('reg_radio', 'reg_approve', 'aprs_map', 'converse', 'send', 'send_bulletins', 'map_tiles')
APPLY_POLL_MS = 100              # check of the apply worker (WEB-8)
SYS_NOTE_WRAP = 370              # px: System-Web note in the limits column (2/5 of the page at 1280x720)
FIELD_PADY = 1                   # px above/below a field row (GUI-2>WEB-2: the other ttk themes need the height)
ACC_ROWS = 9                     # accounts list: rows shown (the list scrolls, the page does not)
ACC_STATES = ('full', 'limited', 'off')
ACC_ERRORS = {'bad_call': 'web_acc_e_call', 'locked': 'web_acc_e_locked', 'busy': 'web_acc_e_busy',
              'error': 'web_acc_e_db'}


class WebSettings(SettingsTab):
    def __init__(self, tabctl, settings_win=None):
        SettingsTab.__init__(self, tabctl, settings_win)
        self._cfg = self.cfg_view().get_web_cfg()
        self._form = wm.form_from_cfg(self._cfg)
        self._vars = {area: {} for area in AREAS}
        self._plain_labels = {}
        self._map_label = None          # PRIO 66 O2: state of the offline tile source under map_tiles
        self._map_shown = None          # mode the map label shows (checked again only when it changes)
        self._start_labels = {}
        self._run_labels = {}
        self._apply_gen = 0             # newest save; an older apply result is not shown
        self._widgets = {area: {} for area in AREAS}
        self._tooltips = []
        self._inner_tabs = {}           # area -> inner notebook (BBS web: connection, functions, accounts)
        self._acc_tree = None           # gap audit A3/A4: BBS web accounts (web/sysop_accounts.py)
        self._acc_info = None
        self._acc_status = None
        self._acc_rows = {}             # tree item -> ('account' | 'open', call)
        self._acc_buttons = {}
        self._browse_buttons = {}       # (area, key) -> '…' button of a path field
        self._sys_note = None           # System-Web: where the login is set up (A27)
        self._sys_stage_info = None     # System-Web: ⓘ what stage A means (A29)
        self._acc_win = None            # the open account dialog (one at a time)

        # the foot first and at the bottom: never pushed out by a tall tab (GUI-2>WEB-2, the other ttk themes)
        foot = ttk.Frame(self)
        foot.pack(side='bottom', fill='x', padx=10, pady=(0, 4))
        areas = ttk.Notebook(self)
        areas.pack(fill='both', expand=True, padx=10, pady=(4, 2))     # user 22.12.: height for wider fonts
        for area in AREAS:
            areas.add(self._build_area(areas, area), text=f' {wm.area_title(area, self._lang)} ')
        ttk.Label(foot, text=self._get('web_restart_note'), wraplength=900, justify='left').pack(anchor='w')
        error_label = ttk.Label(foot, wraplength=900, justify='left')
        error_label.pack(anchor='w', pady=(4, 0))
        self.set_error_label(error_label)
        for area in AREAS:
            self._update_hints(area)
        self._sys_unavailable()
        self._sys_stage_a()
        self._show_run_state(self._web_status())

    # ------------------------------------------------------------------ build
    def _build_area(self, parent, area):
        """ One sub-tab: left connection and TLS (with the hints), right the limits. BBS web: the functions of the
        web page on an inner tab of their own (user 22.12., settings without scroll bars). """
        has_funcs = any(f['key'] in FUNC_KEYS for f in wm.fields(area))
        outer = page = ttk.Frame(parent, padding=(4, 2))
        funcs = None
        if has_funcs:
            inner = ttk.Notebook(outer)
            inner.pack(fill='both', expand=True)
            page = ttk.Frame(inner, padding=(4, 4))
            funcs = ttk.Frame(inner, padding=(10, 8))
            funcs.columnconfigure(1, weight=1)
            inner.add(page, text=f' {self._get("web_grp_conn")} ')
            inner.add(funcs, text=f' {self._get("web_grp_funcs")} ')
            if area == 'bbs':
                accounts = ttk.Frame(inner, padding=(10, 8))
                inner.add(accounts, text=f' {self._get("web_grp_accounts")} ')
                self._build_accounts(accounts)
            self._inner_tabs[area] = inner
        page.columnconfigure(0, weight=3, uniform='web')
        page.columnconfigure(1, weight=2, uniform='web')
        # GUI-2>WEB-2: in classic/clam/alt the connection column was up to 45 px too high at +10 % fonts -
        # less padding in the frames and the field rows (FIELD_PADY), the state lines closer
        conn = ttk.LabelFrame(page, text=self._get('web_grp_conn'), padding=(10, 3))
        conn.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        limits = ttk.LabelFrame(page, text=self._get('web_grp_limits'), padding=(10, 3))
        limits.grid(row=0, column=1, sticky='nsew')
        rows = {id(conn): 0, id(limits): 0, id(funcs): 0}
        for field in wm.fields(area):
            if field['key'] in FUNC_KEYS:
                frame = funcs
            elif field['type'] in ('int', 'float') and field['key'] != 'port':
                frame = limits
            else:
                frame = conn
            rows[id(frame)] = self._build_field(frame, area, field, rows[id(frame)])
        # the two state lines in the shorter column (GUI-2>WEB-2, measured on ws/ws2/vps at +10 %): BBS-Web - the
        # limits (about 100 px free, the connection column was the tallest); System-Web - the connection column
        # (its limits column holds the stage A note)
        state, wrap = (limits, SYS_NOTE_WRAP) if area == 'bbs' else (conn, WRAP)
        start = ttk.Label(state, wraplength=wrap, justify='left')
        start.grid(row=rows[id(state)], column=0, columnspan=3, sticky='w', pady=(4, 0))
        self._start_labels[area] = start
        run = ttk.Label(state, wraplength=wrap, justify='left')     # what the server really does (WEB-7)
        run.grid(row=rows[id(state)] + 1, column=0, columnspan=3, sticky='w', pady=(2, 0))
        self._run_labels[area] = run
        if area == 'sys':
            # gap audit R42 A29/A27: where the login is set up, and what stage A means - in the limits column; the
            # stage A text behind an ⓘ (GUI-2>WEB-2: as a paragraph it made the tab 7 px too high in classic FR;
            # the greyed fields carry it as tooltip too)
            box = ttk.Frame(limits)
            box.grid(row=rows[id(limits)], column=0, columnspan=3, sticky='w', pady=(3, 0))
            note = ttk.Label(box, wraplength=SYS_NOTE_WRAP - 24, justify='left', text=self._sys_login_hint())
            note.pack(side='left', anchor='n')
            self._sys_note = note
            self._sys_stage_info = None
            if wm.sys_stage_a():
                self._sys_stage_info = info_icon(box, self._get('web_sys_stage_a'))
                self._sys_stage_info.pack(side='left', anchor='n', padx=(6, 0))
        return outer

    def _build_field(self, frame, area, field, row) -> int:
        """ Label and widget of one schema field in row; returns the next free row. """
        frame.columnconfigure(1, weight=1)
        key, typ = field['key'], field['type']
        label = wm.text_of(field['label'], self._lang)
        value = self._form[area][key]
        if typ == 'bool':
            var = tk.BooleanVar(self, value=value)
            widget = ttk.Checkbutton(frame, text=label, variable=var,
                                     command=lambda a=area, k=key: self._on_bool(a, k))
            widget.grid(row=row, column=0, columnspan=3, sticky='w', pady=FIELD_PADY)
        elif typ == 'choice':
            ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=FIELD_PADY)
            var = tk.StringVar(self, value=value)
            names = wm.choice_names(field, self._lang)
            shown = tk.StringVar(self, value=dict(names).get(value, names[0][1]))
            widget = ttk.Combobox(frame, textvariable=shown, values=[n for _v, n in names], state='readonly',
                                  width=max(len(n) for _v, n in names) + 2)
            widget.grid(row=row, column=1, columnspan=2, sticky='w', pady=FIELD_PADY, padx=(6, 0))
            widget.bind('<<ComboboxSelected>>',
                        lambda _e, a=area, f=field, v=var, sh=shown: self._on_choice(a, f, v, sh))
        else:
            ttk.Label(frame, text=label + ':').grid(row=row, column=0, sticky='w', pady=FIELD_PADY)
            var = tk.StringVar(self, value=value)
            cell = ttk.Frame(frame)
            cell.grid(row=row, column=1, columnspan=2, sticky='we', pady=FIELD_PADY, padx=(6, 0))
            wide = typ in ('path', 'list', 'host')
            widget = ttk.Entry(cell, textvariable=var, width=ENTRY_WIDTH.get(typ, 22))
            widget.pack(side='left', fill='x' if wide else None, expand=wide)
            if field['unit']:
                ttk.Label(cell, text=field['unit']).pack(side='left', padx=(4, 0))
            if typ == 'path':
                browse = ttk.Button(cell, text='…', width=2, command=lambda a=area, k=key: self._browse(a, k))
                browse.pack(side='left', padx=(4, 0))
                self._browse_buttons[(area, key)] = browse
            trace_owned(self, var, 'write', lambda *_a, a=area: self._update_hints(a))
        self._vars[area][key] = var
        self._widgets[area][key] = widget
        self._tooltips.append(Tooltip(widget, wm.text_of(field['help'], self._lang)))
        row += 1
        if key == 'allow_plain':
            plain = ttk.Label(frame, wraplength=WRAP, justify='left')
            plain.grid(row=row, column=0, columnspan=3, sticky='w', padx=(20, 0), pady=(0, 4))
            plain.grid_remove()                     # shown only while allow_plain is on
            self._plain_labels[area] = plain
            row += 1
        if key == 'map_tiles':
            hint = ttk.Label(frame, wraplength=WRAP, justify='left')
            hint.grid(row=row, column=0, columnspan=3, sticky='w', padx=(20, 0), pady=(0, 4))
            hint.grid_remove()                      # shown only for 'folder' and 'mbtiles'
            self._map_label = hint
            row += 1
        return row

    # ------------------------------------------------------------------ events
    def _form_now(self) -> dict:
        return {area: {key: var.get() for key, var in self._vars[area].items()} for area in AREAS}

    def _on_bool(self, area, key):
        if key == 'allow_plain':
            var = self._vars[area][key]
            was_on = bool(self._form[area]['allow_plain'])
            if wm.needs_confirm(area, was_on, var.get()) and not self._confirm_plain(area):
                var.set(False)
        self._update_hints(area)

    def _on_choice(self, area, field, var, shown):
        names = wm.choice_names(field, self._lang)
        new = next((v for v, n in names if n == shown.get()), names[0][0])
        if wm.needs_choice_confirm(field['key'], var.get(), new) and not self._confirm_choice(field):
            shown.set(dict(names).get(var.get(), names[0][1]))
            return
        var.set(new)
        self._update_hints(area)

    def _confirm_choice(self, field) -> bool:
        """ map_tiles 'fetch' (PRIO 66 K3): the schema help says what happens; asked, default no. """
        try:
            return bool(messagebox.askyesno(wm.text_of(field['label'], self._lang),
                                            self._get('web_plain_confirm').format(
                                                wm.text_of(field['help'], self._lang)),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    def _confirm_plain(self, area) -> bool:
        warning = wm.plain_warning(area, {'allow_plain': True}, self._lang)[1]
        try:
            return bool(messagebox.askyesno(self._get('web_plain_confirm_title'),
                                            self._get('web_plain_confirm').format(warning),
                                            icon='warning', default='no', parent=self))
        except tk.TclError:
            return False

    def _browse(self, area, key):
        try:
            path = filedialog.askopenfilename(parent=self, filetypes=[('PEM', '*.pem *.crt *.key'), ('*', '*')])
        except tk.TclError:
            return
        if path:
            self._vars[area][key].set(path)

    def _update_hints(self, area):
        if area not in self._start_labels:
            return
        form_area = self._form_now()[area]
        plain = wm.plain_warning(area, form_area, self._lang)
        label = self._plain_labels.get(area)
        if label is not None:
            if plain:
                show_state(label, plain[0], plain[1])
                label.grid()
            else:
                label.configure(text='')
                label.grid_remove()
        if 'map_tiles' in form_area:
            self._update_map_hint(form_area['map_tiles'])
        if area == 'sys' and not wm.sys_available():
            show_state(self._start_labels[area], 'wait', self._get('web_sys_w4'))
            return
        hint = wm.start_hint(form_area)
        if hint:
            show_state(self._start_labels[area], hint[0], self._get(hint[1]))
        else:
            show_state(self._start_labels[area], 'off', self._get('web_hint_off'))

    def _update_map_hint(self, mode):
        """ PRIO 66 O2: is the offline tile source there (local reads only, checked when the choice changes). """
        if self._map_label is None or mode == self._map_shown:
            return
        self._map_shown = mode
        if mode not in wm.MAP_OFFLINE_MODES:
            self._map_label.configure(text='')
            self._map_label.grid_remove()
            return
        # the core looks at the source (CONFIG-95 F5: map.tile_source); the answer may come later
        job = core_link.query_then(self, 'map.tile_source', lambda ok, _err, ans: self._map_answer(mode, ok, ans),
                                   mode=mode)
        if not job:
            self._show_map_hint(wm.map_source_unchecked(mode, self._lang))

    def _map_answer(self, mode, ok, answer):
        if mode != self._map_shown:
            return                          # the choice changed meanwhile: its own answer follows
        self._show_map_hint(wm.map_source_hint(mode, self._lang, info_fn=lambda _m: answer if ok else None))

    def _show_map_hint(self, hint):
        try:
            show_state(self._map_label, hint[0], hint[1])
            self._map_label.grid()
        except tk.TclError:
            pass                            # the tab closed meanwhile

    # ------------------------------------------------------------------ accounts (gap audit R42 A3/A4)
    def _build_accounts(self, frame):
        """ BBS web accounts and open radio codes: approve, limit, switch off, remove, set up / new password.
        Changes go at once (no Save), each through web/sysop_accounts in a worker thread (PBKDF2, user DB). """
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self._acc_info = ttk.Label(frame, wraplength=WRAP + 360, justify='left')
        self._acc_info.grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 6))
        cols = ('call', 'state', 'pw')
        tree = ttk.Treeview(frame, columns=cols, show='headings', height=ACC_ROWS, selectmode='browse')
        for col, key, width in (('call', 'web_acc_col_call', 110), ('state', 'web_acc_col_state', 300),
                                ('pw', 'web_acc_col_pw', 130)):
            tree.heading(col, text=self._get(key), anchor='w')
            tree.column(col, width=width, anchor='w', stretch=col == 'state')
        tree.grid(row=1, column=0, sticky='nsew')
        bar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        bar.grid(row=1, column=1, sticky='ns')
        tree.configure(yscrollcommand=bar.set)
        tree.bind('<<TreeviewSelect>>', lambda _e: self._acc_buttons_state())
        self._acc_tree = tree
        buttons = ttk.Frame(frame)
        buttons.grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        # two rows (GUI-2>WEB-1: in one row the seventh button was cut by up to 41 px in the classic and clam
        # themes): the selected account above, the list below
        for row, items in enumerate((
                (('full', 'web_acc_btn_full', lambda: self._acc_set_state('full')),
                 ('limited', 'web_acc_btn_limit', lambda: self._acc_set_state('limited')),
                 ('off', 'web_acc_btn_off', lambda: self._acc_set_state('off')),
                 ('reset', 'web_acc_btn_reset', self._acc_reset)),
                (('cancel', 'web_acc_btn_cancel', self._acc_cancel_open),
                 ('new', 'web_acc_btn_new', self._acc_dialog),
                 ('refresh', 'web_acc_btn_refresh', self._acc_refresh)))):
            line = ttk.Frame(buttons)
            line.grid(row=row, column=0, sticky='w', pady=(0 if row == 0 else 4, 0))
            for name, key, command in items:
                button = ttk.Button(line, text=self._get(key), command=command)
                button.pack(side='left', padx=(0, 4))
                self._acc_buttons[name] = button
        self._acc_status = ttk.Label(frame, wraplength=WRAP + 360, justify='left')
        self._acc_status.grid(row=3, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self._acc_buttons_state()
        self.after_idle(self._acc_refresh)

    def _acc_selected(self):
        """ -> ('account' | 'open', call) of the chosen row, or None """
        if self._acc_tree is None:
            return None
        sel = self._acc_tree.selection()
        return self._acc_rows.get(sel[0]) if sel else None

    def _acc_buttons_state(self):
        chosen = self._acc_selected()
        kind = chosen[0] if chosen else ''
        for name, button in self._acc_buttons.items():
            if name in ACC_STATES or name == 'reset':
                on = kind == 'account'
            elif name == 'cancel':
                on = kind == 'open'
            else:
                on = True
            button.state(['!disabled'] if on else ['disabled'])

    def _acc_bg(self, work, done):
        """ work() in a worker thread (never Tk), done(result) in the Tk thread; an error is a result of None """
        box = {}

        def run():
            try:
                box['result'] = work()
            except Exception as ex:     # noqa: BLE001 - shown as an error line; only the kind, never arguments
                logger.warning(f'Settings Web: account change failed ({type(ex).__name__})')
                box['result'] = None
        worker = threading.Thread(target=run, name='WebAccounts', daemon=True)
        worker.start()
        self.after(APPLY_POLL_MS, self._acc_poll, worker, box, done)
        return worker

    def _acc_poll(self, worker, box, done):
        try:
            if not self.winfo_exists():
                return
            if worker.is_alive():
                self.after(APPLY_POLL_MS, self._acc_poll, worker, box, done)
                return
        except tk.TclError:
            return
        done(box.get('result'))

    @staticmethod
    def _acc_module():
        try:
            from web import sysop_accounts
        except ImportError:
            return None
        return sysop_accounts

    def _acc_refresh(self):
        mod = self._acc_module()
        if mod is None or self._acc_tree is None:
            return None
        return self._acc_bg(mod.overview, self._acc_show)

    def _acc_state_text(self, state: str) -> str:
        return self._get('web_acc_' + state) if state in ACC_STATES else state

    def _acc_show(self, view):
        tree = self._acc_tree
        try:
            if tree is None or not tree.winfo_exists():
                return
        except tk.TclError:
            return
        chosen = self._acc_selected()
        tree.delete(*tree.get_children())
        self._acc_rows = {}
        view = view if isinstance(view, dict) else {}
        for acc in view.get('accounts') or ():
            state = self._acc_state_text(acc.get('state', ''))
            if acc.get('blocked'):
                state += ' · ' + self._get('web_acc_blocked')
            item = tree.insert('', 'end', values=(acc.get('call', ''), state, acc.get('pw_set', '')))
            self._acc_rows[item] = ('account', acc.get('call', ''))
        for reg in view.get('open') or ():
            item = tree.insert('', 'end', values=(reg.get('call', ''), self._get('web_acc_open').format(
                reg.get('minutes', 0), reg.get('ip', '')), ''))
            self._acc_rows[item] = ('open', reg.get('call', ''))
        for item, row in self._acc_rows.items():
            if row == chosen:
                tree.selection_set(item)
                break
        self._acc_info.configure(text=self._get('web_acc_running' if view.get('running') else 'web_acc_stopped'))
        if not self._acc_rows:
            self._acc_status.configure(text=self._get('web_acc_none'))
        self._acc_buttons_state()

    def _acc_need(self, kind: str):
        chosen = self._acc_selected()
        if not chosen or chosen[0] != kind:
            self._acc_status.configure(text=self._get('web_acc_select'))
            return None
        return chosen[1]

    def _acc_done(self, call: str, result):
        """ result: True / '' = done; False / None / error key = not changed. Then the list again. """
        if result is True or result == '':
            show_state(self._acc_status, 'up', self._get('web_acc_saved').format(call))
        else:
            if isinstance(result, str) and result.startswith('web_pw'):
                why = self._get('web_acc_e_pw')
            elif isinstance(result, str) and result in ACC_ERRORS:
                why = self._get(ACC_ERRORS[result])
            else:
                why = self._get('web_acc_e_db')
            show_state(self._acc_status, 'down', self._get('web_acc_failed').format(call, why))
        self._acc_refresh()

    def _acc_set_state(self, state: str):
        mod, call = self._acc_module(), self._acc_need('account')
        if mod is None or not call:
            return None
        return self._acc_bg(lambda: mod.set_state(call, state), lambda res: self._acc_done(call, res))

    def _acc_reset(self, ask=True):
        mod, call = self._acc_module(), self._acc_need('account')
        if mod is None or not call:
            return None
        if ask:
            try:
                if not messagebox.askyesno(self._get('web_grp_accounts'), self._get('web_acc_reset_ask').format(call),
                                           icon='warning', default='no', parent=self):
                    return None
            except tk.TclError:
                return None
        return self._acc_bg(lambda: mod.reset(call), lambda res: self._acc_done(call, res))

    def _acc_cancel_open(self):
        mod, call = self._acc_module(), self._acc_need('open')
        if mod is None or not call:
            return None
        return self._acc_bg(lambda: mod.cancel_open(call), lambda res: self._acc_done(call, res))

    def _acc_create(self, call: str, password: str, again: str, state: str):
        """ -> worker or None; the two passwords must match (checked here, before any work) """
        mod = self._acc_module()
        call = (call or '').strip().upper()
        if mod is None:
            return None
        if password != again:
            show_state(self._acc_status, 'down', self._get('web_acc_mismatch'))
            return None
        return self._acc_bg(lambda: mod.create(call, password, state), lambda res: self._acc_done(call, res))

    def _acc_dialog(self):
        """ call (the chosen row as default), password twice, level; the password is never shown """
        chosen = self._acc_selected()
        try:
            if self._acc_win is not None and self._acc_win.winfo_exists():
                self._acc_win.lift()            # one dialog: the open one comes to the front (GUI>WEB-8)
                self._acc_win.focus_set()
                return
            win = tk.Toplevel(self)
        except tk.TclError:
            return
        self._acc_win = win
        win.title(self._get('web_acc_dlg_title'))
        win.transient(self.winfo_toplevel())
        win.resizable(False, False)
        body = ttk.Frame(win, padding=12)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text=self._get('web_acc_dlg_note'), wraplength=380, justify='left').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        win_note = ttk.Label(body, text='', wraplength=380, justify='left')
        call_var = tk.StringVar(win, value=chosen[1] if chosen else '')
        pw_var, again_var = tk.StringVar(win), tk.StringVar(win)
        names = [(s, self._acc_state_text(s)) for s in ('full', 'limited')]
        level = tk.StringVar(win, value=names[0][1])
        rows = ((self._get('web_acc_col_call'), ttk.Entry(body, textvariable=call_var, width=14)),
                (self._get('web_acc_pw'), ttk.Entry(body, textvariable=pw_var, show='•', width=30)),
                (self._get('web_acc_pw2'), ttk.Entry(body, textvariable=again_var, show='•', width=30)),
                (self._get('web_acc_level'), ttk.Combobox(body, textvariable=level, state='readonly', width=16,
                                                          values=[n for _s, n in names])))
        for i, (text, widget) in enumerate(rows, start=1):
            ttk.Label(body, text=text + ':').grid(row=i, column=0, sticky='w', pady=FIELD_PADY)
            widget.grid(row=i, column=1, sticky='w', pady=FIELD_PADY, padx=(6, 0))
        win_note.grid(row=len(rows) + 1, column=0, columnspan=2, sticky='w')
        buttons = ttk.Frame(body)
        buttons.grid(row=len(rows) + 2, column=0, columnspan=2, sticky='e', pady=(10, 0))

        def ok():
            state = next((s for s, n in names if n == level.get()), 'full')
            if pw_var.get() != again_var.get():     # stays open with a note, both fields emptied (GUI>WEB-8)
                pw_var.set('')
                again_var.set('')
                show_state(win_note, 'down', self._get('web_acc_mismatch'))
                rows[1][1].focus_set()
                return
            self._acc_create(call_var.get(), pw_var.get(), again_var.get(), state)
            pw_var.set('')
            again_var.set('')
            win.destroy()
        ttk.Button(buttons, text=self._get('web_acc_ok'), command=ok).pack(side='left', padx=(0, 4))
        ttk.Button(buttons, text=self._get('web_acc_abort'), command=win.destroy).pack(side='left')
        rows[0 if not chosen else 1][1].focus_set()
        win.bind('<Escape>', lambda _e: win.destroy())

    # ------------------------------------------------------------------ running state (KOORDINATION>WEB-7)
    def _sys_unavailable(self):
        """ System-Web not built yet (W4): its switch greyed out with a note instead of silently doing nothing. """
        if wm.sys_available():
            return
        widget = self._widgets['sys'].get('enabled')
        if widget is not None:
            widget.state(['disabled'])
            self._tooltips.append(Tooltip(widget, self._get('web_sys_w4')))
        show_state(self._start_labels['sys'], 'wait', self._get('web_sys_w4'))

    def _sys_login_hint(self) -> str:
        """ 'Set up the login: User database › Remote rights › System web (sysop access) (...)' - the path from
        the names the user DB window shows, so it follows them in every language (KOORDINATION>WEB-17 NIT) """
        from fnc.str_fnc import get_strTab
        parts = [self._get('user_db'), self._get('remote_rights')]
        title = get_strTab('sysweb_title', self._lang, warning=False)
        parts.append(title if title != 'sysweb_title' else 'System-Web')
        return self._get('web_sys_login_hint').format(' › '.join(parts))

    def _sys_stage_a(self):
        """ A29: TLS, proxy and allowed hosts do nothing while the System-Web is for this computer only """
        if not wm.sys_stage_a():
            return
        for key in wm.SYS_STAGE_A_FIXED:
            for widget in (self._widgets['sys'].get(key), self._browse_buttons.get(('sys', key))):
                if widget is not None:
                    widget.state(['disabled'])
                    self._tooltips.append(Tooltip(widget, self._get('web_sys_stage_a')))

    @staticmethod
    def _web_status():
        try:
            from web.service import get_web_service
        except ImportError:
            return None
        service = get_web_service()
        if service is None:
            return None
        try:
            return service.status()
        except Exception:
            return None

    def _show_run_state(self, status):
        form = self._form_now()
        for area, label in self._run_labels.items():
            state = wm.run_state(None if status is None else status.get(area), bool(form[area].get('enabled')))
            if state is None:
                label.configure(text='')
            else:
                show_state(label, state[0], self._get(state[1]).format(state[2]))

    def _apply_web(self, old: dict, new: dict):
        """ After saving: the web server takes the settings at once; warn about plain text in the network. """
        self._start_apply()
        self._warn_plain(old, new)

    def _start_apply(self):
        """ the web server takes the stored settings (worker thread); the tab shows the result if still open """
        try:
            from web.service import apply_web
        except ImportError:
            apply_web = None
        try:
            if apply_web is None:
                self._show_run_state(None)
                return
            # stopping a listener can take up to ~2 s: never in the Tk thread (KOORDINATION>WEB-8)
            self._apply_gen += 1
            box = {'gen': self._apply_gen}
            worker = threading.Thread(target=self._apply_worker, args=(apply_web, box), name='WebApply', daemon=True)
            worker.start()
            self.after(APPLY_POLL_MS, self._apply_poll, box, worker)
        except tk.TclError:             # window closed with OK meanwhile: the web server applies anyway
            pass

    def _warn_plain(self, old: dict, new: dict):
        plain = [a for a in wm.plain_on_net(new) if a not in wm.plain_on_net(old)]
        if plain:
            areas = ', '.join(wm.area_title(a, self._lang) for a in plain)
            try:
                messagebox.showwarning(self._get('web_plain_saved_title'),
                                       self._get('web_plain_saved').format(areas), parent=self)
            except tk.TclError:
                pass

    @staticmethod
    def _apply_worker(apply_web, box: dict):
        """ Worker thread: only web.service, no Tk. apply_web never raises; the guard is for a stub. """
        try:
            box['status'] = apply_web()
        except Exception:
            box['status'] = None

    def _apply_poll(self, box: dict, worker):
        """ Tk thread: shows the result once the worker is done; an older save's result is dropped. """
        try:
            if not self.winfo_exists():
                return
            if worker.is_alive():
                self.after(APPLY_POLL_MS, self._apply_poll, box, worker)
                return
        except tk.TclError:             # window closed meanwhile: the web server applied anyway
            return
        if box['gen'] == self._apply_gen:
            self._show_run_state(box.get('status'))

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        return wm.has_changes(self.cfg_view().get_web_cfg(), self._form_now())

    def save_config(self) -> bool:
        with cfg_tx(self) as tx:
            # the transaction's view: the remote GUI page writes the same section (its area gui) in one save
            old = tx.get_web_cfg()
            new, self.errors = wm.collect(old, self._form_now(), self._lang)
            self.show_errors()
            if self.errors or new == old:
                return False
            tx.set_web_cfg(new)
            tx.on_done(lambda _failed: self._start_apply())     # the web server reads the stored config
        self._cfg = new
        self._form = wm.form_from_cfg(new)
        self._warn_plain(old, new)
        return True
