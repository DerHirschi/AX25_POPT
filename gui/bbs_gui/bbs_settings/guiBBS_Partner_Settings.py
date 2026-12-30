"""
BBS settings, tab "Partner" (PRIO 68 BS3): list of the forward partners with their state, editor beside it.
View of gui/bbs_gui/bbs_settings/partner_model.py (DEV-BBS); replaces the tab "Forward" with one sub-tab per
partner and the 'NOCALL' placeholder (BS0 F3/F4).

- The list shows call, port, forward mode and state (BBS.get_partner_states, every 2 s, only changed rows are
  set again). Arrows choose, Del deletes (with a question), Ctrl+N makes a new partner. Right click: new, copy as,
  rename (the row menu never deletes, row_menu_model N5).
- The editor works on the window's config: changing to another partner takes the form over (model collect);
  a changed form with errors keeps the selection and says what is wrong, nothing is dropped.
- New / copy / rename / delete change the partner list. The routing tab (until BS4) first writes its inputs into
  the config, then it is rebuilt (B4: inputs were lost before).
- No password ever passes here: has_bbs_pw(call) only answers whether the user DB has one.
- R48 (user): an empty AXIP host is filled with a suggestion (partner_model.axip_suggestion: user DB, then MH of
  the port heard direct; never loopback). It stays a normal input; its source is in the field's tooltip.
- 'Suggest partners...' (PRIO 58c, kernel DEV-BBS): list in guiBBS_Suggest.py; accepting pre-fills a new partner
  here, nothing is saved or connected; 'accepted' is stored only after the window saved it.
User rule: no main-frame scrolling at 1280x720; only the list scrolls.
"""
import copy
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

import bbs.bbs_cfg_check as chk             # pure (IMPORT_PURE, R62)
from cfg.logger_config import logger
from gui.guiMain import ui_access
from gui.gui_classes.guiCL_ask import ask_string
from gui.bbs_gui.bbs_settings import draft_model as dm
from gui.bbs_gui.bbs_settings import partner_model as pm
from gui.bbs_gui.bbs_settings.bbs_link import link_of
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line
from gui.bbs_gui.bbs_settings.guiBBS_ConnScript_add import BBSaddConnScript
from gui.bbs_gui.bbs_settings.guiBBS_Fwdneg import BBSFwdnegDialog
from gui.bbs_gui.bbs_settings.guiBBS_Netx import BBSNetxDialog
from gui.bbs_gui.bbs_settings.guiBBS_Reach import BBSReachDialog
from gui.bbs_gui.bbs_settings.guiBBS_Suggest import BBSSuggestDialog
from gui.gui_classes.guiCL_row_menu import RowMenu
from gui.gui_classes.guiCL_tooltip import Tooltip, attach_texts
from gui.settings.port_settings.common import STATE_SYMBOL, show_state
from gui.settings.settings_base import SettingsTab
from gui.planner.schedule_dialog import PoPT_Set_Scheduler
from schedule.sched_defaults import getNew_schedule_config   # pure (IMPORT_PURE), the same object
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

REFRESH_MS = 2000
FWD_MODES = ('AUTO', 'FBB', 'W0RLI')
SF_PW_TYPES = ('OFF', 'BAYCOM', 'MD5')
# state of get_partner_states -> (symbol of STATE_SYMBOL, text key)
STATE_SHOWN = {
    'connected': ('up', 'bbs_p_st_connected'),
    'waiting':   ('wait', 'bbs_p_st_waiting'),
    'error':     ('down', 'bbs_st_error'),
    'blocked':   ('down', 'bbs_st_blocked'),
    'off':       ('off', 'bbs_st_off'),
    'pms':       ('off', 'bbs_p_st_pms'),
}
# the editor's two columns are uniform: the widest group sets both. 330 made the forward group 367 px with +10 %
# fonts in UA (R40, stricter guiCL_fit); the routing tab uses the same value (one Tk style for both tabs)
HINT_WRAP = 260
# R48: fields whose label carries the warning mark; a warning of axip_add marks the host field
WARN_FIELDS = ('via_calls', 'axip_host', 'sf_pw_type')
WARN_FIELD_OF = {'axip_add': 'axip_host'}
WRAP_STYLE = 'BBSWrap.TCheckbutton'
# C9 under the full fit rule (BBS-251, test hosts): the partner tab has styles of its own, the routing tab keeps
# WRAP_STYLE at HINT_WRAP. The switches wrap at 280 (one line less in classic: the forward group was 20 px too high
# in DE/FR/RU/UA, 1280x720, +10 % fonts, before C9 too); the four small C9 fields lose the wide entry padding of
# awdark/awlight (the row was 24 px too wide there) and the two dialog buttons the high one of classic
PARTNER_WRAP = 280
PARTNER_WRAP_STYLE = 'BBSPartnerWrap.TCheckbutton'
SMALL_ENTRY_STYLE = 'BBSSmall.TEntry'
SMALL_BUTTON_STYLE = 'BBSSmall.TButton'


def state_text(state: str, tr) -> str:
    """ symbol + text, never colour only (matrix 3.9) """
    sym_key = STATE_SHOWN.get(str(state or ''))
    if not sym_key:
        return ''
    return f"{STATE_SYMBOL[sym_key[0]]} {tr(sym_key[1])}"


def own_calls(pms_cfg: dict, popt_cfg) -> tuple:
    """ the BBS call and the station calls: a partner may not be one of them """
    calls = [str(pms_cfg.get('user', '') or '')]
    try:
        calls += list(popt_cfg.get_stat_CFG_keys())
    except Exception as ex:             # no station config (tests, first start): only the BBS call
        logger.debug(f"BBS partner: station calls not readable: {ex}")
    return tuple(c.upper() for c in calls if c)


# R48b: hints that have no line of their own (coordinator, Security condition + user decision)
CALL_CHOICES = ('always', 'mail', 'never')        # B38: texts bbs_fwd_call_*, see _call_choice
MORE_TIP = {'fwd_in_l4': 'bbs_fwd_way_hint', 'axip_no_addr_strict': 'bbs_axip_no_addr_hint'}


class ShownWithText(ttk.Label):
    """ a label in a grid that takes room only while it has a text (error line of the editor) """

    def configure(self, cnf=None, **kw):
        ret = super().configure(cnf, **kw)
        if 'text' in kw or (isinstance(cnf, dict) and 'text' in cnf):
            if str(self.cget('text')):
                self.grid()
            else:
                self.grid_remove()
        return ret

    config = configure


class BBSPartnerSettings(SettingsTab):
    def __init__(self, tabctl, root_win, source=None, popt_cfg=None, has_bbs_pw=None, axip_lookup=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source)
        self._root_win = root_win
        # P172 S5: the station's ports and calls - over the main window's mirror (a remote GUI: the core's copy;
        # POPT_CFG there is the config of the computer the remote GUI runs on)
        self._popt_cfg = popt_cfg if popt_cfg is not None else ui_access.mirror_of(root_win)
        self._link = link_of(root_win)       # BBS-116: the BBS only through the facade
        self._pms_cfg: dict = root_win.get_root_pms_cfg()
        self._pms_cfg.get('fwd_bbs_cfg', {}).pop(pm.PLACEHOLDER, None)     # matrix 3.4: dropped on load
        if has_bbs_pw is None and callable(getattr(root_win, 'get_has_bbs_pw', None)):
            has_bbs_pw = root_win.get_has_bbs_pw()
        self._has_bbs_pw = has_bbs_pw
        # R48: dict(userdb=.get_AXIP, mh=.get_mh_db_by_port) for the AXIP suggestion (bbs_link: userdb.axip, mh.axip)
        if axip_lookup is None and callable(getattr(root_win, 'get_axip_lookup', None)):
            axip_lookup = root_win.get_axip_lookup()
        self._axip_lookup = axip_lookup or {}
        self._axip_offer = {}           # the suggestion put into the empty host field (tooltip names the source)
        self._ports = chk.port_types(self._popt_cfg)
        self._port_names = self._read_port_names()
        self._call = ''                 # partner in the editor
        self._form0 = {}                # its form as loaded (has_changes, switching)
        self._base = self._partners_now()
        self._shown_state = {}          # call -> shown state text (3.15: set only on change)
        self._after_id = None
        self._suggest_win = None        # 58c list (one at a time)
        self._accepted = {}             # 58c: call -> kind, 'accepted' once the window saved it (MULTICAST>BBS-11)
        self._fwdneg_win = None         # 58e window (one at a time)
        self._netx_win = None           # NETX T1 window 'NETX exchange' (one at a time, KOORDINATION>BBS-201)
        self._reach_win = None          # PRIO 158 'Reachability ...' of one partner (one at a time, GUI-300)
        self._fwdneg_taken = set()      # 58e: drafts taken into the editor, dropped once the window saved them
        self._vars = {}
        self._widgets = {}
        self._labels = {}               # field -> (label, its text) for the warning mark (R48)
        self._field_warn = {}           # field -> warning lines (tooltip of the marked label)
        self._via_own = []              # own calls in Via named by the warning (R48 F2 'repair')
        self._tips = []
        # for PoPT_Set_Scheduler (it reads/writes these on its owner)
        self.schedule_config = getNew_schedule_config()
        self.schedule_win = None
        self._build()
        self._fill_list()
        calls = pm.partner_calls(self._pms_cfg)
        self._select(calls[0] if calls else '')
        self._schedule_refresh()

    # ------------------------------------------------------------------ helpers
    def _read_port_names(self) -> dict:
        try:
            return {pid: str((pcfg or {}).get('parm_PortName', '') or '')
                    for pid, pcfg in self._popt_cfg.get_port_CFGs().items()}
        except Exception as ex:         # no port config: ids only
            logger.debug(f"BBS partner: port names not readable: {ex}")
            return {}

    def _port_text(self, pid) -> str:
        name = self._port_names.get(pid, '')
        return f"{pid} {name}".strip()

    def _partners_now(self) -> dict:
        return {c: dict(p) for c, p in (self._pms_cfg.get('fwd_bbs_cfg') or {}).items() if isinstance(p, dict)}

    def _replace_cfg(self, new: dict):
        """ the window and the other tabs hold this dict: change it in place """
        self._pms_cfg.clear()
        self._pms_cfg.update(new)

    def _tip(self, widget, key):
        text = self._get_optional(f'bbs_tip_{key}')
        if text:
            self._tips.append(attach_texts(widget, text))

    # ------------------------------------------------------------------ build
    def _build(self):
        # long switch texts wrap instead of widening the tab (user rule 1280x720, B-0400 was +35 px)
        style = ttk.Style(self)
        style.configure(WRAP_STYLE, wraplength=HINT_WRAP)
        style.configure(PARTNER_WRAP_STYLE, wraplength=PARTNER_WRAP)
        style.configure(SMALL_ENTRY_STYLE, padding=1)
        style.configure(SMALL_BUTTON_STYLE, padding=(6, 1))
        page = ttk.Frame(self, padding=(8, 6))
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(1, weight=1)
        page.rowconfigure(0, weight=1)
        self._build_list(page)
        self._editor = ttk.Frame(page)
        self._editor.grid(row=0, column=1, sticky='nsew', padx=(10, 0))
        self._build_editor(self._editor)
        self._none_label = ttk.Label(page, text=self._get('bbs_p_none'))

    def _build_list(self, page):
        left = ttk.Frame(page)
        left.grid(row=0, column=0, sticky='ns')
        left.rowconfigure(0, weight=1)
        cols = ('call', 'mode', 'state')            # C9 (coordination, BBS-545 a): the port is in the editor only
        tree = ttk.Treeview(left, columns=cols, show='headings', selectmode='browse', height=14)
        # C9 full fit: each column as wide as its heading or its widest text in this font (+ room), no fixed px
        head_font, body_font = tkfont.nametofont('TkHeadingFont'), tkfont.nametofont('TkDefaultFont')
        samples = {'call': ('MD9BBS-15',), 'mode': ('W0RLI', 'AUTO'),
                   'state': tuple(self._get(k) for k in ('bbs_p_st_connected', 'bbs_p_st_waiting', 'bbs_p_st_pms'))}
        for col, key in zip(cols, ('bbs_p_col_call', 'bbs_p_col_mode', 'bbs_p_col_state')):
            tree.heading(col, text=self._get(key))
            width = max([head_font.measure(self._get(key))] + [body_font.measure(t) for t in samples[col]]) + 14
            tree.column(col, width=width, minwidth=40, stretch=False)
        bar = ttk.Scrollbar(left, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=0, column=0, sticky='ns')
        bar.grid(row=0, column=1, sticky='ns')
        tree.bind('<<TreeviewSelect>>', self._on_tree_select)
        tree.bind('<Delete>', lambda _e: self._delete())
        tree.bind('<Control-n>', lambda _e: self._new() or 'break')
        self._tree = tree
        btns = ttk.Frame(left)
        btns.grid(row=1, column=0, columnspan=2, sticky='we', pady=(6, 0))
        self._btn_new = ttk.Button(btns, text=self._get('bbs_p_new'), command=self._new, style=SMALL_BUTTON_STYLE)
        self._btn_copy = ttk.Button(btns, text=self._get('bbs_p_copy'), command=self._copy, style=SMALL_BUTTON_STYLE)
        self._btn_rename = ttk.Button(btns, text=self._get('bbs_p_rename'), command=self._rename, style=SMALL_BUTTON_STYLE)
        self._btn_delete = ttk.Button(btns, text=self._get('bbs_p_delete'), command=self._delete, style=SMALL_BUTTON_STYLE)
        # C9 full fit (vps fonts, RU): the long two on rows of their own - the list column no wider than the list
        self._btn_new.grid(row=0, column=0, sticky='we', padx=(0, 4), pady=(0, 4))
        self._btn_delete.grid(row=0, column=1, sticky='we', padx=(0, 4), pady=(0, 4))
        self._btn_copy.grid(row=1, column=0, columnspan=2, sticky='we', padx=(0, 4), pady=(0, 4))
        self._btn_rename.grid(row=2, column=0, columnspan=2, sticky='we', padx=(0, 4), pady=(0, 4))
        # 58c (DEV-BBS kernel): list of suggested partners; pre-fills the editor only, never saves or connects
        self._btn_suggest = ttk.Button(btns, text=self._get('bbs_btn_suggest'), command=self._suggest)
        self._btn_suggest.grid(row=3, column=0, columnspan=2, sticky='we', padx=(0, 4))
        # 58e FWDNEG (gap audit R42 B1, BBS>GUI-43): negotiate a partner, one-time code, drafts - in a window
        self._btn_fwdneg = ttk.Button(btns, text=self._get('bbs_fwdneg_btn'), command=self._fwdneg)
        self._btn_fwdneg.grid(row=4, column=0, columnspan=2, sticky='we', padx=(0, 4), pady=(4, 0))
        self._tips.append(attach_texts(self._btn_fwdneg, self._get('bbs_fwdneg_tip')))
        # NETX T1 (bbs_netx.md 3.9.4): WP out of the chosen partner (NETX kinds with S2/S6) - in a window
        self._btn_netx = ttk.Button(btns, text=self._get('bbs_netx_btn'), command=self._netx)
        self._btn_netx.grid(row=5, column=0, columnspan=2, sticky='we', padx=(0, 4), pady=(4, 0))
        self._tips.append(attach_texts(self._btn_netx, self._get('bbs_netx_tip')))
        # PRIO 158 (KOORDINATION>GUI-300): grid weekday x hour and the call window suggestion of the chosen partner
        self._btn_reach = ttk.Button(btns, text=self._get('bbs_reach_btn'), command=self._reach)
        self._btn_reach.grid(row=6, column=0, columnspan=2, sticky='we', padx=(0, 4), pady=(4, 0))
        btns.columnconfigure((0, 1), weight=1)
        self._row_menu = RowMenu(tree, (
            ('action', 'bbs_p_new', lambda _v: self._new(), '#iid'),
            ('action', 'bbs_p_copy', lambda call: self._copy(call), '#iid'),
            ('action', 'bbs_p_rename', lambda call: self._rename(call), '#iid'),
            ('sep',),
        ), self._get)

    def _build_editor(self, ed):
        # C9 full fit (vps fonts): no uniform - the two columns take their own width, the rest shared
        ed.columnconfigure((0, 1), weight=1)
        head = ttk.Frame(ed)
        head.grid(row=0, column=0, columnspan=2, sticky='we', pady=(0, 4))
        self._call_label = ttk.Label(head, font=('TkDefaultFont', 12, 'bold'))
        self._call_label.pack(side=tk.LEFT)
        # R48b (user): incoming the SSID is not checked - said where the call is shown
        self._tips.append(attach_texts(self._call_label, '\n'.join(
            t for t in (self._get_optional('bbs_tip_dest_call'), self._get('bbs_tip_call_ssid_in')) if t)))
        self._state_label = ttk.Label(head)
        self._state_label.pack(side=tk.LEFT, padx=(12, 0))

        conn = ttk.LabelFrame(ed, text=self._get('bbs_p_grp_conn'), padding=(8, 4))
        conn.grid(row=1, column=0, sticky='nsew', padx=(0, 6), pady=(0, 6))
        conn.columnconfigure(1, weight=1)
        # R42 (DEV-GUI-2, PT/IT/RU/UA/ES +10 % on pi1/vps 15-39 px too wide): start widths 13, every field grows
        # with the column; the two columns are uniform, so this group set the width of the whole editor
        row = self._entry(conn, 0, 'regio', 'bbs_lbl_regio', width=13, grow=True)
        ttk.Label(conn, text=self._label('bbs_lbl_port')).grid(row=row, column=0, sticky='w', pady=2)
        self._port_choice = {self._port_text(pid): str(pid) for pid in sorted(self._ports)}
        var = tk.StringVar(self)
        combo = ttk.Combobox(conn, textvariable=var, values=list(self._port_choice), state='readonly', width=13)
        combo.grid(row=row, column=1, sticky='we', padx=(6, 0), pady=2)
        combo.bind('<<ComboboxSelected>>', lambda _e: self._port_changed())
        self._vars['port_id'], self._widgets['port_id'] = var, combo
        self._tip(combo, 'port_id')
        # +10 % fonts (DEV-GUI GUI>MULTICAST-11): smaller start width, the long fields grow with the column
        via_row = row + 1
        row = self._entry(conn, via_row, 'via_calls', 'bbs_lbl_via_calls', width=13, grow=True)
        # R48 F2: removes the own calls the warning names from Via; shown only then (a row of its own under Via:
        # beside it the uniform columns made the editor 37-128 px too wide), saved with Save
        self._btn_via_repair = ttk.Button(conn, text=self._get('bbs_via_repair'), command=self._repair_via)
        self._btn_via_repair.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=(0, 2))
        self._btn_via_repair.grid_remove()
        row += 1
        self._tip(self._btn_via_repair, 'via_repair')
        row = self._entry(conn, row, 'axip_host', 'bbs_lbl_axip_host', width=13, tip=False, grow=True)
        self._tips.append((Tooltip(self._widgets['axip_host'], self._axip_tip_text), None))
        self._entry(conn, row, 'axip_port', 'bbs_lbl_axip_port', width=7, tip='axip_add')

        times = ttk.LabelFrame(ed, text=self._get('bbs_p_grp_times'), padding=(8, 4))
        times.grid(row=2, column=0, sticky='nsew', padx=(0, 6), pady=(0, 6))
        row = self._entry(times, 0, 't_o_next_conn', 'conn_intervall', width=5)
        row = self._entry(times, row, 't_o_dead_conn', 'conn_timeout', width=5)
        row = self._state_entries(times, row)
        self._check(times, row, 't_o_increment', 'bbs_lbl_t_o_increment')

        login = ttk.LabelFrame(ed, text=self._get('bbs_p_grp_login'), padding=(8, 4))
        login.grid(row=3, column=0, sticky='nsew', padx=(0, 6))
        # C9 (BBS-251 full fit): the S&F password hint is in the tooltip of the choice, like the mode hint (R48) -
        # the per state box made the left column up to 81 px too high (RU/UA, clam, +10 % fonts, 1280x720)
        self._choice(login, 0, 'sf_pw_type', 'bbs_fwd_sf_pw', SF_PW_TYPES, more_tip='bbs_fwd_sf_pw_hint')
        self._pw_label = ttk.Label(login, wraplength=HINT_WRAP, justify='left')
        self._pw_label.grid(row=1, column=0, columnspan=2, sticky='w', pady=(2, 0))

        fwd = ttk.LabelFrame(ed, text=self._get('bbs_p_grp_fwd'), padding=(8, 4))
        fwd.grid(row=1, column=1, rowspan=3, sticky='nsew')
        # R48: the mode hint is in the tooltip of the choice - the switch fwd_via_node (BBS-74c) made the group
        # 22-44 px too high (DE/FR/IT/RU/UA, +10 % fonts, 1280x720)
        self._choice(fwd, 0, 'fwd_mode', 'bbs_fwd_mode', FWD_MODES, more_tip='bbs_fwd_mode_hint')
        # B38 (D5): one choice "call: always / with mail / never" for noConnect and fwd_only_queue - a check box of
        # its own made the group 7-38 px too high (all themes but default, +10 % fonts, 1280x720)
        row = self._call_choice(fwd, 1)
        for key, label in (('reverseFWD', 'bbs_lbl_reverseFWD'),
                           ('bin_mode', 'bbs_lbl_bin_mode'), ('fwd_in_l4', 'bbs_fwd_in_l4'),
                           # N148: an AXIP partner without address only with a forward password (factory: off),
                           # a mark while usable and off. Here, not under the address: the left column was
                           # 11 px too high (RU/UA, +10 % fonts), this group has room since the way hint is a tooltip
                           ('axip_no_addr_strict', 'bbs_axip_no_addr_strict'),
                           ('fwd_via_node', 'bbs_fwd_via_node'),
                           # R50 (BBS-84): only with fwd_via_node; 'C <partner> <port>' instead of 'C <partner>'
                           ('fwd_node_port', 'bbs_fwd_node_port'),
                           ('fwd_on_beacon', 'bbs_fwd_on_beacon'),
                           ('pn_fwd_alter_path', 'bbs_lbl_pn_fwd_alter_path')):
            # R48b (coordinator, Security condition + user decision): the way hint (AXIP/L4 prove nothing) is no
            # line of its own any more, it is in the tooltips of the L4 switch and of the AXIP address
            row = self._check(fwd, row, key, label,
                              more_tip=MORE_TIP.get(key, ''))
        dialogs = ttk.Frame(fwd)
        dialogs.grid(row=row, column=0, columnspan=2, sticky='w')
        # R42 (DEV-GUI-2): one below the other - side by side they made the forward group 320-330 px in IT/RU
        self._btn_sched = ttk.Button(dialogs, text=self._get('bbs_p_schedule'), command=self._open_schedule,
                                     style=SMALL_BUTTON_STYLE)
        self._btn_sched.grid(row=0, column=0, sticky='w', pady=(0, 4))
        self._btn_script = ttk.Button(dialogs, text=self._get('bbs_p_conn_script'), command=self._open_script,
                                      style=SMALL_BUTTON_STYLE)
        self._btn_script.grid(row=1, column=0, columnspan=2, sticky='w')
        # R50 (BBS-84): the wait of one script step, under the script button - in the times group the left column
        # was 19 px too high (RU, error line shown, +10 % fonts, 1280x720); this group has room
        self._spin(dialogs, 2, 't_o_script', 'bbs_lbl_t_o_script', *chk.SCRIPT_STEP_RANGE)

        # R48b: only with text - empty it still took a line (the tab is tight: RU/UA, +10 % fonts, 1280x720)
        self._err_label = ShownWithText(ed, justify='left', wraplength=700)
        self._err_label.grid(row=4, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self._err_label.grid_remove()
        # R48 (DEV-BBS BBS>GUI-54): warnings of the partner (Via = own call, AXIP on this computer, S&F password
        # missing) never block saving. Shown beside the field: a mark on its label, the text in the label's
        # tooltip - a line below the editor made the tab 84 px too high (+10 % fonts, 1280x720)
        for key in WARN_FIELDS:
            self._tips.append((Tooltip(self._labels[key][0], lambda k=key: '\n'.join(self._field_warn.get(k, ()))),
                               None))
        for key in ('via_calls', 'axip_host', 'axip_port'):
            self._widgets[key].bind('<KeyRelease>', lambda _e: self._show_warnings(), add='+')
        self._widgets['axip_host'].bind('<KeyRelease>', lambda _e: self._mark_no_addr(), add='+')

    def _label(self, label_key: str) -> str:
        """ 'Text:' - some older texts bring their colon already """
        return self._get(label_key).strip().rstrip(':').strip() + ':'

    def _entry(self, frame, row, key, label_key, width, tip=None, grow=False) -> int:
        label = ttk.Label(frame, text=self._label(label_key), wraplength=200, justify='left')
        label.grid(row=row, column=0, sticky='w', pady=2)
        self._labels[key] = (label, self._label(label_key))
        var = tk.StringVar(self)
        entry = ttk.Entry(frame, textvariable=var, width=width)
        entry.grid(row=row, column=1, sticky='we' if grow else 'w', padx=(6, 0), pady=2)
        self._vars[key], self._widgets[key] = var, entry
        if tip is not False:
            self._tip(entry, tip or key)
        return row + 1

    def _state_entries(self, frame, row) -> int:
        """ C9: the dead-connection timeout per state group - its label, then four small fields in one row with a
            short label each (Login, Wait, RX, TX); empty = the timeout above. BBS-251 full fit (11 languages x 6
            themes, +10 % fonts, 1280x720): one row (2x2 was up to 81 px too high in RU/UA, clam), no paddings,
            RU/UA 'wait' short, the S&F hint in a tooltip - the tab keeps the height it had before C9. """
        label = ttk.Label(frame, text=self._label('bbs_lbl_t_o_state'), wraplength=200, justify='left')
        label.grid(row=row, column=0, columnspan=2, sticky='w', pady=(2, 0))
        box = ttk.Frame(frame)
        box.grid(row=row + 1, column=0, columnspan=2, sticky='w', padx=(2, 0))
        for n, field in enumerate(pm.STATE_FIELDS):
            short = 'bbs_lbl_' + field.replace('.', '_')
            ttk.Label(box, text=self._get(short)).grid(row=0, column=2 * n, sticky='w', padx=(0 if not n else 3, 1))
            var = tk.StringVar(self)
            entry = ttk.Entry(box, textvariable=var, width=3, style=SMALL_ENTRY_STYLE)
            entry.grid(row=0, column=2 * n + 1, sticky='w')
            self._vars[field], self._widgets[field] = var, entry
            self._labels[field] = (label, self._label('bbs_lbl_t_o_state'))
            self._tip(entry, 't_o_state')
        return row + 2

    def _spin(self, frame, row, key, label_key, low: int, high: int) -> int:
        """ a number in [low, high] (R50: t_o_script, minutes a connect script step waits); the text goes through
            the partner model like an entry, so a typed wrong value shows its error as before """
        label = ttk.Label(frame, text=self._label(label_key), wraplength=200, justify='left')
        label.grid(row=row, column=0, sticky='w', pady=2)
        self._labels[key] = (label, self._label(label_key))
        var = tk.StringVar(self)
        spin = ttk.Spinbox(frame, textvariable=var, from_=low, to=high, increment=1, width=4, wrap=False)
        spin.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
        self._vars[key], self._widgets[key] = var, spin
        self._tip(spin, key)
        return row + 1

    def _check(self, frame, row, key, label_key, more_tip='') -> int:
        var = tk.BooleanVar(self)
        widget = ttk.Checkbutton(frame, text=self._get(label_key), variable=var, command=self._update_states,
                                 style=PARTNER_WRAP_STYLE)
        widget.grid(row=row, column=0, columnspan=2, sticky='w', pady=1)
        self._vars[key], self._widgets[key] = var, widget
        if more_tip:
            text = '\n'.join(t for t in (self._get_optional(f'bbs_tip_{key}'), self._get(more_tip)) if t)
            self._tips.append(attach_texts(widget, text))
        else:
            self._tip(widget, key)
        return row + 1

    def _call_choice(self, frame, row) -> int:
        """ B38: the choice over the two switches of the form (they stay BooleanVars in _vars, as before): always =
            both off, with mail = fwd_only_queue, never = noConnect (fwd_only_queue kept as it was) """
        label = ttk.Label(frame, text=self._label('bbs_fwd_call'))
        label.grid(row=row, column=0, sticky='w', pady=2)
        self._labels['noConnect'] = (label, self._label('bbs_fwd_call'))
        no_conn, only_q = tk.BooleanVar(self), tk.BooleanVar(self)
        self._vars['noConnect'], self._vars['fwd_only_queue'] = no_conn, only_q
        combo = ttk.Combobox(frame, values=[self._get(f'bbs_fwd_call_{c}') for c in CALL_CHOICES],
                             state='readonly', width=11)
        combo.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)

        def chosen(_event=None):
            i = combo.current()
            if i == 2:
                no_conn.set(True)
            elif i >= 0:
                no_conn.set(False)
                only_q.set(i == 1)
            self._update_states()

        def shown(*_args):
            combo.current(2 if no_conn.get() else 1 if only_q.get() else 0)
        combo.bind('<<ComboboxSelected>>', chosen)
        for var in (no_conn, only_q):
            var.trace_add('write', shown)       # a load or a draft (pause partner) sets the switches
        shown()
        self._widgets['noConnect'] = self._call_combo = combo
        self._tip(combo, 'fwd_call')
        return row + 1

    def _choice(self, frame, row, key, label_key, values, more_tip=''):
        label = ttk.Label(frame, text=self._label(label_key))
        label.grid(row=row, column=0, sticky='w', pady=2)
        self._labels[key] = (label, self._label(label_key))
        var = tk.StringVar(self)
        combo = ttk.Combobox(frame, textvariable=var, values=list(values), state='readonly', width=9)
        combo.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
        combo.bind('<<ComboboxSelected>>', lambda _e: self._update_states())
        self._vars[key], self._widgets[key] = var, combo
        if more_tip:
            text = '\n'.join(t for t in (self._get_optional(f'bbs_tip_{key}'), self._get(more_tip)) if t)
            self._tips.append(attach_texts(combo, text))
        else:
            self._tip(combo, key)

    # ------------------------------------------------------------------ list
    def _row_values(self, row: dict) -> tuple:
        return row['call'], row['fwd_mode'], state_text(row['state'], self._get)

    def _states(self) -> dict:
        return self._link.partner_states()      # bbs.partner_states: {} without an answer

    def _fill_list(self):
        self._tree.delete(*self._tree.get_children())
        self._shown_state = {}
        for row in pm.list_rows(self._pms_cfg, self._states()):
            values = self._row_values(row)
            self._tree.insert('', tk.END, iid=row['call'], values=values)
            self._shown_state[row['call']] = values
        has = bool(self._tree.get_children())
        if has:
            self._none_label.grid_forget()
            self._editor.grid()
        else:
            self._editor.grid_remove()
            self._none_label.grid(row=0, column=1, sticky='nw', padx=(10, 0))
        for btn in (self._btn_copy, self._btn_rename, self._btn_delete):
            btn.state(['!disabled'] if has else ['disabled'])

    def refresh_states(self):
        """ 3.15: only rows whose shown values changed are set again """
        for row in pm.list_rows(self._pms_cfg, self._states()):
            values = self._row_values(row)
            if self._shown_state.get(row['call']) != values and self._tree.exists(row['call']):
                self._tree.item(row['call'], values=values)
                self._shown_state[row['call']] = values
        if self._call:
            self._show_state_label()

    def _schedule_refresh(self):
        try:
            self._after_id = self.after(REFRESH_MS, self._refresh_tick)
        except tk.TclError:
            self._after_id = None

    def _refresh_tick(self):
        self._after_id = None
        self.refresh_states()
        self._schedule_refresh()

    def link_ready(self, what: str):
        """ PRIO 98 rest (R71): the BBS link has an answer that did not exist yet (or changed) - BBSSettingsMain
            calls this from bbs_link.on_ready in the Tk thread. Nothing of the form is replaced: a typed AXIP host
            stays, only an empty one gets the suggestion (as on load). """
        if what == 'pw':
            get = getattr(self._root_win, 'get_has_bbs_pw', None)
            if callable(get):
                self._has_bbs_pw = get()
            self._show_pw_state()
        elif what == 'axip':
            get = getattr(self._root_win, 'get_axip_lookup', None)
            if callable(get):
                self._axip_lookup = get() or {}
            if self._call and not self._axip_offer:
                self._offer_axip()
                self._update_states()
        elif what == 'partner':
            self.refresh_states()

    def _show_state_label(self):
        st = (self._states().get(self._call) or {}).get('state', '')
        sym_key = STATE_SHOWN.get(st)
        if sym_key:
            show_state(self._state_label, sym_key[0], self._get(sym_key[1]))
        else:
            self._state_label.configure(text='')

    # ------------------------------------------------------------------ editor
    def form_now(self) -> dict:
        if not self._call:
            return {}
        form = dict(self._form0)
        for key, var in self._vars.items():
            form[key] = var.get()
        form['port_id'] = self._port_choice.get(form.get('port_id'), form.get('port_id'))
        return form

    def _load(self, call: str):
        self._call = call
        self._form0 = pm.form_from_cfg(self._pms_cfg, call) if call else {}
        if not call:
            return
        self._call_label.configure(text=call)
        for key, var in self._vars.items():
            value = self._form0.get(key, '')
            if key == 'port_id':
                pid = int(value) if str(value).isdigit() else value
                shown = self._port_text(pid)
                if shown not in self._port_choice:      # a port that is gone: shown until changed
                    self._port_choice[shown] = str(value)
                    self._widgets['port_id'].configure(values=list(self._port_choice))
                var.set(shown)
            else:
                var.set(value)
        self._form0 = self.form_now()   # as the widgets show it ('no change' = this)
        self._axip_offer = {}
        self._offer_axip()              # after form0: a suggestion is a change the sysop saves (or deletes)
        self._err_label.configure(text='')
        self._show_pw_state()
        self._show_state_label()
        self._update_states()

    # ------------------------------------------------------------------ R48 AXIP suggestion
    def _port_changed(self):
        self._offer_axip()
        self._update_states()           # greying and warnings of the new port (with the suggestion)

    def _mh_entries(self, port_id) -> list:
        mh = self._axip_lookup.get('mh')
        get = getattr(mh, 'get_mh_db_by_port', None)
        if not callable(get):
            return []
        try:
            return list((get(port_id) or {}).values())
        except Exception as ex:          # MH changes while read: no suggestion this time
            logger.debug(f"BBS partner: MH not readable: {ex}")
            return []

    def _userdb_axip(self, call: str):
        get = getattr(self._axip_lookup.get('userdb'), 'get_AXIP', None)
        if not callable(get):
            return None
        try:
            return get(call)
        except Exception as ex:          # user DB not reachable: MH only
            logger.debug(f"BBS partner: user DB AXIP not readable: {ex}")
            return None

    def _offer_axip(self):
        """ an empty host on an AXIP port gets the suggested address; a typed host is never replaced """
        if not self._call or 'axip_host' not in self._vars or self._vars['axip_host'].get().strip():
            return
        form = self.form_now()
        if not pm.field_states(form, self._ports).get('axip_host'):
            return
        port_id = pm._int(form.get('port_id'))
        offer = pm.axip_suggestion(self._call, self._userdb_axip(self._call), self._mh_entries(port_id),
                                   own_calls(self._pms_cfg, self._popt_cfg))
        if not offer:
            return
        self._vars['axip_host'].set(offer['host'])
        if offer.get('port') and not self._vars['axip_port'].get().strip():
            self._vars['axip_port'].set(str(offer['port']))
        self._axip_offer = dict(offer, port_id=port_id)

    def _axip_tip_text(self) -> str:
        text = '\n'.join(t for t in (self._get_optional('bbs_tip_axip_add'), self._get('bbs_fwd_way_hint'),
                                     self._get('bbs_axip_no_addr_hint')) if t)
        offer = self._axip_offer
        if not offer or 'axip_host' not in self._vars or self._vars['axip_host'].get().strip() != offer['host']:
            return text
        if offer['source'] == 'userdb':
            src = self._get('bbs_axip_sugg_userdb')
        else:
            when = offer.get('when')
            when = date_fmt.strftime('%d.%m.%y %H:%M', when) if hasattr(when, 'strftime') else '-'
            src = self._get('bbs_axip_sugg_mh').format(offer.get('port_id'), when)
        return f"{text}\n{src}" if text else src

    def _show_pw_state(self):
        if self._has_bbs_pw is None or not self._call:
            self._pw_label.configure(text='')
            return
        try:
            present = bool(self._has_bbs_pw(self._call))
        except Exception as ex:          # the user DB is not reachable: say nothing rather than something wrong
            logger.warning(f"BBS partner: user DB not readable: {ex}")
            self._pw_label.configure(text='')
            return
        if present:
            show_state(self._pw_label, 'up', self._get('bbs_p_pw_present'))
        else:
            show_state(self._pw_label, 'wait', self._get('bbs_p_pw_missing'))

    def _update_states(self):
        """ 3.8: greying comes from the model """
        if not self._call:
            return
        states = pm.field_states(self.form_now(), self._ports)
        for key, widget in self._widgets.items():
            on = states.get(key, True)
            if isinstance(widget, ttk.Combobox):
                widget.state(['!disabled', 'readonly'] if on else ['disabled'])
            else:
                widget.state(['!disabled'] if on else ['disabled'])
        for key, btn in (('schedule', self._btn_sched), ('conn_script', self._btn_script)):
            btn.state(['!disabled'] if states.get(key, True) else ['disabled'])
        self._mark_no_addr(states)
        self._show_warnings()

    def _mark_no_addr(self, states=None):
        """ N148: the tab's warning mark (▲, as on the labels) behind the switch while an AXIP partner without
            address is taken without password """
        form = self.form_now()
        if states is None:
            states = pm.field_states(form, self._ports)
            on = states.get('axip_no_addr_strict', True)
            self._widgets['axip_no_addr_strict'].state(['!disabled'] if on else ['disabled'])
        text = self._get('bbs_axip_no_addr_strict')
        self._widgets['axip_no_addr_strict'].configure(
            text=f"{text} {STATE_SYMBOL['wait']}" if pm.no_addr_open(form, states) else text)

    def _show_warnings(self):
        self._field_warn, self._via_own = {}, []
        if self._call:
            self._field_warn = self._warnings_by_field()
        for key in WARN_FIELDS:
            label, text = self._labels[key]
            label.configure(text=f"{STATE_SYMBOL['wait']} {text}" if key in self._field_warn else text)
        if self._via_own and not self._widgets['via_calls'].instate(['disabled']):
            self._btn_via_repair.grid()
        else:
            self._btn_via_repair.grid_remove()

    def _repair_via(self):
        """ R48 F2: only the own calls the warning names leave Via; a change like typing, saved with Save """
        if not self._via_own:
            return
        var = self._vars['via_calls']
        var.set(pm.via_without(var.get(), self._via_own))
        self._show_warnings()

    def _warnings_by_field(self) -> dict:
        new, _errors = self._collect()
        try:
            own_ports = chk.own_axip_ports(self._popt_cfg)
        except Exception as ex:          # no port config: loopback is named without 'own port'
            logger.debug(f"BBS partner: own AXIP ports not readable: {ex}")
            own_ports = None
        warns = pm.warnings(new, self._call, self._ports, own_calls(self._pms_cfg, self._popt_cfg),
                            self._has_bbs_pw, own_ports)
        ret = {}
        self._via_own = [str(w[2]) for w in warns if w[1] == 'bbs_warn_via_own']
        for warn in warns:
            field = str(warn[0]).partition('.')[2]
            ret.setdefault(WARN_FIELD_OF.get(field, field), []).append(error_line(warn, self._lang))
        return {k: v for k, v in ret.items() if k in WARN_FIELDS}

    def _changed(self) -> bool:
        return bool(self._call) and self.form_now() != self._form0

    def _collect(self) -> tuple:
        return pm.collect(self._pms_cfg, self._call, self.form_now(), ports=self._ports,
                          own_calls=own_calls(self._pms_cfg, self._popt_cfg), has_bbs_pw=self._has_bbs_pw)

    def _commit(self) -> bool:
        """ the editor into the window's config. A changed form with errors: nothing taken, errors shown. """
        if not self._call or not self._changed():
            return True
        new, errors = self._collect()
        if errors:
            self.errors = errors
            self._show_editor_errors()
            return False
        self._replace_cfg(new)
        self._form0 = self.form_now()
        return True

    def _show_editor_errors(self):
        lines = self.error_lines()
        if lines:
            show_state(self._err_label, 'down', ('\n' + STATE_SYMBOL['down'] + ' ').join(lines))
        else:
            self._err_label.configure(text='')

    def _select(self, call: str):
        if call and self._tree.exists(call):
            self._tree.selection_set(call)
            self._tree.focus(call)
            self._tree.see(call)
        self._load(call)

    def _on_tree_select(self, _event=None):
        sel = self._tree.selection()
        call = sel[0] if sel else ''
        if call == self._call:
            return
        if not self._commit():
            self._tree.selection_set(self._call)     # stay: the inputs would be lost
            return
        self.errors = []
        self._load(call)

    def show_field(self, field: str):
        """ the window shows an error of '<CALL>.<field>': choose that partner """
        call = str(field).partition('.')[0]
        if call and call != self._call and self._tree.exists(call):
            self._form0 = self.form_now()           # the error is in the config already, nothing to keep here
            self._select(call)

    # ------------------------------------------------------------------ actions
    def _ask_call(self, title_key: str, initial: str = ''):
        try:
            call = ask_string(self._get(title_key), self._get('bbs_p_ask_call'),
                              initialvalue=initial, parent=self)
        except tk.TclError:
            return None
        return str(call).strip().upper() if call else None

    def _apply_action(self, new: dict, err: str, select: str) -> bool:
        if err:
            show_state(self._err_label, 'down', self._get(err).format(select) if '{}' in self._get(err)
                       else f"{self._get(err)}: {select}")
            return False
        self._replace_cfg(new)
        self._fill_list()
        self._call = ''
        self._select(select if select in pm.partner_calls(self._pms_cfg) else
                     (pm.partner_calls(self._pms_cfg) or [''])[0])
        partners_changed = getattr(self._root_win, 'partners_changed', None)
        if callable(partners_changed):
            partners_changed()
        return True

    def _flush_routing(self):
        """ 3.12: the routing tab (until BS4) writes its inputs into the config before the partner list changes """
        flush = getattr(self._root_win, 'flush_routing', None)
        if callable(flush):
            flush()

    def _run(self, action, select: str):
        """ action() -> (new_cfg, error key). Checked first: a refused action changes nothing (no routing flush);
            else the routing inputs go into the config (3.12) and the action runs on that config. """
        _new, err = action()
        if err:
            return self._apply_action(_new, err, select)
        self._flush_routing()
        new, err = action()
        return self._apply_action(new, err, select)

    def _new(self):
        if not self._commit():
            return
        call = self._ask_call('bbs_p_new')
        if call:
            self._run(lambda: pm.new_partner(self._pms_cfg, call), call)

    def _copy(self, src: str = ''):
        src = src or self._call
        if not src or not self._commit():
            return
        call = self._ask_call('bbs_p_copy')
        if call:
            self._run(lambda: pm.copy_partner(self._pms_cfg, src, call), call)

    def _rename(self, old: str = ''):
        old = old or self._call
        if not old or not self._commit():
            return
        call = self._ask_call('bbs_p_rename', old)
        if call and call != old:
            self._run(lambda: pm.rename_partner(self._pms_cfg, old, call), call)

    def _delete(self):
        call = self._call
        if not call:
            return
        text = self._get('bbs_p_delete_confirm').format(call)
        if (self._states().get(call) or {}).get('state') == 'connected':
            text += '\n\n' + self._get('bbs_p_delete_pending')     # 3.11: takes effect after the forward
        try:
            yes = messagebox.askyesno(self._get('bbs_p_delete').rstrip(' .…'), text, icon='warning',
                                      default='no', parent=self)
        except tk.TclError:
            return
        if not yes:
            return
        self._form0 = self.form_now()                  # its inputs go with it
        self._run(lambda: pm.delete_partner(self._pms_cfg, call), '')

    # ------------------------------------------------------------------ 58c partner suggestions
    def _suggest(self):
        if self._suggest_win is not None:
            self._suggest_win.lift()
            return
        self._suggest_win = BBSSuggestDialog(self, self._link, self._get)

    def suggest_closed(self):
        self._suggest_win = None

    # ------------------------------------------------------------------ PRIO 158 reachability (GUI-300)
    def _reach(self):
        self.open_reach()

    def open_reach(self, call: str = ''):
        """ the dialog of call (default: the partner in the editor); one at a time - another partner closes the
            open one. Returns the dialog, None without a partner """
        call = str(call or self._call or '').upper()
        if not call:
            return None
        win = self._reach_win
        if win is not None and win.winfo_exists() and getattr(win, '_call', '') == call:
            win.lift()
            return win
        if win is not None:
            win.close()
        self._reach_win = BBSReachDialog(self, self._link, self._get, call)
        return self._reach_win

    def reach_closed(self):
        self._reach_win = None

    def reach_may_apply(self) -> bool:
        """ Take over writes the core's config: only while the settings window holds no unsaved input (it saves
            its copy whole) """
        changed = getattr(self._root_win, 'has_changes', None)
        return not (callable(changed) and changed())

    def reach_taken_over(self, call: str, window: dict):
        """ the core took the suggestion over (conn_window, reach_window, reach_probe of call): the window's copy
            and its 'unchanged' state get the same, so a later OK keeps them """
        values = {'conn_window': dict(window), 'reach_window': dict(window), 'reach_probe': True}
        entry = (self._pms_cfg.get('fwd_bbs_cfg') or {}).get(call)
        if not isinstance(entry, dict):
            return
        entry.update(copy.deepcopy(values))
        if call in self._base:
            self._base[call] = copy.deepcopy(entry)
        taken = getattr(self._root_win, 'reach_taken_over', None)
        if callable(taken):
            taken(call, values)

    def accept_suggestion(self, kind: str, call: str) -> bool:
        """ 'direct' only: a new partner in the editor, pre-filled by the model. Saving stays the sysop's click;
            'accepted' is stored only after that (saved), a cancel leaves the suggestion open. """
        if kind != 'direct' or not call or not self._commit():
            return False
        if not self._run(lambda: pm.new_partner(self._pms_cfg, call), call):
            return False
        self._accepted[call] = kind
        return True

    def take_draft(self, draft: dict) -> tuple:
        """ PRIO 87 R7: the route audit's 'pause partner' into the editor (draft_model.pause_form: noConnect on).
            Nothing is saved; the sysop saves with the window or drops it with Cancel. -> (ok, reason key);
            changed False when the partner was paused already """
        call = draft.get('partner', '')
        if not self._tree.exists(call):
            return False, dm.UNKNOWN
        if call != self._call and not self._commit():
            return False, 'bbs_draft_form_errors'       # the shown partner has input errors: they stay
        if call != self._call:
            self.errors = []
            self._select(call)
        form, changed = dm.pause_form(self.form_now())
        self._vars['noConnect'].set(bool(form['noConnect']))
        self._update_states()
        return True, '' if changed else 'bbs_draft_already'

    # ------------------------------------------------------------------ 58e FWDNEG
    def _fwdneg(self):
        if self._fwdneg_win is not None:
            self._fwdneg_win.lift()
            return
        port_text = self._vars['port_id'].get() if 'port_id' in self._vars else ''
        self._fwdneg_win = BBSFwdnegDialog(self, self._link, self._get, self._port_choice, port_text)

    def fwdneg_closed(self):
        self._fwdneg_win = None

    def _netx(self):
        if self._netx_win is not None:
            self._netx_win.lift()
            return
        if not self._call or not self._commit():
            return
        self._netx_win = BBSNetxDialog(self, self._call, self._get)

    def netx_closed(self):
        self._netx_win = None

    def take_fwdneg(self, draft: dict) -> bool:
        """ a negotiated draft into the editor (partner_model.partner_from_draft): new partner or the agreed fields
            of an existing one. Nothing is saved; the draft is dropped only after the window was saved. """
        call = str((draft or {}).get('call') or '').strip().upper()
        if not call or not self._commit():
            return False
        if not self._run(lambda: pm.partner_from_draft(self._pms_cfg, draft), call):
            return False
        self._fwdneg_taken.add(call)
        return True

    def _drop_taken_drafts(self):
        """ after a save: drafts taken as partners are done (bbs.fwdneg_drop; a failure is logged, the partner is
            saved and only the draft stays in the list) """
        done = {c for c in self._fwdneg_taken if c in self._base}
        self._fwdneg_taken = set()
        for call in sorted(done):
            self._link.send('bbs.fwdneg_drop', call=call)
        if self._fwdneg_win is not None:
            self._fwdneg_win.drafts_changed()       # F7: 'taken, not saved yet' ends, the list is read again

    def _mark_accepted(self):
        """ after a save: suggestions taken as partners -> 'accepted' (bbs.suggestion_state in the core's worker; a
            failure is logged, the partner is saved and only the suggestion may come again) """
        done = {c: k for c, k in self._accepted.items() if c in self._base}
        self._accepted = {}             # saved or gone (deleted/renamed before the save): nothing left to mark
        for call, kind in sorted(done.items()):
            self._link.send('bbs.suggestion_state', kind=kind, subject=call, state='accepted')

    # ------------------------------------------------------------------ dialogs (stay dialogs, matrix: F5)
    def _open_schedule(self):
        if not self._call or self.schedule_win or not self._commit():
            return
        entry = (self._pms_cfg.get('fwd_bbs_cfg') or {}).get(self._call) or {}
        self.schedule_config = dict(entry.get('scheduler_cfg') or getNew_schedule_config())
        self._sched_call = self._call
        PoPT_Set_Scheduler(self)

    def scheduler_config_save_task(self):
        """ called by PoPT_Set_Scheduler on OK """
        entry = (self._pms_cfg.get('fwd_bbs_cfg') or {}).get(getattr(self, '_sched_call', ''))
        if isinstance(entry, dict):
            entry['scheduler_cfg'] = dict(self.schedule_config)

    def _open_script(self):
        add_win = getattr(self._root_win, 'add_win', None)
        if hasattr(add_win, 'lift'):
            add_win.lift()
            return
        if self._call and self._commit():
            BBSaddConnScript(self._root_win, self._call)

    # ------------------------------------------------------------------ SettingsTab
    def has_changes(self) -> bool:
        return self._changed() or self._partners_now() != self._base

    def save_config(self) -> bool:
        """ Takes a changed form. Unchanged partners are checked by the window's apply (apply_cfg checks the
            whole config and names the field; show_field brings the partner) """
        if not self._changed():
            self.errors = []
            return self._partners_now() != self._base
        new, self.errors = self._collect()
        if self.errors:
            self._show_editor_errors()
            return False
        changed = self._changed()
        self._replace_cfg(new)
        self._form0 = self.form_now()
        self._err_label.configure(text='')
        return changed or self._partners_now() != self._base

    def saved(self):
        """ 3.14: the selection stays on the same partner """
        self._base = self._partners_now()
        self._form0 = self.form_now()
        self._mark_accepted()
        self._drop_taken_drafts()
        self.refresh_states()

    def error_lines(self) -> list:
        return [error_line(err, self._lang) for err in self.errors]

    def destroy_win(self):
        """ 2.13: no state callback after the window is gone """
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass                    # already gone with the window
            self._after_id = None
        if self._suggest_win is not None:
            self._suggest_win.close()
        if self._fwdneg_win is not None:
            self._fwdneg_win.close()
        if self.schedule_win is not None:
            try:
                self.schedule_win.destroy_win()
            except tk.TclError:
                pass                    # already closed by the user
