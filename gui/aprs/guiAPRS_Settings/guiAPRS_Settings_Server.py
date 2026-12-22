"""
    PoPT - APRS settings, tab "Server": the built-in APRS server (PRIO 74, ax25aprs/aprs_server.py).
    Checks are Tk-free (aprs_server.cfg_from_form). Public reach only after a two-step confirmation.
    Saving restarts only the server (APRSmain.srv_apply), never APRSmain.reinit(): beacons, digi and IGate stay
    untouched. The password is hashed at once; the entry fields are cleared after saving.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from ax25aprs.aprs_server import MAX_CLIENTS, cfg_from_form
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class APRSserverSettings(ttk.Frame):
    def __init__(self, tabctl, root_win):
        ttk.Frame.__init__(self, tabctl)
        self._root_win = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        cfg = POPT_CFG.get_CFG_aprs_srv()
        self._cfg = cfg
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

    def _ais(self):
        try:
            return self._root_win.popt_main_gui.get_AIS_mainGUI()
        except AttributeError:
            return None

    def _show_state(self, error: str = '', arg: str = ''):
        has_pw = bool(self._cfg.get('secret')) and not self._clear_pw
        self._pw_state.configure(text=self._getTabStr('aprs_srv_pw_set' if has_pw else 'aprs_srv_pw_unset'))
        if error:
            self._status.configure(text=self._getTabStr(f'aprs_srv_err_{error}').format(arg))
            return
        ais = self._ais()
        state = ais.srv_status() if hasattr(ais, 'srv_status') else {'running': False, 'problem': ''}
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
            self._show_state(error)
            return False
        self._cfg = cfg
        POPT_CFG.set_CFG_aprs_srv(cfg)
        POPT_CFG.request_save()
        ais = self._ais()
        if hasattr(ais, 'srv_apply'):
            try:
                ais.srv_apply()
            except Exception as ex:     # noqa: BLE001 - the settings window must stay usable
                logger.error(f'APRS server: apply failed: {ex!r}')
        self._show_state(error)
        return False
