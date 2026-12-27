"""
    PoPT - APRS settings, tab "Server": the built-in APRS server (PRIO 74, ax25aprs/aprs_server.py).
    Checks are Tk-free (aprs_srv_config.cfg_from_form). Public reach only after a two-step confirmation.
    Saving restarts only the server (APRSmain.srv_apply), never APRSmain.reinit(): beacons, digi and IGate stay
    untouched. The password is hashed at once; the entry fields are cleared after saving.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from ax25aprs.aprs_limits_constant import MAX_CLIENTS
from ax25aprs.aprs_srv_config import cfg_from_form
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.aprs import aprs_ui
from gui.guiMain.ask_again import AskAgain, after_again


class APRSserverSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        cfg = dict(aprs_ui.cfg(self).get_CFG_aprs_srv())   # the mirror's copy (Fern-GUI S2 order 5)
        self._cfg = cfg
        self._error = ''
        self.on_var = tk.BooleanVar(self, value=bool(cfg.get('on')))
        self.bind_var = tk.StringVar(self, value=str(cfg.get('bind', '127.0.0.1')))
        self.port_var = tk.StringVar(self, value=str(cfg.get('port', 14580)))
        self.allow_var = tk.StringVar(self, value=' '.join(cfg.get('allow') or []))
        self.max_var = tk.StringVar(self, value=str(cfg.get('max_clients', 4)))
        self.feed_is_var = tk.BooleanVar(self, value=bool(cfg.get('feed_is')))
        self.pw_var = tk.StringVar(self)
        self.pw2_var = tk.StringVar(self)
        self._clear_pw = False

        frame = ttk.LabelFrame(self, text=self._getTabStr('aprs_srv_frame'))
        frame.pack(fill='x', padx=10, pady=10)
        frame.columnconfigure(1, weight=1)
        ttk.Checkbutton(frame, text=self._getTabStr('aprs_srv_on'), variable=self.on_var).grid(
            row=0, column=0, columnspan=2, sticky='w', padx=5, pady=4)
        rows = (('aprs_srv_bind', ttk.Entry(frame, textvariable=self.bind_var, width=28)),
                ('aprs_srv_port', ttk.Spinbox(frame, from_=1024, to=65535, width=7, textvariable=self.port_var)),
                ('aprs_srv_allow', ttk.Entry(frame, textvariable=self.allow_var, width=40)),
                ('aprs_srv_max', ttk.Spinbox(frame, from_=1, to=MAX_CLIENTS, width=4, textvariable=self.max_var)))
        for row, (key, widget) in enumerate(rows, start=1):
            ttk.Label(frame, text=self._getTabStr(key)).grid(row=row, column=0, sticky='w', padx=5, pady=3)
            widget.grid(row=row, column=1, sticky='w', padx=5, pady=3)
        ttk.Checkbutton(frame, text=self._getTabStr('aprs_srv_feed_is'), variable=self.feed_is_var).grid(
            row=5, column=0, columnspan=2, sticky='w', padx=5, pady=4)

        pw_frame = ttk.LabelFrame(self, text=self._getTabStr('aprs_srv_pw'))
        pw_frame.pack(fill='x', padx=10, pady=(0, 10))
        ttk.Entry(pw_frame, textvariable=self.pw_var, show='*', width=24).grid(row=0, column=0, padx=5, pady=4)
        ttk.Label(pw_frame, text=self._getTabStr('aprs_srv_pw2')).grid(row=0, column=1, padx=5)
        ttk.Entry(pw_frame, textvariable=self.pw2_var, show='*', width=24).grid(row=0, column=2, padx=5, pady=4)
        self._pw_state = ttk.Label(pw_frame)
        self._pw_state.grid(row=1, column=0, columnspan=2, sticky='w', padx=5, pady=4)
        ttk.Button(pw_frame, text=self._getTabStr('aprs_srv_pw_clear'), command=self._clear_password).grid(
            row=1, column=2, sticky='e', padx=5, pady=4)

        self._status = ttk.Label(self, justify='left', wraplength=520)
        self._status.pack(fill='x', padx=15)
        ttk.Label(self, text=self._getTabStr('aprs_srv_note'), wraplength=520, justify='left').pack(
            fill='x', padx=15, pady=(8, 4))
        self._show_state()

    def _show_state(self, error: str = '', arg: str = ''):
        has_pw = bool(self._cfg.get('secret')) and not self._clear_pw
        self._pw_state.configure(text=self._getTabStr('aprs_srv_pw_set' if has_pw else 'aprs_srv_pw_unset'))
        if error:
            self._status.configure(text=self._getTabStr(f'aprs_srv_err_{error}').format(arg))
            return
        aprs_ui.ask(self, 'aprs.srv_status', self._show_srv_status)

    def _show_srv_status(self, state):
        """ the answer of aprs.srv_status (R68: without waiting) """
        if not self.winfo_exists():
            return
        if not isinstance(state, dict):
            # NETMAP-LEER (R73): no answer is not 'off' - the line stays as it is, asked again later
            if getattr(self, '_srv_again', None) is None:
                self._srv_again = AskAgain()
            after_again(self, self._srv_again, lambda: aprs_ui.ask(self, 'aprs.srv_status', self._show_srv_status))
            return
        if getattr(self, '_srv_again', None) is not None:
            self._srv_again.answered()
        if state.get('running'):
            text = self._getTabStr('aprs_srv_status_run').format(clients=state.get('clients', 0))
        elif state.get('problem') and state.get('problem') != 'off':
            text = self._getTabStr(f"aprs_srv_err_{state['problem']}")
        else:
            text = self._getTabStr('aprs_srv_status_off')
        self._status.configure(text=text)

    def _clear_password(self):
        self._clear_pw = True
        self.pw_var.set('')
        self.pw2_var.set('')
        self._show_state()

    def _confirm_public(self) -> bool:
        title = self._getTabStr('aprs_srv_pub_title')
        return (messagebox.askokcancel(title, self._getTabStr('aprs_srv_pub_ask1'), parent=self)
                and messagebox.askokcancel(title, self._getTabStr('aprs_srv_pub_ask2'), icon='warning',
                                           parent=self))

    def save_config(self) -> bool:
        """ always False: no APRSmain.reinit() (beacons/digi/IGate stay as they are) """
        cfg, error, arg, confirm = cfg_from_form(
            self._cfg, self.on_var.get(), self.bind_var.get(), self.port_var.get(), self.allow_var.get(),
            self.max_var.get(), self.feed_is_var.get(), self.pw_var.get(), self.pw2_var.get(), self._clear_pw)
        self.pw_var.set('')
        self.pw2_var.set('')
        if error:
            self._show_state(error, arg)
            return False
        if confirm:
            if self._confirm_public():
                cfg['public'] = True
            else:
                cfg['on'] = False
                error = 'not_confirmed'
        self._clear_pw = False
        if cfg == self._cfg:
            self._error = error
            self._show_state(error)
            return False
        self._cfg = cfg
        # written, saved and applied (srv_apply) by aprs.settings_save; the state is shown when it is done
        self._root_win.set_area_cfg('aprs_srv', cfg)
        self._error = error
        self._show_state(error)
        return False

    def after_save(self, _ok: bool = True):
        """ the main window's 'Save' is done in the core: the server state now """
        self._show_state(self._error)
        self._error = ''
