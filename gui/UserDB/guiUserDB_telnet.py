"""
User DB, tab rights: section "Telnet access" (T4.2).

Access mode (off / with password / call only) is applied with the "Save" button of the user DB
window like the other fields. "Set password …" and "Remove password" act at once through the facade
(userdb.telnet_access_set / userdb.telnet_password_clear -> rights_manager), which stores only a hash.
Fern-S2 order 7: the state comes from userdb.access, the commands answer in the Tk thread (job_done).
The password is never shown, never logged and not kept after the dialog closes.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.UserDB.telnet_access_model import mode_labels, mode_from_label, access_sentence, base_call
from gui.settings.port_settings.common import show_state


class TelnetAccessFrame(ttk.LabelFrame):
    def __init__(self, parent, user_db_gui):
        self._get = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        super().__init__(parent, text=self._get('tn_access_title'))
        self._user_db_gui = user_db_gui
        self._call = ''
        self._state = None
        self._mode_var = tk.StringVar(self)
        self._dialog = None

        # tight rows (GUI-121): the access page of the rights tab stacks PRP, System-Web and Telnet and must stay
        # within the 460 px of the user DB window (test_rights_sysweb_access) with the buttons in a row of their own
        ttk.Label(self, text=self._get('tn_access_mode')).grid(row=0, column=0, sticky='w', padx=(10, 6), pady=(4, 2))
        self._mode_box = ttk.Combobox(self, textvariable=self._mode_var, state='readonly', width=30,
                                      values=[text for _mode, text in mode_labels(self._get)])
        self._mode_box.grid(row=0, column=1, sticky='w', pady=(4, 2))
        self._mode_box.bind('<<ComboboxSelected>>', lambda _e: self._show_state())
        # the password buttons in a row of their own under the mode (GUI-121, user DB pages in the left column):
        # beside the mode the access page was 910 px wide in FR with +10 % fonts (vps), wider than the rights tab
        buttons = ttk.Frame(self)
        buttons.grid(row=1, column=0, columnspan=5, sticky='w', padx=(10, 4), pady=(0, 2))
        self._set_btn = ttk.Button(buttons, text=self._get('tn_pw_set_btn'), command=self._open_dialog)
        self._set_btn.pack(side='left', padx=(0, 4))
        self._clear_btn = ttk.Button(buttons, text=self._get('tn_pw_clear_btn'), command=self._clear_password)
        self._clear_btn.pack(side='left', padx=4)
        self._state_label = ttk.Label(self, anchor='w', justify='left', wraplength=560)
        self._state_label.grid(row=2, column=0, columnspan=5, sticky='we', padx=10, pady=(0, 4))
        self.columnconfigure(4, weight=1)

    # ------------------------------------------------------------------ data
    def _fetch_state(self):
        """ the telnet state of the base call from the core (userdb.access), None if not answered """
        state = self._user_db_gui.user_db.access(self._call).get('telnet') if self._call else None
        return dict(state) if state else None

    def load(self, entry, state=None):
        """ Show the state of the selected user DB entry (None = nothing selected); state: from userdb.access """
        self._close_dialog()
        self._call = base_call(getattr(entry, 'call_str', '')) if entry is not None else ''
        self._state = (dict(state) if state else self._fetch_state()) if self._call else None
        title = self._get('tn_access_title')
        if self._call and base_call(entry.call_str) != str(entry.call_str).upper():
            title = self._get('tn_access_title_base').format(self._call)
        self.configure(text=title)
        if self._state is None:
            self._mode_var.set('')
        else:
            self._mode_var.set(dict(mode_labels(self._get))[self._state['mode']])
        widget_state = 'normal' if self._state is not None else 'disabled'
        self._set_btn.configure(state=widget_state)
        self._mode_box.configure(state='readonly' if self._state is not None else 'disabled')
        self._show_state()

    def _selected_mode(self):
        return mode_from_label(self._get, self._mode_var.get()) if self._state is not None else None

    def _show_state(self):
        tag, text = access_sentence(self._get, self._state, self._selected_mode())
        show_state(self._state_label, tag, text)
        has_pw = bool(self._state and self._state.get('pw_set'))
        self._clear_btn.configure(state='normal' if has_pw else 'disabled')

    def _refresh(self, keep_selection: bool = True):
        state = self._fetch_state() if self._call else None
        if state is not None:
            selected = self._selected_mode() if keep_selection else None
            self._state = state
            self._mode_var.set(dict(mode_labels(self._get))[selected or self._state['mode']])
        if self.winfo_exists():
            self._show_state()

    def save(self):
        """ Called by the "Save" button of the user DB window: apply a changed access mode. """
        if self._state is None or not self._call:
            return
        mode = self._selected_mode()
        if mode == self._state.get('mode'):
            return

        def done(ok, error):
            if not self.winfo_exists():
                return
            if not ok:
                messagebox.showerror(self._get('tn_access_title'), self._get(error or 'tn_err_call'), parent=self)
            self._refresh(keep_selection=False)
        self._user_db_gui.user_db.call('telnet_access_set', done, call=self._call, mode=mode)

    # ------------------------------------------------------------------ password
    def _open_dialog(self):
        if self._state is None or not self._call:
            return
        if self._dialog is not None:
            self._dialog.lift()
            return
        self._dialog = TelnetPasswordDialog(self, self._call, self._password_entered)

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
            reply('tn_err_call')
            return

        def done(ok, error):
            if not ok:
                reply(error or 'tn_err_call')
                return
            if self.winfo_exists():
                # setting a password means: access with password
                self._mode_var.set(dict(mode_labels(self._get))['password'])
                self._refresh()
            self._sys_msg(self._get('tn_pw_saved').format(call))
            reply('')
        self._user_db_gui.user_db.call('telnet_access_set', done, call=call, mode='password', password=password)

    def _clear_password(self):
        if not (self._state and self._state.get('pw_set')):
            return
        if not messagebox.askyesno(self._get('tn_pw_clear_title'),
                                   self._get('tn_pw_clear_ask').format(self._call), parent=self):
            return
        call = self._call

        def done(ok, _error):
            if self.winfo_exists():
                self._refresh(keep_selection=False)
            if ok:
                self._sys_msg(self._get('tn_pw_cleared').format(call))
        self._user_db_gui.user_db.call('telnet_password_clear', done, call=call)

    def _sys_msg(self, text: str):
        try:
            getattr(self._user_db_gui, '_root_win').sysMsg_to_monitor(text)
        except Exception as ex:
            logger.debug(f'Telnet access: no monitor message: {ex}')

    def destroy(self):
        self._close_dialog()
        super().destroy()


class TelnetPasswordDialog(tk.Toplevel):
    """ Enter the password twice. Shows the rules and the plain-text hint; never shows the password. """

    def __init__(self, owner: TelnetAccessFrame, call: str, on_save):
        super().__init__(owner)
        self._get = owner._get
        self._owner = owner
        self._on_save = on_save
        self.title(self._get('tn_pw_dlg_title').format(call))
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
        ttk.Label(body, text=self._get('tn_pw_rules'), wraplength=380, justify='left').grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(8, 2))
        hint = ttk.Label(body, wraplength=380, justify='left')
        hint.grid(row=3, column=0, columnspan=2, sticky='w', pady=(2, 6))
        show_state(hint, 'wait', self._get('tn_pw_plain_hint'))
        self._error = ttk.Label(body, wraplength=380, justify='left')
        self._error.grid(row=4, column=0, columnspan=2, sticky='w')
        buttons = ttk.Frame(body)
        buttons.grid(row=5, column=0, columnspan=2, sticky='e', pady=(10, 0))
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
        if not password:                # an empty field is no password (the core takes '' as "no new password")
            self._answer('tn_pw_empty')
            return
        if password != self._pw2.get():
            self._pw2.set('')
            self._answer('tn_pw_mismatch')
            return
        # the core checks the other rules (telnet_auth.check_password_rules): the error key comes back by job_done
        self._on_save(password, self._answer)        # Fern-S2 order 7: the core answers (job_done)
        password = None

    def _answer(self, error: str):
        """ '' = saved: the dialog closes; else the error under the fields, the input stays (a rule of the core) """
        if error:
            try:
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
            pass
        self._owner.dialog_closed()
        try:
            self.destroy()
        except tk.TclError:
            pass
