import tkinter as tk
from tkinter import messagebox, ttk

from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx, mirror_of
from cfg.logger_config import logger
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.prp.shell_proxy import ShellProxy
from gui.prp.ui_key_proxy import UiKeyProxy
from gui.settings.prp_shell_section import PRPShellSection, keep_console_values, on_question
from gui.settings.prp_ui_section import PRPUISection
from prp.prp_shell_const import PASSWORD_MIN
from prp.prp_admin.prp_admin_modules.run_cmd_const import (RUN_CMD_ALL, parse_whitelist_text, format_whitelist_text,
                                                          risky_entries)


WRAP = 760          # px: the hints of the options group (one width; 600 made the page too tall at +10 %, all languages)


class PRPSettings(ttk.Frame):
    def __init__(self, tabctl, root_win=None):
        ttk.Frame.__init__(self, tabctl)
        # R73 (live 2.127.90): the way to the core for cfg_tx (cfg_write.UP_ATTRS) - root_win was not kept, the
        # PRP page saved nothing in PoPT since R67 ("without a way to the core")
        self._settings_win = root_win
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())

        self._handshake_always_var = tk.BooleanVar(self)
        self._cli_esc_always_var = tk.BooleanVar(self)
        self._handshake_timeout_var = tk.IntVar(self)
        self._run_cmd_var = tk.BooleanVar(self)
        self._run_cmd_whitelist_var = tk.StringVar(self)

        self.masked = []                # GCV-7 (R83): own fields the station sent masked - the page is locked
        self._create_widgets()
        self._load_cfg()
        self._lock_masked()

    # GCV-7 (R83): the fields this page reads and writes itself (the pair keys and the console have their own way)
    OWN_KEYS = ('handshake_always', 'cli_esc_always', 'handshake_timeout', 'admin_run_cmd', 'admin_run_cmd_whitelist')

    def _lock_masked(self):
        """ a value of OWN_KEYS the core sent masked ('***'): shown as the factory value before, saved as it -
        now every input of the page disabled, the hint says which, save_config writes nothing """
        from gui.settings.cfg_write import masked_fields
        from gui.settings.settings_base import _disable_inputs
        from gui.settings.port_settings.common import show_state
        self.masked = masked_fields(self, 'prp_cfg', self.OWN_KEYS)
        if not self.masked:
            return
        _disable_inputs(self)
        self._masked_lbl = self._timeout_hint       # the hint line of the options (no extra row: 1280x720)
        self._masked_lbl.configure(wraplength=1000, justify='left')
        show_state(self._masked_lbl, 'down', get_strTab('sett_masked_locked', POPT_CFG.get_guiCFG_language()).format(
            fields=', '.join(self.masked)))

    def _create_widgets(self):
        # sub tabs: the page must fit the settings window at 1280x720 without scrolling (GUI rule)
        self.pages = ttk.Notebook(self)
        self.pages.pack(fill="both", expand=True, padx=6, pady=6)
        options_page = ttk.Frame(self.pages)
        self.pages.add(options_page, text=self._getTabStr('prp_options'))
        main_frame = ttk.LabelFrame(options_page, text=self._getTabStr('prp_options'))
        main_frame.pack(fill="x", padx=10, pady=10)
        # PRIO 76: PRP over UI (switch, mode, pair keys)
        try:
            own_calls = mirror_of(self).get_stat_CFG_keys()
        except Exception as ex:
            logger.warning(f"PRP settings: own stations not readable ({type(ex).__name__})")
            own_calls = []
        ui_page = ttk.Frame(self.pages)
        self.pages.add(ui_page, text=self._getTabStr('prp_ui_tab'))
        self.ui_section = PRPUISection(ui_page, self._getTabStr, own_calls=own_calls,
                                       store=UiKeyProxy(self))
        self.ui_section.pack(fill="x", padx=10, pady=10)
        self._own_calls = own_calls
        self._shell_proxy = ShellProxy(self)        # PRIO 104 (N189): the console, see _build_shell_row
        self._shell_top = None
        self._shell_on_var = tk.BooleanVar(self)
        self._shell_ask = lambda title, text: messagebox.askyesno(title, text, parent=self, icon='warning')
        self._shell_say = lambda title, text: messagebox.showwarning(title, text, parent=self)
        self._run_cmd_say = self._shell_say         # K7: RUN_COMMAND with risky entries, when saved

        handshake = ttk.Checkbutton(
            main_frame,
            text=self._getTabStr('prp_handshake_always'),
            variable=self._handshake_always_var,
        )
        handshake.grid(row=0, column=0, columnspan=2, sticky="w", padx=15, pady=8)
        # PRIO 171: who sends on its own (sysop stations only) - the long text as a tooltip, the hint stays one line
        self._handshake_tip = Tooltip(handshake, self._getTabStr('prp_handshake_tip'))

        ttk.Label(
            main_frame,
            text=self._getTabStr('prp_handshake_hint'),
            wraplength=WRAP,
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=30, pady=(0, 8))

        ttk.Checkbutton(
            main_frame,
            text=self._getTabStr('prp_cli_esc_always'),
            variable=self._cli_esc_always_var,
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=15, pady=8)

        ttk.Label(
            main_frame,
            text=self._getTabStr('prp_handshake_timeout'),
        ).grid(row=3, column=0, sticky="w", padx=15, pady=8)

        ttk.Spinbox(
            main_frame,
            from_=60,
            to=3600,
            increment=10,
            width=8,
            textvariable=self._handshake_timeout_var,
        ).grid(row=3, column=1, sticky="w", padx=15, pady=8)

        self._timeout_hint = ttk.Label(
            main_frame,
            text=self._getTabStr('prp_handshake_timeout_hint'),
        )
        self._timeout_hint.grid(row=4, column=0, columnspan=2, sticky="w", padx=15, pady=(0, 12))

        # == PRP-Admin RUN_COMMAND (S1) - Standard aus
        ttk.Separator(main_frame, orient='horizontal').grid(
            row=5, column=0, columnspan=2, sticky="ew", padx=15, pady=8)

        ttk.Checkbutton(
            main_frame,
            text=self._getTabStr('prp_admin_run_cmd'),
            variable=self._run_cmd_var,
        ).grid(row=6, column=0, sticky="w", padx=15, pady=8)
        self._build_shell_row(main_frame, row=6)       # PRIO 104 (N189): beside RUN_COMMAND, no row of its own

        ttk.Label(
            main_frame,
            text=self._getTabStr('prp_admin_run_cmd_hint') + ' ' + self._getTabStr('prp_admin_run_cmd_args_hint'),
            wraplength=WRAP,
        ).grid(row=7, column=0, columnspan=2, sticky="w", padx=30, pady=(0, 8))

        ttk.Label(
            main_frame,
            text=self._getTabStr('prp_admin_run_cmd_whitelist'),
            wraplength=360,         # FR/ES with wider fonts pushed the entry out of the frame (DEV-PRP PRP>GUI-2-1)
            justify=tk.LEFT,
        ).grid(row=8, column=0, sticky="w", padx=15, pady=8)

        ttk.Entry(
            main_frame,
            width=36,       # GUI-2-101: 40 was 5 px too wide (FR, awdark, 10 % wider fonts, vps)
            textvariable=self._run_cmd_whitelist_var,
        ).grid(row=8, column=1, sticky="w", padx=15, pady=8)

        # N41: '*', Shells/Interpreter in der Liste geben alles frei -> deutlich warnen (Text, nicht nur Farbe);
        # leere Liste = kein Befehl erlaubt -> Hinweis
        self._run_cmd_warn = ttk.Label(
            main_frame,
            text=self._getTabStr('prp_admin_run_cmd_all_warn'),
            wraplength=WRAP,
            foreground='#b00020',
        )
        self._run_cmd_warn.grid(row=9, column=0, columnspan=2, sticky="w", padx=15, pady=(0, 8))
        self._run_cmd_var.trace_add('write', lambda *_: self._update_run_cmd_warn())
        self._run_cmd_whitelist_var.trace_add('write', lambda *_: self._update_run_cmd_warn())

    # ------------------------------------------------------------------ PRIO 104 console (N189)
    def _build_shell_row(self, parent, row: int):
        """ the console switch beside RUN_COMMAND (user decision N189: no sub tab of its own; the page fits 1280x720
        and 1536x810). Switching on shows the warning first and asks; it goes to the core at once through the facade
        (prp.shell_set, local only, CORE_ONLY), not with the tab. Calls, keys and the brake: the dialog. """
        line = ttk.Frame(parent)
        line.grid(row=row, column=1, sticky="w", padx=15, pady=0)
        self._shell_check = ttk.Checkbutton(line, text=self._getTabStr('prp_sh_quick'), variable=self._shell_on_var,
                                            command=self._shell_toggled)
        self._shell_check.grid(row=0, column=0, sticky="w", padx=(0, 10))
        self._shell_tip = Tooltip(self._shell_check, self._getTabStr('prp_sh_hint').format(PASSWORD_MIN))
        ttk.Button(line, text=self._getTabStr('prp_sh_setup'), command=self.open_shell).grid(row=0, column=1)
        self._update_shell_state()

    def _update_shell_state(self):
        """ the switch shows the core's state; without it (a remote GUI, no core) it cannot be used here """
        try:
            if not self._shell_check.winfo_exists():
                return
            try:
                state = self._shell_proxy.state()
            except Exception:       # noqa: no answer - the switch is greyed out, the dialog says why
                self._shell_on_var.set(False)
                self._shell_check.state(['disabled'])
                # R73 (gap audit R2): the tooltip says why (a remote GUI: only at the core's computer)
                self._shell_tip.set_text('\n\n'.join((self._getTabStr('prp_sh_core_only'),
                                                       self._getTabStr('prp_sh_hint').format(PASSWORD_MIN))))
                return
            self._shell_on_var.set(state.get('on') is True)
            self._shell_check.state(['!disabled'])
            self._shell_tip.set_text(self._getTabStr('prp_sh_hint').format(PASSWORD_MIN))
        except tk.TclError:     # the settings window closes with the dialog open: nothing left to show
            return

    def _shell_toggled(self):
        on = bool(self._shell_on_var.get())
        title = self._getTabStr('prp_sh_title')
        try:
            state = self._shell_proxy.state()
        except Exception as ex:
            self._update_shell_state()
            self._shell_say(title, self._getTabStr('prp_sh_err').format(str(ex)[:100]))
            return False
        if on and state.get('on') is not True and not self._shell_ask(title, on_question(
                self._getTabStr, state, state.get('calls') or [])):
            self._update_shell_state()
            return False

        def done(ok, error, _result):
            if not ok:
                self._shell_say(title, self._getTabStr('prp_sh_err').format(str(error)[:100]))
            self._update_shell_state()
        self._shell_proxy.send('prp.shell_set', done, on=on)
        return True

    def open_shell(self):
        """ the console settings in a dialog over the settings window (one at a time) """
        if self._shell_top is not None and self._shell_top.winfo_exists():
            self._shell_top.lift()
            return self._shell_top
        top = tk.Toplevel(self)
        top.title(self._getTabStr('prp_sh_title'))
        top.transient(self.winfo_toplevel())
        self.shell_section = PRPShellSection(top, self._getTabStr, own_calls=self._own_calls,
                                             proxy=self._shell_proxy)
        self.shell_section.pack(fill="both", expand=True, padx=10, pady=10)
        ttk.Button(top, text='OK', command=top.destroy).pack(pady=(0, 10))
        top.bind('<Destroy>', lambda e: self._update_shell_state() if e.widget is top else None)
        self._shell_top = top
        return top

    def _update_run_cmd_warn(self):
        try:
            enabled = bool(self._run_cmd_var.get())
            words   = parse_whitelist_text(self._run_cmd_whitelist_var.get())
        except tk.TclError:
            enabled, words = False, []
        text, color = run_cmd_warning(enabled, words, self._getTabStr)
        if not text:
            self._run_cmd_warn.grid_remove()
            return
        self._run_cmd_warn.configure(text=text, foreground=color)
        self._run_cmd_warn.grid()

    def _load_cfg(self):
        cfg = mirror_of(self).prp_cfg
        try:
            timeout = int(cfg.get('handshake_timeout', 90))
        except (TypeError, ValueError, tk.TclError):
            timeout = 90
        self._handshake_always_var.set(bool(cfg.get('handshake_always', False)))
        self._cli_esc_always_var.set(bool(cfg.get('cli_esc_always', True)))
        self._handshake_timeout_var.set(max(60, min(timeout, 3600)))
        self._run_cmd_var.set(bool(cfg.get('admin_run_cmd', False)))
        wl = cfg.get('admin_run_cmd_whitelist', [])
        self._run_cmd_whitelist_var.set(format_whitelist_text(wl if isinstance(wl, (list, tuple)) else []))
        self._update_run_cmd_warn()
        self.ui_section.load(cfg)

    def save_config(self):
        if self.masked:
            return False                # GCV-7: locked - never the factory value over the station's
        try:
            timeout = int(self._handshake_timeout_var.get())
        except (TypeError, ValueError, tk.TclError):
            timeout = 90
        timeout = max(60, min(timeout, 3600))
        self._handshake_timeout_var.set(timeout)

        if self.ui_section.check() is not None:     # gap audit r53: bad broadcast senders, nothing saved
            return False
        cfg = dict(mirror_of(self).prp_cfg)
        cfg['handshake_always'] = bool(self._handshake_always_var.get())
        cfg['cli_esc_always'] = bool(self._cli_esc_always_var.get())
        cfg['handshake_timeout'] = timeout
        old_risky = set(risky_entries(cfg.get('admin_run_cmd_whitelist') or [])) if cfg.get('admin_run_cmd') else set()
        cfg['admin_run_cmd'] = bool(self._run_cmd_var.get())
        cfg['admin_run_cmd_whitelist'] = parse_whitelist_text(self._run_cmd_whitelist_var.get())
        new_risky = risky_entries(cfg['admin_run_cmd_whitelist']) if cfg['admin_run_cmd'] else []
        if any(w not in old_risky for w in new_risky):
            # PRIO 104 K7 (spec D.11): saved anyway, but said once more - the setup check keeps a WARN
            self._run_cmd_say(self._getTabStr('prp_admin_run_cmd'),
                              run_cmd_warning(True, cfg['admin_run_cmd_whitelist'], self._getTabStr)[0])
        self.ui_section.save_into(cfg)
        keep_console_values(self._shell_proxy, cfg)     # PRIO 104: the tab never changes the console
        with cfg_tx(self) as tx:
            # R72 PRIO 106: the switch of remote GPIO belongs to the GPIO page - the value of this transaction (that
            # page may have set it in the same OK), never the mirror's older copy
            cfg['ui_gpio_enabled'] = dict(tx.prp_cfg or {}).get('ui_gpio_enabled', cfg.get('ui_gpio_enabled', False))
            tx.set_prp_cfg(cfg)
        return True


def run_cmd_warning(enabled: bool, words, get_str):
    """ (Text, Farbe) der Warnung unter der RUN_COMMAND-Whitelist, ('', None) = keine (N41) """
    if not enabled:
        return '', None
    if not words:
        return get_str('prp_admin_run_cmd_empty_info'), ''
    if RUN_CMD_ALL in words:
        return get_str('prp_admin_run_cmd_all_warn'), '#b00020'
    risky = risky_entries(words)
    if risky:
        return get_str('prp_admin_run_cmd_risky_warn').format(', '.join(risky)), '#b00020'
    return '', None
