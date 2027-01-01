# gui/UserDB/guiPRPRights.py
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.constant import COLOR_MAP
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from cfg.string_tab_rights import STR_TABLE_RIGHTS
from cli.cli_const import CLI_DEF_CMD_ALL, CLI_EXPLICIT_RIGHTS, CLI_FUNCTION_RIGHTS
from core.rights_notes import no_login_warn_rights, entry_notes
from core.ui_port.leaks import REDACTED
from UserDB.rights_values import CUSTOM_CLI_RIGHTS, PRP_ADMIN_LEVEL, rights_to_store
from fnc.str_fnc import get_strTab
from gui.UserDB.guiUserDB_ftpcode import FtpCodeRow
from gui.UserDB.guiUserDB_mail import MailAccessFrame
from gui.UserDB.rights_pw_reveal import SysPwReveal
from gui.UserDB.guiUserDB_sysweb import SysWebAccessFrame
from gui.UserDB.guiUserDB_telnet import TelnetAccessFrame
from gui.guiMain import ui_access
from gui.gui_classes.guiCL_cmd_rights import confirm_no_login
from prp.prp_const import PRP_FNC_TAB


# PRP admin and what hangs on it: only for the level 'admin' or own rights (N54, _prp_admin_allowed)
# R64: userdb_sync = prp.prp_const.PRP_FNC_USERDB_SYNC (user DB sync over PRP OPT 29, level admin, DEV-PRP)
PRP_ADMIN_ONLY = ('prp_admin', 'prp_log_dl', 'userdb_sync')

def plan_pages(items: list, widths: dict, rows: int, page_width: int, gap: int = 14) -> list:
    """ KOORDINATION>RECHTE-20: [[column, ...] per page], a column = up to `rows` items in order; a page holds
    the columns while their widest item (+ gap) sum up to page_width - at least one column per page. """
    columns = [items[i:i + rows] for i in range(0, len(items), rows)]
    pages, width = [], 0
    for column in columns:
        col_width = max(widths.get(item, 0) for item in column) + gap
        if not pages or width + col_width > page_width:
            pages.append([])
            width = 0
        pages[-1].append(column)
        width += col_width
    return pages


def other_password_left(sys_clear: bool, prp_clear: bool, sys_left: bool, prp_left: bool, same: bool):
    """ R68 (SECURITY>KOORDINATION-405 S6), Tk-free: what the rights tab says when one N169 password goes and the
    other stays. -> None, ('ask', other) when both were the same password (remove both?), ('info', other) else;
    other: 'PRP' or 'SYS', the one still set """
    if sys_clear and not prp_clear and prp_left:
        return ('ask' if same else 'info'), 'PRP'
    if prp_clear and not sys_clear and sys_left:
        return ('ask' if same else 'info'), 'SYS'
    return None


class GUI_PRP_Rights(ttk.Frame):
    """
    Tab für PRP-Rechte im UserDB-Notebook.
    Benutzerfreundlich mit Checkboxes – kein JSON!
    - Vordefinierte Level (Dropdown)
    - Individuelle Funktionen (Checkboxes)
    - Zugangspasswort
    - Komplett sperren
    """

    def __init__(self, frame, user_db_gui):
        super().__init__(frame)
        self._user_db_gui = user_db_gui
        self.style_name = user_db_gui.style_name
        self._get_colorMap = lambda : COLOR_MAP.get(self.style_name, ('#000000',  '#d9d9d9'))
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())

        self._functions_tab = dict(PRP_FNC_TAB)  # Kopie machen!
        self._functions_tab.update(CLI_FUNCTION_RIGHTS)
        self._functions_tab.update(CLI_EXPLICIT_RIGHTS)     # R72: only here, never in the level editor
        self._functions     = sorted(list(set(CLI_DEF_CMD_ALL + list(PRP_FNC_TAB.keys())))) + list(CLI_FUNCTION_RIGHTS) \
            + list(CLI_EXPLICIT_RIGHTS)
        self._hidden_custom = {}    # entries of the custom rights without a check box: kept on saving

        # Vordefinierte Levels aus Config
        self._levels = list(POPT_CFG.right_level_tab.keys())

        self._current_entry = None
        self._vars_wo = {}  # Für Checkboxes vars
        self._vars_w  = {}  # Für Checkboxes vars
        self._no_login_ok = set()   # F-RM1 (DEV-Rechte): writing rights without login already asked or loaded

        self._create_widgets()
        self._load_current()

    def _create_widgets(self):
        self._level_var   = tk.StringVar()
        self._blocked_var = tk.BooleanVar()
        self._pw_var      = tk.StringVar()      # N169: the SYS password (clear text)
        self._show_pw_var = tk.BooleanVar()
        self._prp_new_var = tk.StringVar()      # N169: a new PRP password (stored as a hash, never shown)
        self._prp_state_var = tk.StringVar()
        self._prp_remove = False

        main_frame = ttk.LabelFrame(self, text=self._getTabStr('remote_rights'))
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)

        # === Rechte-Level ===
        level_frame = ttk.LabelFrame(main_frame, text=self._getTabStr('right_level'))
        level_frame.pack(fill="x", pady=5, padx=5)

        ttk.Label(level_frame, text="Level:").grid(row=0, column=0, sticky="w", padx=10, pady=8)
        self.level_combo = ttk.Combobox(level_frame, textvariable=self._level_var, values=self._levels, state="readonly",
                                        width=15)
        self.level_combo.grid(row=0, column=1, padx=10, pady=8)
        self.level_combo.bind("<<ComboboxSelected>>", self._apply_level)

        self._blocked_check = ttk.Checkbutton(level_frame, text=self._getTabStr('block_remote_access'),
                                              variable=self._blocked_var, command=lambda: self._update_notes())
        self._blocked_check.grid(row=0, column=2, sticky="w", padx=30, pady=8)
        # R5' (DEV-Rechte): what today's rules make of the shown rights (display only)
        self._notes_label = ttk.Label(level_frame, justify="left", wraplength=800)
        self._notes_label.grid(row=1, column=0, columnspan=3, sticky="w", padx=10, pady=(0, 8))
        self._notes_state = ('', '', '')      # (inherited, base call, rights shown)

        # === Individuelle Rechte === (mit horizontaler Scrollbar)
        # KOORDINATION>RECHTE-20 (fit rule): one notebook - individual rights without / with login as a grid on
        # pages, and the access (PRP password, System-Web, telnet) on a tab of its own; no scroll bar
        cmd_tab = ttk.Notebook(main_frame)
        cmd_tab.pack(fill="both", expand=True, pady=5, padx=5)

        wo_login_f = ttk.Frame(cmd_tab)
        w_login_f  = ttk.Frame(cmd_tab)

        cmd_tab.add(wo_login_f, text=self._getTabStr('without_login'))
        cmd_tab.add(w_login_f, text=self._getTabStr('with_login'))
        #wo_login_f.pack(fill='both', expand=True)
        #w_login_f.pack(fill='both', expand=True)

        # KOORDINATION>RECHTE-20 (fit rule, no scroll bar in a form): the rights as a grid on pages
        # (CLI commands A-.., functions) instead of one horizontally scrolling row of about 3 000 px
        self._build_pages(wo_login_f, self._vars_wo, self._on_cmd_select_wo)
        self._build_pages(w_login_f, self._vars_w, self._on_cmd_select_w)

        # === Zugangspasswort === PRP, System-Web and Telnet one below the other: side by side the page was
        # wider than the user DB window with wider fonts (vps, USERDB-37: up to 889 px of 871)
        access_f = ttk.Frame(cmd_tab)
        cmd_tab.add(access_f, text=self._getTabStr('rights_page_access'))
        self._cmd_tab, self._access_page = cmd_tab, access_f      # R73: show_access() (Settings > Remote GUI)
        pw_frame = ttk.LabelFrame(access_f, text=self._getTabStr('password_for_prp_login'))
        pw_frame.pack(fill="x", pady=(3, 0), padx=5)

        # N169: SYS (clear text) and PRP (hash only) side by side in one frame - a second frame made the access
        # page too high for the user DB window (fit rule, 460 px)
        ttk.Label(pw_frame, text='SYS:').grid(row=0, column=0, sticky="w", padx=(10, 4), pady=2)
        self.pw_entry = ttk.Entry(pw_frame, textvariable=self._pw_var, show="*", width=14)
        self.pw_entry.grid(row=0, column=1, padx=4, pady=2)
        # Fern-GUI S4: below admin over the network the SYS password comes as '***' and reveal is refused - no box
        self._show_pw_box = None
        if ui_access.may_reveal(self._user_db_gui):
            self._show_pw_box = ttk.Checkbutton(pw_frame, text=self._getTabStr('show'), variable=self._show_pw_var,
                                                command=self._toggle_pw)
            self._show_pw_box.grid(row=0, column=2, padx=(4, 12))
        # PRP: only "set / not set", an empty field for a new one, remove
        ttk.Label(pw_frame, text='PRP:').grid(row=0, column=3, sticky="w", padx=(12, 4))
        ttk.Label(pw_frame, textvariable=self._prp_state_var).grid(row=0, column=4, sticky="w", padx=4)
        self.prp_entry = ttk.Entry(pw_frame, textvariable=self._prp_new_var, show="*", width=14)
        self.prp_entry.grid(row=0, column=5, padx=4, pady=2)
        ttk.Button(pw_frame, text=self._getTabStr('rights_prp_pw_remove'),
                   command=self._mark_prp_remove).grid(row=0, column=6, padx=(4, 10))

        # === System-Web sysop role and password (KOORDINATION>RECHTE-18, DEV-Rechte) ===
        # R78 A1 (KOORDINATION>USERDB-93/100): the FTP one-time code of the base call, local GUI only - a narrow
        # frame beside System-Web (it leaves about half the page width free): a row in the PRP frame was 33 px too
        # high (ws2), a frame beside Telnet and Mail too wide in nl/fr/es
        web_row = ttk.Frame(access_f)
        web_row.pack(fill="x", pady=(3, 0), padx=5)
        self._sysweb_frame = SysWebAccessFrame(web_row, self._user_db_gui)
        self._sysweb_frame.pack(side="left", fill="both", expand=True)
        self._ftp_code = FtpCodeRow(web_row, self._user_db_gui)
        self._ftp_code.frame.pack(side="left", fill="y", padx=(5, 0))

        # === Telnet-Zugang (T4.2) and Mail-Zugang (POP3, KOORDINATION>USERDB-70) side by side under PRP and
        # System-Web (pack: the two 'left' frames share the rest of the page): one below the other the access page
        # was 544 px high (tab 456 px); each of the two is under 400 px wide
        self._telnet_frame = TelnetAccessFrame(access_f, self._user_db_gui)
        self._telnet_frame.pack(side="left", fill="both", expand=True, pady=(3, 0), padx=(5, 0))
        self._mail_frame = MailAccessFrame(access_f, self._user_db_gui)
        self._mail_frame.pack(side="left", fill="both", expand=True, pady=(3, 0), padx=5)

    # --- KOORDINATION>RECHTE-20: rights grid on pages (no scroll bar) ---
    PAGE_ROWS = 6           # check buttons per column (the height of the former scroll row)
    PAGE_WIDTH = 780        # px a page may take (rights tab 871 px in the 1060 px user DB window)

    def show_access(self):
        """ R73 (user): the page with PRP / System-Web / Telnet access in front (Settings > Remote GUI,
        "Open user DB", whose hint names User DB > Remote Rights > System-Web) """
        self._cmd_tab.select(self._access_page)

    def _build_pages(self, parent, vars_dict: dict, command):
        """ Fills vars_dict[func] = (BooleanVar, Checkbutton). The CLI commands (sorted) and then the functions
        (PRP, function rights) flow in columns of PAGE_ROWS; a new page (sub tab) starts when the next column
        would make the page wider than PAGE_WIDTH - measured in the GUI language and font of this window. """
        pages = ttk.Notebook(parent)
        pages.pack(fill="both", expand=True, padx=2, pady=2)
        probe = ttk.Checkbutton(pages)
        widths = {}
        for func in self._functions:
            probe.configure(text=self._get_function_name(func))
            widths[func] = probe.winfo_reqwidth()
        probe.destroy()
        # PRP functions and function rights by their own tables (_get_function_name adds every CLI command to
        # _functions_tab, so that table cannot tell them apart)
        named = set(PRP_FNC_TAB) | set(CLI_FUNCTION_RIGHTS) | set(CLI_EXPLICIT_RIGHTS)
        cli_cmds = [func for func in self._functions if func not in named]
        functions = [func for func in self._functions if func in named]
        for group, items in (('cli', cli_cmds), ('fnc', functions)):
            layout = plan_pages(items, widths, self.PAGE_ROWS, self.PAGE_WIDTH)
            for n, columns in enumerate(layout):
                frame = ttk.Frame(pages)
                for col, column in enumerate(columns):
                    for row, func in enumerate(column):
                        var = tk.BooleanVar()
                        cb = ttk.Checkbutton(frame, text=self._get_function_name(func), variable=var,
                                             command=lambda fnc=command: fnc())
                        cb.grid(row=row, column=col, sticky="w", padx=(4, 10), pady=2)
                        vars_dict[func] = var, cb
                funcs = [func for column in columns for func in column]
                pages.add(frame, text=self._page_title(group, funcs, n, len(layout)))

    def _page_title(self, group: str, funcs: list, n: int, count: int) -> str:
        if group == 'cli':
            first, last = funcs[0][:1].upper(), funcs[-1][:1].upper()
            return f"{self._getTabStr('rights_page_cmds')} {first}–{last}" if first != last else \
                f"{self._getTabStr('rights_page_cmds')} {first}"
        title = self._getTabStr('rights_page_functions')
        # 'Functions 2', not 'Functions 2/3' (GUI-121, user DB pages in the left column): the tab row of six pages
        # was the widest part of the rights tab in FR/NL with +10 % fonts (vps)
        return f"{title} {n + 1}" if count > 1 else title

    def _get_function_name(self, func_key):
        # function rights with a translated text (string_tab_rights 'func_right_<key>'), like the level editor
        if (func_key in CLI_FUNCTION_RIGHTS or func_key in CLI_EXPLICIT_RIGHTS) \
                and 'func_right_' + func_key in STR_TABLE_RIGHTS:
            return self._getTabStr('func_right_' + func_key)
        for cmd in CLI_DEF_CMD_ALL:
            if cmd not in self._functions_tab:
                self._functions_tab[cmd] = f"{cmd}"
        return self._functions_tab.get(func_key, func_key.replace('_', ' ').title())

    # --- R5' (DEV-Rechte): notes for the shown entry (core.rights_notes.entry_notes) ---
    def _set_notes_state(self, own_rights):
        call = str(getattr(self._current_entry, 'call_str', '') or '').upper()
        if own_rights:
            self._notes_state = ('', '', own_rights)
        else:
            level, custom, from_base = self._inherited()
            base = call.split('-')[0]
            self._notes_state = ('base' if from_base else 'default', base, custom if custom is not None else level)
        self._update_notes()

    def _update_notes(self):
        label = getattr(self, '_notes_label', None)
        if label is None:
            return
        inherited, base, rights = getattr(self, '_notes_state', ('', '', ''))
        notes = entry_notes(rights, POPT_CFG.right_level_tab, POPT_CFG.global_rights.get('default_level', 'basic'),
                            inherited=inherited, base_call=base, blocked=bool(self._blocked_var.get()))
        label.configure(text='\n'.join('• ' + self._getTabStr(key).format(*args) for key, args in notes))

    def _toggle_pw(self):
        show = "" if self._show_pw_var.get() else "*"
        self.pw_entry.config(show=show)
        reveal = self._pw_reveal()        # Fern-GUI S4: over the network the value comes as '***' - ask with reveal
        if reveal is not None:
            reveal.show() if self._show_pw_var.get() else reveal.hide()

    def _pw_reveal(self):
        """ the S4 reveal of the SYS password (rights_pw_reveal), made on first use; None without a User-DB access """
        got = getattr(self, '_sys_pw_reveal', None)
        udb = getattr(getattr(self, '_user_db_gui', None), 'user_db', None)
        if got is None and udb is not None and hasattr(udb, 'reveal_access'):
            got = self._sys_pw_reveal = SysPwReveal(self, udb, self._user_db_gui, self._getTabStr)
        return got

    def _apply_level(self, event=None):
        """Wendet vordefiniertes Level auf Checkboxes an"""
        self._hidden_custom = {}        # a level chosen: nothing of the former custom rights is kept
        if event is not None:           # chosen by the sysop: own rights from now on
            self._notes_state = ('', '', self._level_var.get())
            self._update_notes()
        level = self._level_var.get()
        if not level or level not in POPT_CFG.right_level_tab:
            return

        level_rights = POPT_CFG.right_level_tab[level]
        self._set_cmd_vars(level_rights, level=level)

    def _keep_hidden(self, rights) -> None:
        """ Custom rights of the entry: remember what has no check box (commands of other modules), so
        saving keeps it. 'all' is shown as all boxes and stored as such (as before). """
        rights = rights if isinstance(rights, dict) else {}
        self._hidden_custom = {key: [f for f in rights.get(key, []) if f not in self._vars_wo and f != 'all']
                               for key in ('no_login', 'with_login')}

    def _set_cmd_vars(self, rights: dict, level: str = None):
        """ Ticks the boxes exactly as N54 grants the lists (core.rights.legacy._lists): 'all' without login is
            only the no_login list of the level 'basic', everything else of it counts after the login.
            Ticking every box for it made the first click store all function rights without login as Custom
            (RECHTE>USERDB-2).
            level: the level shown (None = own rights, Custom). PRP admin and its log download come only with the
            level 'admin' or own rights (rights_manager._prp_admin_allowed) - never through another level, so
            'extended' with 'all' after the login no longer ticks them (RECHTE>USERDB-3). """
        never = set() if level is None or level == PRP_ADMIN_LEVEL else set(PRP_ADMIN_ONLY)
        allowed_wo = set(rights.get('no_login', []) or [])
        allowed_w = set(rights.get('with_login', []) or [])
        all_w = 'all' in allowed_w or 'all' in allowed_wo
        if 'all' in allowed_wo:
            basic = POPT_CFG.right_level_tab.get('basic', {}) if isinstance(POPT_CFG.right_level_tab, dict) else {}
            allowed_wo = (allowed_wo - {'all'}) | {f for f in (basic or {}).get('no_login', []) or [] if f != 'all'}
        allowed_wo -= never
        allowed_w -= never
        for func, var in self._vars_wo.items():
            if func in allowed_wo:
                var[0].set(True)
                var[1].configure(state='normal')
                self._vars_w[func][1].configure(state='disabled')
            else:
                var[0].set(False)
                self._vars_w[func][1].configure(state='normal')
                if func in allowed_w or (all_w and func not in never):
                    self._vars_w[func][0].set(True)
                    var[1].configure(state='disabled')
                else:
                    self._vars_w[func][0].set(False)
        # F-RM1 (DEV-Rechte): what loading ticked without login is not asked again
        self._no_login_ok = set(no_login_warn_rights([f for f, var in self._vars_wo.items() if var[0].get()]))


    def _inherited(self) -> tuple:
        """ (level, custom dict or None, from_base) for an entry without own rights (userdb.access) """
        got = (getattr(self, '_access', None) or {}).get('inherited') or {}
        custom = got.get('custom')
        return str(got.get('level') or POPT_CFG.global_rights.get('default_level', 'basic')), \
            (dict(custom) if isinstance(custom, dict) else None), bool(got.get('from_base'))

    def _load_current(self):
        self._current_entry = self._user_db_gui.current_ent
        ftp_code = getattr(self, '_ftp_code', None)
        if ftp_code is not None:
            ftp_code.load(getattr(self._current_entry, 'call_str', '') if self._current_entry else '')
        # Fern-S2 order 7: inherited rights, SYS/PRP password, telnet and System-Web state from the core
        self._access = self._user_db_gui.user_db.access(self._current_entry.call_str) if self._current_entry \
            else {}
        if not self._current_entry:
            self._level_var.set(self._levels[0] if self._levels else "")
            for var in self._vars_wo.values():
                var[1].configure(state='normal')
                var[0].set(False)
            for var in self._vars_w.values():
                var[1].configure(state='normal')
                var[0].set(False)
            self._pw_var.set("")
            self._loaded_pw = ""
            self._load_prp_state(False)
            self._blocked_var.set(False)
            self._blocked_check.configure(state='normal')
            self._telnet_frame.load(None)
            self._sysweb_frame.load(None)
            self._mail_frame.load(None)
            self._notes_state = ('', '', '')
            self._update_notes()
            return

        # Rechte aus DB laden (als dict mit 'no_login' / 'with_login')
        self._shown_inherited = None        # R17b U-S1: what was shown for an entry without own rights
        prp_rights = getattr(self._current_entry, 'rights', None)
        self._keep_hidden(None)
        if isinstance(prp_rights, dict) and 'no_login' in prp_rights:
            # Custom-Rechte
            self._keep_hidden(prp_rights)
            self._set_cmd_vars(prp_rights)
            self._level_var.set("Custom")
        elif prp_rights:
            # Predefined Level
            self._level_var.set(str(prp_rights))
            self._apply_level()
        else:
            # R17 M2: no own rights - show what applies (base call's rights for an SSID, else default level)
            level, custom, _from_base = self._inherited()
            if custom is not None:
                self._keep_hidden(custom)
                self._set_cmd_vars(custom)
                self._level_var.set("Custom")
                self._shown_inherited = self._collect_custom()
            else:
                self._level_var.set(level)
                self._apply_level()
                self._shown_inherited = level

        # SYS password - U7 A7: the one that counts (base call first, like get_auth_password at the SYS login)
        if getattr(self, '_sys_pw_reveal', None) is not None:
            self._sys_pw_reveal.reset()             # S4: a revealed password of the former entry goes
        self._loaded_pw = str(self._access.get('auth_password') or '')
        self._pw_var.set(self._loaded_pw)
        self._load_prp_state(bool(self._access.get('prp_set')))
        self._prp_same_sys = bool(self._access.get('prp_same_sys'))     # R68: both the same (N169 migration)

        # Blocked
        self._blocked_var.set(getattr(self._current_entry, 'blocked', False))
        # E12.58: an own call is never blocked (the core refuses it) - greyed out; an old block can still be lifted
        own = self._access.get('own_call') is True and not self._blocked_var.get()
        self._blocked_check.configure(state='disabled' if own else 'normal')
        self._telnet_frame.load(self._current_entry, self._access.get('telnet'))
        self._sysweb_frame.load(self._current_entry, self._access.get('sysweb'))
        self._mail_frame.load(self._current_entry, self._access.get('mail'))
        self._set_notes_state(prp_rights)

    def _load_prp_state(self, is_set: bool):
        """ N169: the PRP password is a hash - the tab shows only set / not set and an empty field for a new one """
        self._prp_new_var.set('')
        self._prp_remove = False
        self._prp_loaded_set = bool(is_set)
        self._prp_state_var.set(self._getTabStr('rights_prp_pw_set' if is_set else 'rights_prp_pw_unset'))

    def _mark_prp_remove(self):
        """ N169: remove the PRP password with the next save (the field is emptied) """
        self._prp_new_var.set('')
        self._prp_remove = True
        self._prp_state_var.set(self._getTabStr('rights_prp_pw_unset'))

    def _save_password(self):
        """ U7 A7 / N169: the SYS password (clear text, auth_password) through set_sys_login_password and the PRP
        password (hash only) through set_prp_password, each on its own - like the console and the access wizard:
        the rules (min. 8 characters, no space at the ends), the base call (where the login looks first) and the
        revocation of the old password. SYS: unchanged -> nothing; emptied -> removed. PRP: a new one typed ->
        stored; 'remove' -> removed; else nothing. Refused -> nothing stored, said. """
        call = self._current_entry.call_str
        pw = self._pw_var.get()
        new_prp = self._prp_new_var.get()
        if pw == REDACTED:                 # S4: the network mark is no password - unchanged, never sent
            pw = getattr(self, '_loaded_pw', '')
        pw, prp_remove = GUI_PRP_Rights._check_other_password(self, pw, new_prp)
        self._prp_remove = prp_remove
        if pw != getattr(self, '_loaded_pw', ''):
            def sys_done(ok, error):     # Fern-S2 order 7: userdb.sys_password_set ran in the core
                if ok:
                    if getattr(self._current_entry, 'call_str', None) == call:
                        self._loaded_pw = pw
                    return
                self._pw_refused('SYS', call, error)
            self._user_db_gui.user_db.call('sys_password_set', sys_done, call=call, password=pw)
        if new_prp or self._prp_remove:
            def prp_done(ok, error):
                if ok:
                    if getattr(self._current_entry, 'call_str', None) == call:
                        self._load_prp_state(bool(new_prp))
                    return
                self._pw_refused('PRP', call, error)
            self._user_db_gui.user_db.call('prp_password_set', prp_done, call=call, password=new_prp)

    def _check_other_password(self, pw: str, new_prp: str) -> tuple:
        """ R68 (SECURITY>KOORDINATION-405 S6): removing one of the two N169 passwords leaves the other. Said; when
        both are the same password (N169 migration), the sysop is asked whether to remove both. -> (pw, prp_remove)
        as they are saved (a 'yes' empties the SYS field or marks the PRP one for removal) """
        prp_remove = bool(getattr(self, '_prp_remove', False)) and not new_prp
        what = other_password_left(sys_clear=not pw and bool(getattr(self, '_loaded_pw', '')),
                                   prp_clear=prp_remove, sys_left=bool(pw),
                                   prp_left=bool(getattr(self, '_prp_loaded_set', False)) and not new_prp,
                                   same=bool(getattr(self, '_prp_same_sys', False)))
        if what is None:
            return pw, prp_remove
        kind, other = what
        title = self._getTabStr('rights_pw_title')
        if kind == 'ask':
            if messagebox.askyesno(title, self._getTabStr('rights_pw_both_ask').format(other), parent=self):
                if other == 'PRP':
                    prp_remove = True
                    self._prp_new_var.set('')
                else:
                    pw = ''
                    self._pw_var.set('')
        else:
            messagebox.showinfo(title, self._getTabStr('rights_pw_other_set').format(other), parent=self)
        return pw, prp_remove

    def _pw_refused(self, what: str, call: str, error):
        logger.warning(f"Rights tab: {what} password of {call} not stored: {error}")
        if self.winfo_exists():
            messagebox.showerror(self._getTabStr('rights_pw_title'),
                                 self._getTabStr('rights_pw_refused').format(error), parent=self)

    def _collect_custom(self) -> dict:
        return {
            'no_login':   sorted({func for func, var in self._vars_wo.items() if var[0].get()}
                                 | set(self._hidden_custom.get('no_login', []))),
            'with_login': sorted({func for func, var in self._vars_w.items() if var[0].get()}
                                 | set(self._hidden_custom.get('with_login', []))),
            # chosen by the sysop: the routing commands are not merged in again
            'cli_rights': CUSTOM_CLI_RIGHTS,
        }

    def save(self):
        if not self._current_entry:
            logger.warning("Kein User zum Speichern")
            return

        level = self._level_var.get()
        if level == "Custom":
            # Rechte als Dict speichern
            chosen = self._collect_custom()
        else:
            chosen = level
        # R17 M2 / R17b U-S1: inherited rights saved unchanged stay 'not set' (follow the base call / default
        # level); every choice of the sysop is stored explicitly
        setattr(self._current_entry, 'rights', rights_to_store(chosen, getattr(self, '_shown_inherited', None)))

        self._save_password()

        # Blocked
        setattr(self._current_entry, 'blocked', self._blocked_var.get())
        # Telnet access mode (password: own dialog, saved at once)
        self._telnet_frame.save()
        self._sysweb_frame.save()           # System-Web role (password: own dialog, saved at once)
        self._mail_frame.save()             # mail access switch (password: own dialog, saved at once)

        #self._user_db.save_data()
        logger.info(f"PRP-Rechte für {self._current_entry.call_str} gespeichert")
        #self.user_db_gui._root_win.sysMsg_to_monitor(f"PRP-Rechte für {self.current_entry.call_str} gespeichert")

    def _on_cmd_select_w(self, event=None):
        if self._level_var.get() != "Custom":
            self._level_var.set("Custom")
            self._notes_state = ('', '', {'no_login': [], 'with_login': []})     # R5': own custom rights now
            self._update_notes()

        for func, var in self._vars_w.items():
            if var[0].get():
                self._vars_wo[func][0].set(False)
                self._vars_wo[func][1].configure(state='disabled')
            else:
                self._vars_wo[func][1].configure(state='normal')

    def _check_no_login_write(self):
        """ F-RM1 (DEV-Rechte, decision DEV-Koordination): a writing function right newly ticked without login -
            ask once; 'no' unticks it again """
        ticked = [func for func, var in self._vars_wo.items() if var[0].get()]
        new = [right for right in no_login_warn_rights(ticked) if right not in self._no_login_ok]
        if not new:
            return
        if confirm_no_login(self, new, tr=self._getTabStr, get_text=self._get_function_name):
            self._no_login_ok.update(new)
            return
        for right in new:
            self._vars_wo[right][0].set(False)

    def _on_cmd_select_wo(self):
        self._check_no_login_write()
        if self._level_var.get() != "Custom":
            self._level_var.set("Custom")
            self._notes_state = ('', '', {'no_login': [], 'with_login': []})     # R5': own custom rights now
            self._update_notes()

        for func, var in self._vars_wo.items():
            if var[0].get():
                self._vars_w[func][0].set(False)
                self._vars_w[func][1].configure(state='disabled')
            else:
                self._vars_w[func][1].configure(state='normal')
        self._notes_state = ('', '', self._collect_custom())     # F-RM1: the note follows the ticks
        self._update_notes()

    def on_entry_selected(self):
        self._load_current()