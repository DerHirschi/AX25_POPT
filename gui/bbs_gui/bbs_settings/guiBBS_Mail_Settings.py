"""
BBS settings, tab "Mail-Server" (KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 9; NNTP since R58, BBS-141,
bbs_nntp.md 9): the POP3 and the NNTP server of the box and the mail access / mail password of users (one for
both). Through the facade only (bbs.mailsrv_*, bbs_link); no scroll bar, no sub-tab, fits 1280x720 and 1536x810.

The settings are not part of the BBS config of the window: OK / Save of the window send them with
bbs.mailsrv_apply when they changed (checked here first with the same rules as the core, bbs.mail_server.cfg_apply),
only after the window's own check and bbs.cfg_apply went through (save_own, BBS-hunt R65).
Mail access and password are actions of their own (buttons), at once. The password fields are emptied after every
try; the password goes only into the command argument 'password' (the facade redacts it, never logged).
"""
import tkinter as tk
from tkinter import ttk

from cfg.mail_srv_cfg import (GROUP_CASES, NNTP_NUMBERS, POP3_NUMBERS, check_nntp, check_pop3, getNew_nntp_cfg,
                              getNew_pop3_cfg)
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings.bbs_link import when_done
from gui.gui_classes.guiCL_tooltip import attach_texts

NUM_FIELDS = ('max_conn', 'max_conn_ip', 'max_msgs', 'max_size', 'idle_auth', 'idle_trans')
# NNTP: the numbers in one row; max_size and render_budget keep their defaults here (config file)
NNTP_NUM_FIELDS = ('max_conn', 'max_conn_ip', 'max_conn_call', 'max_over', 'idle_auth', 'idle_trans')
NNTP_TEXT_FIELDS = ('bind', 'tls_cert', 'tls_key', 'group_prefix')
KB = 1024
CASE_TEXTS = ('afu', 'AFU')          # GROUP_CASES lower / upper: the example rubric as shown


class BBSMailSrvSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._lang = POPT_CFG.get_guiCFG_language()
        self._getTabStr = lambda key: get_strTab(key, self._lang)
        get_link = getattr(root_win, 'get_bbs_link', None)
        self._link = get_link() if callable(get_link) else None
        self._cfg = getNew_pop3_cfg()           # what the core has; the form is compared with it
        self._ncfg = getNew_nntp_cfg()
        self._loaded = False
        self.errors = []
        self.save_note = ''
        self._vars = {}
        self._nvars = {}
        self._tips = []
        self._build()
        self._fill(self._cfg)
        self._fill_nntp(self._ncfg)
        self.reload()

    # ------------------------------------------------------------------ layout
    def _build(self):
        t = self._getTabStr
        self._state = ttk.Label(self, text='', anchor=tk.W, justify=tk.LEFT)
        self._state.pack(side=tk.TOP, fill=tk.X, padx=10, pady=(4, 0))
        self._follow_width(self, self._state, 24)
        body = ttk.Frame(self)
        body.pack(side=tk.TOP, fill=tk.X, padx=10)
        srv = ttk.LabelFrame(body, text=t('mailsrv_pop3'))
        srv.grid(row=0, column=0, sticky='nsew', padx=(0, 8), pady=2)
        lim = ttk.LabelFrame(body, text=t('mailsrv_limits'))
        lim.grid(row=0, column=1, sticky='nsew', pady=2)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1)

        v = self._vars
        v['on'] = tk.BooleanVar(self)
        v['bind'] = tk.StringVar(self)
        v['port'] = tk.StringVar(self)
        top = ttk.Frame(srv)
        top.grid(row=1, column=0, columnspan=4, sticky=tk.W, padx=6, pady=(2, 1))
        ttk.Checkbutton(top, text=t('mailsrv_on'), variable=v['on']).pack(side=tk.LEFT)
        ttk.Label(top, text=t('mailsrv_bind')).pack(side=tk.LEFT, padx=(12, 2))
        self._tip(ttk.Entry(top, textvariable=v['bind'], width=18), 'bind').pack(side=tk.LEFT)
        ttk.Label(top, text=t('mailsrv_port')).pack(side=tk.LEFT, padx=(12, 2))
        self._tip(ttk.Spinbox(top, from_=0, to=65535, width=7, textvariable=v['port']), 'port').pack(side=tk.LEFT)
        tls = ttk.Frame(srv)                    # certificate and key in one row
        tls.grid(row=2, column=0, columnspan=4, sticky='we', padx=6, pady=1)
        for key in ('tls_cert', 'tls_key'):
            v[key] = tk.StringVar(self)
            ttk.Label(tls, text=t('mailsrv_' + key)).pack(side=tk.LEFT, padx=(0 if key == 'tls_cert' else 10, 2))
            self._tip(ttk.Entry(tls, textvariable=v[key], width=14), key).pack(side=tk.LEFT, fill=tk.X, expand=True)
        v['allow_plain'] = tk.BooleanVar(self)
        self._tip(ttk.Checkbutton(srv, text=t('mailsrv_allow_plain'), variable=v['allow_plain'],
                                  command=self._plain_note), 'allow_plain') \
            .grid(row=4, column=0, columnspan=4, sticky=tk.W, padx=6, pady=2)
        self._plain_lbl = ttk.Label(srv, text='', justify=tk.LEFT)
        self._plain_lbl.grid(row=5, column=0, columnspan=4, sticky='we', padx=6)
        self._plain_lbl.grid_remove()          # only with its text: an empty line costs a row of the tab
        self._follow_width(srv, self._plain_lbl, 12)
        v['dele_mode'] = tk.StringVar(self, value='trash')
        dele = ttk.Frame(srv)
        dele.grid(row=6, column=0, columnspan=4, sticky=tk.W, padx=6, pady=(1, 3))
        ttk.Label(dele, text=t('mailsrv_dele')).pack(side=tk.LEFT)
        for mode in ('trash', 'read'):
            self._tip(ttk.Radiobutton(dele, text=t('mailsrv_dele_' + mode), value=mode, variable=v['dele_mode']),
                      'dele_' + mode).pack(side=tk.LEFT, padx=(6, 0))
        srv.columnconfigure(1, weight=1)

        for row, key in enumerate(NUM_FIELDS):
            v[key] = tk.StringVar(self)
            _default, low, high = POP3_NUMBERS[key]
            if key == 'max_size':
                low, high = low // KB, high // KB
            ttk.Label(lim, text=t('mailsrv_' + key)).grid(row=row, column=0, sticky=tk.W, padx=6, pady=1)
            self._tip(ttk.Spinbox(lim, from_=low, to=high, width=7, textvariable=v[key]), key) \
                .grid(row=row, column=1, sticky=tk.W, padx=(0, 6))
        self._build_nntp(body)
        self._build_users()

    def _build_nntp(self, body):
        """ the NNTP server (bulletins as newsgroups, read only): a compact frame under POP3 - the settings left in
        three rows, plain login and the numbers right (three rows of two); no sub-tab, no scroll bar """
        t = self._getTabStr
        frm = ttk.LabelFrame(body, text=t('mailsrv_nntp'))
        frm.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=(0, 2))
        left, right = ttk.Frame(frm), ttk.Frame(frm)
        left.grid(row=0, column=0, sticky='nsew', padx=6, pady=(0, 2))
        right.grid(row=0, column=1, sticky='ne', padx=6, pady=(0, 2))
        frm.columnconfigure(0, weight=1)
        v = self._nvars
        v['on'] = tk.BooleanVar(self)
        v['allow_plain'] = tk.BooleanVar(self)
        self._case_var = tk.StringVar(self, CASE_TEXTS[0])
        for key in NNTP_TEXT_FIELDS + ('port', 'hide_rubrics'):
            v[key] = tk.StringVar(self)
        ttk.Checkbutton(left, text=t('mailsrv_nntp_on'), variable=v['on']).grid(row=0, column=0, sticky=tk.W)
        ttk.Label(left, text=t('mailsrv_bind')).grid(row=0, column=1, sticky=tk.W, padx=(10, 2))
        self._tip(ttk.Entry(left, textvariable=v['bind'], width=10), 'bind').grid(row=0, column=2, sticky='we')
        ttk.Label(left, text=t('mailsrv_port')).grid(row=0, column=3, sticky=tk.W, padx=(10, 2))
        self._tip(ttk.Spinbox(left, from_=0, to=65535, width=7, textvariable=v['port']), 'nntp_port') \
            .grid(row=0, column=4, sticky=tk.W)
        self._tip(ttk.Checkbutton(right, text=t('mailsrv_nntp_plain'), variable=v['allow_plain'],
                                  command=self._plain_note), 'allow_plain') \
            .grid(row=0, column=0, columnspan=4, sticky=tk.W)
        # small widths: the entries grow with the window (expand), the fit test at +10 % fonts needs the room
        for row, pairs in ((1, (('group_prefix', 'nntp_group_prefix', 6), ('hide_rubrics', 'hide_rubrics', 8))),
                           (2, (('tls_cert', 'tls_cert', 6), ('tls_key', 'tls_key', 6)))):
            line = ttk.Frame(left)
            line.grid(row=row, column=0, columnspan=5, sticky='we', pady=1)
            for n, (key, tip, width) in enumerate(pairs):
                ttk.Label(line, text=t('mailsrv_' + key)).pack(side=tk.LEFT, padx=(8 if n else 0, 2))
                entry = ttk.Entry(line, textvariable=v[key], width=width)
                self._tip(entry, tip).pack(side=tk.LEFT, fill=tk.X, expand=n == 1 or key == 'tls_cert')
                if key == 'group_prefix':       # R68: afu / AFU right after the prefix: the value is its own label,
                    # the tip explains it (no label: at +10 % fonts the row was 25 px too wide, R68 full run)
                    self._case_box = ttk.Combobox(line, textvariable=self._case_var, values=CASE_TEXTS, width=4,
                                                  state='readonly')
                    self._tip(self._case_box, 'nntp_group_case').pack(side=tk.LEFT, padx=(2, 0))
        left.columnconfigure(2, weight=1)
        for n, key in enumerate(NNTP_NUM_FIELDS):
            v[key] = tk.StringVar(self)
            _default, low, high = NNTP_NUMBERS[key]
            row, col = 1 + n // 2, (n % 2) * 2
            ttk.Label(right, text=t('mailsrv_' + key)).grid(row=row, column=col, sticky=tk.W, padx=(0 if col == 0
                                                                                                  else 8, 2))
            self._tip(ttk.Spinbox(right, from_=low, to=high, width=5, textvariable=v[key]), 'nntp_' + key) \
                .grid(row=row, column=col + 1, sticky=tk.W, pady=1)

    def _build_users(self):
        t = self._getTabStr
        usr = ttk.LabelFrame(self, text=t('mailsrv_users'))
        usr.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=(2, 4))
        form = ttk.Frame(usr)
        form.pack(side=tk.LEFT, anchor=tk.N, padx=6, pady=2)
        self._call_var = tk.StringVar(self)
        self._pw1, self._pw2 = tk.StringVar(self), tk.StringVar(self)
        # three rows (R58: the NNTP section took the room): call + access, the two password fields, their buttons
        ttk.Label(form, text=t('mailsrv_user_call')).grid(row=0, column=0, sticky=tk.W)
        acc = ttk.Frame(form)
        acc.grid(row=0, column=1, sticky=tk.W)
        ttk.Entry(acc, textvariable=self._call_var, width=12).pack(side=tk.LEFT)
        ttk.Button(acc, text=t('mailsrv_access_on'), command=lambda: self._access(True)).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(acc, text=t('mailsrv_access_off'), command=lambda: self._access(False)).pack(side=tk.LEFT, padx=4)
        ttk.Label(form, text=t('mailsrv_pw_new')).grid(row=1, column=0, sticky=tk.W)
        pws = ttk.Frame(form)
        pws.grid(row=1, column=1, sticky=tk.W, pady=1)
        ttk.Entry(pws, textvariable=self._pw1, show='*', width=12).pack(side=tk.LEFT)
        ttk.Label(pws, text=t('mailsrv_pw_again')).pack(side=tk.LEFT, padx=(6, 2))
        ttk.Entry(pws, textvariable=self._pw2, show='*', width=12).pack(side=tk.LEFT)
        pwb = ttk.Frame(form)
        pwb.grid(row=2, column=1, sticky=tk.W)
        ttk.Button(pwb, text=t('mailsrv_pw_set'), command=self._set_pw).pack(side=tk.LEFT)
        ttk.Button(pwb, text=t('mailsrv_pw_clear'), command=self._clear_pw).pack(side=tk.LEFT, padx=4)
        right = ttk.Frame(usr)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=4)
        # the answer line under the list (the list gives way): never below the form, which has no room left
        self._user_msg = ttk.Label(right, text='', justify=tk.LEFT)
        self._user_msg.pack(side=tk.BOTTOM, fill=tk.X)
        self._follow_width(right, self._user_msg, 4)
        # GUI-340 items 3/4: a Treeview with columns as the other BBS tabs, and a scroll bar (lists may scroll)
        box = ttk.Frame(right)
        box.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._list = ttk.Treeview(box, columns=USER_COLS, show='headings', height=4, selectmode='browse')
        for col, width in zip(USER_COLS, (110, 90, 90)):
            self._list.heading(col, text=t('mailsrv_col_' + col), anchor=tk.W)
            self._list.column(col, width=width, minwidth=60, stretch=True, anchor=tk.W)
        bar = ttk.Scrollbar(box, orient=tk.VERTICAL, command=self._list.yview)
        self._list.configure(yscrollcommand=bar.set)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self._list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._list.bind('<<TreeviewSelect>>', self._pick_user)
        self._rows = []

    @staticmethod
    def _follow_width(frame, label, pad: int):
        """ GUI-340 item 6: the label wraps at the width of its frame, as the other tabs (no fixed wraplength) """
        frame.bind('<Configure>', lambda e: label.configure(wraplength=max(120, e.width - pad)), add='+')

    def _tip(self, widget, key: str):
        """ GUI-340 item 5: the tooltip mailsrv_tip_<key> of a technical field; returns the widget """
        text = self._getTabStr('mailsrv_tip_' + key)
        if text and not text.startswith('mailsrv_tip_'):
            self._tips.append(attach_texts(widget, text))
        return widget

    # ------------------------------------------------------------------ form
    def _fill(self, cfg: dict):
        for key in ('on', 'allow_plain'):
            self._vars[key].set(bool(cfg.get(key)))
        for key in ('bind', 'tls_cert', 'tls_key', 'dele_mode'):
            self._vars[key].set(str(cfg.get(key, '')))
        self._vars['port'].set(str(cfg.get('port', 0)))
        for key in NUM_FIELDS:
            value = int(cfg.get(key, POP3_NUMBERS[key][0]))
            self._vars[key].set(str(value // KB if key == 'max_size' else value))
        self._plain_note()

    def _fill_nntp(self, cfg: dict):
        for key in ('on', 'allow_plain'):
            self._nvars[key].set(bool(cfg.get(key)))
        for key in NNTP_TEXT_FIELDS:
            self._nvars[key].set(str(cfg.get(key, '')))
        self._nvars['port'].set(str(cfg.get('port', 0)))
        self._nvars['hide_rubrics'].set(' '.join(cfg.get('hide_rubrics') or ()))
        self._case_var.set(CASE_TEXTS[1] if cfg.get('group_case') == 'upper' else CASE_TEXTS[0])
        for key in NNTP_NUM_FIELDS:
            self._nvars[key].set(str(int(cfg.get(key, NNTP_NUMBERS[key][0]))))
        self._plain_note()

    def nntp_form(self) -> dict:
        """ the NNTP values of the form; hide_rubrics: words separated by blanks or commas, in capitals """
        v = self._nvars
        out = {key: bool(v[key].get()) for key in ('on', 'allow_plain')}
        for key in NNTP_TEXT_FIELDS:
            out[key] = v[key].get().strip()
        out['group_case'] = GROUP_CASES[CASE_TEXTS.index(self._case_var.get())] \
            if self._case_var.get() in CASE_TEXTS else 'lower'
        out['hide_rubrics'] = sorted({w for w in v['hide_rubrics'].get().replace(',', ' ').upper().split()})
        for key in ('port',) + NNTP_NUM_FIELDS:
            text = v[key].get().strip()
            try:
                out[key] = int(text)
            except ValueError:
                out[key] = text
        return out

    def form(self) -> dict:
        """ the values of the form; a field that is no number stays text (the check names it) """
        out = {key: bool(self._vars[key].get()) for key in ('on', 'allow_plain')}
        for key in ('bind', 'tls_cert', 'tls_key', 'dele_mode'):
            out[key] = self._vars[key].get().strip()
        for key in ('port',) + NUM_FIELDS:
            text = self._vars[key].get().strip()
            try:
                value = int(text)
            except ValueError:
                out[key] = text
                continue
            out[key] = value * KB if key == 'max_size' else value
        return out

    def _plain_note(self):
        """ the warning under POP3: for every server with a plain login from outside """
        plain = self._vars['allow_plain'].get() or ('allow_plain' in self._nvars and self._nvars['allow_plain'].get())
        self._plain_lbl.configure(text=self._getTabStr('mailsrv_warn_plain') if plain else '')
        if plain:
            self._plain_lbl.grid()
        else:
            self._plain_lbl.grid_remove()

    # ------------------------------------------------------------------ the window's OK / Save
    def _pop3_changed(self) -> bool:
        return self.form() != {k: self._cfg.get(k) for k in self.form()}

    def _nntp_changed(self) -> bool:
        return self.nntp_form() != {k: self._ncfg.get(k) for k in self.nntp_form()}

    def has_changes(self) -> bool:
        return self._loaded and (self._pop3_changed() or self._nntp_changed())

    def save_config(self):
        """ checked here (both servers, also the port of the other one); nothing is sent here - save_own sends each
        changed server with its own bbs.mailsrv_apply after the window's apply (BBS-hunt R65) """
        self.errors = []
        if not self.has_changes():
            return
        pop3, nntp = dict(self._cfg, **self.form()), dict(self._ncfg, **self.nntp_form())
        if self._pop3_changed():
            self.errors += [(field, key, '') for field, key in check_pop3(pop3, nntp)]
        if self._nntp_changed():
            self.errors += [('nntp:' + field, key, '') for field, key in check_nntp(nntp, pop3)]

    def save_own(self, done):
        """ BBS-hunt R65: the window's checks and bbs.cfg_apply went through - now each changed server goes with its
        own bbs.mailsrv_apply. done(ok, text) once all answered (at once when nothing changed); a refused or failed
        apply: its text, the window stays open """
        parts = []
        if self._link is not None and self.has_changes():
            if self._pop3_changed():
                parts.append(({'pop3': self.form()}, ''))
            if self._nntp_changed():
                parts.append(({'nntp': self.nntp_form()}, 'nntp:'))
        if not parts:
            done(True)
            return
        left, failed = [len(parts)], []

        def answer(res, prefix):
            text = self._applied(res, prefix)
            if text:
                failed.append(text)
            left[0] -= 1
            if not left[0]:
                done(not failed, '; '.join(failed))
        for cfg, prefix in parts:
            when_done(self, self._link.request('bbs.mailsrv_apply', cfg=cfg), lambda res, p=prefix: answer(res, p))

    def error_lines(self) -> list:
        return self._lines(self.errors)

    def _lines(self, errors) -> list:
        out = []
        for field, key, _value in errors:
            name, nntp = (field[5:], True) if field.startswith('nntp:') else (field, False)
            known = name in (self._nvars if nntp else self._vars)
            label = self._getTabStr('mailsrv_' + name) if known else name
            out.append(f"{'NNTP ' if nntp else ''}{label}: {self._getTabStr(key)}")
        return out

    def saved(self):
        """ the BBS config of the window was saved (nothing of this tab is in it) """

    def _applied(self, res, prefix: str = '') -> str:
        """ the answer of one bbs.mailsrv_apply: '' when saved (the tab reads again), else the text of the failure """
        if res[0] != 'ok' or not isinstance(res[1], dict):
            text = str(res[1] or '-')
            self._show_state_text(text)
            return text
        if not res[1].get('ok'):
            errors = [(prefix + e[0], e[1], '') for e in res[1].get('errors') or ()]
            text = '; '.join(self._lines(errors)) or '-'
            self._show_state_text(text)
            return text
        self.reload()
        return ''

    # ------------------------------------------------------------------ answers of the core
    def reload(self):
        if self._link is None:
            return
        when_done(self, self._link.request('bbs.mailsrv_cfg'), self._cfg_answer)
        when_done(self, self._link.request('bbs.mailsrv_state'), self._state_answer)
        when_done(self, self._link.query_then('bbs.mailsrv_users'), self._users_answer)

    def _cfg_answer(self, res):
        if res[0] == 'ok' and isinstance(res[1], dict) and isinstance(res[1].get('pop3'), dict):
            self._cfg = dict(getNew_pop3_cfg(), **res[1]['pop3'])
            self._fill(self._cfg)
            if isinstance(res[1].get('nntp'), dict):
                self._ncfg = dict(getNew_nntp_cfg(), **res[1]['nntp'])
                self._fill_nntp(self._ncfg)
            self._loaded = True

    def _state_answer(self, res):
        if res[0] != 'ok' or not isinstance(res[1], dict):
            self._show_state_text(str(res[1] or '-'))
            return
        parts = []
        for server, name, tls in (('pop3', 'POP3', 'STLS'), ('nntp', 'NNTP', 'STARTTLS')):
            st = res[1].get(server)
            if not isinstance(st, dict):
                continue
            if st.get('running'):
                text = self._getTabStr('mailsrv_state_run').format(bind=st.get('bind', ''), port=st.get('port', ''),
                                                                   n=st.get('clients', 0),
                                                                   tls=', ' + tls if st.get('tls') else '')
            else:
                reason = str(st.get('problem') or 'off')
                text = self._getTabStr('mailsrv_state_off').format(reason=self._getTabStr('mailsrv_prob_' + reason)
                                                                   if reason in PROBLEMS else reason)
            parts.append(f'{name}: {text}')
        self._show_state_text(' · '.join(parts))

    def _show_state_text(self, text: str):
        try:
            self._state.configure(text=text)
        except tk.TclError:
            pass    # window closed meanwhile

    def _users_answer(self, res):
        if res[0] != 'ok' or not isinstance(res[1], list):
            return
        yes, no = self._getTabStr('mailsrv_yes'), self._getTabStr('mailsrv_no')
        self._rows = [r for r in res[1] if isinstance(r, dict)]
        try:
            self._list.delete(*self._list.get_children())
            for n, r in enumerate(self._rows):
                self._list.insert('', tk.END, iid=str(n), values=(
                    r.get('call', ''), yes if r.get('access') else no, yes if r.get('pw') else no))
        except tk.TclError:
            pass    # window closed meanwhile

    def _pick_user(self, _event=None):
        sel = self._list.selection()
        if sel and sel[0].isdigit() and int(sel[0]) < len(self._rows):
            self._call_var.set(self._rows[int(sel[0])].get('call', ''))

    # ------------------------------------------------------------------ users
    def _user_answer(self, res):
        if res[0] == 'ok' and not res[1]:
            text = self._getTabStr('mailsrv_done')
        elif res[0] == 'ok':
            text = self._getTabStr(str(res[1])).strip().lstrip('#').strip()
        else:
            text = str(res[1] or '-')
        try:
            self._user_msg.configure(text=text)
        except tk.TclError:
            return
        if self._link is not None:
            when_done(self, self._link.query_then('bbs.mailsrv_users'), self._users_answer)

    def _access(self, on: bool):
        call = self._call_var.get().strip().upper()
        if self._link is None or not call:
            return
        when_done(self, self._link.request('bbs.mailsrv_set_access', call=call, on=bool(on)), self._user_answer)

    def _set_pw(self):
        call = self._call_var.get().strip().upper()
        pw1, pw2 = self._pw1.get(), self._pw2.get()
        self._pw1.set('')
        self._pw2.set('')
        if self._link is None or not call:
            return
        if pw1 != pw2:
            self._user_msg.configure(text=self._getTabStr('mailsrv_pw_mismatch'))
            return
        if not pw1:
            return
        when_done(self, self._link.request('bbs.mailsrv_set_pw', call=call, password=pw1), self._user_answer)

    def _clear_pw(self):
        call = self._call_var.get().strip().upper()
        self._pw1.set('')
        self._pw2.set('')
        if self._link is None or not call:
            return
        when_done(self, self._link.request('bbs.mailsrv_set_pw', call=call, password=''), self._user_answer)


PROBLEMS = ('off', 'no_port', 'bind_failed', 'bbs_off', 'error')
USER_COLS = ('call', 'access', 'pw')
