"""
BBS settings, tab "Mail-Zugang" (R70, user decision N179; until R70 the lower part of the tab "Mail-Server",
KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 9): the mail access and the mail password of users - one for
POP3, NNTP and SMTP. Through the facade only (bbs.mailsrv_users, bbs.mailsrv_set_access, bbs.mailsrv_set_pw); no
scroll bar of the tab (the list may scroll), fits 1280x720 and 1536x810.

Access and password are actions of their own (buttons), at once - nothing of this tab is in the BBS config of the
window, so OK / Save / Cancel do not touch it. The password fields are emptied after every try; the password goes
only into the command argument 'password' (the facade redacts it, never logged).
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings.bbs_link import when_done
from gui.guiMain.ask_again import AskAgain, after_again
from gui.gui_classes.guiCL_wrap import follow_wrap

USER_COLS = ('call', 'access', 'pw')


class BBSMailAccessSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._lang = POPT_CFG.get_guiCFG_language()
        self._getTabStr = lambda key: get_strTab(key, self._lang)
        get_link = getattr(root_win, 'get_bbs_link', None)
        self._link = get_link() if callable(get_link) else None
        self.errors = []
        self.save_note = ''
        self._rows = []
        self._build()
        # SECURITY>BBS-67 KANN 2: a typed password does not stay in the Tk variables after the window closed
        self.bind('<Destroy>', self._forget_pw, add='+')
        self.reload()

    def _forget_pw(self, event=None):
        if event is not None and event.widget is not self:
            return
        for var in (self._pw1, self._pw2):
            try:
                var.set('')
            except tk.TclError:
                pass

    # ------------------------------------------------------------------ layout
    def _build(self):
        t = self._getTabStr
        hint = ttk.Label(self, text=t('mailacc_hint'), justify=tk.LEFT)
        hint.pack(side=tk.TOP, fill=tk.X, padx=12, pady=(6, 2))
        self._follow_width(self, hint, 28)
        usr = ttk.LabelFrame(self, text=t('mailsrv_users'))
        usr.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=(2, 6))
        form = ttk.Frame(usr)
        form.pack(side=tk.LEFT, anchor=tk.N, padx=6, pady=4)
        self._call_var = tk.StringVar(self)
        self._pw1, self._pw2 = tk.StringVar(self), tk.StringVar(self)
        ttk.Label(form, text=t('mailsrv_user_call')).grid(row=0, column=0, sticky=tk.W, pady=2)
        ttk.Entry(form, textvariable=self._call_var, width=12).grid(row=0, column=1, sticky=tk.W, pady=2)
        acc = ttk.Frame(form)
        acc.grid(row=1, column=1, sticky=tk.W, pady=(0, 8))
        ttk.Button(acc, text=t('mailsrv_access_on'), command=lambda: self._access(True)).pack(side=tk.LEFT)
        ttk.Button(acc, text=t('mailsrv_access_off'), command=lambda: self._access(False)).pack(side=tk.LEFT, padx=4)
        ttk.Label(form, text=t('mailsrv_pw_new')).grid(row=2, column=0, sticky=tk.W, pady=2)
        ttk.Entry(form, textvariable=self._pw1, show='*', width=16).grid(row=2, column=1, sticky=tk.W, pady=2)
        ttk.Label(form, text=t('mailsrv_pw_again').strip()).grid(row=3, column=0, sticky=tk.W, pady=2)
        ttk.Entry(form, textvariable=self._pw2, show='*', width=16).grid(row=3, column=1, sticky=tk.W, pady=2)
        pwb = ttk.Frame(form)
        pwb.grid(row=4, column=1, sticky=tk.W, pady=(0, 4))
        ttk.Button(pwb, text=t('mailsrv_pw_set'), command=self._set_pw).pack(side=tk.LEFT)
        ttk.Button(pwb, text=t('mailsrv_pw_clear'), command=self._clear_pw).pack(side=tk.LEFT, padx=4)
        # the answer of an action under the form, wrapped at the form's width
        self._user_msg = ttk.Label(form, text='', justify=tk.LEFT, wraplength=260)
        self._user_msg.grid(row=5, column=0, columnspan=2, sticky='we', pady=(6, 0))
        right = ttk.Frame(usr)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=4)
        # GUI-340 items 3/4: a Treeview with columns as the other BBS tabs, and a scroll bar (lists may scroll)
        self._list = ttk.Treeview(right, columns=USER_COLS, show='headings', height=12, selectmode='browse')
        for col, width in zip(USER_COLS, (140, 110, 110)):
            self._list.heading(col, text=t('mailsrv_col_' + col), anchor=tk.W)
            self._list.column(col, width=width, minwidth=60, stretch=True, anchor=tk.W)
        bar = ttk.Scrollbar(right, orient=tk.VERTICAL, command=self._list.yview)
        self._list.configure(yscrollcommand=bar.set)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        self._list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._list.bind('<<TreeviewSelect>>', self._pick_user)

    @staticmethod
    def _follow_width(frame, label, pad: int):
        """ GUI-340 item 6: the label wraps at the width of its frame """
        follow_wrap(frame, (label,), lambda w: max(120, w - pad))

    # ------------------------------------------------------------------ the window (nothing to save here)
    def has_changes(self) -> bool:
        return False

    def save_config(self):
        self.errors = []

    def saved(self):
        """ the BBS config of the window was saved (nothing of this tab is in it) """

    # ------------------------------------------------------------------ answers of the core
    def reload(self):
        if self._link is not None:
            when_done(self, self._link.query_then('bbs.mailsrv_users'), self._users_answer)

    def _users_answer(self, res):
        if res[0] != 'ok' or not isinstance(res[1], list):
            # NETMAP-LEER (R73): no answer is not 'no users' - asked again later
            if getattr(self, '_users_again', None) is None:
                self._users_again = AskAgain()
            after_again(self, self._users_again, self.reload)
            return
        if getattr(self, '_users_again', None) is not None:
            self._users_again.answered()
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
        self.reload()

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
