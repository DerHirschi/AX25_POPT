"""
User DB, tab rights, access page: section "Mail access (POP3)" (doc/protokolle/bbs_pop3.md 6.9 and 9,
KOORDINATION>USERDB-70).

The switch "Mail access allowed" is applied with the "Save" button of the user DB window like the telnet mode
(userdb.mail_access_set; off ends the running mail sessions at once). "Set mail password …" and "Remove mail
password" act at once through the facade (userdb.mail_pw_set / userdb.mail_pw_clear, admin, local only); the core
stores only a hash. The state comes with the rights tab's userdb.access read ('mail': access, pw_set, pw_date):
the window only shows "set / not set" with the date. The password is never shown, never logged and not kept
after the dialog closes.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.UserDB.telnet_access_model import base_call
from gui.settings.port_settings.common import show_state


class MailAccessFrame(ttk.LabelFrame):
    def __init__(self, parent, user_db_gui):
        self._get = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        super().__init__(parent, text=self._get('mail_title'))
        self._user_db_gui = user_db_gui
        self._call = ''
        self._state = None
        self._access_var = tk.BooleanVar(self, value=False)
        self._dialog = None

        # beside the telnet section on the access page of the rights tab (860 x 460 px, test_rights_sysweb_access):
        # narrow - switch, buttons and the state line in rows of their own
        self._access_box = ttk.Checkbutton(self, text=self._get('mail_access_on'), variable=self._access_var,
                                           command=self._show_state)
        self._access_box.grid(row=0, column=0, sticky='w', padx=(10, 6), pady=(4, 2))
        buttons = ttk.Frame(self)
        buttons.grid(row=1, column=0, sticky='w', padx=(10, 4), pady=(0, 2))
        self._set_btn = ttk.Button(buttons, text=self._get('mail_pw_set_btn'), command=self._open_dialog)
        self._set_btn.pack(side='left', padx=(0, 4))
        self._clear_btn = ttk.Button(buttons, text=self._get('mail_pw_clear_btn'), command=self._clear_password)
        self._clear_btn.pack(side='left', padx=4)
        self._state_label = ttk.Label(self, anchor='w', justify='left', wraplength=330)
        self._state_label.grid(row=2, column=0, sticky='we', padx=10, pady=(0, 4))
        self.columnconfigure(0, weight=1)

    # ------------------------------------------------------------------ data
    def _fetch_state(self):
        """ the mail state of the base call from the core (userdb.access), None if not answered """
        state = self._user_db_gui.user_db.access(self._call).get('mail') if self._call else None
        return dict(state) if state else None

    def load(self, entry, state=None):
        """ Show the state of the selected entry (None = nothing selected); state: from userdb.access """
        self._close_dialog()
        self._call = base_call(getattr(entry, 'call_str', '')) if entry is not None else ''
        self._state = (dict(state) if state else self._fetch_state()) if self._call else None
        title = self._get('mail_title')
        if self._call and base_call(entry.call_str) != str(entry.call_str).upper():
            title = self._get('mail_title_base').format(self._call)
        self.configure(text=title)
        self._access_var.set(bool(self._state and self._state.get('access')))
        on = self._state is not None
        self._access_box.configure(state='normal' if on else 'disabled')
        self._set_btn.configure(state='normal' if on else 'disabled')
        self._show_state()

    def state_text(self) -> tuple:
        """ (tag, text) of the state line: "set (date) / not set", never more """
        if not self._call:
            return '', ''
        if self._state is None:
            return 'down', self._get('mail_state_na')
        if self._state.get('pw_set'):
            return 'up', self._get('mail_state_set').format(str(self._state.get('pw_date') or '') or '—')
        text = self._get('mail_state_unset')
        if self._access_var.get():
            text += ' ' + self._get('mail_state_no_pw')
        return 'wait', text

    def _show_state(self):
        tag, text = self.state_text()
        show_state(self._state_label, tag, text)
        has_pw = bool(self._state and self._state.get('pw_set'))
        self._clear_btn.configure(state='normal' if has_pw else 'disabled')

    def _refresh(self):
        state = self._fetch_state() if self._call else None
        if state is not None:
            self._state = state
            self._access_var.set(bool(state.get('access')))
        if self.winfo_exists():
            self._show_state()

    def save(self):
        """ Called by the "Save" button of the user DB window: apply a changed access switch """
        if self._state is None or not self._call:
            return
        on = bool(self._access_var.get())
        if on == bool(self._state.get('access')):
            return

        def done(ok, error):
            if not self.winfo_exists():
                return
            if not ok:
                messagebox.showerror(self._get('mail_title'), self._get(error or 'mail_err_call'), parent=self)
            self._refresh()
        self._user_db_gui.user_db.call('mail_access_set', done, call=self._call, on=on)

    # ------------------------------------------------------------------ password
    def _open_dialog(self):
        if self._state is None or not self._call:
            return
        if self._dialog is not None:
            self._dialog.lift()
            return
        self._dialog = MailPasswordDialog(self, self._call, self._password_entered)

    def _close_dialog(self):
        if self._dialog is not None:
            self._dialog.close()
        self._dialog = None

    def dialog_closed(self):
        self._dialog = None

    def _password_entered(self, password: str, reply):
        """ From the dialog: reply('') = saved (dialog closes), else reply(error key) - when the core answered """
        call = self._call
        if not call:
            reply('mail_err_call')
            return

        def done(ok, error):
            if not ok:
                reply(error or 'mail_err_call')
                return
            if self.winfo_exists():
                access = self._access_var.get()
                self._refresh()
                self._access_var.set(access)          # an unsaved switch stays as the sysop set it
                self._show_state()
            self._sys_msg(self._get('mail_pw_saved').format(call))
            reply('')
        self._user_db_gui.user_db.call('mail_pw_set', done, call=call, password=password)

    def _clear_password(self):
        if not (self._state and self._state.get('pw_set')):
            return
        if not messagebox.askyesno(self._get('mail_pw_clear_btn'),
                                   self._get('mail_pw_clear_ask').format(self._call), parent=self):
            return
        call = self._call

        def done(ok, _error):
            if self.winfo_exists():
                access = self._access_var.get()
                self._refresh()
                self._access_var.set(access)
                self._show_state()
            if ok:
                self._sys_msg(self._get('mail_pw_cleared').format(call))
        self._user_db_gui.user_db.call('mail_pw_clear', done, call=call)

    def _sys_msg(self, text: str):
        try:
            getattr(self._user_db_gui, '_root_win').sysMsg_to_monitor(text)
        except Exception as ex:
            logger.debug(f'Mail access: no monitor message: {ex}')

    def destroy(self):
        self._close_dialog()
        super().destroy()


class MailPasswordDialog(tk.Toplevel):
    """ Enter the mail password twice, no echo; shows the rules; never shows the password """

    def __init__(self, owner: MailAccessFrame, call: str, on_save):
        super().__init__(owner)
        self._get = owner._get
        self._owner = owner
        self._on_save = on_save
        self.title(self._get('mail_pw_dlg_title').format(call))
        self.transient(owner.winfo_toplevel())
        self.resizable(False, False)
        self._pw1 = tk.StringVar(self)
        self._pw2 = tk.StringVar(self)

        body = ttk.Frame(self, padding=14)
        body.pack(fill='both', expand=True)
        ttk.Label(body, text=self._get('tn_pw_new')).grid(row=0, column=0, sticky='w', pady=4)
        first = ttk.Entry(body, textvariable=self._pw1, show='•', width=32)
        first.grid(row=0, column=1, sticky='we', pady=4, padx=(8, 0))
        ttk.Label(body, text=self._get('tn_pw_repeat')).grid(row=1, column=0, sticky='w', pady=4)
        ttk.Entry(body, textvariable=self._pw2, show='•', width=32).grid(row=1, column=1, sticky='we', pady=4,
                                                                        padx=(8, 0))
        ttk.Label(body, text=self._get('mail_pw_rules'), wraplength=380, justify='left').grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(8, 6))
        self._error = ttk.Label(body, wraplength=380, justify='left')
        self._error.grid(row=3, column=0, columnspan=2, sticky='w')
        buttons = ttk.Frame(body)
        buttons.grid(row=4, column=0, columnspan=2, sticky='e', pady=(10, 0))
        ttk.Button(buttons, text=self._get('tn_pw_save'), command=self._save).pack(side='left', padx=(0, 6))
        ttk.Button(buttons, text=self._get('cancel'), command=self.close).pack(side='left')
        self.bind('<Return>', lambda _e: self._save())
        self.bind('<Escape>', lambda _e: self.close())
        self.protocol('WM_DELETE_WINDOW', self.close)
        first.focus_set()
        try:
            self.grab_set()
        except tk.TclError:
            pass            # not viewable yet: the dialog works without the grab

    def _save(self):
        password = self._pw1.get()
        if password != self._pw2.get():
            self._answer('mail_pw_mismatch')
            return
        # the rules (8..64, no control characters, no space at the ends) are checked by the core
        # (UserDB/mail_access.check_mail_pw_rules): its error key comes back as the answer
        self._on_save(password, self._answer)        # the core answers (job_done)
        password = None

    def _answer(self, error: str):
        """ '' = saved: the dialog closes; else the error under the fields """
        if error:
            try:
                self._pw2.set('')
                show_state(self._error, 'down', self._get(error))
            except tk.TclError:
                pass        # the dialog went away meanwhile
            return
        self.close()

    def close(self):
        self._pw1.set('')
        self._pw2.set('')
        try:
            self.grab_release()
        except tk.TclError:
            pass            # no grab (the window manager refused it) - nothing to release
        self._owner.dialog_closed()
        try:
            self.destroy()
        except tk.TclError:
            pass            # already gone with its owner
