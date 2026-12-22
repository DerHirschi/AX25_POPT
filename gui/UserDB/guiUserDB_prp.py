import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab


class GUI_PRP_Options(ttk.Frame):
    def __init__(self, frame, user_db_gui):
        super().__init__(frame)
        self._user_db_gui = user_db_gui
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._prp_global_lbl = self._getTabStr('prp_global')
        self._prp_on_lbl = self._getTabStr('prp_on')
        self._prp_off_lbl = self._getTabStr('prp_off')
        self._prp_option_values = [self._prp_global_lbl, self._prp_on_lbl, self._prp_off_lbl]
        self._prp_option_map = {
            self._prp_global_lbl: None,
            self._prp_on_lbl: True,
            self._prp_off_lbl: False,
        }
        self._prp_handshake_var = tk.StringVar(self, self._prp_global_lbl)
        self._prp_cli_esc_var = tk.StringVar(self, self._prp_global_lbl)
        self._comp_peer_var = tk.StringVar(self, self._prp_global_lbl)      # COMP (DEV-FileTransfer)
        self._comp_map = {self._prp_global_lbl: '', self._prp_on_lbl: 'on', self._prp_off_lbl: 'off'}
        self._prp_auto_login_var = tk.BooleanVar(self)
        self._create_widgets()
        self._load_current()

    def _create_widgets(self):
        main_frame = ttk.Frame(self)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)

        ttk.Label(main_frame, text=self._getTabStr('prp_handshake_always')).grid(
            row=0, column=0, sticky="w", padx=10, pady=6
        )
        ttk.Combobox(main_frame, textvariable=self._prp_handshake_var,
                     values=self._prp_option_values, state="readonly", width=12).grid(
            row=0, column=1, sticky="w", padx=10, pady=6
        )

        ttk.Label(main_frame, text=self._getTabStr('prp_cli_esc_always')).grid(
            row=1, column=0, sticky="w", padx=10, pady=6
        )
        ttk.Combobox(main_frame, textvariable=self._prp_cli_esc_var,
                     values=self._prp_option_values, state="readonly", width=12).grid(
            row=1, column=1, sticky="w", padx=10, pady=6
        )

        ttk.Label(main_frame, text=self._getTabStr('userdb_comp_peer')).grid(
            row=2, column=0, sticky="w", padx=10, pady=6
        )
        ttk.Combobox(main_frame, textvariable=self._comp_peer_var,
                     values=self._prp_option_values, state="readonly", width=12).grid(
            row=2, column=1, sticky="w", padx=10, pady=6
        )

        ttk.Checkbutton(main_frame, text=self._getTabStr('prp_auto_login'),
                        variable=self._prp_auto_login_var).grid(
            row=3, column=0, columnspan=2, sticky="w", padx=10, pady=6
        )

        ttk.Label(main_frame, text=self._getTabStr('prp_handshake_hint'),
                  wraplength=600).grid(
            row=4, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 6)
        )

    def _set_prp_option_var(self, var, value):
        if value is None:
            var.set(self._prp_global_lbl)
        elif bool(value):
            var.set(self._prp_on_lbl)
        else:
            var.set(self._prp_off_lbl)

    def _load_current(self):
        self._current_entry = self._user_db_gui.current_ent
        if not self._current_entry:
            self._prp_handshake_var.set(self._prp_global_lbl)
            self._prp_cli_esc_var.set(self._prp_global_lbl)
            self._comp_peer_var.set(self._prp_global_lbl)
            self._prp_auto_login_var.set(False)
            return

        self._set_prp_option_var(self._prp_handshake_var,
                                 getattr(self._current_entry, 'prp_handshake_always', None))
        self._set_prp_option_var(self._prp_cli_esc_var,
                                 getattr(self._current_entry, 'prp_cli_esc_always', None))
        self._prp_auto_login_var.set(bool(getattr(self._current_entry, 'prp_auto_login', False)))
        comp = getattr(self._current_entry, 'comp_peer', '')
        self._comp_peer_var.set({'on': self._prp_on_lbl, 'off': self._prp_off_lbl}.get(comp, self._prp_global_lbl))

    def save(self):
        if not self._current_entry:
            logger.warning("Kein User zum Speichern")
            return

        setattr(self._current_entry, 'prp_handshake_always',
                self._prp_option_map.get(self._prp_handshake_var.get(), None))
        setattr(self._current_entry, 'prp_cli_esc_always',
                self._prp_option_map.get(self._prp_cli_esc_var.get(), None))
        setattr(self._current_entry, 'prp_auto_login', bool(self._prp_auto_login_var.get()))
        setattr(self._current_entry, 'comp_peer', self._comp_map.get(self._comp_peer_var.get(), ''))

    def on_entry_selected(self):
        self._load_current()
