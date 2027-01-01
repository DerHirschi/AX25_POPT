"""
BBS settings, tab "Mail-Server" (KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 9; NNTP since R58, BBS-141,
bbs_nntp.md 9; SMTP since R70, bbs_smtp.md 9): the POP3, NNTP and SMTP server of the box. The mail access / mail
password of users (one for all three) is the tab "Mail-Zugang" since R70 (N179, guiBBS_MailAccess_Settings).
Through the facade only (bbs.mailsrv_*, bbs_link); no scroll bar, no sub-tab, fits 1280x720 and 1536x810.

The settings are not part of the BBS config of the window: OK / Save of the window send them with
bbs.mailsrv_apply when they changed (checked here first with the same rules as the core, bbs.mail_server.cfg_apply),
only after the window's own check and bbs.cfg_apply went through (save_own, BBS-hunt R65).
"""
import tkinter as tk
from tkinter import ttk

from cfg.mail_srv_cfg import (GROUP_CASES, NNTP_NUMBERS, POP3_NUMBERS, SMTP_NUMBERS, check_nntp, check_pop3,
                              check_smtp, getNew_nntp_cfg, getNew_pop3_cfg, getNew_smtp_cfg)
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings.bbs_link import when_done
from gui.guiMain.ask_again import AskAgain, after_again
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.settings.port_settings.common import state_color
from gui.gui_classes.guiCL_wrap import follow_wrap

NUM_FIELDS = ('max_conn', 'max_conn_ip', 'max_msgs', 'max_size', 'idle_auth', 'idle_trans')
# NNTP: the numbers in rows of two; audit R78 A9: max_size (kB) and render_budget (MB) too, every limit has its way (connections: the dialog, GUI-2-105)
NNTP_NUM_FIELDS = ('max_conn', 'max_conn_ip', 'max_conn_call', 'max_over', 'idle_auth', 'idle_trans', 'max_size',
                   'render_budget')
NNTP_TEXT_FIELDS = ('bind', 'tls_cert', 'tls_key', 'group_prefix')
NNTP_THEME_FLAGS = ('rubric_alias', 'subject_rubric')    # PRIO 163, on from the factory (cfg/mail_srv_cfg.py)
# SMTP: the numbers in rows of two; audit R78 A9: connections and idle times too, every limit has its way (connections: the dialog, GUI-2-105)
SMTP_NUM_FIELDS = ('day_pn', 'day_bl', 'max_rcpt', 'max_size', 'max_conn', 'max_conn_ip', 'idle_auth', 'idle_trans')
SMTP_TEXT_FIELDS = ('bind', 'tls_cert', 'tls_key')
KB = 1024
MB = 1024 * 1024
UNITS = {'max_size': KB, 'render_budget': MB}    # the form shows these in kB / MB, the config keeps bytes
# label of an NNTP / SMTP number: its own text where the POP3 one ('mailsrv_' + key) does not fit
FLAG_WRAP = 170         # GUI-2-101: NNTP plain login / posting, px
# KOORDINATION>GUI-2-105 (with DEV-BBS, BBS>GUI-2-31): the connection limits (protection against misuse) in the
# dialog 'More limits ...' - on the page the tab was 22-27 px too tall in awdark/awlight (+10 % fonts) and too wide
# in RU; the limits a sysop sets for the operation stay on the page. Same variables, same checks and saving.
POP3_MORE = ('max_conn', 'max_conn_ip', 'idle_auth', 'idle_trans')
NNTP_MORE = ('max_conn', 'max_conn_ip', 'max_conn_call', 'max_over', 'idle_auth', 'idle_trans')
SMTP_MORE = ('max_conn', 'max_conn_ip', 'idle_auth', 'idle_trans')
MORE_LABEL_WRAP = 150   # px, the names in the dialog (three columns; RU +10 % was 1265 px wide at 190)
LIM_LABEL_WRAP = 110    # px, the names of the POP3 limits on the page (two rows, lower than POP3)
NNTP_LEFT = ('max_size', 'render_budget')       # NNTP numbers in the left part (the frame keeps its height)
NNTP_LABELS = {'max_size': 'mailsrv_smtp_max_size', 'render_budget': 'mailsrv_nntp_render_budget'}
SMTP_LABELS = {'max_conn_ip': 'mailsrv_max_conn_ip'}     # the other SMTP labels are short ones of their own (width)


def to_form(key: str, value) -> str:
    return str(int(value) // UNITS.get(key, 1))


def from_form(key: str, text: str):
    """ a field of the form -> the config value; a field that is no number stays text (the check names it) """
    try:
        return int(text) * UNITS.get(key, 1)
    except ValueError:
        return text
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
        self._scfg = getNew_smtp_cfg()
        self._loaded = False
        self.errors = []
        self.save_note = ''
        self._vars = {}
        self._nvars = {}
        self._svars = {}
        self._tips = []
        self._core_errors = []          # the last refusal of bbs.mailsrv_apply (field, key, value)
        self._more_win = None
        self._more_tips = 0
        self._build()
        self._fill(self._cfg)
        self._fill_nntp(self._ncfg)
        self._fill_smtp(self._scfg)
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

        for key in NUM_FIELDS:
            v[key] = tk.StringVar(self)
        for row, key in enumerate([k for k in NUM_FIELDS if k not in POP3_MORE]):
            _default, low, high = POP3_NUMBERS[key]
            if key == 'max_size':
                low, high = low // KB, high // KB
            # GUI-2-101: rows without spacing (awdark); the names wrap - RU was 7 px too wide (classic/awthemes, vps)
            ttk.Label(lim, text=t('mailsrv_' + key), wraplength=LIM_LABEL_WRAP, justify=tk.LEFT).grid(
                row=row, column=0, sticky=tk.W, padx=6)
            self._tip(ttk.Spinbox(lim, from_=low, to=high, width=7, textvariable=v[key]), key) \
                .grid(row=row, column=1, sticky=tk.W, padx=(0, 6))
        self._build_nntp(body)
        self._build_smtp(body)
        self._build_more(body)

    def _build_nntp(self, body):
        """ the NNTP server (bulletins as newsgroups, read only): a compact frame under POP3 - the settings left in
        four rows (the 4th: size and render budget), plain login and the numbers right (three rows of two); no
        sub-tab, no scroll bar """
        t = self._getTabStr
        frm = ttk.LabelFrame(body, text=t('mailsrv_nntp'))
        frm.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=(0, 2))
        left, right = ttk.Frame(frm), ttk.Frame(frm)
        left.grid(row=0, column=0, sticky='nsew', padx=6)      # GUI-2-101: no gap below (awdark height)
        right.grid(row=0, column=1, sticky='ne', padx=6)
        frm.columnconfigure(0, weight=1)
        v = self._nvars
        v['on'] = tk.BooleanVar(self)
        v['allow_plain'] = tk.BooleanVar(self)
        v['allow_post'] = tk.BooleanVar(self)
        for key in NNTP_THEME_FLAGS:
            v[key] = tk.BooleanVar(self, value=True)
        self._case_var = tk.StringVar(self, CASE_TEXTS[0])
        for key in NNTP_TEXT_FIELDS + ('port', 'hide_rubrics'):
            v[key] = tk.StringVar(self)
        ttk.Checkbutton(left, text=t('mailsrv_nntp_on'), variable=v['on']).grid(row=0, column=0, sticky=tk.W)
        ttk.Label(left, text=t('mailsrv_bind')).grid(row=0, column=1, sticky=tk.W, padx=(10, 2))
        self._tip(ttk.Entry(left, textvariable=v['bind'], width=10), 'bind').grid(row=0, column=2, sticky='we')
        ttk.Label(left, text=t('mailsrv_port')).grid(row=0, column=3, sticky=tk.W, padx=(10, 2))
        self._tip(ttk.Spinbox(left, from_=0, to=65535, width=7, textvariable=v['port']), 'nntp_port') \
            .grid(row=0, column=4, sticky=tk.W)
        flags = ttk.Frame(right)
        flags.grid(row=0, column=0, columnspan=4, sticky=tk.W)
        # GUI-2-101: the two switches with texts that wrap (a ttk.Checkbutton cannot) - side by side they made the
        # right part 60 px too wide (RU/PT, every theme, vps); short texts stay on one line
        self._wrap_check(flags, t('mailsrv_nntp_plain'), v['allow_plain'], 'allow_plain', self._plain_note) \
            .pack(side=tk.LEFT, anchor='n')
        # R70 (N176): posting through the acceptance of SMTP, off from the factory (bbs_nntp.md 10)
        self._wrap_check(flags, t('mailsrv_nntp_post'), v['allow_post'], 'nntp_allow_post') \
            .pack(side=tk.LEFT, anchor='n', padx=(10, 0))
        # PRIO 163 (BBS>GUI-2-32): the two switches of NNTP with bulletin themes, under the two above - the right
        # part has had room since the connection limits went into the dialog 'More limits ...' (GUI-2-105)
        themes = ttk.Frame(right)
        themes.grid(row=1, column=0, columnspan=4, sticky=tk.W, pady=(2, 0))
        for n, key in enumerate(NNTP_THEME_FLAGS):
            self._wrap_check(themes, t('mailsrv_nntp_' + key), v[key], 'nntp_' + key) \
                .pack(side=tk.LEFT, anchor='n', padx=(10 if n else 0, 0))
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
        sizes = ttk.Frame(left)             # R79 A9: the two size limits as the 4th row left, so the frame keeps
        sizes.grid(row=3, column=0, columnspan=5, sticky=tk.W, pady=1)     # its height (right: 4 rows already)
        for n, key in enumerate(NNTP_NUM_FIELDS):
            v[key] = tk.StringVar(self)
            if key in NNTP_MORE:
                continue                    # in the dialog 'More limits ...'
            _default, low, high = NNTP_NUMBERS[key]
            low, high = low // UNITS.get(key, 1), high // UNITS.get(key, 1)
            label = t(NNTP_LABELS.get(key, 'mailsrv_' + key))
            spin = ttk.Spinbox(right if key not in NNTP_LEFT else sizes, from_=low, to=high, width=5,
                               textvariable=v[key])
            if key in NNTP_LEFT:
                ttk.Label(sizes, text=label).pack(side=tk.LEFT, padx=(8 if key != NNTP_LEFT[0] else 0, 2))
                self._tip(spin, 'nntp_' + key).pack(side=tk.LEFT)
                continue
            row, col = 1 + n // 2, (n % 2) * 2
            ttk.Label(right, text=label).grid(row=row, column=col, sticky=tk.W, padx=(0 if col == 0 else 8, 2))
            self._tip(spin, 'nntp_' + key).grid(row=row, column=col + 1, sticky=tk.W)

    def _build_smtp(self, body):
        """ the SMTP server (mail program sends PN and bulletins, R70): on, address and port, then TLS left; plain
        login as the 3rd row left; the numbers right (rows of two); no sub-tab, no scroll bar """
        t = self._getTabStr
        frm = ttk.LabelFrame(body, text=t('mailsrv_smtp'))
        frm.grid(row=2, column=0, columnspan=2, sticky='nsew', pady=(0, 2))
        left, right = ttk.Frame(frm), ttk.Frame(frm)
        left.grid(row=0, column=0, sticky='nsew', padx=6)
        right.grid(row=0, column=1, sticky='ne', padx=6)
        frm.columnconfigure(0, weight=1)
        v = self._svars
        v['on'] = tk.BooleanVar(self)
        v['allow_plain'] = tk.BooleanVar(self)
        for key in SMTP_TEXT_FIELDS + ('port',) + SMTP_NUM_FIELDS:
            v[key] = tk.StringVar(self)
        self._tip(ttk.Checkbutton(left, text=t('mailsrv_smtp_on'), variable=v['on']), 'smtp_on') \
            .grid(row=0, column=0, sticky=tk.W)
        ttk.Label(left, text=t('mailsrv_bind')).grid(row=0, column=1, sticky=tk.W, padx=(10, 2))
        self._tip(ttk.Entry(left, textvariable=v['bind'], width=10), 'smtp_bind').grid(row=0, column=2, sticky='we')
        ttk.Label(left, text=t('mailsrv_port')).grid(row=0, column=3, sticky=tk.W, padx=(10, 2))
        self._tip(ttk.Spinbox(left, from_=0, to=65535, width=7, textvariable=v['port']), 'smtp_port') \
            .grid(row=0, column=4, sticky=tk.W)
        # plain login as the 3rd row left (R79 A9: the 8 numbers right take 4 rows; above them the tab was 10 px
        # too high in the settings window); in the row of address and port it was 20 px too wide
        self._tip(ttk.Checkbutton(left, text=t('mailsrv_nntp_plain'), variable=v['allow_plain'],
                                  command=self._plain_note), 'allow_plain') \
            .grid(row=2, column=0, columnspan=5, sticky=tk.W)
        line = ttk.Frame(left)
        line.grid(row=1, column=0, columnspan=5, sticky='we', pady=1)
        for n, key in enumerate(('tls_cert', 'tls_key')):
            ttk.Label(line, text=t('mailsrv_' + key)).pack(side=tk.LEFT, padx=(8 if n else 0, 2))
            self._tip(ttk.Entry(line, textvariable=v[key], width=6), 'smtp_' + key) \
                .pack(side=tk.LEFT, fill=tk.X, expand=True)
        left.columnconfigure(2, weight=1)
        for n, key in enumerate([k for k in SMTP_NUM_FIELDS if k not in SMTP_MORE]):
            _default, low, high = SMTP_NUMBERS[key]
            low, high = low // UNITS.get(key, 1), high // UNITS.get(key, 1)
            row, col = n // 2, (n % 2) * 2
            ttk.Label(right, text=t(SMTP_LABELS.get(key, 'mailsrv_smtp_' + key))).grid(row=row, column=col, sticky=tk.W,
                                                                 padx=(0 if col == 0 else 8, 2))
            self._tip(ttk.Spinbox(right, from_=low, to=high, width=6, textvariable=v[key]), 'smtp_' + key) \
                .grid(row=row, column=col + 1, sticky=tk.W)

    # ------------------------------------------------------------------ more limits (dialog)
    def _more_specs(self):
        """ (server name, prefix of errors, variables, keys, numbers, label key, tip key) per server """
        return (('POP3', '', self._vars, POP3_MORE, POP3_NUMBERS,
                 lambda k: 'mailsrv_' + k, lambda k: k),
                ('NNTP', 'nntp:', self._nvars, NNTP_MORE, NNTP_NUMBERS,
                 lambda k: NNTP_LABELS.get(k, 'mailsrv_' + k), lambda k: 'nntp_' + k),
                ('SMTP', 'smtp:', self._svars, SMTP_MORE, SMTP_NUMBERS,
                 lambda k: SMTP_LABELS.get(k, 'mailsrv_smtp_' + k), lambda k: 'smtp_' + k))

    def _build_more(self, body):
        """ the button to the dialog and the note beside it: how many values differ from the default, or that a
        field in the dialog has an error (BBS>GUI-2-31: the sysop must see it) """
        row = ttk.Frame(body)
        row.grid(row=3, column=0, columnspan=2, sticky='we', pady=(2, 0))
        self._more_btn = ttk.Button(row, text=self._getTabStr('mailsrv_more_btn'), command=self.open_more_limits)
        self._more_btn.pack(side=tk.LEFT)
        self._more_lbl = ttk.Label(row, text='', justify=tk.LEFT)
        self._more_lbl.pack(side=tk.LEFT, padx=(8, 0))
        self._follow_width(row, self._more_lbl, 260)
        for _title, _prefix, variables, keys, _numbers, _label, _tip in self._more_specs():
            for key in keys:
                variables[key].trace_add('write', lambda *_a: self._more_note())

    def more_errors(self) -> list:
        """ the errors (check here and refusal of the core) of a field in the dialog """
        fields = {prefix + key for _t, prefix, _v, keys, _n, _l, _tip in self._more_specs() for key in keys}
        return [e for e in self.errors + self._core_errors if e[0] in fields]

    def more_changed(self) -> int:
        """ how many values of the dialog differ from the default """
        return sum(variables[key].get().strip() != to_form(key, numbers[key][0])
                   for _t, _p, variables, keys, numbers, _l, _tip in self._more_specs() for key in keys)

    def _more_note(self):
        try:
            errors = self.more_errors()
            if errors:
                self._more_lbl.configure(text=self._getTabStr('mailsrv_more_error'), foreground=state_color(self, 'down'))
            else:
                n = self.more_changed()
                self._more_lbl.configure(text=self._getTabStr('mailsrv_more_changed').format(n=n) if n else '',
                                         foreground='')
            if self._more_win is not None:
                self._more_err.configure(text='\n'.join(self._lines(errors)))
        except tk.TclError:
            pass        # closed meanwhile

    def open_more_limits(self):
        """ the dialog: the connection limits of POP3, NNTP and SMTP side by side; the spin boxes hold the
        variables of the page, so OK / Save of the window takes them as before """
        if self._more_win is not None:
            self._more_win.lift()
            return self._more_win
        t = self._getTabStr
        win = tk.Toplevel(self)
        win.title(t('mailsrv_more_title'))
        win.transient(self.winfo_toplevel())
        self._more_win = win
        tips0 = len(self._tips)
        frame = ttk.Frame(win, padding=8)
        frame.pack(fill=tk.BOTH, expand=True)
        for col, (title, _prefix, variables, keys, numbers, label, tip) in enumerate(self._more_specs()):
            # the short server name: the titles of the page side by side were too wide (RU +10 %: 1265 px)
            box = ttk.LabelFrame(frame, text=title, padding=(6, 2))
            box.grid(row=0, column=col, sticky='nsew', padx=(0 if col == 0 else 6, 0))
            for row, key in enumerate(keys):
                _default, low, high = numbers[key]
                ttk.Label(box, text=t(label(key)), wraplength=MORE_LABEL_WRAP, justify=tk.LEFT).grid(
                    row=row, column=0, sticky=tk.W)
                self._tip(ttk.Spinbox(box, from_=low, to=high, width=6, textvariable=variables[key]), tip(key)) \
                    .grid(row=row, column=1, sticky=tk.W, padx=(4, 0), pady=1)
        ttk.Label(frame, text=t('mailsrv_more_hint'), justify=tk.LEFT).grid(row=1, column=0, columnspan=3,
                                                                           sticky=tk.W, pady=(6, 0))
        self._more_err = ttk.Label(frame, text='', justify=tk.LEFT, foreground=state_color(self, 'down'),
                                   wraplength=MORE_LABEL_WRAP * 3)
        self._more_err.grid(row=2, column=0, columnspan=3, sticky=tk.W)
        ttk.Button(frame, text=t('mailsrv_more_close'), command=self.close_more_limits).grid(
            row=3, column=0, columnspan=3, sticky=tk.E, pady=(6, 0))
        self._more_tips = len(self._tips) - tips0
        win.protocol('WM_DELETE_WINDOW', self.close_more_limits)
        self._more_note()
        return win

    def close_more_limits(self):
        win, self._more_win = self._more_win, None
        if self._more_tips:
            del self._tips[-self._more_tips:]
            self._more_tips = 0
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass

    def _wrap_check(self, parent, text: str, var, tip_key: str, command=None) -> ttk.Frame:
        """ GUI-2-101: a switch whose text wraps at FLAG_WRAP (a click on the text switches too) """
        cell = ttk.Frame(parent)
        box = ttk.Checkbutton(cell, variable=var, command=command)
        box.pack(side=tk.LEFT, anchor='n')
        label = ttk.Label(cell, text=text, wraplength=FLAG_WRAP, justify=tk.LEFT)
        label.pack(side=tk.LEFT, anchor='n')
        label.bind('<Button-1>', lambda _e: box.invoke())
        self._tip(label, tip_key)          # one tip per field: on the text (the larger target)
        return cell

    @staticmethod
    def _follow_width(frame, label, pad: int):
        """ GUI-340 item 6: the label wraps at the width of its frame, as the other tabs (no fixed wraplength) """
        follow_wrap(frame, (label,), lambda w: max(120, w - pad))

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
        for key in ('on', 'allow_plain', 'allow_post'):
            self._nvars[key].set(bool(cfg.get(key)))
        for key in NNTP_THEME_FLAGS:
            self._nvars[key].set(cfg.get(key, True) is not False)
        for key in NNTP_TEXT_FIELDS:
            self._nvars[key].set(str(cfg.get(key, '')))
        self._nvars['port'].set(str(cfg.get('port', 0)))
        self._nvars['hide_rubrics'].set(' '.join(cfg.get('hide_rubrics') or ()))
        self._case_var.set(CASE_TEXTS[1] if cfg.get('group_case') == 'upper' else CASE_TEXTS[0])
        for key in NNTP_NUM_FIELDS:
            self._nvars[key].set(to_form(key, cfg.get(key, NNTP_NUMBERS[key][0])))
        self._plain_note()

    def _fill_smtp(self, cfg: dict):
        for key in ('on', 'allow_plain'):
            self._svars[key].set(bool(cfg.get(key)))
        for key in SMTP_TEXT_FIELDS:
            self._svars[key].set(str(cfg.get(key, '')))
        self._svars['port'].set(str(cfg.get('port', 0)))
        for key in SMTP_NUM_FIELDS:
            self._svars[key].set(to_form(key, cfg.get(key, SMTP_NUMBERS[key][0])))
        self._plain_note()

    def smtp_form(self) -> dict:
        """ the SMTP values of the form; max_size in kB as POP3 (UNITS) """
        v = self._svars
        out = {key: bool(v[key].get()) for key in ('on', 'allow_plain')}
        for key in SMTP_TEXT_FIELDS:
            out[key] = v[key].get().strip()
        for key in ('port',) + SMTP_NUM_FIELDS:
            out[key] = from_form(key, v[key].get().strip())
        return out

    def nntp_form(self) -> dict:
        """ the NNTP values of the form; hide_rubrics: words separated by blanks or commas, in capitals """
        v = self._nvars
        out = {key: bool(v[key].get()) for key in ('on', 'allow_plain', 'allow_post') + NNTP_THEME_FLAGS}
        for key in NNTP_TEXT_FIELDS:
            out[key] = v[key].get().strip()
        out['group_case'] = GROUP_CASES[CASE_TEXTS.index(self._case_var.get())] \
            if self._case_var.get() in CASE_TEXTS else 'lower'
        out['hide_rubrics'] = sorted({w for w in v['hide_rubrics'].get().replace(',', ' ').upper().split()})
        for key in ('port',) + NNTP_NUM_FIELDS:
            out[key] = from_form(key, v[key].get().strip())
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
        plain = any(v['allow_plain'].get() for v in (self._vars, self._nvars, self._svars) if 'allow_plain' in v)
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

    def _smtp_changed(self) -> bool:
        return self.smtp_form() != {k: self._scfg.get(k) for k in self.smtp_form()}

    def has_changes(self) -> bool:
        return self._loaded and (self._pop3_changed() or self._nntp_changed() or self._smtp_changed())

    def save_config(self):
        """ checked here (every server, also the ports of the others); nothing is sent here - save_own sends each
        changed server with its own bbs.mailsrv_apply after the window's apply (BBS-hunt R65) """
        self.errors = []
        if not self.has_changes():
            self._more_note()
            return
        pop3, nntp = dict(self._cfg, **self.form()), dict(self._ncfg, **self.nntp_form())
        smtp = dict(self._scfg, **self.smtp_form())
        if self._pop3_changed():
            self.errors += [(field, key, '') for field, key in check_pop3(pop3, [nntp, smtp])]
        if self._nntp_changed():
            self.errors += [('nntp:' + field, key, '') for field, key in check_nntp(nntp, [pop3, smtp])]
        if self._smtp_changed():
            self.errors += [('smtp:' + field, key, '') for field, key in check_smtp(smtp, [pop3, nntp])]
        self._more_note()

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
            if self._smtp_changed():
                parts.append(({'smtp': self.smtp_form()}, 'smtp:'))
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
            server, _sep, name = field.rpartition(':')
            fields = {'nntp': self._nvars, 'smtp': self._svars}.get(server, self._vars)
            label = self._getTabStr('mailsrv_' + name) if name in fields else name
            out.append(f"{server.upper() + ' ' if server else ''}{label}: {self._getTabStr(key)}")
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
            self._core_errors = [e for e in self._core_errors if not e[0].startswith(prefix or ':')] + errors
            self._more_note()
            text = '; '.join(self._lines(errors)) or '-'
            self._show_state_text(text)
            return text
        self._core_errors = [e for e in self._core_errors if e[0].rpartition(':')[0] != prefix.rstrip(':')]
        self._more_note()
        self.reload()
        return ''

    # ------------------------------------------------------------------ answers of the core
    def reload(self):
        if self._link is None:
            return
        when_done(self, self._link.request('bbs.mailsrv_cfg'), self._cfg_answer)
        when_done(self, self._link.request('bbs.mailsrv_state'), self._state_answer)

    def _cfg_answer(self, res):
        if res[0] == 'ok' and isinstance(res[1], dict) and isinstance(res[1].get('pop3'), dict):
            self._cfg = dict(getNew_pop3_cfg(), **res[1]['pop3'])
            self._fill(self._cfg)
            if isinstance(res[1].get('nntp'), dict):
                self._ncfg = dict(getNew_nntp_cfg(), **res[1]['nntp'])
                self._fill_nntp(self._ncfg)
            if isinstance(res[1].get('smtp'), dict):
                self._scfg = dict(getNew_smtp_cfg(), **res[1]['smtp'])
                self._fill_smtp(self._scfg)
            self._loaded = True
            if getattr(self, '_cfg_again', None) is not None:
                self._cfg_again.answered()
        elif not self._loaded:
            # NETMAP-LEER (R73): no answer - read again later (before: _loaded stayed False, edits not saved)
            if getattr(self, '_cfg_again', None) is None:
                self._cfg_again = AskAgain()
            after_again(self, self._cfg_again, self.reload)

    def _state_answer(self, res):
        if res[0] != 'ok' or not isinstance(res[1], dict):
            self._show_state_text(str(res[1] or '-'))
            if self._link is not None:      # NETMAP-LEER (R73): the state asked again later
                if getattr(self, '_state_again', None) is None:
                    self._state_again = AskAgain()
                after_again(self, self._state_again,
                            lambda: when_done(self, self._link.request('bbs.mailsrv_state'), self._state_answer))
            return
        if getattr(self, '_state_again', None) is not None:
            self._state_again.answered()
        parts = []
        for server, name, tls in (('pop3', 'POP3', 'STLS'), ('nntp', 'NNTP', 'STARTTLS'),
                                  ('smtp', 'SMTP', 'STARTTLS')):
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


PROBLEMS = ('off', 'no_port', 'bind_failed', 'bbs_off', 'error')
