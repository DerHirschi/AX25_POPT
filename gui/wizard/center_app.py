"""
'Setup & assistants' window (DEV-Wizard S9): 'Settings > Setup & assistants ...' in the main window.

Top: one tile per assistant, three in a row, a click opens it. Below: the result of 'check the setup'
(core/wizard/setup_check.py) as a list (Treeview: level and text); the chosen finding is shown in full below
the list with a button that opens the assistant or the settings window that fixes it (double click too).
The list is read again when the window gets the focus back (e.g. after a wizard was closed) and with the
'check again' button. The window itself never scrolls (user rule: only lists, tables and text scroll),
also not at 1280x720 with 10 % larger fonts (tests/test_wizard_setup_check.py, gui.gui_classes.guiCL_fit).

The window only reads the config; writing stays with the wizards and the settings window.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
import core.wizard.setup_check as setup_check
from fnc.str_fnc import get_strTab
from gui.wizard.fonts import heading
from gui.wizard.icons import ACCENT, draw_icon
from gui import gui_modules
from gui.wizard import core_link

WIN_W, WIN_H = 980, 660
TILE_PIC = 36
CHECK_ROWS = 3      # rows of the finding list (it scrolls inside itself)
TILE_COLS = 3       # assistant tiles per row
LEVEL_MARK = {setup_check.LEVEL_ERROR: '✖', setup_check.LEVEL_WARN: '⚠', setup_check.LEVEL_INFO: 'ℹ'}
LEVEL_TAG = {setup_check.LEVEL_ERROR: 'error', setup_check.LEVEL_WARN: 'warn', setup_check.LEVEL_INFO: 'info'}

# (id, title key, help key, icon) – the order of the tiles
ASSISTANTS = (
    ('port', 'wz_pw_title', 'wz_sc_port_help', 'port'),
    ('beacon', 'wz_bw_title', 'wz_sc_beacon_help', 'beacon'),
    ('aprs', 'wz_aw_title', 'wz_sc_aprs_help', 'aprs'),
    ('node', 'wz_rn_title', 'wz_sc_node_help', 'network'),
    ('netrom', 'wz_nl_title', 'wz_sc_netrom_help', 'network'),
    ('converse', 'wz_cw_title', 'wz_sc_converse_help', 'converse'),
    ('bbs', 'wz_bb_title', 'wz_sc_bbs_help', 'mail'),
    ('access', 'wz_ac_title', 'wz_sc_access_help', 'kernel'),
    ('tnn', 'wz_tn_title', 'wz_sc_tnn_help', 'network'),
)

_OPEN = {}


def _open_assistant(main_gui, name):
    """ opens the assistant or settings page of a tile or fix; the tile of a hidden GUI module (the window was
    built before a module change) gives the module hint (GUI-2 SOLL, R67) """
    from gui.guiMain.module_hint import modules_cfg
    if not gui_modules.is_on('wizard', name, modules_cfg()):
        from gui.guiMain.module_hint import ModuleHint
        ModuleHint(getattr(main_gui, 'main_win', None), gui_modules.module_of('wizard', name),
                   on_show=getattr(main_gui, 'apply_modules', None), owner=main_gui)
        return None
    return _open_assistant_shown(main_gui, name)


# R71 gap audit L2: a settings finding opens the settings window on the page of its area (finding.area)
SETTINGS_PAGES = {'station': 'stat_settings', 'port': 'port', 'beacon': 'beacon_settings',
                  'aprs': 'port',       # wz_ck_aprs_axip: AXIP ports without a target - the port settings
                  'ft': 'port',         # wz_ck_pb_tx_nobaud: the baud rate of a port
                  'gpio': 'GPIO',       # R72 PRIO 106: remote GPIO releases (frame 'Fern-GPIO' of the GPIO page)
                  'prp': 'prp_settings',    # R72 PRIO 106: 'PRP over UI' and the pair keys
                  'mqtt': 'mqtt_settings',  # R72 PRIO 107 step 6: the 4 MQTT findings, page MQTT / Home Assistant
                  'ft_share': 'ft_settings',        # R72 PRIO 109: file area, private files
                  'notify': 'notify_settings',      # R72 PRIO 109: the event ft_upload
                  'rgui': 'remote_gui_settings'}    # R72 (sketch PRIO 108): accounts of the remote GUI
USERDB_RIGHTS_AREA, USERDB_RIGHTS_TAB = 'rights', 'rights'     # R72 PRIO 109: User DB, tab 'Remote Rights'
SETTINGS_PAGE_SEP = ':'
ROUTING_AREA, ROUTING_PAGE = 'config', 'ip'     # R71 gap audit L1: routing window, Configuration > IP


def fix_target(finding) -> str:
    """ the opener name of a finding's fix: a settings finding with a known area -> 'settings:<page>' """
    fix = str(getattr(finding, 'fix', '') or '')
    page = SETTINGS_PAGES.get(str(getattr(finding, 'area', '') or ''))
    if fix == setup_check.FIX_SETTINGS and page:
        return f'{fix}{SETTINGS_PAGE_SEP}{page}'
    if fix == setup_check.FIX_USERDB and str(getattr(finding, 'area', '') or '') == USERDB_RIGHTS_AREA:
        return f'{fix}{SETTINGS_PAGE_SEP}{USERDB_RIGHTS_TAB}'
    return fix


def _open_assistant_shown(main_gui, name):
    if name == setup_check.FIX_PORT:
        from gui.wizard.port_app import open_port_wizard
        return open_port_wizard(main_gui)
    if name == setup_check.FIX_BEACON:
        from gui.wizard.beacon_app import open_beacon_wizard
        return open_beacon_wizard(main_gui)
    if name == 'aprs':
        from gui.wizard.aprs_app import open_aprs_wizard
        return open_aprs_wizard(main_gui)
    if name == 'node':
        from gui.wizard.node_app import open_node_wizard
        return open_node_wizard(main_gui)
    if name == 'converse':
        from gui.wizard.converse_app import open_converse_wizard
        return open_converse_wizard(main_gui)
    if name == 'access':
        from gui.wizard.access_app import open_access_wizard
        return open_access_wizard(main_gui)
    if name == 'bbs':
        from gui.wizard.bbs_app import open_bbs_wizard
        return open_bbs_wizard(main_gui)
    if name == 'netrom':
        from gui.wizard.netrom_app import open_netrom_wizard
        return open_netrom_wizard(main_gui)
    if name == 'tnn':
        from gui.wizard.tnn_app import open_tnn_wizard
        return open_tnn_wizard(main_gui)
    if name == 'modules':
        from gui.wizard.modules_app import open_modules_window
        return open_modules_window(main_gui)
    if name.startswith(setup_check.FIX_SETTINGS + SETTINGS_PAGE_SEP):
        from gui.wizard.core_link import open_settings_page
        page = name[len(setup_check.FIX_SETTINGS + SETTINGS_PAGE_SEP):]
        win = open_settings_page(main_gui, 'all_sett', page)
        if win is not None:
            return win
        name = setup_check.FIX_SETTINGS     # page hidden or not there: the window as before
    if name.split(SETTINGS_PAGE_SEP)[0] == setup_check.FIX_USERDB:
        # R72 PRIO 109: the User DB window (DEV-GUI-2's opener, tab 'Remote Rights' for 'userdb:rights')
        manager = getattr(main_gui, 'toplevel_manager', None)
        if manager is None or not hasattr(manager, 'open_user_db_win'):
            return None
        tab = name[len(setup_check.FIX_USERDB + SETTINGS_PAGE_SEP):] if SETTINGS_PAGE_SEP in name else ''
        manager.open_user_db_win(tab=tab)
        return getattr(manager, 'userdb_win', None)
    if name == setup_check.FIX_ROUTING:
        manager = getattr(main_gui, 'toplevel_manager', None)
        if manager is None:
            return None
        manager.open_RoutingTab_win(ROUTING_AREA, select=ROUTING_PAGE)
        return getattr(manager, 'routingTab_win', None)
    if name == setup_check.FIX_SETTINGS:
        manager = getattr(main_gui, 'toplevel_manager', None)
        if manager is not None:
            return manager.open_settings_window('all_sett')
    if name == setup_check.FIX_FILES:
        # R66 gap 7: Settings › File transfer › File area, row 'Collect PACSAT files' (fead42cb6); opens only
        from gui.wizard.core_link import open_settings_page
        return open_settings_page(main_gui, 'all_sett', 'ft_settings')
    if name == setup_check.FIX_APRS_BLN:
        # R71 (PRIO 93): APRS settings, page 'Bulletins (send)'; opens only
        from gui.wizard.aprs_app import open_aprs_bulletins
        return open_aprs_bulletins(main_gui)
    if name == setup_check.FIX_RGUI:
        # R70 L5: Settings › Remote GUI (gui/settings/guiRemoteGuiSettings.py, local only); opens only
        from gui.wizard.core_link import open_settings_page
        return open_settings_page(main_gui, 'all_sett', 'remote_gui_settings')
    if name == setup_check.FIX_BBS:
        from gui.wizard.bbs_app import open_bbs_settings
        return open_bbs_settings(main_gui)
    if name == setup_check.FIX_UDS:
        from gui.UserDB.guiUserDBsync import open_sync_window
        return open_sync_window(main_gui)
    return None


def uds_partners(main_gui):
    """ R66 gap list 5: the User DB sync partners for the info finding; None (nothing said) without the role
    admin or an answer """
    from gui.guiMain.ui_access import core_query
    try:
        out = core_query(main_gui, 'udbsync.partners')
    except Exception as ex:
        logger.debug(f'Setup center: udbsync.partners: {ex!r}')
        return None
    return out if isinstance(out, list) else None



def gpio_pairs(main_gui, prp_cfg=None):
    """ R72 PRIO 106: the PRP-UI key pairs [(call, call)] for the remote GPIO findings, only while remote GPIO is
    on; None (nothing said) when it is off, without an answer or with an unusable store (prp.ui_keys) """
    if prp_cfg is None:
        prp_cfg = POPT_CFG.prp_cfg
    if not isinstance(prp_cfg, dict) or prp_cfg.get('ui_gpio_enabled') is not True:
        return None
    from gui.guiMain.ui_access import core_query
    try:
        answer = core_query(main_gui, 'prp.ui_keys')
    except Exception as ex:
        logger.debug(f'Setup center: prp.ui_keys: {ex!r}')
        return None
    if not isinstance(answer, dict) or answer.get('usable') is not True or not isinstance(answer.get('pairs'), list):
        return None
    return [tuple(p[:2]) for p in answer['pairs'] if isinstance(p, (list, tuple)) and len(p) >= 2]


def gpio_has_read(main_gui):
    """ R72 PRIO 106 rule 1: has_read(call) -> True / False / None for the remote GPIO findings - the right gpio.read
    of a peer after the login (rights.function_right, the check of the GPIO service). None: no answer, refused or
    an invalid call - not known, nothing said. Asked only for the peers of the key pairs, only while remote GPIO is
    on (setup_check asks it only then). """
    def has_read(call):
        from gui.guiMain.ui_access import core_query
        try:
            answer = core_query(main_gui, 'rights.function_right', call=str(call), name='gpio_read')
        except Exception as ex:
            logger.debug(f'Setup center: rights.function_right: {ex!r}')
            return None
        return answer if isinstance(answer, bool) else None
    return has_read


def shell_pairs(main_gui, prp_cfg=None):
    """ R72 (PRIO 104): the shell key pairs [(call, call)] of the PRP console for its findings, only while the
    console is on; None (nothing said) when it is off, without an answer or with an unusable store (prp.shell_state) """
    if prp_cfg is None:
        prp_cfg = POPT_CFG.prp_cfg
    if not isinstance(prp_cfg, dict) or prp_cfg.get('admin_shell') is not True:
        return None
    from gui.guiMain.ui_access import core_query
    try:
        answer = core_query(main_gui, 'prp.shell_state')
    except Exception as ex:
        logger.debug(f'Setup center: prp.shell_state: {ex!r}')
        return None
    if not isinstance(answer, dict) or answer.get('usable') is not True or answer.get('more') is True \
            or not isinstance(answer.get('pairs'), list):
        return None     # 'more': not every pair in the answer - a missing key could be one of the rest
    return [tuple(p[:2]) for p in answer['pairs'] if isinstance(p, (list, tuple)) and len(p) >= 2]


def remote_window(main_gui) -> bool:
    """ the main window runs on a station far away (PoPT --remote, gui/remote_connect/remote_boot.RemoteBoot): its
    POPT_CFG is the config file of the GUI's computer, not the station's """
    return getattr(getattr(main_gui, 'core_boot', None), 'closes_station', True) is False


def remote_check(main_gui) -> list:
    """ center hunt R72 (MUSS): the setup check of the station a remote window is logged in to - computed in its
    core (wizard.setup_check), never from the local config. No answer: one finding that says so, no other """
    from gui.guiMain.ui_access import core_query
    try:
        rows = core_query(main_gui, 'wizard.setup_check')
    except Exception as ex:
        logger.debug(f'Setup center: wizard.setup_check: {ex!r}')
        rows = None
    if not isinstance(rows, list):
        return [setup_check.Finding(setup_check.LEVEL_WARN, 'wz_sc_remote_no_check', (), '', '')]
    out = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 5 or row[0] not in setup_check.LEVELS:
            continue
        args = tuple(row[2]) if isinstance(row[2], (list, tuple)) else ()
        out.append(setup_check.Finding(row[0], str(row[1]), args, str(row[3] or ''), str(row[4] or '')))
    return out


def shown_assistants(modules_cfg) -> tuple:
    """ N131 M2: the tiles of the GUI modules shown ('all': ASSISTANTS itself, nothing changes) """
    shown = tuple(a for a in ASSISTANTS if gui_modules.is_on('wizard', a[0], modules_cfg))
    return ASSISTANTS if len(shown) == len(ASSISTANTS) else shown

class SetupCenter:

    def __init__(self, master, lang=0, check=None, opener=None, on_close=None, modules=None, core_missing=None,
                 core_reset=None):
        """
        check():          [Finding] (default: setup_check.check_popt_cfg)
        opener(name):     opens an assistant / the settings ('port', 'beacon', 'settings')
        on_close():       called once when the window closes
        modules():        the gui_cfg_modules value (default: the GUI config); the tiles follow it on refresh
        core_missing():   True when the core did not answer (an assistant could not open): said in the window
        core_reset():     called before each opener call (only an assistant that asks the core sets it again)
        """
        self._lang = lang
        self._modules = modules or (lambda: POPT_CFG.get_guiPARM_main_param_by_key('gui_cfg_modules'))
        self._core_missing = core_missing or (lambda: False)
        self._core_reset = core_reset or (lambda: None)
        self._tiles_on = None
        self._check = check or setup_check.check_popt_cfg
        self._opener = opener
        self._on_close = on_close
        self._closed = False
        self._watched = set()                  # windows opened by a fix or tile: closing one checks again
        self.findings = []
        self.win = tk.Toplevel(master)
        try:
            self.win.title(self._t('wz_sc_title'))
            self._center()
            self.win.protocol('WM_DELETE_WINDOW', self.close)
            self.win.bind('<Destroy>', self._destroyed, add='+')
            self.win.bind('<Escape>', lambda e: self.close())
            self.win.bind('<FocusIn>', self._focus_in)
            try:
                from gui.guiToplevelBase import set_popt_icon
                set_popt_icon(self.win)
            except Exception as ex:
                logger.debug(f'Setup center: no window icon ({ex})')
            self._build()
            self.refresh()
        except Exception:
            self._closed = True
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            raise

    # ------------------------------------------------------------ helpers
    def _t(self, key, *args):
        text = get_strTab(key, self._lang, warning=False)
        if args:
            try:
                return text.format(*args)
            except (IndexError, KeyError, ValueError):
                return text
        return text

    def _colors(self):
        style = ttk.Style(self.win)
        bg = style.lookup('TFrame', 'background') or self.win.cget('background')
        fg = style.lookup('TLabel', 'foreground') or 'black'
        return bg, fg

    def _muted(self):
        try:
            return ttk.Style(self.win).lookup('TLabel', 'foreground', ['disabled']) or '#888888'
        except tk.TclError:
            return '#888888'

    def _icon(self, parent, name, size):
        bg, fg = self._colors()
        canvas = tk.Canvas(parent, width=size, height=size, highlightthickness=0, borderwidth=0, background=bg)
        draw_icon(canvas, name, 0, 0, size, fg=fg, accent=ACCENT)
        return canvas

    def _center(self):
        try:
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            height = min(WIN_H, max(420, sh - 60))
            self.win.geometry(f'{WIN_W}x{height}+{max(0, (sw - WIN_W) // 2)}+{max(0, (sh - height) // 2)}')
        except tk.TclError:
            pass
        self.win.minsize(760, 420)

    # ------------------------------------------------------------ layout
    def _build(self):
        bg, _fg = self._colors()
        try:
            self.win.configure(background=bg)
        except tk.TclError:
            pass
        outer = ttk.Frame(self.win)
        outer.pack(fill='both', expand=True)
        # buttons first (bottom): they stay visible when the window is small
        buttons = ttk.Frame(outer)
        buttons.pack(side='bottom', fill='x', padx=12, pady=10)
        ttk.Button(buttons, text=self._t('wz_btn_close'), command=self.close).pack(side='right')
        # GUI-2 NIT (R67): an assistant that cannot open because the core does not answer says so here
        self.no_core = ttk.Label(buttons, text='', foreground='#d9534f')
        self.no_core.pack(side='right', padx=12)
        # N131 M3: 'Modules …' as a button (a tenth tile does not fit the window, R66 gap 7)
        self.btn_modules = ttk.Button(buttons, text=self._t('mod_menu'), command=lambda: self.open('modules'))
        self.btn_modules.pack(side='left')
        ttk.Separator(outer, orient='horizontal').pack(side='bottom', fill='x')
        head = ttk.Frame(outer)
        head.pack(fill='x', padx=18, pady=(6, 2))
        self._icon(head, 'preview', 48).pack(side='left', padx=(0, 14))
        box = ttk.Frame(head)
        box.pack(side='left', fill='x', expand=True)
        ttk.Label(box, text=self._t('wz_sc_title'), font=heading(self.win, 14)).pack(anchor='w')
        ttk.Label(box, text=self._t('wz_sc_help'), wraplength=WIN_W - 140, justify='left').pack(anchor='w')
        # check (packed from the bottom before the tiles: it always keeps its room)
        check = ttk.Frame(outer)
        check.pack(side='bottom', fill='x', padx=18)
        line = ttk.Frame(check)
        line.pack(fill='x', pady=(4, 2))
        ttk.Label(line, text=self._t('wz_sc_check'), font=heading(self.win, 11)).pack(side='left')
        self.summary = ttk.Label(line, text='')
        self.summary.pack(side='left', padx=12)
        ttk.Button(line, text=self._t('wz_sc_again'), command=self.refresh).pack(side='right')
        frame = ttk.Frame(check)
        frame.pack(fill='x', pady=(2, 2))
        self.tree = ttk.Treeview(frame, columns=('text',), show='tree', height=CHECK_ROWS, selectmode='browse')
        self.tree.column('#0', width=34, minwidth=34, stretch=False, anchor='center')
        self.tree.column('text', width=WIN_W - 340, stretch=True)     # room for the fix button beside it
        bar = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self._bar = bar
        self.tree.pack(side='left', fill='x', expand=True)
        # the fix of the chosen finding beside the list (R69: in a row of its own below the list the button made the
        # check taller and cut the tiles at +10 % in the theme classic; in the line above it did not fit in Dutch)
        self.fix_button = ttk.Button(frame, text='', command=self.fix)
        self.tree.tag_configure('error', foreground='#d9534f')
        self.tree.tag_configure('warn', foreground='#d9a000')
        self.tree.bind('<<TreeviewSelect>>', lambda e: self._show_finding())
        self.tree.bind('<Double-1>', lambda e: self.fix())
        detail = ttk.Frame(check)
        detail.pack(fill='x', pady=(2, 2))
        self.detail = ttk.Label(detail, text='', wraplength=WIN_W - 60, justify='left')    # the fix button is above
        self.detail.pack(side='left', fill='x', expand=True, anchor='w')
        # assistants: tiles, three in a row, in a plain frame (the window does not scroll)
        ttk.Label(outer, text=self._t('wz_sc_assistants'), font=heading(self.win, 11)).pack(
            anchor='w', padx=18, pady=(2, 2))
        self._tiles_frame = ttk.Frame(outer)
        self._tiles_frame.pack(fill='both', expand=True, padx=18)
        self.tiles = {}
        self._build_tiles()

    def _build_tiles(self):
        """ the tiles of the GUI modules shown; built again on refresh when they changed (GUI-2 SOLL, R67) """
        tiles = self._tiles_frame
        for child in tiles.winfo_children():
            child.destroy()
        for col in range(TILE_COLS):
            tiles.columnconfigure(col, weight=0, uniform='')
        self.tiles = {}
        cfg = self._modules()
        self._tiles_on = gui_modules.modules_on(cfg)
        shown = shown_assistants(cfg)
        cols = max(1, min(len(shown), TILE_COLS))
        for i, (name, title_key, help_key, icon) in enumerate(shown):
            col = i % cols
            tile = ttk.Frame(tiles, relief='groove', borderwidth=2, padding=(6, 2), cursor='hand2')
            tile.grid(row=i // cols, column=col, sticky='nsew', padx=(0, 8 if col < cols - 1 else 0),
                      pady=(0, 2))
            tiles.columnconfigure(col, weight=1, uniform='tiles')
            pic = self._icon(tile, icon, TILE_PIC)
            pic.grid(row=0, column=0, rowspan=2, padx=(0, 8), sticky='n')
            wrap = (WIN_W - 60) // cols - TILE_PIC - 34
            # the title wraps too (R69: 'Set up the mailbox (BBS/PMS)' was cut at +10 % on the vps)
            title = ttk.Label(tile, text=self._t(title_key), font=heading(self.win, 10), wraplength=wrap,
                              justify='left')
            title.grid(row=0, column=1, sticky='w')
            hint = ttk.Label(tile, text=self._t(help_key), foreground=self._muted(), wraplength=wrap, justify='left')
            hint.grid(row=1, column=1, sticky='w')
            for widget in (tile, pic, title, hint):
                widget.bind('<Button-1>', lambda e, n=name: self.open(n))
            self.tiles[name] = tile

    # ------------------------------------------------------------ actions
    def refresh(self):
        if self._closed:
            return
        try:
            if gui_modules.modules_on(self._modules()) != self._tiles_on:
                self._build_tiles()
        except tk.TclError as ex:
            logger.warning(f'Setup center: tiles: {ex}')
        old = self.selected()                   # before the findings are read again
        try:
            self.findings = list(self._check() or [])
        except Exception as ex:
            logger.error(f'Setup check failed: {ex!r}', exc_info=True)
            self.findings = [setup_check.Finding(setup_check.LEVEL_ERROR, 'wz_apply_error', (repr(ex),))]
        self.tree.delete(*self.tree.get_children())
        counts = {lvl: sum(1 for f in self.findings if f.level == lvl) for lvl in setup_check.LEVELS}
        if not self.findings:
            self.tree.insert('', 'end', iid='ok', text='✔', values=(self._t('wz_sc_all_ok'),))
            self.summary.configure(text='')
        else:
            self.summary.configure(text=self._t('wz_sc_summary', counts[setup_check.LEVEL_ERROR],
                                                counts[setup_check.LEVEL_WARN], counts[setup_check.LEVEL_INFO]),
                                   foreground=self._muted())
            for nr, finding in enumerate(self.findings):
                self.tree.insert('', 'end', iid=str(nr), text=LEVEL_MARK.get(finding.level, 'ℹ'),
                                 values=(self._t(finding.text_key, *finding.args),),
                                 tags=(LEVEL_TAG.get(finding.level, 'info'),))
            # keep the chosen finding when the list is read again (focus back), else the first (worst) one
            keys = [(f.text_key, tuple(f.args)) for f in self.findings]
            want = (old.text_key, tuple(old.args)) if old is not None else None
            self.tree.selection_set(str(keys.index(want)) if want in keys else '0')
        self._show_finding()

    def selected(self):
        """ The chosen finding or None """
        sel = self.tree.selection()
        if not sel or not sel[0].isdigit() or int(sel[0]) >= len(self.findings):
            return None
        return self.findings[int(sel[0])]

    def _show_finding(self):
        finding = self.selected()
        if finding is None:
            self.detail.configure(text='')
            self.fix_button.pack_forget()
            return
        self.detail.configure(text=self._t(finding.text_key, *finding.args))
        if finding.fix:
            self.fix_button.configure(text=self._t('wz_sc_fix_' + finding.fix))
            self.fix_button.pack(side='right', anchor='n', padx=(8, 0), before=self._bar)   # right of the bar
        else:
            self.fix_button.pack_forget()

    def fix(self):
        """ Opens what fixes the chosen finding (button beside the list, double click) """
        finding = self.selected()
        if finding is None or not finding.fix:
            return None
        return self.open(fix_target(finding))

    def open(self, name):
        if self._opener is None:
            return None
        self._core_reset()
        try:
            out = self._opener(name)
        except Exception as ex:
            logger.error(f'Setup center: open {name}: {ex!r}', exc_info=True)
            return None
        self._show_core_state(out is None and self._core_missing())
        self._watch(out)
        return out

    REFRESH_AFTER_MS = 150      # the closed window's save is through (the wizard shows the core's result first)

    def _watch(self, out):
        """ center hunt R72: a fixed finding goes at once - the window a fix or tile opened (settings window,
        wizard, routing window) checks again when it closes, also when the focus then goes to the main window
        and not back here (before: only <FocusIn> of this window, the old finding stayed) """
        top = out if isinstance(out, tk.Misc) else getattr(out, 'win', None)
        if not isinstance(top, tk.Misc):
            return
        try:
            top = top.winfo_toplevel()
            if top is self.win or str(top) in self._watched:
                return
            top.bind('<Destroy>', lambda ev, t=top: self._watched_closed(ev, t), add='+')
            self._watched.add(str(top))
        except tk.TclError:
            pass

    def _watched_closed(self, event, top):
        if event.widget is not top:
            return              # a child of the window went, not the window
        self._watched.discard(str(top))
        if not self._closed:
            try:
                self.win.after(self.REFRESH_AFTER_MS, self.refresh)
            except tk.TclError:
                pass

    def _show_core_state(self, missing: bool):
        try:
            self.no_core.configure(text=self._t('wz_sc_no_core') if missing else '')
        except tk.TclError:
            pass

    def _focus_in(self, event):
        if event.widget is self.win:
            self.refresh()

    def _destroyed(self, event):
        """ PRIO 98 (DEV-GUI d70e31db4 pattern): the Toplevel destroyed another way (a helper destroying raw
        Toplevels, the main window going) - close() as well, else _OPEN kept a dead window and the next open
        ended in a TclError """
        if event.widget is self.win and not self._closed:
            self.close()

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        if self._on_close is not None:
            self._on_close()


def open_setup_center(main_gui):
    """ main_gui: gui.guiMain.guiMain.PoPT_GUI_Main (main_win, toplevel_manager). Only one window at a time. """
    win = _OPEN.get('win')
    if win is not None and not win._closed:
        try:
            win.win.lift()
            win.win.focus_force()
            win.refresh()
        except Exception:
            pass
        return win

    def beacon_switch():
        from gui.wizard.beacon_app import beacon_switch as switch
        return switch(main_gui)

    def check():
        if remote_window(main_gui):
            return remote_check(main_gui)       # the station's config, from its core
        return setup_check.check_popt_cfg(beacon_switch=beacon_switch(), uds_partners=uds_partners(main_gui),
                                          gpio_pairs=gpio_pairs(main_gui), gpio_has_read=gpio_has_read(main_gui),
                                          shell_pairs=shell_pairs(main_gui))

    try:
        win = SetupCenter(main_gui.main_win, lang=POPT_CFG.get_guiCFG_language(), check=check,
                          opener=lambda name: _open_assistant(main_gui, name),
                          on_close=lambda: _OPEN.pop('win', None),
                          core_missing=core_link.core_missing, core_reset=core_link.reset_core_state)
    except Exception as ex:
        logger.error(f'Setup center: window failed: {ex!r}', exc_info=True)
        return None
    _OPEN['win'] = win
    return win
