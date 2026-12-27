# gui/UserDB/guiRightLevelEditor.py
import copy
import logging
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.constant import COLOR_MAP
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.string_tab_rights import STR_TABLE_RIGHTS
from cli.cli_const import CLI_DEF_CMD_ALL, CLI_DEF_CMD_CONV, CLI_FUNCTION_RIGHTS
from fnc.str_fnc import get_strTab
from prp.prp_const import PRP_FNC_TAB
from gui.gui_classes.guiCL_ask import ask_string
from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.guiCL_cmd_rights import CmdRights, confirm_no_login
from gui import rights_block_list as rbl
from UserDB.rights_values import level_edit_error
from core.rights.legacy import level_notes, no_login_warn_rights
from gui.gui_classes.ui_subscribe import subscribe_or_none


# Groups of the list: the help areas of the CLI commands (CliCmd.area); PRP functions, function rights, converse
GROUP_PRP = 'prp'
GROUP_FUNCTION = 'function'
GROUP_CONV = 'conv'


CLI_DECL_MODULES = ('cli.cli_main.cliMain', 'cli.cli_frontends.cliNODE', 'cli.cli_frontends.cliBOX',
                    'cli.cli_frontends.cliMCAST')


def _declared(obj):
    """ the CliCmd tuples of a class: CLI_CMDS (command modules) and CMDS_* (DefaultCLI, frontends) """
    for attr in dir(obj):
        if attr == 'CLI_CMDS' or attr.startswith('CMDS_'):
            cmds = getattr(obj, attr, None)
            if isinstance(cmds, (tuple, list)):
                yield cmds


def cmd_areas() -> dict:
    """ command name -> help area (cli/cli_help/registry.py AREAS) from the command declarations of the CLI:
    DefaultCLI first, then the command modules, then the frontends (a command declared twice keeps its first
    area, e.g. CH of DefaultCLI before the MCast CH). Commands without a declaration: not in the dict. """
    import importlib
    import sys
    from cli.cli_help.registry import CliCmd
    for name in CLI_DECL_MODULES:
        importlib.import_module(name)
    names = [n for n in CLI_DECL_MODULES[:1]] + \
        sorted(n for n in sys.modules if n.startswith('cli.cli_commands.')) + list(CLI_DECL_MODULES[1:])
    areas = {}
    for name in names:
        mod = sys.modules.get(name)
        for obj in list(vars(mod).values()) if mod is not None else ():
            if not isinstance(obj, type) or obj.__module__ != name:
                continue
            for cmds in _declared(obj):
                for cmd in cmds:
                    if isinstance(cmd, CliCmd):
                        areas.setdefault(cmd.name, cmd.area)
    return areas


def rights_rows(cmds, prp_fncs, function_rights, conv_cmds, areas=None) -> list:
    """ [(key, group)] for the list: CLI commands by help area (no declaration: converse or 'general'), then PRP functions,
    function rights and converse commands (a key that is also a CLI command stays with the command) """
    areas = cmd_areas() if areas is None else areas
    rows = [(cmd, areas.get(cmd) or (GROUP_CONV if cmd in conv_cmds else 'general')) for cmd in cmds]
    rows += [(key, GROUP_PRP) for key in prp_fncs]
    rows += [(key, GROUP_FUNCTION) for key in function_rights]
    rows += [(key, GROUP_CONV) for key in conv_cmds]
    seen, out = set(), []
    for key, group in rows:
        if key not in seen:
            seen.add(key)
            out.append((key, group))
    return out


# Fern-S2 (KOORDINATION>RECHTE-35): the window reaches the core only through the facade - the config areas with
# cfg.set (CfgMirror of the main window), the User-DB with the rights.* queries and commands (UserDB/rights_ui_port)
AREA_LEVELS = 'right_level_tab'
AREA_GLB = 'glb_rights'
POLL_MS = 40


class FacadeWriter:
    """ The writes of the window over the main window's UiClient and CfgMirror. One cfg.set per area at a time:
    a newer value of the same area waits for the job_done of the one before and is then sent with the version
    read again (else every write after the first one of a burst - closing saves every level - was stale). A value
    equal to the last one known for the area is not sent. Failures go to on_error(text), also of the rights.*
    commands. Tk-free: poll() is called by the window (after()) while busy() is true. """

    def __init__(self, client, mirror, on_error):
        self._client = client
        self._mirror = mirror
        self._on_error = on_error
        self._known = {}            # area -> last value loaded or sent
        self._pending = {}          # area -> newest value waiting for the job before
        self._jobs = {}             # job id -> area or command name
        self._on_ok = {}            # job id -> on_ok(result) of a command
        self._overlay = {}          # area -> {key: value} a command changed, until the mirror has it (R62b)
        self._holds = {}            # job id -> area a running command writes in the core: puts of it wait (R63)
        self._sub = subscribe_or_none(client, self._on_event, {'job_done'}, 'right_level_editor')   # R66: closed core
        self.window = None          # core_only: the editor, for the step-up dialog (set by the editor)

    def known(self, area: str, value):
        self._known[area] = copy.deepcopy(value)

    def put(self, area: str, value):
        """ the area gets this value (now, or after the job running for it) """
        if area in self._jobs.values() or area in self._holds.values():
            self._pending[area] = copy.deepcopy(value)
            return
        self._pending.pop(area, None)
        over = self._overlay.get(area)
        if over and isinstance(value, dict):
            value = dict(value, **copy.deepcopy(over))      # built before the command's answer: its keys win
        if self._known.get(area) == value:
            return
        self._read(area)            # the mirror learns the current version (base_version of cfg.set)

        def again():                # after the step-up: the same value once more (known would skip it)
            self._known.pop(area, None)
            self.put(area, value)
        self._send(area, lambda: self._mirror.set(area, value), retry=again)
        self._known[area] = copy.deepcopy(value)

    def latest(self, area: str, read):
        """ the area as the core will have it: the newest value put while a write of it is open (the mirror
        still has the one before), else read() """
        if area in self._pending:
            return copy.deepcopy(self._pending[area])
        if area in self._jobs.values() and area in self._known:
            return copy.deepcopy(self._known[area])
        value = read()
        over = self._overlay.get(area) or {}
        for key in [k for k in over if isinstance(value, dict) and value.get(k) == over[k]]:
            del over[key]               # the mirror has it now
        if over and isinstance(value, dict):
            value = dict(value, **copy.deepcopy(over))
        return value

    def command(self, name: str, on_ok=None, hold_area=None, **args):
        """ a rights.* command; on_ok(result) when its job_done is ok (R62b). hold_area: the area the command
            writes in the core (rights.block_list_set: glb_rights) - a put of it waits for the command's answer
            and goes then with the version read again: else it was stale (R63, closing the editor) """
        job_id = self._send(name, lambda: self._client.call(name, **args), on_ok,
                            retry=lambda: self.command(name, on_ok, hold_area, **args))
        if job_id and hold_area is not None:
            self._holds[job_id] = hold_area

    def overlay(self, area: str, key: str, value):
        """ the core changed area[key] by a command (rights.block_list_set): latest() and the next put() of the area
            carry it, also while the mirror still has the value before (R62b) """
        self._overlay.setdefault(area, {})[key] = copy.deepcopy(value)
        if area in self._known:
            self._known[area][key] = copy.deepcopy(value)

    def query(self, name: str, **args):
        """ the answer, None if refused, failed or not answered (on_error has the reason) """
        from core.ui_port.commands import CommandRefused
        from core.ui_port.jobs import JobFailed
        from core.ui_port.queries import QueryTimeout
        try:
            return self._client.query(name, **args)
        except (CommandRefused, QueryTimeout, JobFailed) as ex:
            self._on_error(f'{name}: {ex}')
            return None

    def busy(self) -> bool:
        return bool(self._jobs or self._pending)

    def poll(self):
        drain = getattr(self._sub, 'drain', None)
        if callable(drain):
            drain()

    def close(self):
        """ no more events (the window is gone and nothing is open) """
        if self._sub is not None:
            self._client.unsubscribe(self._sub)
            self._sub = None

    # -- inside
    def _read(self, area: str):
        try:
            getattr(self._mirror, 'right_level_tab' if area == AREA_LEVELS else 'global_rights')
        except Exception as ex:     # noqa: reading only refreshes the version; cfg.set reports a stale one
            logger.debug(f'RightLevelEditor: {area} not read again: {ex!r}')

    def _send(self, what: str, send, on_ok=None, retry=None):
        from core.ui_port.commands import CommandRefused
        from gui.guiMain import ui_access
        try:
            job_id = send()
        except (CommandRefused, RuntimeError) as ex:        # MirrorWriteError is a RuntimeError
            text = f'{what}: {ex}'
            # core_only (KOORDINATION>GUI-215): StepUpRequired - the password again, then the same request; closed
            # without: the refusal as before
            if not (retry is not None and self.window is not None and ui_access.needs_step_up(ex)
                    and ui_access.ask_step_up(self.window, retry, lambda: self._on_error(text))):
                self._on_error(text)
            return 0
        if job_id:
            self._jobs[job_id] = what
            if on_ok is not None:
                self._on_ok[job_id] = on_ok
        return job_id

    def _on_event(self, kind, fields):
        what = self._jobs.pop(fields.get('id'), None)
        on_ok = self._on_ok.pop(fields.get('id'), None)
        held = self._holds.pop(fields.get('id'), None)
        if what is None:
            return
        if not fields.get('ok'):
            self._known.pop(what, None)         # not stored: the same value again is sent again
            self._on_error(str(fields.get('error') or what))
        elif on_ok is not None:
            try:
                on_ok(fields.get('result'))
            except Exception as ex:     # noqa: BLE001 - a broken callback must not stop the other answers
                logger.warning(f'RightLevelEditor: {what} answer not taken: {ex!r}')
        for area in (what, held):
            if area in self._pending:
                self.put(area, self._pending.pop(area))


def facade_of(root):
    """ (UiClient, CfgMirror) of the main window; (None, None) without them """
    get_client = getattr(root, 'get_ui_client', None)
    client = get_client() if callable(get_client) else None
    mirror = getattr(root, 'cfg_mirror', None)
    if client is None or mirror is None:
        return None, None
    return client, mirror


class RightLevelEditor(PoPTToplevel):
    """
    Toplevel-Fenster zum Bearbeiten der globalen Rechte-Level und glb_rights
    """

    def __init__(self, parent):
        # Fern-S2: client and mirror of the main window; without them nothing is written (log and one error)
        client, mirror = facade_of(parent)
        if mirror is None:
            from cfg.cfg_mirror import CfgMirror
            mirror = CfgMirror()        # reading only; a mirror of its own, no cache shared with other windows
        self._cfg = mirror
        self._no_core_shown = False
        self._writer = FacadeWriter(client, mirror, self._write_failed) if client is not None else None
        if self._writer is not None:
            self._writer.window = self          # core_only: the step-up dialog over the editor
        self._poll_widget = getattr(parent, 'main_win', None)
        # AP-9b (USERDB>GUI-2): window class only; contents and rights logic unchanged (DEV-UserDB)
        super().__init__(parent,
                         title=get_strTab("right_level_editor_title", self._cfg.get_guiCFG_language()),
                         size=(1000, 650),
                         offset=(0, 0),
                         manager_attr='right_level_win')
        self.style_name = parent.style_name
        fg, self._bg = COLOR_MAP.get(self.style_name, ('#000000', '#d9d9d9'))

        # Funktionen
        #self._functions_tab = PRP_FNC_TAB
        #self._functions = CLI_DEF_CMD_ALL + list(self._functions_tab.keys())
        self._functions_tab = dict(PRP_FNC_TAB)  # Kopie machen!
        self._functions_tab.update(CLI_FUNCTION_RIGHTS)
        self._functions     = sorted(list(CLI_DEF_CMD_ALL)) + list(PRP_FNC_TAB.keys()) + list(CLI_FUNCTION_RIGHTS)
        self._conv_fncs     = sorted(list(CLI_DEF_CMD_CONV))
        # one list per level and login state (guiCL_cmd_rights): keys and their group
        rows = rights_rows(sorted(CLI_DEF_CMD_ALL), list(PRP_FNC_TAB), list(CLI_FUNCTION_RIGHTS), self._conv_fncs)
        self._rows = [(key, self._getTabStr('rights_group_' + group)) for key, group in rows]
        self._row_keys = [key for key, _group in rows]

        # Level und Vars
        self._levels = dict(self._cfg.right_level_tab)
        self._no_login_vars = {}        # level name -> CmdRights (without login)
        self._with_login_vars = {}      # level name -> CmdRights (with login)
        self._note_labels = {}      # R5': level name -> label with the notes

        # Globale Rechte laden
        self._glb_rights = dict(self._cfg.global_rights)
        if self._writer is not None:
            self._writer.known(AREA_LEVELS, self._levels)
            self._writer.known(AREA_GLB, self._glb_rights)

        self._create_widgets()
        self._load_all_levels()
        self._load_glb_rights()

    def _create_widgets(self):
        main_frame = ttk.Frame(self, padding=10)
        main_frame.pack(fill="both", expand=True)

        # === Globale PRP-Rechte (oben) ===
        glb_frame = ttk.LabelFrame(main_frame, text=self._getTabStr('glb_rights_txt'))
        glb_frame.pack(fill="x", pady=(0, 15))

        grid = ttk.Frame(glb_frame)
        grid.pack(padx=10, pady=10, anchor="w")

        # Default Level
        ttk.Label(grid, text=self._getTabStr('new_user_std_level')).grid(row=0, column=0, sticky="w", pady=5)
        self._default_level_var = tk.StringVar(value=self._glb_rights.get('default_level', 'basic'))
        self._default_level_combo = ttk.Combobox(grid, textvariable=self._default_level_var, state="readonly", width=20)
        self._default_level_combo.grid(row=0, column=1, sticky="w", padx=(10, 0), pady=5)
        self._default_level_combo.bind("<<ComboboxSelected>>", lambda e: self._save_glb_rights())

        # Remote Zugriff erlaubt
        self._remote_allowed_var = tk.BooleanVar(value=self._glb_rights.get('remote_access_allowed', True))
        ttk.Checkbutton(grid, text=self._getTabStr('allow_remote_access'),
                        variable=self._remote_allowed_var,
                        command=self._save_glb_rights).grid(row=1, column=0, columnspan=2, sticky="w", pady=5)

        # Erweiterte Rechte nur mit Login
        self._login_required_var = tk.BooleanVar(value=self._glb_rights.get('login_required_for_extended', True))
        #ttk.Checkbutton(grid,
        #                text='Erweiterte Rechte nur mit Login', # TODO StringTab
        #                variable=self._login_required_var,
        #                command=self._save_glb_rights).grid(row=2, column=0, columnspan=2, sticky="w", pady=5)

        # Rights block list (A23): glb_rights['block_list'] - remote access, PRP, telnet and web login; not the AX.25
        # call block list of Security > Calls (each text names the other). Saved on leaving the field or Return.
        ttk.Label(grid, text=self._getTabStr('rights_block_list')).grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.block_list_var = tk.StringVar(value=rbl.as_text(self._glb_rights.get('block_list', [])))
        self._block_entry = ttk.Entry(grid, textvariable=self.block_list_var, width=40)
        self._block_entry.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=(6, 0))
        for seq in ('<FocusOut>', '<Return>'):
            self._block_entry.bind(seq, lambda e: self._save_block_list())
        self._block_hint = ttk.Label(grid, text=self._getTabStr('rights_block_list_hint'), wraplength=760,
                                     justify=tk.LEFT)
        self._block_hint.grid(row=3, column=0, columnspan=2, sticky="w", pady=(2, 0))
        # RECHTE>GUI-2-4 NIT: closing by the window's X gives no reliable FocusOut - typed calls are saved there too
        self.protocol("WM_DELETE_WINDOW", self._close_by_x)

        grid.columnconfigure(1, weight=1)

        # === Level verwalten ===
        manage_frame = ttk.LabelFrame(main_frame, text=self._getTabStr('edit_rights'))
        manage_frame.pack(fill="x", pady=(0, 10))

        btn_frame = ttk.Frame(manage_frame)
        btn_frame.pack(fill="x", padx=5, pady=5)

        ttk.Button(btn_frame, text=self._getTabStr('new_level'), command=self._add_new_level).pack(side="left", padx=5)
        ttk.Button(btn_frame, text=self._getTabStr('rename_level'), command=self._rename_level).pack(side="left", padx=5)
        ttk.Button(btn_frame, text=self._getTabStr('delete_level'), command=self._delete_level, style="Danger.TButton").pack(side="left", padx=5)
        ttk.Button(btn_frame, text=self._getTabStr('close'), command=lambda :self.close()).pack(side="right", padx=5)
        ttk.Button(btn_frame, text=self._getTabStr('rights_report_btn'),
                   command=self._show_report).pack(side="right", padx=5)

        # Haupt-Notebook für die Level
        self._level_notebook = ttk.Notebook(main_frame)
        self._level_notebook.pack(fill="both", expand=True)

        # Style für Lösch-Button
        style = ttk.Style()
        style.configure("Danger.TButton", foreground="red")

    def _load_glb_rights(self):
        """Lädt die globalen Rechte in die GUI"""
        self._glb_rights = dict(self._cfg.global_rights)
        self._default_level_var.set(self._glb_rights.get('default_level', 'basic'))
        self._remote_allowed_var.set(self._glb_rights.get('remote_access_allowed', True))
        self._login_required_var.set(self._glb_rights.get('login_required_for_extended', True))
        self.block_list_var.set(rbl.as_text(self._glb_rights.get('block_list', [])))

        # Combobox mit aktuellen Leveln füllen
        self._default_level_combo['values'] = list(self._levels.keys())

    def _save_glb_rights(self):
        """Speichert globale Rechte sofort"""

        # keys without a field here (block_list, ...) stay as they are - before, block_list was set to []
        new_glb = self._glb_now()
        new_glb.update({
            'default_level': self._default_level_var.get(),
            'remote_access_allowed': self._remote_allowed_var.get(),
            'login_required_for_extended': self._login_required_var.get(),
        })
        new_glb.setdefault('block_list', [])

        self._put(AREA_GLB, new_glb)
        self._update_notes()        # R5': the note 'default level' moves with it

    def _save_block_list(self):
        """ A23: the field into glb_rights['block_list'] - valid calls only, never an own call; the field shows
        what was saved, the hint line what was not taken; every change into the security audit """
        calls, invalid, own = rbl.parse(self.block_list_var.get(), self._cfg.get_stat_CFG_keys())
        new_glb = self._glb_now()
        old = list(new_glb.get('block_list') or [])
        self.block_list_var.set(rbl.as_text(calls))
        notes = []
        if invalid:
            notes.append(self._getTabStr('rights_block_list_bad').format(', '.join(invalid)))
        if own:
            notes.append(self._getTabStr('rights_block_list_own').format(', '.join(own)))
        self._block_hint.configure(text=' '.join(notes) or self._getTabStr('rights_block_list_hint'),
                                   foreground='#b00020' if notes else '')
        added, removed = rbl.diff(old, calls)
        if not added and not removed:
            return
        # R62b: the core checks, saves (before the answer) and audits it - rights.block_list_set; its answer is the
        # list in force: the window's glb_rights carry it, so a following save of glb_rights does not write back
        # the list before (the mirror may still have it)
        self._command('rights.block_list_set', on_ok=self._block_list_saved, hold_area=AREA_GLB, calls=calls)

    def _block_list_saved(self, result):
        calls = (result or {}).get('calls') if hasattr(result, 'get') else None
        if self._writer is not None and calls is not None:
            self._writer.overlay(AREA_GLB, 'block_list', [str(c) for c in calls])

    # --- Rest wie zuvor, nur Scroll-Logik verbessert ---

    def _load_all_levels(self):
        for tab in self._level_notebook.winfo_children():
            tab.destroy()

        self._no_login_vars.clear()
        self._with_login_vars.clear()

        # Combobox aktualisieren
        self._default_level_combo['values'] = list(self._levels.keys())

        for level_name in self._levels.keys():
            self._create_level_tab(level_name)

    def _create_level_tab(self, level_name: str):
        level_frame = ttk.Frame(self._level_notebook)
        self._level_notebook.add(level_frame, text=level_name)

        # R5': what today's rules do with this level (display only)
        note = ttk.Label(level_frame, justify="left", wraplength=900)
        note.pack(fill="x", padx=8, pady=(6, 0))
        self._note_labels[level_name] = note
        self._update_notes(level_name)

        inner_notebook = ttk.Notebook(level_frame)
        inner_notebook.pack(fill="both", expand=True, padx=5, pady=5)

        tab_no = ttk.Frame(inner_notebook)
        inner_notebook.add(tab_no, text=self._getTabStr('without_login'))

        tab_with = ttk.Frame(inner_notebook)
        inner_notebook.add(tab_with, text=self._getTabStr('with_login'))

        self._create_rights_grid(tab_no, level_name, is_no_login=True)
        self._create_rights_grid(tab_with, level_name, is_no_login=False)

    def _create_rights_grid(self, parent: ttk.Frame, level_name: str, is_no_login: bool):
        """ the commands and rights of the level as a list (only the list scrolls, user 22.12.) """
        level_cfg = self._levels.get(level_name, {'no_login': [], 'with_login': []})
        key = 'no_login' if is_no_login else 'with_login'
        box = CmdRights(parent, rows=self._rows, checked=set(level_cfg.get(key, [])),
                        get_text=self._row_text, tr=self._getTabStr,
                        on_change=lambda changed, l=level_name, n=is_no_login: self._on_rights_change(l, n))
        box.pack(fill="both", expand=True, padx=5, pady=5)
        (self._no_login_vars if is_no_login else self._with_login_vars)[level_name] = box
        if not is_no_login:
            no_box = self._no_login_vars.get(level_name)
            if no_box is not None:      # with login: what is allowed without login already is shown as (✓)
                box.set_disabled(no_box.get())

    def _on_rights_change(self, level_name: str, is_no_login: bool):
        if is_no_login:
            self._check_no_login_write(level_name)
            self._update_dependency(level_name)
        else:
            self._save_level(level_name)

    def _check_no_login_write(self, level_name: str):
        """ F-RM1: a writing function right newly put into the list without login - ask once (per level and
            right while the window is open); 'no' takes it out of the list again before saving """
        box = self._no_login_vars.get(level_name)
        if box is None:
            return
        known = getattr(self, '_no_login_ok', None)
        if known is None:
            known = self._no_login_ok = {}
        if level_name not in known:     # what the level had before this change counts as asked
            known[level_name] = set(no_login_warn_rights((self._levels.get(level_name) or {}).get('no_login')))
        new = [right for right in no_login_warn_rights(box.get()) if right not in known[level_name]]
        if not new:
            return
        if confirm_no_login(self, new, tr=self._getTabStr, get_text=self._row_text, ask=messagebox.askyesno):
            known[level_name].update(new)
        else:
            box.set(box.get() - set(new))

    def _update_dependency(self, level_name: str, func: str = ''):
        """ allowed without login: not again with login (that box is cleared and disabled), then save """
        no_box = self._no_login_vars.get(level_name)
        with_box = self._with_login_vars.get(level_name)
        if no_box is not None and with_box is not None:
            given = no_box.get()
            with_box.set(with_box.get() - given)
            with_box.set_disabled(given)
        self._save_level(level_name)

    def _row_text(self, key: str) -> str:
        if key in self._conv_fncs and key not in CLI_DEF_CMD_ALL:
            return f"Converse - {key}"
        return self._get_function_name(key)

    def _get_function_name(self, func_key: str):
        # function rights with a translated text (string_tab_rights 'func_right_<key>'), else the text of the tab
        if func_key in CLI_FUNCTION_RIGHTS and 'func_right_' + func_key in STR_TABLE_RIGHTS:
            return self._getTabStr('func_right_' + func_key)
        return self._functions_tab.get(func_key, func_key)

    # --- R5': notes and report (display only, core.rights.legacy) ---
    def _notes_text(self, level_name: str) -> str:
        default = self._default_level_var.get() if hasattr(self, '_default_level_var') else ''
        return '\n'.join('• ' + self._getTabStr(key)
                         for key in level_notes(self._levels, level_name, default or 'basic'))

    def _update_notes(self, level_name: str = None):
        for name in ([level_name] if level_name else list(self._note_labels)):
            label = self._note_labels.get(name)
            if label is not None and label.winfo_exists():
                label.configure(text=self._notes_text(name))

    def _report_text(self, max_calls: int = 30):
        """ the report text; None if the core gave no report (the error is shown) """
        report = self._query('rights.report', levels=self._levels, glb_rights=self._glb_now())
        if not isinstance(report, dict):
            return None

        def calls(rows):
            if not rows:
                return '  ' + self._getTabStr('rights_report_none')
            lines = ['  {} ({})'.format(call, level) for call, level in rows[:max_calls]]
            if len(rows) > max_calls:
                lines.append('  ' + self._getTabStr('rights_report_more').format(len(rows) - max_calls))
            return '\n'.join(lines)

        level, following = report['default']
        return '\n'.join((self._getTabStr('rights_report_no_login'), calls(report['no_login']), '',
                          self._getTabStr('rights_report_with_login'), calls(report['with_login']), '',
                          self._getTabStr('rights_report_default').format(following, level)))

    def _show_report(self):
        text = self._report_text()
        if text is not None:
            messagebox.showinfo(self._getTabStr('rights_report_title'), text, parent=self)

    # --- Fern-S2: writing and asking over the facade ---
    def _glb_now(self) -> dict:
        """ glb_rights with this window's own write that the core has not answered yet """
        def read():
            return dict(self._cfg.global_rights)
        return dict(self._writer.latest(AREA_GLB, read)) if self._writer is not None else read()

    def _put(self, area: str, value) -> bool:
        """ the config area gets value (cfg.set); False without connection to the core """
        if self._writer is None:
            self._no_core(area)
            return False
        self._writer.put(area, value)
        self._watch()
        return True

    def _command(self, name: str, on_ok=None, hold_area=None, **args) -> bool:
        if self._writer is None:
            self._no_core(name)
            return False
        self._writer.command(name, on_ok=on_ok, hold_area=hold_area, **args)
        self._watch()
        return True

    def _query(self, name: str, **args):
        if self._writer is None:
            self._no_core(name)
            return None
        return self._writer.query(name, **args)

    def _no_core(self, what: str):
        log_throttled(logger, logging.WARNING, ('right_level_editor_no_core', what),
                      f"RightLevelEditor: {what} not written, the main window has no UI client / config mirror")
        if not self._no_core_shown:
            self._no_core_shown = True
            self._show_error(self._getTabStr('rights_level_no_core'))

    def _write_failed(self, text: str):
        logger.warning(f"RightLevelEditor: {text}")
        self._show_error(self._getTabStr('rights_level_failed').format(text))

    def _show_error(self, text: str):
        try:
            parent = self if self.winfo_exists() else None
        except tk.TclError:
            parent = None
        messagebox.showerror(self._getTabStr('error'), text, parent=parent)

    def _watch(self):
        """ job_done of the writes is read in the Tk thread - also after the window closed (main window) """
        if getattr(self, '_watching', False):
            return
        self._watching = True
        self._after(self._poll)

    def _after(self, fnc):
        for widget in (self._poll_widget, self):
            try:
                widget.after(POLL_MS, fnc)
                return
            except (AttributeError, tk.TclError):
                continue
        self._watching = False

    def _poll(self):
        writer = self._writer
        if writer is None:
            return
        writer.poll()
        if writer.busy():
            self._after(self._poll)
            return
        self._watching = False
        try:
            gone = not self.winfo_exists()
        except tk.TclError:
            gone = True
        if gone:
            writer.close()

    def _save_level(self, level_name: str):
        no_set = self._no_login_vars[level_name].get()
        with_set = self._with_login_vars[level_name].get()
        no_login   = [f for f in self._row_keys if f in no_set]
        with_login = [f for f in self._row_keys if f in with_set]
        # entries without a row ('all', commands of other modules) are kept, not dropped silently
        old = self._levels.get(level_name) or {}
        rows = set(self._row_keys)
        no_login   += [f for f in old.get('no_login', []) if f not in rows]
        with_login += [f for f in old.get('with_login', []) if f not in rows]

        self._levels[level_name] = {'no_login': no_login, 'with_login': with_login}
        self._put(AREA_LEVELS, self._levels)
        self._update_notes(level_name)

        # Default-Level-Combobox aktualisieren
        if level_name not in self._default_level_combo['values']:
            values = list(self._default_level_combo['values']) + [level_name]
            self._default_level_combo['values'] = values

    # --- Level-Management-Methoden bleiben gleich ---
    def _add_new_level(self):
        name = ask_string(self._getTabStr('new_level'), self._getTabStr('new_level_name'), parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        if name in self._levels:
            messagebox.showwarning(self._getTabStr('already_exists'), self._getTabStr('new_level_name').format(name))
            return

        self._levels[name] = {'no_login': [], 'with_login': []}
        self._create_level_tab(name)
        self._level_notebook.select(self._level_notebook.tabs()[-1])
        self._save_level(name)

    def _rename_level(self):
        current_tab_id = self._level_notebook.select()
        if not current_tab_id:
            return
        current_name = self._level_notebook.tab(current_tab_id, "text")
        error = level_edit_error(current_name, self._default_level_var.get(), delete=False)
        if error:
            messagebox.showerror(self._getTabStr('error'), self._getTabStr(error), parent=self)
            return

        new_name = ask_string(self._getTabStr('rename_level'), f"{self._getTabStr('new_name')}:", initialvalue=current_name, parent=self)
        if not new_name or not new_name.strip():
            return
        new_name = new_name.strip()
        if new_name in self._levels and new_name != current_name:
            messagebox.showwarning(self._getTabStr('already_exists'), self._getTabStr('new_level_name').format(new_name))
            return

        # == Level Namen in allen UserDB Einträgen ändern (Fern-S2: who is affected is asked first, then the
        # command renames them in the core; None: no answer, nothing is changed)
        changed = self._query('rights.level_calls', level=current_name)
        if changed is None or not self._command('rights.level_rename', old=current_name, new=new_name):
            return

        self._levels[new_name]          = self._levels.pop(current_name)
        self._no_login_vars[new_name]   = self._no_login_vars.pop(current_name)
        self._with_login_vars[new_name] = self._with_login_vars.pop(current_name)

        self._level_notebook.tab(current_tab_id, text=new_name)
        self._put(AREA_LEVELS, self._levels)
        # Default-Combo aktualisieren
        self._default_level_combo['values'] = list(self._levels.keys())
        # U18: the default level follows the rename (else new stations fell back to 'guest')
        if self._default_level_var.get() == current_name:
            self._default_level_var.set(new_name)
            self._save_glb_rights()
        if changed:
            messagebox.showinfo(self._getTabStr('rename_level'),
                                self._getTabStr('level_rename_affected').format(len(changed),
                                                                                self._call_list(changed)),
                                parent=self)

    @staticmethod
    def _call_list(calls: list, limit=20) -> str:
        return ', '.join(calls[:limit]) + (' …' if len(calls) > limit else '')

    def _delete_level(self):
        current_tab_id = self._level_notebook.select()
        if not current_tab_id:
            return
        level_name = self._level_notebook.tab(current_tab_id, "text")

        error = level_edit_error(level_name, self._default_level_var.get(), delete=True)
        if error:
            messagebox.showerror(self._getTabStr('error'), self._getTabStr(error), parent=self)
            return

        question = self._getTabStr('ask_delete_level').format(level_name)
        affected = self._query('rights.level_calls', level=level_name)
        if affected is None:            # no answer: who would lose the level is unknown - nothing is deleted
            return
        if affected:    # U18: show who loses the level
            question += '\n\n' + self._getTabStr('level_delete_affected').format(len(affected),
                                                                                  self._call_list(affected))
        if messagebox.askyesno(self._getTabStr('delete_level'), question, parent=self):
            self._level_notebook.forget(current_tab_id)
            self._levels.pop(level_name, None)
            self._no_login_vars.pop(level_name, None)
            self._with_login_vars.pop(level_name, None)

            self._put(AREA_LEVELS, self._levels)
            self._default_level_combo['values'] = list(self._levels.keys())
            # R17: the entries lose the name, else a new level of the same name would give them its rights
            # (U18: the User-DB is saved by the command, the config by cfg.set)
            self._command('rights.level_clear', level=level_name)

    def _close_by_x(self):
        try:
            self._save_block_list()
        finally:
            self.destroy_win()

    def close(self):
        self._save_block_list()
        self._save_glb_rights()
        for level_name in self._levels.keys():
            self._save_level(level_name)
        self.destroy_win()