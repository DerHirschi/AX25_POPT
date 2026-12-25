"""
User DB, tab rights: section "System-Web (sysop access)" (KOORDINATION>RECHTE-18, L20).

The System-Web login (web/sys_auth.py) needs gui_role and the own password gui_pw_hash of the base call.
- Role (none / admin / operator / viewer): applied with the "Save" button of the user DB window like the other
  fields; "none" removes role and password (asked first).
- "Set password ..." / "Remove password": at once through the facade (userdb.sysweb_access_set /
  userdb.sysweb_password_clear -> rights_manager.set_gui_access / clear_gui_password), which store only a hash and
  write an audit line. Fern-S2 order 7: the state comes from userdb.access, the commands answer in the Tk thread. The password is never shown, never logged and not kept after
  the dialog closes.
Local only: this window is the only place that sets it - never over radio, telnet or the web.
While remote control is locked (core/security/remote_lock, told by userdb.access) the state line says that System-Web refuses every
sysop login; setting role and password here stays possible.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.UserDB.telnet_access_model import base_call
from gui.settings.port_settings.common import show_state

ROLES = ('', 'admin', 'operator', 'viewer')       # '' = no sysop access (UserDB.rights_manager.GUI_ROLES)


def role_labels(get) -> list:
    return [(role, get('sysweb_role_' + (role or 'none'))) for role in ROLES]


def state_sentence(get, state, selected_role, locked: bool) -> tuple:
    """ (show_state tag, text) for the state line. state: rights_manager.get_gui_access() or None. """
    if state is None:
        return 'off', ''
    role = state['role']
    if selected_role is not None and selected_role != role:
        if not selected_role:
            return 'wait', get('sysweb_state_remove')
        return 'wait', get('sysweb_state_changed').format(selected_role)
    if not role:
        return 'off', get('sysweb_state_none')
    if not state['pw_set']:
        return 'wait', get('sysweb_state_nopw').format(role)
    if locked:
        return 'down', get('sysweb_state_locked').format(role)
    return 'up', get('sysweb_state_ok').format(role, state['pw_date'] or '?', state['call'])


def remote_locked(state) -> bool:
    """ the remote lock as the core told it with the state (userdb.access sysweb.remote_locked); not told: locked
        (fail closed) - only the hint, the lock itself is checked in web/api_sys """
    if not isinstance(state, dict):
        return True                 # SECURITY-294 KANN 2: nothing told (no state) counts as locked, too
    return state.get('remote_locked') is not False


class SysWebAccessFrame(ttk.LabelFrame):
    def __init__(self, parent, user_db_gui):
        self._get = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        super().__init__(parent, text=self._get('sysweb_title'))
        self._user_db_gui = user_db_gui
        self._call = ''
        self._state = None
        self._role_var = tk.StringVar(self)
        self._dialog = None

        # fit rule: below the PRP password on the access page of the 1060 px user DB window - the role box needs no label
        # (its values say it, the tooltip explains)
        self._role_box = ttk.Combobox(self, textvariable=self._role_var, state='readonly', width=10,
                                      values=[text for _role, text in role_labels(self._get)])
        self._role_box.grid(row=0, column=1, sticky='w', padx=(8, 0), pady=6)
        self._role_box.bind('<<ComboboxSelected>>', lambda _e: self._show_state())
        self._set_btn = ttk.Button(self, text=self._get('sysweb_pw_set_btn'), command=self._open_dialog)
        self._set_btn.grid(row=0, column=2, sticky='w', padx=(8, 4), pady=6)
        self._clear_btn = ttk.Button(self, text=self._get('sysweb_pw_clear_btn'), command=self._clear_password)
        self._clear_btn.grid(row=0, column=3, sticky='w', padx=(0, 4), pady=6)
        self._state_label = ttk.Label(self, anchor='w', wraplength=380, justify='left')
        self._state_label.grid(row=1, column=0, columnspan=5, sticky='we', padx=10, pady=(0, 6))
        self.columnconfigure(4, weight=1)
        for widget in (self._role_box, self._set_btn, self._clear_btn):
            Tooltip(widget, self._get('sysweb_help'))

    # ------------------------------------------------------------------ data
    _NO_ACCESS = {'role': '', 'pw_set': False, 'pw_date': ''}

    def _fetch_state(self):
        """ the System-Web state of the base call from the core (userdb.access); no entry: no role, no password;
            None if the core did not answer (as before without User-DB: the frame stays disabled) """
        got = self._user_db_gui.user_db.access(self._call) if self._call else None
        if not got:
            return None
        state = got.get('sysweb')
        return dict(state) if state else dict(self._NO_ACCESS, call=self._call)

    def load(self, entry, state=None):
        """ Show the state of the selected user DB entry (None = nothing selected); state: from userdb.access """
        self._close_dialog()
        call = str(getattr(entry, 'call_str', '') or '') if entry is not None else ''
        self._call = base_call(call) if call else ''          # as rights_manager._base_call_of
        self._state = None
        if self._call:
            self._state = dict(state) if state else self._fetch_state()
        title = self._get('sysweb_title')
        if self._call and self._call != call.upper():
            title = self._get('sysweb_title_base').format(self._call)
        self.configure(text=title)
        self._role_var.set(dict(role_labels(self._get))[self._state['role']] if self._state else '')
        self._role_box.configure(state='readonly' if self._state is not None else 'disabled')
        self._show_state()

    def _selected_role(self):
        if self._state is None:
            return None
        labels = {text: role for role, text in role_labels(self._get)}
        return labels.get(self._role_var.get(), self._state['role'])

    def _show_state(self):
        selected = self._selected_role()
        tag, text = state_sentence(self._get, self._state, selected, remote_locked(self._state))
        show_state(self._state_label, tag, text)
        has_pw = bool(self._state and self._state.get('pw_set'))
        self._set_btn.configure(text=self._get('sysweb_pw_change_btn' if has_pw else 'sysweb_pw_set_btn'),
                                state='normal' if selected else 'disabled')
        self._clear_btn.configure(state='normal' if has_pw else 'disabled')

    def _reload(self, keep_selection: bool = True):
        if not self.winfo_exists():
            return
        selected = self._selected_role() if keep_selection else None
        self._state = self._fetch_state()
        role = selected if selected is not None else self._state['role']
        self._role_var.set(dict(role_labels(self._get))[role])
        self._show_state()

    def save(self):
        """ Called by the "Save" button of the user DB window: apply a changed role. """
        if self._state is None or not self._call:
            return
        role = self._selected_role()
        if role == self._state['role']:
            return
        if not role and not messagebox.askyesno(self._get('sysweb_title'),
                                                self._get('sysweb_role_remove_ask').format(self._call), parent=self):
            self._reload(keep_selection=False)
            return
        def done(ok, error):
            if not ok and self.winfo_exists():
                messagebox.showerror(self._get('sysweb_title'), self._get(error or 'gui_err_call'), parent=self)
            self._reload(keep_selection=False)
        self._user_db_gui.user_db.call('sysweb_access_set', done, call=self._call, role=role)

    # ------------------------------------------------------------------ password
    def _open_dialog(self):
        if self._state is None or not self._call or not self._selected_role():
            return
        if self._dialog is not None:
            self._dialog.lift()
            return
        self._dialog = SysWebPasswordDialog(self, self._call, self._password_entered)

    def _close_dialog(self):
        if self._dialog is not None:
            self._dialog.close()
        self._dialog = None

    def dialog_closed(self):
        self._dialog = None

    def _password_entered(self, password: str, reply):
        """ From the dialog: reply('') = saved (dialog closes), else reply(error key); sets the chosen role, too """
        role, call = self._selected_role(), self._call
        if not role:
            reply('gui_err_role')
            return

        def done(ok, error):
            if not ok:
                reply(error or 'gui_err_call')
                return
            self._reload(keep_selection=False)
            self._sys_msg(self._get('sysweb_pw_saved').format(call))
            reply('')
        self._user_db_gui.user_db.call('sysweb_access_set', done, call=call, role=role, password=password)

    def _clear_password(self):
        if not (self._state and self._state.get('pw_set')):
            return
        if not messagebox.askyesno(self._get('sysweb_title'),
                                   self._get('sysweb_pw_clear_ask').format(self._call), parent=self):
            return
        call = self._call

        def done(ok, error):
            if not ok and self.winfo_exists():
                messagebox.showerror(self._get('sysweb_title'), self._get(error or 'gui_err_call'), parent=self)
            self._reload()
            if ok:
                self._sys_msg(self._get('sysweb_pw_cleared').format(call))
        self._user_db_gui.user_db.call('sysweb_password_clear', done, call=call)

    def _sys_msg(self, text: str):
        try:
            getattr(self._user_db_gui, '_root_win').sysMsg_to_monitor(text)
        except Exception as ex:
            logger.debug(f'System-Web access: no monitor message: {ex}')

    def destroy(self):
        self._close_dialog()
        super().destroy()


class SysWebPasswordDialog(tk.Toplevel):
    """ Enter the password twice. Shows the rules; never shows the password. """

    def __init__(self, owner: SysWebAccessFrame, call: str, on_save):
        super().__init__(owner)
        self._get = owner._get
        self._owner = owner
        self._on_save = on_save
        self.title(self._get('sysweb_pw_dlg_title').format(call))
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
        ttk.Label(body, text=self._get('sysweb_pw_rules'), wraplength=380, justify='left').grid(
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
            pass

    def _save(self):
        password = self._pw1.get()
        error = ''
        if password != self._pw2.get():
            error = 'tn_pw_mismatch'
        if error:
            self._answer(error)
            return
        self._on_save(password, self._answer)   # rules and minimum length: rights_manager.set_gui_access (core)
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
            pass        # no grab (another window had it): nothing to release
        self._owner.dialog_closed()
        try:
            self.destroy()
        except tk.TclError:
            pass        # already gone with the user DB window
