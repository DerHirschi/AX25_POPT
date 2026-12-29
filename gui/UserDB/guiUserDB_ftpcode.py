"""
User DB, rights tab, access page: the FTP one-time code of a base call (R78 A1, KOORDINATION>USERDB-93;
doc/protokolle/ftp_ipoax25.md section 3.2 and 8: "User DB entry (local GUI only)").

    state   userdb.ftp_code_state(call)   -> set / not set (never the secret)
    make    userdb.ftp_code_make(call)    -> the secret, shown ONCE in a small window (text and otpauth line for
                                             an authenticator app); closing it forgets it
    delete  userdb.ftp_code_delete(call)

The three are role admin. In the remote GUI (KOORDINATION>USERDB-121, SECURITY>USERDB-60) the row is the same: make
asks with reveal (the core's gate: TLS / loopback / secrets_plain, step-up; refused before a code is made, the
gate's text shown), delete and make ask for the step-up password when the core wants it. The secret is never
logged, never kept in this object and never put into a Tk variable of the tab. Tk thread only.
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain import ui_access


# as ax25.ax25_ft.ftp.ftp_auth DIGITS / STEP_S (no core import in the GUI, ui_port arch rule; test checks equality)
OTP_DIGITS = 6
OTP_STEP_S = 30
SHOW_S = 300            # SECURITY>KOORDINATION-704: the secret window closes itself after 5 min (unattended screen)


def otpauth_text(call: str, secret_b32: str) -> str:
    """ the otpauth line of an authenticator app (as ftp_auth.otpauth_line, from the Base32 text the core sends) """
    return f'otpauth://totp/PoPT:{call}?secret={secret_b32}&issuer=PoPT&digits={OTP_DIGITS}&period={OTP_STEP_S}'


def base_of(call: str) -> str:
    return str(call or '').split('-')[0].strip().upper()


class FtpCodeRow:
    """ a small frame of its own, packed by the access page beside Telnet and Mail (fit rule, KOORDINATION>
        USERDB-100: a row more in the PRP frame made the rights tab 33 px too high on ws2): the state, then the
        two buttons one below the other """

    def __init__(self, parent, user_db_gui):
        self._get = lambda key: get_strTab(key, POPT_CFG.get_guiCFG_language())
        self._gui = user_db_gui
        self._call = ''
        self._ask = 0                   # generation of the state asked (an older answer is dropped)
        self._busy = False
        self.dialog = None
        self.frame = frame = ttk.LabelFrame(parent, text=self._get('ftp_code_label').rstrip(':'))
        self.state_var = tk.StringVar(frame)
        # the state in the frame's title ('FTP-Code: eingerichtet'): a label row made the tab too high (ws2)
        self.state_var.trace_add('write', lambda *_a: self._title())
        self.make_btn = ttk.Button(frame, text=self._get('ftp_code_make'), command=self.make)
        self.make_btn.pack(fill='x', padx=4, pady=(2, 2))
        self.delete_btn = ttk.Button(frame, text=self._get('ftp_code_delete'), command=self.delete)
        self.delete_btn.pack(fill='x', padx=4, pady=(0, 4))

    def _title(self):
        state = self.state_var.get()
        text = self._get('ftp_code_label').rstrip(':')
        try:
            self.frame.configure(text=f'{text}: {state}' if state else text)
        except tk.TclError:
            pass                        # the tab is gone

    @property
    def remote(self) -> bool:
        return ui_access.remote(self._gui)

    # ------------------------------------------------------------------ state
    def load(self, call: str):
        """ another entry: its state asked (base call) """
        call = base_of(call)
        if call != self._call:
            self._close_dialog()        # the secret of another entry is never left open
        self._call = call
        self._ask += 1
        gen = self._ask
        if not self._call:
            self.state_var.set('')
            return
        self.state_var.set('…')

        def came(ok, _error='', value=None):
            if gen != self._ask:
                return                  # another entry meanwhile
            if not ok or not isinstance(value, dict) or not value.get('ready', False):
                self.state_var.set(self._get('ftp_code_unknown'))
                return
            self.state_var.set(self._get('ftp_code_set' if value.get('set') else 'ftp_code_unset'))
        if not ui_access.core_query_async(self._gui, 'userdb.ftp_code_state', came, call=self._call):
            self.state_var.set(self._get('ftp_code_unknown'))

    def _reload(self, call):
        if call == self._call:
            self.load(call)

    # ------------------------------------------------------------------ make / delete
    def make(self):
        call = self._call
        if not call or self._busy:
            return
        if not messagebox.askyesno(self._get('ftp_code_label'), self._get('ftp_code_make_ask').format(call),
                                   parent=self._gui):
            return
        self._send_make(call)

    def _send_make(self, call):
        self._busy = True

        def done(ok, error='', result=None):
            self._busy = False
            secret = result.get('secret') if ok and isinstance(result, dict) else None
            if not secret:
                logger.info(f'User DB: FTP code for {call} not made: {error}')     # never a secret here
                self._say_error(error)
                self._reload(call)
                return
            self._show_once(call, str(secret))
            self._reload(call)
        if self.remote:                 # the secret only through the reveal gate; step-up: the dialog, then again
            def retry():
                self._busy = False
                self._send_make(call)
            sent = ui_access.core_call_reveal(self._gui, 'userdb.ftp_code_make',
                                              ui_access.guard_step_up(self._gui, done, retry), call=call)
        else:
            sent = ui_access.core_call_result(self._gui, 'userdb.ftp_code_make', done, call=call)
        if not sent:
            self._busy = False
            self._say_error('not sent')

    def delete(self):
        call = self._call
        if not call or self._busy:
            return
        if not messagebox.askyesno(self._get('ftp_code_label'), self._get('ftp_code_delete_ask').format(call),
                                   parent=self._gui):
            return
        self._busy = True

        def done(ok, error=''):
            self._busy = False
            if not ok:
                self._say_error(error)
            self._reload(call)
        if not ui_access.core_call_then(self._gui, 'userdb.ftp_code_delete', done, call=call):
            self._busy = False
            self._say_error('not sent')

    def _say_error(self, error):
        try:
            messagebox.showerror(self._get('ftp_code_label'), self._get('ftp_code_failed').format(error or '?'),
                                 parent=self._gui)
        except tk.TclError:
            pass                        # the window is gone: nothing to say

    # ------------------------------------------------------------------ the secret, once
    def _show_once(self, call: str, secret: str):
        """ a small window with the secret and the otpauth line; nothing kept when it closes """
        self._close_dialog()
        try:
            win = tk.Toplevel(self._gui)
        except tk.TclError:
            return                      # the User DB window closed meanwhile: the secret is dropped
        self.dialog = win
        win.title(self._get('ftp_code_label') + ' ' + call)
        win.transient(self._gui)
        ttk.Label(win, text=self._get('ftp_code_once').format(SHOW_S // 60), wraplength=420, justify='left').pack(padx=10, pady=(8, 4),
                                                                                           anchor='w')
        for text in (secret, otpauth_text(call, secret)):
            box = tk.Text(win, height=2 if len(text) > 60 else 1, width=64, wrap='char')
            box.insert('1.0', text)
            box.configure(state='disabled')
            box.pack(padx=10, pady=2, fill='x')
        ttk.Button(win, text=self._get('ftp_code_close'), command=self._close_dialog).pack(pady=(4, 8))
        win.protocol('WM_DELETE_WINDOW', self._close_dialog)
        win.after(int(SHOW_S * 1000), lambda: self._close_if(win))

    def _close_if(self, win):
        """ the time is up: closes this window (not a later one) """
        if self.dialog is win:
            self._close_dialog()

    def _close_dialog(self):
        win, self.dialog = self.dialog, None
        if win is None:
            return
        try:
            win.destroy()
        except tk.TclError:
            pass                        # gone already
