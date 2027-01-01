import random
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from cfg.bundled import bundled
from cfg.constant import ENCODINGS, STATION_TYPS, LANG_IND
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from cli.cli_main.login_pw import norm_pw_type, BAYCOM_POSITIONS, USER_PW_MAX
from fnc.str_fnc import conv_time_DE_str, get_strTab, lob_gen
from gui.MapView.tkMapView_override import SafeTkinterMapView
from gui.UserDB.guiNewEntry import GUINewUserEntry
from gui.UserDB.guiUserDB_connHistory import GuiUserDbConnHistory
from gui.UserDB.guiUserDB_peer_params import GuiPeerParams
from gui.UserDB.guiUserDB_prp import GUI_PRP_Options
from gui.UserDB.guiUserDB_rights import GUI_PRP_Rights
from gui.UserDB.userdb_access import NOT_SENT, UserDbAccess
from UserDB.userdb_fields import ANSI_MODES, OWN_CALL_BLOCK
from gui.UserDB import overview_model as ovm
from gui.guiMsgBoxes import AskMsg, InfoMsg, WarningMsg
from gui.gui_classes.guiCL_row_menu import RowMenu, remote_gpio_entry, station_monitor_entry
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI


def udb_heading_font(widget):
    """ R43 N141: the page heading in the theme's heading font, a bit larger (no Courier) """
    import tkinter.font as tkfont
    font = tkfont.Font(root=widget, name='TkHeadingFont', exists=True).copy()    # nametofont(root=) needs 3.10
    font.configure(size=int(font.cget('size') * 1.4) or 13, weight='bold')
    widget._udb_heading_font = font             # keep a reference
    return font



def int_from_var(var, old):
    """ R47 U2: a number field; text that is no number ('12a', empty) keeps the stored value and puts it
        back into the field (before: ValueError on every tree click, the window could not be saved) """
    try:
        return int(str(var.get()).strip())
    except (ValueError, tk.TclError):
        try:
            var.set(old)
        except tk.TclError:
            pass
        return old

def ui_access_local_only(error) -> bool:
    """ GCV-31: the core's refusal of a local only query for this login """
    from gui.guiMain.ui_access import LOCAL_ONLY
    return LOCAL_ONLY in str(error)


MAP_RETRY_MS = 1000         # USERDB-137: first new ask after a failed map_points, doubled up to
MAP_RETRY_MAX_MS = 30000    # this


class UserDB(tk.Toplevel):
    def __init__(self, root, ent_key=''):
        tk.Toplevel.__init__(self, master=root.main_win)
        try:
            self._build(root, ent_key)
        except Exception:
            self._abort_open()
            raise

    def _abort_open(self):
        """ R47 U4: the window failed to build. It registers itself only at the end, so nobody would
            close it: the map threads ran on and the next open built a second window. Stopped here. """
        map_widget = getattr(self, '_map_widget', None)
        if map_widget is not None:
            try:
                map_widget.destroy()
            except Exception as ex:
                logger.error(f"User-DB window: map not stopped after a failed open: {ex!r}")
        self.is_destroyed = True
        try:
            tk.Toplevel.destroy(self)
        except tk.TclError:     # Tk already gone
            pass

    def _build(self, root, ent_key):
        self._root_win          = root
        self._getTabStr         = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._aprs_icon_tab_24  = self._root_win.guiIcon.get_aprs_icon_tab_24()
        win_height = 615
        win_width  = 1060
        self.style = root.style
        self.style_name = root.style_name
        self.title(self._getTabStr('user_db'))
        # self.geometry("{}x{}".format(self.win_width, self.win_height))
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{self._root_win.main_win.winfo_x()}+"
                      f"{self._root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        super().lift()
        # self.attributes("-topmost", True)

        ###############
        # VARS
        # self.user_db = root.ax25_port_handler.user_db
        #
        self._own_lat, self._own_lon = UserDbAccess(root).own_position()
        self._map_ask       = 0     # USERDB-137: number of the newest map_points ask (older answers are dropped)
        self._map_retry     = None  # after id of the next ask after a failed one
        self._map_fails     = 0
        self._markers       = {}  # {call: {'marker': MarkerObj, 'lat': float, 'lon': float}}
        self._paths         = []  # Liste von Path-Objekten für Verbindungslinien
        self._current_path  = None
        # MapView Thread Ctrl.
        self._quit          = False
        self._withdrawn     = False
        self.is_destroyed   = False
        ########################
        # Fern-S2 order 7: the User-DB only through the facade (owner: the main window with its UiClient)
        self._user_db           = UserDbAccess(root)
        self.current_ent        = None
        self.NewUser_ent_win    = None
        self._selected          = []
        self._lifted_key        = None     # R47 U1: entry opened by lift(ent_key), not by the tree
        self._shown_filter      = None     # R47 U3: filter of the rows shown in the tree

        self._filter_var = tk.StringVar(self, value='')
        self._call_label_var = tk.StringVar(self)
        self._name_var = tk.StringVar(self)
        self._typ_var = tk.StringVar(self, value='SYSOP')
        self._sysop_var = tk.StringVar(self, value='SYSOP')
        self._qth_var = tk.StringVar(self)
        self._loc_var = tk.StringVar(self)
        self._zip_var = tk.StringVar(self)
        self._land_var = tk.StringVar(self)
        self._encoding_var = tk.StringVar(self, value='UTF-8')
        self._software_var = tk.StringVar(self)
        self._prmail_var = tk.StringVar(self)
        self._email_var = tk.StringVar(self)
        self._http_var = tk.StringVar(self)
        self._lang_var = tk.StringVar(self)
        self._ansi_var = tk.StringVar(self)     # USERDB-139: the shown text of auto / yes / no
        self._conn_count_var = tk.StringVar(self)
        self._dist_var = tk.StringVar(self)
        self._last_conn_var = tk.StringVar(self)
        self._net_seen_var = tk.StringVar(self)       # PRIO 63: 'seen in the net' (inventory)
        self._last_edit_var = tk.StringVar(self)
        self._max_pac_var = tk.StringVar(self, value='0')
        self._pac_len_var = tk.StringVar(self, value='0')
        self._axip_add_var = tk.StringVar(self, value='')
        self._axip_port_var = tk.StringVar(self, value='0')
        self._fake_attempts_var = tk.StringVar(self, value='5')
        self._fill_char_var = tk.StringVar(self, value='80')
        self._login_cmd_var = tk.StringVar(self, value='SYS')
        self._sys_profile_var = tk.StringVar(self, value='')     # B6: '' (shown as 'automatic') or a profile id
        self._sys_profile_seen_var = tk.StringVar(self, value='')
        self._autoLogin_var = tk.BooleanVar(self, value=False)
        self._autoLogin_var.trace_add('write', lambda *_: self._update_legacy_state())
        self._legacy_popt_var = tk.BooleanVar(self, value=False)     # U-2: old PoPT 2.127.11 prompt
        # BBS login (PLAN_BBS_LOGIN S6): procedure at the remote station, BBS login of this user here
        self._sys_pw_type_var = tk.StringVar(self, value='BAYCOM')
        self._bbs_pw_type_var = tk.StringVar(self, value='OFF')
        self._bbs_pw_hint_var = tk.StringVar(self, value='')
        self._bbs_pw_type_var.trace_add('write', lambda *_: self._update_bbs_pw_hint())
        self._bbs_pw_var = tk.StringVar(self, value='')     # only a NEW password; the stored one is never shown
        self._bbs_pw_state_var = tk.StringVar(self, value='')
        self._bbs_pw_clear = False                           # 'Delete' pressed, applied on save
        self._sys_pw_var = tk.StringVar(self, value='')      # G3: same for the SYS password
        self._sys_pw_state_var = tk.StringVar(self, value='')
        self._sys_pw_clear = False
        self._stations_node_var = tk.StringVar(self)
        self._stations_bbs_var = tk.StringVar(self)
        self._stations_other_var = tk.StringVar(self)
        ###############
        main_f          = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        if self._user_db.save_blocked():
            # L5: the file could not be read at start - nothing here is saved until the next start
            ttk.Label(main_f, text=self._getTabStr('userdb_save_off'), foreground='#c05000',
                      wraplength=900).pack(fill='x', padx=10, pady=(5, 0))

        main_f_upper    = ttk.Frame(main_f)
        main_f_button   = ttk.Frame(main_f)
        main_f_upper.pack( fill='both', expand=True)
        main_f_button.pack(fill='x',    expand=False, pady=10)
        self._btn_bar = main_f_button
        ##########################
        # OK, Save, Cancel - as in the settings window (R43 N141: fixed widths cut 'Speichern'/'Abbrechen')
        main_f_button.pack_configure(padx=10)
        ttk.Button(main_f_button, text=self._getTabStr('OK'), command=self._ok_btn_cmd).pack(side='left')
        ttk.Button(main_f_button, text=self._getTabStr('save'), command=self._save_btn_cmd).pack(side='left', padx=(6, 0))
        ttk.Button(main_f_button, text=self._getTabStr('cancel'), command=self.destroy_win).pack(side='right')
        ################################################
        # Frames
        main_f_left   = ttk.Frame(main_f_upper)
        main_f_right  = ttk.Frame(main_f_upper)
        main_f_left.pack( side='left', fill='y',    expand=False,  padx=5, pady=5)
        main_f_right.pack(side='left', fill='both', expand=True,   padx=5, pady=5)

        right_f_upper = ttk.Frame(main_f_right)
        right_f_lower = ttk.Frame(main_f_right)
        right_f_upper.pack(fill='x',    expand=False, pady=(0, 4))
        # L8: "seen in mail (unconfirmed)", grey, read only; packed only when the entry has a hint
        self._mail_hint_label = ttk.Label(main_f_right, foreground='gray45', anchor='e', justify='right')
        self._mail_hint_anchor = right_f_lower
        right_f_lower.pack(fill='both', expand=True)
        # R43 N141: the call as the page heading (was Courier 14 between the buttons)
        ttk.Label(right_f_upper, textvariable=self._call_label_var, font=udb_heading_font(self)
                  ).pack(side='left', anchor='w')
        ttk.Label(right_f_upper, textvariable=self._software_var).pack(side='right', anchor='e')
        # B22 (P79): the user's own game invitation opt-in in the heading row (no extra height), grey; packed only
        # when it is on, the sysop may reset it
        self._game_frame = ttk.Frame(right_f_upper)
        self._game_label = ttk.Label(self._game_frame, foreground='gray45')
        self._game_label.pack(side='left')
        # a link, not a button: a button is taller than the heading row in some themes (fit B22)
        self._link_font = tkfont.Font(self, font='TkDefaultFont', underline=True)   # kept: freed with the window
        reset = ttk.Label(self._game_frame, text=self._getTabStr('udb_game_reset'), foreground='royal blue',
                          cursor='hand2', font=self._link_font, takefocus=1)
        reset.pack(side='left', padx=(6, 0))
        for seq in ('<Button-1>', '<Return>', '<space>'):
            reset.bind(seq, lambda _e: self._game_invite_reset())
        self._game_reset_link = reset
        ###############################################
        # left: filter above the list (as in the overview), New / Delete below it (they act on the list)
        filter_f = ttk.Frame(main_f_left)
        tree_f   = ttk.Frame(main_f_left)
        list_btn_f = ttk.Frame(main_f_left)
        filter_f.pack(fill='x', pady=(0, 4))
        tree_f.pack(fill='both', expand=True)
        list_btn_f.pack(fill='x', pady=(4, 0))
        ttk.Label(filter_f, text='Filter').pack(side='left')
        filter_ent = ttk.Entry(filter_f, textvariable=self._filter_var, width=9)    # a call with SSID (GUI-121)
        filter_ent.pack(side='left', fill='x', expand=True, padx=(4, 0))
        filter_ent.bind('<KeyRelease>', self._update_tree)

        self._tree = ttk.Treeview(tree_f, columns=('call',), show='tree')
        self._tree.pack(side='left', anchor='w', fill='both', expand=True)
        scrollbar = ttk.Scrollbar(tree_f, orient='vertical', command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='left', anchor='w', fill='y', expand=False)
        self._tree.bind('<<TreeviewSelect>>', self._select_entry)
        self._tree.column("#0", width=0, minwidth=0, stretch=tk.NO)      # the filter row may widen the column
        self._tree.column("call", anchor='w', stretch=tk.YES, width=110)
        self._update_tree()
        # a plain ttk button: the red tk button was the only one of its kind; deleting still asks first (N5)
        ttk.Button(list_btn_f, text=self._getTabStr('new'), command=self._new_btn_cmd).pack(side='left')
        ttk.Button(list_btn_f, text=self._getTabStr('delete'), command=self._del_btn_cmd).pack(side='right')

        ##################################################################
        # tabs
        # N141 (user 23.12.): the tabs stay on top (no page column)
        tabControl = ttk.Notebook(right_f_lower)
        tabControl.pack(fill='both', expand=True)
        tab1 = ttk.Frame(tabControl)
        tab2 = ttk.Frame(tabControl)
        tab3 = ttk.Frame(tabControl)
        tab4 = ttk.Frame(tabControl)
        tab5 = ttk.Frame(tabControl)
        tab6 = ttk.Frame(tabControl)
        tab7 = ttk.Frame(tabControl)

        tabControl.add(tab1, text=self._getTabStr('main_page'))
        tabControl.add(tab2, text=self._getTabStr('settings'))
        tabControl.add(tab3, text=self._getTabStr('passwords'))
        tabControl.add(tab4, text=self._getTabStr('stations'))
        tabControl.add(tab5, text=self._getTabStr('remote_rights'))
        tabControl.add(tab7, text=self._getTabStr('prp_options'))
        tabControl.add(tab6, text=self._getTabStr('connection_history'))

        self._tab_ctl, self._rights_page = tabControl, tab5      # R72: show_rights() (Settings > GPIO, "Rights ...")

        # ====== Rights Level Editor Tab 5
        self._rights_tab = GUI_PRP_Rights(tab5, self)
        self._rights_tab.pack(fill="both", expand=True)
        # self.tree.bind('<<TreeviewSelect>>', self.entry_selected)

        # ====== PRP Options Tab 7
        self._prp_tab = GUI_PRP_Options(tab7, self)
        self._prp_tab.pack(fill="both", expand=True)

        # ====== Connection History Tab 6
        self._conn_history_tab = GuiUserDbConnHistory(tab6, self)
        self._conn_history_tab.pack(fill="both", expand=True)
        #################################################
        # Main page (R43 N141): a grid instead of place() with fixed x/y - the last row ('Net') was cut
        tr = self._getTabStr
        tab1.columnconfigure(1, weight=1)
        tab1.columnconfigure(3, weight=1)

        def field(row, col, text, widget, span=1):
            ttk.Label(tab1, text=text).grid(row=row, column=col, sticky='w', padx=(8, 4), pady=2)
            widget.grid(row=row, column=col + 1, columnspan=span, sticky='w', pady=2)
            return widget

        field(0, 0, 'Name', ttk.Entry(tab1, textvariable=self._name_var, width=22))
        typ_ent = field(0, 2, 'Typ', ttk.OptionMenu(tab1, self._typ_var, *([self._typ_var.get()] + STATION_TYPS)))
        typ_ent.configure(width=8)
        field(1, 0, 'QTH', ttk.Entry(tab1, textvariable=self._qth_var, width=22))
        # R79 audit 122 A4: the sysop calls come async (_ask_sysops); until then the menu has the known ones
        self._sysop_calls = []
        self._sysop_ask = 0
        self._sysop_ent = field(1, 2, 'Sysop', ttk.OptionMenu(tab1, self._sysop_var, self._sysop_var.get(), ''))
        self._sysop_ent.configure(width=8)
        field(2, 0, 'LOC', ttk.Entry(tab1, textvariable=self._loc_var, width=8))
        field(2, 2, 'LAND', ttk.Entry(tab1, textvariable=self._land_var, width=8))
        field(3, 0, 'ZIP', ttk.Entry(tab1, textvariable=self._zip_var, width=10))
        field(3, 2, tr('txt_decoding'),
              ttk.OptionMenu(tab1, self._encoding_var, *([self._encoding_var.get()] + list(ENCODINGS))))
        field(4, 0, 'PR-MAIL', ttk.Entry(tab1, textvariable=self._prmail_var, width=40), span=3)
        field(5, 0, 'E-MAIL', ttk.Entry(tab1, textvariable=self._email_var, width=40), span=3)
        field(6, 0, 'WEB', ttk.Entry(tab1, textvariable=self._http_var, width=40), span=3)
        ttk.Label(tab1, text='Infos').grid(row=7, column=0, sticky='nw', padx=(8, 4), pady=2)
        self._info_ent = tk.Text(tab1, width=50, height=6, relief="flat", highlightthickness=0)
        self._info_ent.grid(row=7, column=1, columnspan=3, sticky='nsew', pady=2)
        tab1.rowconfigure(7, weight=1)
        ##############################
        # MiniMap: right of the fields, as high as they are
        map_frame = ttk.Frame(tab1, height=200, width=200)
        map_frame.grid(row=0, column=4, rowspan=7, sticky='ne', padx=8, pady=2)
        map_frame.grid_propagate(False)
        map_frame.pack_propagate(False)
        self._map_widget = SafeTkinterMapView(root_win=self, master=map_frame, corner_radius=0)
        self._map_widget.pack(fill="both", expand=True)
        self._map_widget.set_position(self._own_lat, self._own_lon)
        self._map_widget.set_zoom(2)
        ##################################
        # bottom: CLI language and the read-only numbers in one framed block (as the info blocks elsewhere)
        lang_opt = list(LANG_IND.keys())
        self._lang_var.set('')
        info = ttk.LabelFrame(tab1, text=tr('udb_info'), padding=(6, 2))
        info.grid(row=8, column=0, columnspan=5, sticky='ew', padx=8, pady=(6, 4))
        ttk.Label(info, text=tr('language')).grid(row=0, column=0, sticky='w')
        ttk.OptionMenu(info, self._lang_var, *([self._lang_var.get()] + lang_opt)).grid(
            row=0, column=1, sticky='w', padx=(4, 24))
        # USERDB-139: does the station show ANSI? below the language, over the two rows the counts of column 2 open
        # anyway (one row: alt +8 px - a menu is higher than a label)
        # (beside the language: clam fr 1280x720 +10 % 48 px too wide, KOORDINATION>USERDB-146; own row: alt +8 px)
        self._ansi_texts = {mode: tr('udb_ansi_' + mode) for mode in ANSI_MODES}
        self._ansi_var.set(self._ansi_texts['auto'])
        self._ansi_row = (ttk.Label(info, text='ANSI'),
                          ttk.OptionMenu(info, self._ansi_var, self._ansi_var.get(), *self._ansi_texts.values()))
        self._ansi_row[0].grid(row=1, column=0, rowspan=2, sticky='w')
        self._ansi_row[1].grid(row=1, column=1, rowspan=2, sticky='w', padx=(4, 24))
        for col, rows in ((2, (('udb_conn_count', self._conn_count_var), ('distance', self._dist_var),
                               ('udb_net_seen', self._net_seen_var))),
                          (4, (('udb_last_conn', self._last_conn_var), ('udb_last_edit', self._last_edit_var)))):
            for row, (key, var) in enumerate(rows):
                ttk.Label(info, text=tr(key)).grid(row=row, column=col, sticky='w')
                ttk.Label(info, textvariable=var).grid(row=row, column=col + 1, sticky='w', padx=(6, 24))

        #######################
        # TAB2 settings - a grid like the main page (N141, user 23.12.: the other pages too; was place() with x/y)
        pad = dict(padx=(8, 4), pady=2)
        tab2.columnconfigure(4, weight=1)
        tab2.rowconfigure(1, weight=1)
        ttk.Label(tab2, text='C-Text').grid(row=0, column=0, columnspan=4, sticky='w', **pad)
        self._ctext_ent = tk.Text(tab2, width=80, height=12, relief="flat", highlightthickness=0)
        self._ctext_ent.grid(row=1, column=0, columnspan=5, sticky='nsew', padx=8, pady=2)
        ttk.Label(tab2, text='Max-Pac').grid(row=2, column=0, sticky='w', **pad)
        ttk.OptionMenu(tab2, self._max_pac_var, *([self._max_pac_var.get()] + list(range(8)))
                       ).grid(row=2, column=1, sticky='w', pady=2)
        ttk.Label(tab2, text='Pac-Len').grid(row=2, column=2, sticky='w', padx=(24, 4), pady=2)
        ttk.Spinbox(tab2, textvariable=self._pac_len_var, from_=0, to=256, increment=10, width=4
                    ).grid(row=2, column=3, sticky='w', pady=2)
        ttk.Label(tab2, text='AXIP-Address').grid(row=3, column=0, sticky='w', **pad)
        ttk.Entry(tab2, textvariable=self._axip_add_var, width=40).grid(row=3, column=1, columnspan=4, sticky='w',
                                                                        pady=2)
        ttk.Label(tab2, text='AXIP-Port').grid(row=4, column=0, sticky='w', **pad)
        ttk.Entry(tab2, textvariable=self._axip_port_var, width=6).grid(row=4, column=1, sticky='w', pady=(2, 6))

        #######################
        # TAB3 passwords - two framed blocks: login at the remote station (SYS) and the BBS login here
        tr = self._getTabStr
        sys_f = ttk.LabelFrame(tab3, text=tr('syspassword').rstrip(': '), padding=(6, 2))
        sys_f.pack(fill='x', padx=8, pady=(6, 4))
        # G3 (CLI>USERDB-6): only a NEW SYS password, masked, one line; the stored one is never shown
        ttk.Entry(sys_f, textvariable=self._sys_pw_var, show='*', width=60).grid(row=0, column=0, columnspan=6,
                                                                                 sticky='w', pady=2)
        ttk.Button(sys_f, text=tr('userdb_pw_clear'), command=self._clear_sys_pw).grid(row=1, column=0, sticky='w',
                                                                                       pady=2)
        ttk.Label(sys_f, textvariable=self._sys_pw_state_var).grid(row=1, column=1, columnspan=5, sticky='w',
                                                                   padx=(8, 0))
        # fake attempts incl. the real one, fill chars
        ttk.Label(sys_f, text=tr('trys')).grid(row=2, column=0, sticky='w', pady=2)
        ttk.Spinbox(sys_f, textvariable=self._fake_attempts_var, from_=1, to=10, increment=1, width=3
                    ).grid(row=2, column=1, sticky='w', padx=(4, 24))
        ttk.Label(sys_f, text=tr('fillchars')).grid(row=2, column=2, sticky='w')
        ttk.Spinbox(sys_f, textvariable=self._fill_char_var, from_=0, to=120, increment=10, width=4
                    ).grid(row=2, column=3, sticky='w', padx=(4, 0))
        ttk.Label(sys_f, text=tr('login_cmd')).grid(row=3, column=0, sticky='w', pady=2)
        ttk.Entry(sys_f, textvariable=self._login_cmd_var, width=14).grid(row=3, column=1, sticky='w',
                                                                          padx=(4, 24))
        # B6: system profile of the remote software (login forms); 'automatic' = detection, else the sysop's choice
        ttk.Label(sys_f, text=tr('userdb_sys_profile')).grid(row=3, column=2, sticky='w')
        self._sys_profile_cb = ttk.Combobox(sys_f, textvariable=self._sys_profile_var, state='readonly', width=14,
                                            values=self._sys_profile_choices(''))
        self._sys_profile_cb.grid(row=3, column=3, sticky='w', padx=(4, 0))
        self._sys_profile_cb.bind('<Map>', self._ask_sys_profiles, add='+')
        ttk.Label(sys_f, textvariable=self._sys_profile_seen_var).grid(row=3, column=4, sticky='w', padx=(6, 0))
        ttk.Checkbutton(sys_f, text='Auto Login', variable=self._autoLogin_var).grid(row=4, column=0, columnspan=2,
                                                                                     sticky='w', pady=2)
        # procedure of the login at the remote station (BAYCOM or MD5)
        ttk.Label(sys_f, text=tr('userdb_sys_pw_type')).grid(row=4, column=2, sticky='w')
        ttk.Combobox(sys_f, textvariable=self._sys_pw_type_var, values=['BAYCOM', 'MD5'], state='readonly', width=8
                     ).grid(row=4, column=3, sticky='w', padx=(4, 0))
        # U-2: answer the old PoPT 2.127.11 prompt (no call in it); only with auto login (CLI checks the rest)
        self._legacy_popt_cb = ttk.Checkbutton(sys_f, variable=self._legacy_popt_var,
                                               text=tr('userdb_sys_pw_legacy_popt'))
        self._legacy_popt_cb.grid(row=5, column=0, columnspan=6, sticky='w', padx=(20, 0), pady=(0, 2))
        self._update_legacy_state()
        # BBS login of this user at our BOX (password masked, never shown in clear)
        bbs_f = ttk.LabelFrame(tab3, text='BBS', padding=(6, 2))
        bbs_f.pack(fill='x', padx=8, pady=(0, 4))
        ttk.Label(bbs_f, text=tr('userdb_bbs_pw_type')).grid(row=0, column=0, sticky='w', pady=2)
        ttk.Combobox(bbs_f, textvariable=self._bbs_pw_type_var, values=['OFF', 'BAYCOM', 'MD5'], state='readonly',
                     width=8).grid(row=0, column=1, sticky='w', padx=(4, 24))
        ttk.Label(bbs_f, text=tr('userdb_bbs_pw')).grid(row=0, column=2, sticky='w')
        ttk.Entry(bbs_f, textvariable=self._bbs_pw_var, show='*', width=30).grid(row=0, column=3, sticky='w',
                                                                                 padx=(4, 0))
        # G2 (BBS-28/USERDB>BBS-7): stored password only as 'set / not set', plus 'Delete'
        ttk.Button(bbs_f, text=tr('userdb_pw_clear'), command=self._clear_bbs_pw).grid(row=1, column=2, sticky='w',
                                                                                       pady=2)
        ttk.Label(bbs_f, textvariable=self._bbs_pw_state_var).grid(row=1, column=3, sticky='w', padx=(4, 0))
        # P19 SOLL-1: BAYCOM only stops guessing, not listening on the air (shown while BAYCOM is selected)
        ttk.Label(bbs_f, textvariable=self._bbs_pw_hint_var, wraplength=640).grid(row=2, column=0, columnspan=4,
                                                                                 sticky='w', pady=(2, 4))

        #######################
        # TAB4 stations: nodes, BBS, other - one row each
        for row, var in enumerate((self._stations_node_var, self._stations_bbs_var, self._stations_other_var)):
            ttk.Label(tab4, textvariable=var).grid(row=row, column=0, sticky='w', padx=12, pady=(12 if not row else 4,
                                                                                               4))
        # U7-6: learned link parameters of the peer, read only (gui/UserDB/guiUserDB_peer_params.py)
        tab4.columnconfigure(0, weight=1)
        self._peer_params_frame = GuiPeerParams(tab4, self._read_peer_params,
                                                POPT_CFG.get_guiCFG_language(), self._peer_params_learning_on,
                                                ask_live=self._read_rx_live, ask_own=self._read_rx_own_fec,
                                                open_setting=self._open_port_setting,       # P99 c
                                                ask_days=self._read_rx_days)                # P162 S4
        self._peer_params_frame.grid(row=3, column=0, sticky='we', padx=12, pady=(10, 4))
        ################################
        #
        self._init_RClick_menu()
        if not ent_key:
            self._select_entry_fm_ch_id()
        else:
            self._select_entry_fm_key(ent_key)
        self._rights_tab.on_entry_selected()
        self._prp_tab.on_entry_selected()
        self._update_map()
        self._conn_history_tab.update_conn_his()
        if self._role_locked():
            # GCV-31: remote operator / viewer - the note of GCV-20's line instead of an empty window without a word
            from gui.guiMain.unread_note import role_refused
            if role_refused(self, self._getTabStr('user_db')):
                # the note line costs its height: the button row gives it back (pady 10 -> 2/4) - the window fits
                # 1280x720 in classic at +10 % as before (fit test GCV-31)
                self._btn_bar.pack_configure(pady=(2, 4))
        root.toplevel_manager.userdb_win = self

    ######################################################
    @property
    def gui_popt_root(self):
        return self._root_win

    @property
    def user_db(self):
        """ the User-DB through the facade (gui/UserDB/userdb_access.UserDbAccess) for the tabs """
        return self._user_db

    ######################################################
    def _init_RClick_menu(self):
        """ PRIO 67 stage 2 (N5): the menu only shows/copies - deleting is the button with its question """
        if self._tree:
            self._row_menu = RowMenu(self._tree, (station_monitor_entry(self._root_win, 'call'),
                                                  remote_gpio_entry(self._root_win, 'call')), self._getTabStr)

    ######################################################
    # MAP
    def _get_station_icon(self, call: str, symbol=None, stat_typ=None):
        """ marker icon: the APRS symbol of the node table, else by station type (userdb.location / map_points) """
        if symbol is None or stat_typ is None:
            _lat, _lon, _loc, stat_typ, symbol = self._user_db.location(call)
        symbol = tuple(symbol) if isinstance(symbol, list) else (symbol or ('', ''))
        default_icon = self._aprs_icon_tab_24.get(('\\', 'X'), None)
        icon_map = {
            'BBS':   self._aprs_icon_tab_24.get('/B', default_icon),
            'NODE':  self._aprs_icon_tab_24.get('/r', default_icon),
            'SYSOP': self._aprs_icon_tab_24.get('/y', default_icon)
        }
        aprs_icon = self._aprs_icon_tab_24.get(symbol, default_icon)
        if aprs_icon:
            return aprs_icon
        if stat_typ:
            return icon_map.get(stat_typ, default_icon)
        return default_icon

    def _update_map(self):
        """Aktualisiert die Karte mit Stationen und deren Routen als Verbindungslinien."""
        self._clear_map()  # Vorherige Marker und Pfade löschen
        # Pi measurement (10 000 entries): every move of the map redraws every marker, a selection took 4.4 s.
        # At most the cap of the overview (same setting), the stations connected last first; the selected
        # station gets its marker in _draw_connection anyway. The core picks them (userdb.map_points).
        # USERDB-137: asked without waiting in the Tk thread (QueryTimeout under load left the map empty without a
        # word, and Tk stood still up to JOB_WAIT_S); the markers when the answer is there, a failed ask is asked
        # again (backing off) while the window is open; only the newest ask draws.
        self._map_fails = 0
        self._ask_map_points()

    def _ask_map_points(self):
        self._map_retry_cancel()
        if self._quit or self._role_locked():
            return                      # GCV-31: refused for the role - not asked again and again
        limit = ovm.norm_map_max(POPT_CFG.get_guiPARM_main_param_by_key(ovm.MAP_MAX_KEY))
        self._map_ask += 1
        ask = self._map_ask

        def done(points, _total):
            if ask == self._map_ask and not self._quit:
                self._map_fails = 0
                self._draw_map_points(points)

        def failed(error):
            if ask != self._map_ask or self._quit:
                return
            self._map_fails += 1
            if 'needs role' in str(error) or ui_access_local_only(error):
                logger.info(f"User-DB window: map points refused ({error}) - not asked again")
                return                  # GCV-31: a refusal that stays is no reason to ask every 30 s
            delay = min(MAP_RETRY_MAX_MS, MAP_RETRY_MS * 2 ** min(self._map_fails - 1, 5))
            logger.info(f"User-DB window: map points not loaded ({error}), again in {delay} ms")
            try:
                self._map_retry = self.after(delay, self._ask_map_points)
            except tk.TclError:
                self._map_retry = None      # window already gone
        if not self._user_db.map_points_async(limit, done, failed):
            self._draw_map_points(self._user_db.map_points(limit)[0])     # no client that asks so (old way)

    def _map_retry_cancel(self):
        if self._map_retry is not None:
            try:
                self.after_cancel(self._map_retry)
            except tk.TclError:
                pass                        # window already gone: nothing to cancel
            self._map_retry = None

    def _draw_map_points(self, points):
        """ adds the markers of points; the ones already there (the selected station of _draw_connection) stay """
        for call, lat, lon, stat_typ, symbol in points:
            if call in self._markers:
                continue

            offset_range = 0.0002  # Ca. 10-11 Meter, anpassen nach Bedarf
            lat += random.uniform(-offset_range, offset_range)
            lon += random.uniform(-offset_range, offset_range)
            icon = self._get_station_icon(call, symbol, stat_typ)
            # Marker für die Station setzen
            marker = self._map_widget.set_marker(lat, lon, text=call, icon=icon)
            self._markers[call] = {'marker': marker, 'lat': lat, 'lon': lon}

    def _clear_map(self):
        """Löscht alle Marker und Pfade von der Karte."""
        for call, data in list(self._markers.items()):
            data['marker'].delete()
            del self._markers[call]
        for path in self._paths:
            path.delete()
        self._paths.clear()

    def _draw_connection(self):
        # By Grok-AK
        tree = self._tree
        selected = tree.selection()
        #self._select_entry(event)
        if not selected:
            return

        item = tree.item(selected[0])
        values = item['values']
        if not values:
            return

        # Alten Pfad löschen, falls vorhanden. The map moves once per selection (fit_bounding_box below, or back
        # to the own place when the station has no position): each move redraws every marker (Pi: 4.4 s).
        had_path = bool(self._current_path)
        if self._current_path:
            self._current_path.delete()
            self._current_path = None

        # Bestimme Indizes je nach Treeview
        call_index = 0  # mh_call
        call = values[call_index].strip()
        if not call:
            return

        target_lat, target_lon, _target_loc, target_typ, target_symbol = self._user_db.location(call)
        if not target_lat or not target_lon:
            if had_path:                        # position unknown: the view of the last station goes
                self._map_widget.set_position(self._own_lat, self._own_lon)
                self._map_widget.set_zoom(2)
            return  # Position unbekannt

        # Linie zeichnen
        path_coords = [(self._own_lat, self._own_lon), (target_lat, target_lon)]
        self._current_path = self._map_widget.set_path(path_coords, color="blue", width=2)

        # Marker für eigene Position sicherstellen
        if 'Own' not in self._markers:
            # own_icon = self._get_station_icon('')  # Default Icon, da kein Call
            own_marker = self._map_widget.set_marker(self._own_lat, self._own_lon, text="My Station", )
            self._markers['Own'] = {'marker': own_marker, 'lat': self._own_lat, 'lon': self._own_lon}

        # Marker für Zielstation sicherstellen
        if call not in self._markers:
            target_icon = self._get_station_icon(call, target_symbol, target_typ)
            target_marker = self._map_widget.set_marker(target_lat, target_lon, text=call, icon=target_icon)
            self._markers[call] = {'marker': target_marker, 'lat': target_lat, 'lon': target_lon}

        # Karte anpassen: Bounding Box mit Padding
        min_lat = min(self._own_lat, target_lat)
        max_lat = max(self._own_lat, target_lat)
        min_lon = min(self._own_lon, target_lon)
        max_lon = max(self._own_lon, target_lon)

        delta_lat = max_lat - min_lat
        delta_lon = max_lon - min_lon
        padding = 0.1 * max(delta_lat, delta_lon, 0.01)  # Mindestpadding für nahe Punkte

        north_lat = max_lat + padding
        south_lat = min_lat - padding
        west_lon = min_lon - padding
        east_lon = max_lon + padding

        self._map_widget.fit_bounding_box((north_lat, west_lon), (south_lat, east_lon))
    ##########################

    def _select_entry(self, event=None):
        if not self._tree.selection() and self.current_ent is not None \
                and self.current_ent.call_str == self._lifted_key:
            # R47 U1: lift() cleared the tree selection for an entry the tree does not show; keep the form
            self._selected = []
            return
        self._lifted_key = None
        self._save_vars()
        self._selected = []
        self._draw_connection()
        for selected_item in self._tree.selection():
            item = self._tree.item(selected_item)
            self._selected.append(item['values'][0])
        if self._selected:
            self.current_ent = self._user_db.get_entry(self._selected[-1])
            self._set_var_to_ent()
            self._rights_tab.on_entry_selected()
            self._prp_tab.on_entry_selected()
            self._conn_history_tab.update_conn_his()
            return
        self._clean_ent()

    def _select_entry_fm_ch_id(self):
        """ the entry of the station on the current channel (the link made it: userdb.entry of its call) """
        from gui.guiMain.ui_access import channel_snap
        # A15 (N165, R83): the snapshot 'channels' has to_call - no waiting query 'channel' in the Tk thread
        row = channel_snap(self._root_win, int(getattr(self._root_win, 'channel_index', 0) or 0))
        if row:
            self._select_entry_fm_key(row.get('to_call', ''))

    def _role_locked(self) -> bool:
        """ GCV-31: the remote login may not read userdb.* (userdb_access.role_locked); a facade without the
        question (local, an older one) is not locked """
        ask = getattr(self._user_db, 'role_locked', None)
        return bool(ask()) if callable(ask) else False

    def _select_entry_fm_key(self, key: str):
        asked = str(key or '').strip().upper()
        keys = set(self._user_db.keys())
        if key not in keys and '-' in str(key):   # RM1: call with SSID, entry without
            key = str(key).split('-')[0]
        ent = self._user_db.get_entry(key) if key in keys else None
        if ent is not None:
            self.current_ent = ent
            self._set_var_to_ent()
        elif asked:
            # P149 (user): a call without entry - an empty form and a hint, never the entry shown before
            self._clean_ent()
            self._show_unknown_call(asked)

    def _show_unknown_call(self, call: str):
        """ P149: the heading row says the call has no entry - in the place of the software (empty without entry), no
            extra row (the window is at its height at 1280x720); the next entry shown writes its software there """
        lang = POPT_CFG.get_guiCFG_language()
        self._software_var.set(get_strTab('userdb_unknown_call', lang).format(call))

    def _update_tree(self, event=None):
        tree_filter = self._filter_var.get().upper()
        if event is not None and tree_filter == self._shown_filter:
            return                      # R47 U3: arrows, Shift, Tab in the filter field change nothing
        self._shown_filter = tree_filter
        keep = set(self._tree_keys())
        for i in self._tree.get_children():
            self._tree.delete(i)
        ent = sorted(self._user_db.keys())
        again = []
        for ret_ent in ent:
            if tree_filter in ret_ent:
                iid = self._tree.insert('', 'end', values=ret_ent)
                if ret_ent in keep:
                    again.append(iid)
        if again:                       # R47 U3: the selection stays where its rows are still shown
            self._tree.selection_set(again)
            self._tree.see(again[-1])

    def _on_select_sysop(self, event=None):
        lang = POPT_CFG.get_guiCFG_language()
        if self.current_ent is not None:
            msg = AskMsg(titel=get_strTab('userdb_add_sysop_ent1', lang),
                         message=get_strTab('userdb_add_sysop_ent2', lang),
                         parent_win=self)
            if msg:
                sysop_key = self._sysop_var.get()
                if sysop_key in self._user_db.keys():
                    # the fields set so far first, then the empty ones from the sysop's entry; shown when done
                    call = self.current_ent.call_str
                    self._user_db.flush(self.current_ent)
                    self._user_db.call('copy_from_sysop', lambda ok, _err: ok and self._reload_entry(call),
                                       call=call, sysop=sysop_key)

    def _reload_entry(self, call: str):
        """ the entry shown again from the core (after a command changed it), if it is still the one shown """
        if getattr(self.current_ent, 'call_str', None) != call or self._quit:
            return
        ent = self._user_db.get_entry(call)
        if ent is not None:
            self.current_ent = ent
            self._set_var_to_ent()

    def _show_mail_hint(self, hint, heard=''):
        """ L8: the grey hint line under the heading, gone (no height) without a hint; PRIO 122 S4: with field G
            (YYMMDD a sync partner last heard the station) as a second line """
        from gui.UserDB.mail_hint_text import mail_hint_text, heard_text
        lang = POPT_CFG.get_guiCFG_language()
        text = '\n'.join(t for t in (mail_hint_text(hint, lambda key: get_strTab(key, lang)),
                                      heard_text(heard, lambda key: get_strTab(key, lang))) if t)
        self._mail_hint_label.configure(text=text)
        if text:
            self._mail_hint_label.pack(fill='x', pady=(0, 4), before=self._mail_hint_anchor)
        else:
            self._mail_hint_label.pack_forget()

    def _show_game_invite(self, level):
        """ B22: 'online' / 'pn' as a grey line with the reset button; nothing (no height) for 'off' """
        if level in ('online', 'pn'):
            self._game_label.configure(text=self._getTabStr('udb_game_invite').format(
                self._getTabStr('udb_game_lvl_' + level)))
            self._game_frame.pack(side='left', padx=(12, 0))
        else:
            self._game_frame.pack_forget()

    def _game_invite_reset(self):
        """ B22: game invitations of the shown station off (userdb.game_invite_off, admin, audited) """
        if self.current_ent is None:
            return
        call = str(self.current_ent.call_str)
        if not AskMsg(titel=self._getTabStr('udb_game_reset'),
                      message=self._getTabStr('udb_game_reset_q').format(call), parent_win=self):
            return

        def done(ok, error=''):
            if self._quit:
                return
            if not ok:
                WarningMsg(self._getTabStr('user_db'), self._getTabStr('udb_game_reset_failed').format(error or '?'))
            self._reload_entry(call)
        if not self._user_db.call('game_invite_off', done, call=call):
            done(False, 'not sent')

    def _set_var_to_ent(self):
        if self.current_ent is not None:
            self._call_label_var.set(self.current_ent.call_str)
            self._name_var.set(self.current_ent.Name)
            self._qth_var.set(self.current_ent.QTH)
            self._loc_var.set(self.current_ent.LOC)
            if self.current_ent.Distance < 0:
                self._dist_var.set("---- km")
            else:
                self._dist_var.set(f"{round(self.current_ent.Distance, 1)} km")
            self._prmail_var.set(self.current_ent.PRmail)
            self._email_var.set(self.current_ent.Email)
            self._http_var.set(self.current_ent.HTTP)
            self._encoding_var.set(self.current_ent.Encoding)
            ansi = getattr(self.current_ent, 'ansi', 'auto')
            self._ansi_var.set(self._ansi_texts.get(ansi, self._ansi_texts['auto']))
            self._software_var.set(self.current_ent.Software)
            self._show_mail_hint(getattr(self.current_ent, 'mail_hint', None),
                                 getattr(self.current_ent, 'heard_reported', ''))
            self._show_game_invite(getattr(self.current_ent, 'game_invite', 'off'))
            self._zip_var.set(self.current_ent.ZIP)
            self._land_var.set(self.current_ent.Land)
            self._typ_var.set(self.current_ent.TYP)

            self._pac_len_var.set(str(self.current_ent.pac_len))
            self._max_pac_var.set(str(self.current_ent.max_pac))
            """self.last_edit_var.set(
                f"{self.db_ent.last_edit.date()} - "
                f"{self.db_ent.last_edit.time().hour}:"
                f"{self.db_ent.last_edit.time().minute}"
            )"""
            self._last_edit_var.set(self.current_ent.last_edit)
            if type(self.current_ent.last_conn) == str:
                self._last_conn_var.set(self.current_ent.last_conn)
            else:
                last = self.current_ent.last_conn
                self._last_conn_var.set('---' if last is None else date_fmt.de_str(last))
            self._conn_count_var.set(str(self.current_ent.Connects))
            self._show_net_seen(self.current_ent.call_str)


            # ==================
            lang_keys = list(LANG_IND.keys())
            current_lang = int(self.current_ent.Language)
            if current_lang == -1:
                current_lang = POPT_CFG.get_guiCFG_language()
            self._lang_var.set(lang_keys[current_lang])
            # ==================
            self._info_ent.delete(0.0, tk.END)
            self._info_ent.insert(tk.INSERT, self.current_ent.Info)

            self._ctext_ent.delete(0.0, tk.END)
            self._ctext_ent.insert(tk.INSERT, self.current_ent.CText)

            # self.sys_password_ent.delete(0.0, tk.END)
            self._legacy_popt_var.set(getattr(self.current_ent, 'sys_pw_legacy_popt', False) is True)
            if hasattr(self.current_ent, 'sys_pw_autologin'):
                self._autoLogin_var.set(bool(self.current_ent.sys_pw_autologin))
            else:
                self._autoLogin_var.set(False)
            self._sys_pw_var.set('')
            self._sys_pw_clear = False
            self._update_sys_pw_state()
            self._fake_attempts_var.set(str(self.current_ent.sys_pw_parm[0]))
            self._fill_char_var.set(str(self.current_ent.sys_pw_parm[1]))
            if len(self.current_ent.sys_pw_parm) == 2:
                self.current_ent.sys_pw_parm.append('SYS')
            self._login_cmd_var.set(str(self.current_ent.sys_pw_parm[2]))
            self._sys_pw_type_var.set(norm_pw_type(getattr(self.current_ent, 'sys_pw_type', ''), 'BAYCOM'))
            self._show_sys_profile()
            self._bbs_pw_type_var.set(norm_pw_type(getattr(self.current_ent, 'bbs_pw_type', '')))
            self._bbs_pw_var.set('')
            self._bbs_pw_clear = False
            self._update_bbs_pw_state()
            axip = self.current_ent.AXIP
            if not axip:
                axip = '', 0
            self._axip_add_var.set(axip[0])
            self._axip_port_var.set(axip[1])
            self._update_sysop_opt()
            self._update_stations()

    def _sysop_opt_remove(self):
        self._sysop_var.set('')  # remove default selection only, not the full list
        self._sysop_ent['menu'].delete(0, 'end')  # remove full list

    def _update_sysop_opt(self):
        self._sysop_opt_remove()  # remove all options

        if self.current_ent.TYP == 'SYSOP':
            self._sysop_var.set('')
            self._sysop_ent.configure(state='disabled')

        else:
            self._sysop_ent.configure(state='normal')
            self._sysop_var.set(self.current_ent.Sysop_Call)
            # print(f"Sysop_ca: {self._db_ent.Sysop_Call}")
            self._sysop_ent.setvar(self.current_ent.Sysop_Call)

            self._fill_sysop_menu()
            self._ask_sysops()

    def _fill_sysop_menu(self):
        try:
            menu = self._sysop_ent['menu']
            menu.delete(0, 'end')
            if self.current_ent is None or self.current_ent.TYP == 'SYSOP':
                return
            for opt in self._sysop_calls:
                menu.add_command(label=opt, command=tk._setit(self._sysop_var, opt))
        except tk.TclError:
            pass                                # the window is gone

    def _ask_sysops(self):
        """ R79 audit 122 A4: one async run over the pages of userdb.calls_page (no blocking query a selection in
            the Tk thread); an older answer is dropped, a refused / lost one keeps the list known so far """
        self._sysop_ask += 1
        gen = self._sysop_ask

        def got(ok, calls):
            if gen != self._sysop_ask:
                return
            if ok:
                self._sysop_calls = sorted(str(c) for c in calls)
            self._fill_sysop_menu()
        self._user_db.get_keys_by_typ_async('SYSOP', got)

    def _update_stations(self):
        sysop_key = ''
        if self.current_ent is not None:
            if self.current_ent.TYP == 'SYSOP':
                sysop_key = self.current_ent.call_str
            else:
                sysop_key = self.current_ent.Sysop_Call

        node_str  = 'NODES: '
        bbs_str   = 'BBS: '
        other_str = 'OTHER: '

        if sysop_key:
            stat_dict = self._user_db.get_keys_by_sysop(sysop=sysop_key)
            node_calls = stat_dict['NODE']
            bbs_calls = stat_dict['BBS']
            other_calls = []
            for k in stat_dict.keys():
                if k not in ['NODE', 'BBS']:
                    for call in stat_dict[k]:
                        other_calls.append(call)
            node_str = node_str + ' '.join(node_calls)
            bbs_str = bbs_str + ' '.join(bbs_calls)
            other_str = other_str + ' '.join(other_calls)

        self._stations_node_var.set(node_str)
        self._stations_bbs_var.set(bbs_str)
        self._stations_other_var.set(other_str)
        frame = getattr(self, '_peer_params_frame', None)
        if frame is not None:
            frame.show(getattr(self.current_ent, 'call_str', ''))

    def _read_peer_params(self, call: str, done) -> int:
        """ U7-6: the learned link parameters of call - slow query userdb.peer_params, done(ok, error, records) """
        from gui.guiMain.ui_access import core_query_then
        return core_query_then(self._root_win, 'userdb.peer_params', done, call=call)

    def _read_rx_live(self, call: str, port, done) -> int:
        """ P99 c: live reception summary of call on port (DEV-Direwolf ext.rx_quality), without waiting """
        from gui.guiMain.ui_access import core_query_async
        return core_query_async(self._root_win, 'ext.rx_quality', done, call=call, port=int(port))

    def _read_rx_days(self, call: str, port, done) -> int:
        """ P162 S4: the day values of call on port kept with the MH entry (mh.rxq), without waiting """
        from gui.guiMain.ui_access import core_query_async
        return core_query_async(self._root_win, 'mh.rxq', done, call=call, port_id=int(port))

    def _read_rx_own_fec(self, port, done) -> int:
        """ P99 c: FX25TX / IL2PTX of the port's Dire Wolf (slow query ext.rx_own_fec) """
        from gui.guiMain.ui_access import core_query_then
        return core_query_then(self._root_win, 'ext.rx_own_fec', done, port=int(port))

    def _open_port_setting(self, port, field: str):
        """ P99 c: the Dire Wolf setting of the port with the field in sight; PoPT never switches it """
        from gui.settings.port_open import open_port_field
        open_port_field(self._root_win, port, field)

    def _peer_params_learning_on(self) -> bool:
        return self._user_db.peer_params_learning()

    def _save_all(self, after=None, distances: bool = False):
        """ the one save path of 'Save' and 'OK': rights tab (blocked, auth password, level), PRP tab, the
            fields of the entry, then the file. OK saved only the fields before (finding CLEANUP>USERDB-5,
            SECURITY>USERDB-18: a block set in the rights tab was dropped without a word).
            Fern-S2 order 7: the changes go to the core as commands; the file is written after the fields arrived
            (userdb.save waits for userdb.entry_set), then after(ok) in the Tk thread. """
        self._rights_tab.save()
        self._prp_tab.save()

        def fields_done(ok, _err):
            # GCV-45 siblings: after(ok) only for a save that stored all - the fields refused (said by
            # _fields_sent in a dialog) or the file not written make after(False): no praise, no 'saved'
            answered = []

            def file_done(ok_, error=''):
                answered.append(ok_)
                if not ok_:
                    self._say_not_saved(error)
                if after:
                    after(bool(ok and ok_))
            if not self._user_db.call('save', file_done, distances=distances) and not answered:
                file_done(False, NOT_SENT)          # refused at once: done is not called - say it now
        self._save_vars(done=fields_done)

    def _say_not_saved(self, error):
        """ GCV-45 siblings: the file save was refused - the dialog of R71 #6, said even after OK (window gone) """
        call = getattr(self.current_ent, 'call_str', '') or ''
        WarningMsg(self._getTabStr('user_db'),
                   self._getTabStr('userdb_entry_not_saved').format(call, str(error or '')[:160]))

    def _save_btn_cmd(self):
        call = getattr(self.current_ent, 'call_str', None)

        def saved(_ok):
            if self._quit:
                return
            self._root_win.ConnStatusBar.update_station_info()
            self._update_map()
            self._draw_connection()
            if self._user_db.save_blocked():
                self._root_win.sysMsg_to_monitor(self._getTabStr('userdb_save_off'))      # L5: not 'saved'
            elif call and _ok:      # GCV-45 siblings: 'saved' only when it was (a refusal is said in a dialog)
                self._root_win.sysMsg_to_monitor(self._getTabStr('userdb_save_hint').format(call))
            if call:
                self._reload_entry(call)        # distance and last edit as the core computed them
        self._save_all(saved, distances=True)

    def _update_legacy_state(self):
        """ U-2: the old-prompt switch counts only with auto login, so it is only active then """
        cb = getattr(self, '_legacy_popt_cb', None)
        if cb is not None:
            cb.configure(state='normal' if self._autoLogin_var.get() else 'disabled')

    # -- B6: system profile (UserDB.sys_profile; '' = detect)
    def _sys_profile_choices(self, current: str) -> list:
        """ 'automatic' first, then the profile ids (a chosen id that is gone stays in the list, not lost); the
            ids: slow query userdb.sys_profiles (R58 USERDB-72), until it answered none """
        ids = list(getattr(self, '_sys_profile_ids', None) or [])
        if current and current not in ids:
            ids.append(current)
        return [self._getTabStr('userdb_sys_profile_auto')] + ids

    def _ask_sys_profiles(self, _event=None):
        """ once, when the field is first shown (<Map> of the combobox, its tab): not at the window's start, where
            net_seen and peer_params are asked already - the core delivers at most two unread results per client
            (core/ui_port/events.RESULTS_WAITING_MAX); not answered: asked again at the next show """
        if getattr(self, '_sys_profile_ids', None) is not None:
            return
        from gui.guiMain.ui_access import core_query_then
        asking = self._sys_profile_ids = []     # asked: not again until it answers

        def done(ok, _error, ids):
            if not ok or not isinstance(ids, list):
                self._sys_profile_ids = None
                return
            self._sys_profile_ids = [str(i) for i in ids]
            if hasattr(self, '_sys_profile_cb') and self.winfo_exists():
                current = str(getattr(self.current_ent, 'sys_profile', '') or '')
                self._sys_profile_cb.configure(values=self._sys_profile_choices(current))
        if not core_query_then(self._root_win, 'userdb.sys_profiles', done) and self._sys_profile_ids is asking:
            self._sys_profile_ids = None    # NETMAP-LEER (R73): not sent (no client yet) - asked at the next show

    def _show_sys_profile(self):
        current = str(getattr(self.current_ent, 'sys_profile', '') or '')
        if hasattr(self, '_sys_profile_cb'):
            self._sys_profile_cb.configure(values=self._sys_profile_choices(current))
        self._sys_profile_var.set(current or self._getTabStr('userdb_sys_profile_auto'))
        seen = str(getattr(self.current_ent, 'sys_profile_seen', '') or '')
        self._sys_profile_seen_var.set(self._getTabStr('userdb_sys_profile_seen').format(seen) if seen else '')

    def _save_sys_profile(self):
        value = self._sys_profile_var.get().strip()
        if value == self._getTabStr('userdb_sys_profile_auto'):
            value = ''
        self.current_ent.sys_profile = value       # sent with the other fields (userdb.entry_set)

    def _save_bbs_pw(self):
        """ BBS login of this user (A PW / A LO). Same rules as the BOX command ALTER: BAYCOM needs at
            least 5 characters without blanks, else the old setting stays (review R17b S4).
            G2: the field only takes a NEW password; empty keeps the stored one (its type can still change).
            'Delete' clears the password and sets the type to OFF, like A PW OFF. """
        if getattr(self, '_bbs_pw_clear', False):
            self.current_ent.bbs_pw, self.current_ent.bbs_pw_type = '', 'OFF'
            self._bbs_pw_clear = False
            self._after_bbs_pw_save()
            return
        raw = str(self._bbs_pw_var.get()).strip('\r\n')
        bbs_pw = raw[:USER_PW_MAX] if raw else str(getattr(self.current_ent, 'bbs_pw', '') or '')
        pw_type = norm_pw_type(self._bbs_pw_type_var.get()) if bbs_pw else 'OFF'
        # a stored password (PW_KEPT) is checked by the core (userdb.entry_set, _fields_sent says it)
        if raw and pw_type == 'BAYCOM' and len(bbs_pw.replace(' ', '')) < BAYCOM_POSITIONS:
            WarningMsg(self._getTabStr('userdb_bbs_pw'), self._getTabStr('userdb_bbs_pw_short'))
            return
        if len(raw) > USER_PW_MAX:
            InfoMsg(self._getTabStr('userdb_bbs_pw'), self._getTabStr('userdb_bbs_pw_cut').format(USER_PW_MAX))
        self.current_ent.bbs_pw = bbs_pw
        self.current_ent.bbs_pw_type = pw_type
        self._after_bbs_pw_save()

    def _after_bbs_pw_save(self):
        """ The new password leaves the field after saving; the window only shows 'set / not set'. """
        self._bbs_pw_var.set('')
        if hasattr(self, '_bbs_pw_state_var'):
            self._update_bbs_pw_state()

    def _clear_bbs_pw(self):
        """ G2 'Delete': marks the BBS password for deletion (applied on save, type becomes OFF). """
        self._bbs_pw_clear = True
        self._bbs_pw_var.set('')
        self._bbs_pw_type_var.set('OFF')
        self._update_bbs_pw_state()

    def _update_bbs_pw_state(self):
        """ G2: 'set' / 'not set' / 'will be deleted' - never the password itself. """
        if getattr(self, '_bbs_pw_clear', False):
            key = 'userdb_pw_state_clear'
        elif self.current_ent is not None and getattr(self.current_ent, 'bbs_pw', ''):
            key = 'userdb_pw_state_set'
        else:
            key = 'userdb_pw_state_unset'
        self._bbs_pw_state_var.set(self._getTabStr(key))

    def _save_sys_pw(self):
        """ G3 (CLI>USERDB-6): our SYS password at the remote station. The field only takes a NEW password;
            empty keeps the stored one. CR/LF are removed everywhere (the CLI answers with the characters at
            positions 1..n, a line break would split the answer), blanks stay (they count as positions),
            no length limit (BPQ asks positions up to 256). 'Delete' clears it on save. """
        if getattr(self, '_sys_pw_clear', False):
            self.current_ent.sys_pw = ''
        else:
            new_pw = str(self._sys_pw_var.get()).replace('\r', '').replace('\n', '')
            if new_pw:
                self.current_ent.sys_pw = new_pw
        self._sys_pw_clear = False
        self._sys_pw_var.set('')
        if hasattr(self, '_sys_pw_state_var'):
            self._update_sys_pw_state()

    def _clear_sys_pw(self):
        """ G3 'Delete': marks the SYS password for deletion (applied on save). """
        self._sys_pw_clear = True
        self._sys_pw_var.set('')
        self._update_sys_pw_state()

    def _update_sys_pw_state(self):
        """ G3: 'set' / 'not set' / 'will be deleted' - never the password itself. """
        self._sys_pw_state_var.set(self._getTabStr(self._pw_state_key(
            getattr(self, '_sys_pw_clear', False), 'sys_pw')))

    def _pw_state_key(self, clear: bool, attr: str) -> str:
        if clear:
            return 'userdb_pw_state_clear'
        if self.current_ent is not None and getattr(self.current_ent, attr, ''):
            return 'userdb_pw_state_set'
        return 'userdb_pw_state_unset'

    def _update_bbs_pw_hint(self):
        """ P19 SOLL-1 (DEV-Security): show the BAYCOM hint only while BAYCOM is chosen for the BBS login. """
        pw_type = str(self._bbs_pw_type_var.get()).upper()
        self._bbs_pw_hint_var.set(self._getTabStr('userdb_bbs_baycom_hint') if pw_type == 'BAYCOM' else '')

    def _save_vars(self, done=None):
        """ the form into the shown entry, the changed fields to the core; done(ok, error) when they arrived """
        if self.current_ent is None:
            if done is not None:
                done(True, '')
            return
        self.current_ent.Name   = str(self._name_var.get())
        self.current_ent.QTH    = str(self._qth_var.get())
        self.current_ent.LOC    = str(self._loc_var.get())

        self.current_ent.PRmail = str(self._prmail_var.get())
        self.current_ent.Email = str(self._email_var.get())
        self.current_ent.HTTP = str(self._http_var.get())
        if str(self._encoding_var.get()) != str(self.current_ent.Encoding):
            self.current_ent.encoding_src = 'manual'    # GCV-55: changed by hand, never by the automatic finding
        self.current_ent.Encoding = str(self._encoding_var.get())
        self.current_ent.ansi = {v: k for k, v in self._ansi_texts.items()}.get(self._ansi_var.get(), 'auto')
        self.current_ent.ZIP = str(self._zip_var.get())
        self.current_ent.Land = str(self._land_var.get())
        self.current_ent.Language = int(LANG_IND.get(self._lang_var.get(), POPT_CFG.get_guiCFG_language()))

        self.current_ent.pac_len = int_from_var(self._pac_len_var, self.current_ent.pac_len)
        self.current_ent.max_pac = int_from_var(self._max_pac_var, self.current_ent.max_pac)
        self.current_ent.CText = str(self._ctext_ent.get(0.0, tk.END)[:-1])
        self.current_ent.Info = str(self._info_ent.get(0.0, tk.END)[:-1])

        self._save_sys_pw()
        old_parm = list(self.current_ent.sys_pw_parm or []) + [0, 0]
        self.current_ent.sys_pw_parm = [
            int_from_var(self._fake_attempts_var, old_parm[0]),
            int_from_var(self._fill_char_var, old_parm[1]),
            str(self._login_cmd_var.get()),
        ]
        self.current_ent.sys_pw_autologin = bool(self._autoLogin_var.get())
        self.current_ent.sys_pw_legacy_popt = bool(self._legacy_popt_var.get())
        self.current_ent.sys_pw_type = norm_pw_type(self._sys_pw_type_var.get(), 'BAYCOM')
        self._save_sys_profile()
        if self.current_ent.sys_pw_type == 'OFF':
            self.current_ent.sys_pw_type = 'BAYCOM'
        self._save_bbs_pw()

        self.current_ent.last_edit = conv_time_DE_str()
        self.current_ent.TYP = str(self._typ_var.get())
        if self.current_ent.TYP == 'SYSOP':
            self.current_ent.Sysop_Call = ''
        else:
            tmp = str(self._sysop_var.get())
            if tmp != self.current_ent.Sysop_Call:
                self.current_ent.Sysop_Call = tmp
                self._on_select_sysop()
        axip_add  = self._axip_add_var.get()
        axip_add  = axip_add.replace(' ', '')
        axip_port = self._axip_port_from_var()
        self.current_ent.AXIP = (
            axip_add,
            axip_port
        )
        # to the core: place and distance from the locator, last edit and source M (A3 S0: public fields the
        # sysop changed here are kept by the sysop) are set there (userdb.entry_set)
        self._user_db.flush(self.current_ent, self._fields_sent(done))
        # self._root_win.gui_set_distance()

    def _fields_sent(self, done=None):
        """ job_done of userdb.entry_set: the BBS rule the core checks against the stored password (BAYCOM needs at
            least 5 characters) is said like the window's own check; then done(ok, error) """
        def fields_sent(ok, error):
            if not ok and error == 'userdb_bbs_pw_short' and not self._quit:
                WarningMsg(self._getTabStr('userdb_bbs_pw'), self._getTabStr('userdb_bbs_pw_short'))
            elif not ok and error == OWN_CALL_BLOCK:
                # E12.58: said even on 'OK' (window closing) - the other changes go with the next save
                WarningMsg(self._getTabStr('user_db'), self._getTabStr(OWN_CALL_BLOCK).format(
                    getattr(self.current_ent, 'call_str', '') or ''))
                if not self._quit:
                    self._reload_entry(getattr(self.current_ent, 'call_str', '') or '')
            elif not ok and not self._quit:     # R71 #6: never a silent loss (own account or last admin from afar)
                call = getattr(self.current_ent, 'call_str', '') or ''
                WarningMsg(self._getTabStr('user_db'),
                           self._getTabStr('userdb_entry_not_saved').format(call, str(error or '')[:160]))
                if call:
                    self._reload_entry(call)
            if done is not None:
                done(ok, error)
        return fields_sent

    def _axip_port_from_var(self) -> int:
        """ AXIP port of the field; empty = 0. A typo ('8093x', out of 0-65535) keeps the stored port
            instead of overwriting it with 0 without a word (finding CLEANUP>USERDB-5 SOLL). """
        text = str(self._axip_port_var.get()).strip()
        if not text:
            return 0
        try:
            port = int(text)
        except ValueError:
            port = -1
        if 0 <= port <= 65535:
            return port
        old = self.current_ent.AXIP[1] if isinstance(self.current_ent.AXIP, (tuple, list)) \
            and len(self.current_ent.AXIP) == 2 else 0
        logger.warning(f"User-DB: AXIP port {text!r} of {self.current_ent.call_str} is no port, "
                       f"the stored port {old} stays")
        self._axip_port_var.set(str(old))
        return old

    def _clean_ent(self):
        self.current_ent = None
        self._call_label_var.set('')
        self._name_var.set('')
        self._qth_var.set('')
        self._loc_var.set('')
        self._dist_var.set('')
        self._prmail_var.set('')
        self._email_var.set('')
        self._http_var.set('')
        self._encoding_var.set('')
        self._software_var.set('')
        self._show_mail_hint(None)
        self._zip_var.set('')
        self._land_var.set('')
        self._typ_var.set('')

        self._pac_len_var.set(str(0))
        self._max_pac_var.set(str(0))

        self._last_edit_var.set('')
        self._last_conn_var.set('')
        self._conn_count_var.set(str(0))
        self._net_seen_var.set('')

        self._info_ent.delete(0.0, tk.END)
        self._ctext_ent.delete(0.0, tk.END)

        # self.sys_password_ent.delete(0.0, tk.END)
        self._sys_pw_var.set('')
        self._sys_pw_clear = False
        self._sys_pw_state_var.set('')
        self._fake_attempts_var.set(str(0))
        self._fill_char_var.set(str(0))

        self._login_cmd_var.set('')
        self._autoLogin_var.set(False)
        self._legacy_popt_var.set(False)
        self._sys_pw_type_var.set('BAYCOM')
        self._sys_profile_var.set(self._getTabStr('userdb_sys_profile_auto'))
        self._sys_profile_seen_var.set('')
        self._bbs_pw_type_var.set('OFF')
        self._bbs_pw_var.set('')
        self._bbs_pw_clear = False
        self._bbs_pw_state_var.set('')

    def _ok_btn_cmd(self):
        root, blocked = self._root_win, self._user_db.save_blocked()

        def saved(_ok):                 # the window is gone by then: only the main window is told
            root.ConnStatusBar.update_station_info()
            if blocked:
                root.sysMsg_to_monitor(self._getTabStr('userdb_save_off'))      # L5
            elif _ok:               # GCV-45 siblings: no praise for a refused save (said in a dialog)
                root.sysMsg_to_monitor(lob_gen(POPT_CFG.get_guiCFG_language()))
        self._save_all(saved)
        self.destroy_win()

    def _tree_keys(self) -> list:
        """ calls of the rows selected in the tree now (not a cached list) """
        keys = []
        for iid in self._tree.selection():
            values = self._tree.item(iid, 'values')
            if values:
                keys.append(str(values[0]))
        return keys

    def _del_btn_cmd(self):
        """ the only way to delete (N5): several selected entries -> one question for all of them.
            R47 U1: only when the shown entry is one of them; after lift(C) the form shows C and the
            delete must not hit the rows A, B the tree had selected before """
        keys = self._tree_keys()
        shown = getattr(self.current_ent, 'call_str', None)
        if len(keys) > 1 and shown in keys:
            self._selected = keys
            self._del_selected()
            return
        if self.current_ent is not None:
            msg = AskMsg(titel=self._getTabStr('userdb_del_hint1').format(self.current_ent.call_str),
                         message=self._getTabStr('userdb_del_hint2').format(self.current_ent.call_str),
                         parent_win=self)
            # self.settings_win.lift()
            if msg:
                self._send_delete([str(self.current_ent.call_str)])

    def _del_selected(self):
        if not self._selected:
            return
        msg = AskMsg(
            titel=self._getTabStr('userdb_del_hint2_1').format(len(self._selected)),
            message=self._getTabStr('userdb_del_hint2_2').format(len(self._selected)),
            parent_win=self)
        if not msg:
            return

        self._send_delete([str(sel_ent) for sel_ent in self._selected])

    def _tree_rows(self) -> list:
        """ the calls of the list as shown, top to bottom """
        return [str(self._tree.item(i)['values'][0]) for i in self._tree.get_children()]

    def _send_delete(self, calls: list):
        """ R81 user find: the list and the form follow the answer - deleted: the rows go, the neighbour (the
            row after, else the one before) is chosen and shown on both sides; refused (rights, step-up cancelled,
            remote): a message, nothing taken away. A step-up: core_call_then opens the dialog and sends again """
        rows = self._tree_rows()
        gone = set(calls)
        idx = [i for i, c in enumerate(rows) if c in gone]
        after = [c for c in rows[idx[-1] + 1:] if c not in gone] if idx else []
        before = [c for c in rows[:idx[0]] if c not in gone] if idx else []
        neighbour = after[0] if after else (before[-1] if before else '')

        def done(ok, error=''):
            if self._quit:
                return
            if not ok:
                logger.warning(f'User DB: delete refused: {error}')
                WarningMsg(self._getTabStr('user_db'), self._getTabStr('userdb_del_failed').format(error or '?'))
                self._update_tree()
                return
            self._clean_ent()               # the deleted entry is never saved back by the next selection
            self._update_tree()
            self._show_in_tree(neighbour)
        if not self._user_db.call('entry_delete', done, calls=list(calls)):
            done(False, 'not sent')

    def _show_in_tree(self, call: str):
        """ chooses call in the list and shows it on the right (nothing when it is not in the list) """
        iid = next((i for i in self._tree.get_children() if str(self._tree.item(i)['values'][0]) == call), None)
        self._tree.selection_set(() if iid is None else (iid,))
        if iid is None:
            return
        self._tree.see(iid)
        self._selected = [call]
        self._select_entry_fm_key(call)

    def _new_btn_cmd(self):
        if not self.NewUser_ent_win:
            self.NewUser_ent_win = GUINewUserEntry(self)

    def set_newUser_ent(self, db_entry):
        self.current_ent = db_entry
        self._set_var_to_ent()

    #######################################
    def tasker(self):
        if self._quit:
            if self.is_destroyed:
                return True
            map_threads = self._map_widget.get_threads()
            if all(not t.is_alive() for t in map_threads):
                self.is_destroyed = True
                tk.Toplevel.destroy(self)
            return True
        if self._withdrawn:
            return False
        if hasattr(self._map_widget, 'tasker'):
            return self._map_widget.tasker()
        return False

    ##########################
    def _show_net_seen(self, call: str):
        """ PRIO 63: one line from the network inventory - slow query userdb.net_seen (a DB read in the core);
            '---' until it answers, an older answer for another entry is dropped """
        from gui.guiMain.ui_access import core_query_then
        self._net_seen_var.set('---')

        def done(ok, _error, line):
            if ok and getattr(self.current_ent, 'call_str', None) == call:
                self._net_seen_var.set(str(line or '---'))
        core_query_then(self._root_win, 'userdb.net_seen', done, call=call)

    #################################################
    def _add_thread_gc(self, thread):
        if hasattr(self._root_win, 'add_thread_gc'):
            self._root_win.add_thread_gc(thread)

    def _on_close(self):
        if self._withdrawn:
            return
        self._withdrawn = True
        self.withdraw()

    def show_rights(self):
        """ R72 (list check #4/D2): the tab "Remote Rights" in front - the only place where gpio.read / gpio.set
        are granted (not in the level editor) """
        self._tab_ctl.select(self._rights_page)

    def show_access(self):
        """ R73: Remote Rights > access (PRP, System-Web, Telnet) in front """
        self.show_rights()
        self._rights_tab.show_access()

    def lift(self, ent_key=''):
        self._withdrawn = False
        self.deiconify()
        super().lift()
        self._save_vars()               # R47 U1: edits of the entry shown so far are kept, as on a tree click
        if not ent_key:
            self._select_entry_fm_ch_id()
        else:
            self._select_entry_fm_key(ent_key)
        self._sync_tree_to_current()
        self._rights_tab.on_entry_selected()
        self._prp_tab.on_entry_selected()
        self._conn_history_tab.update_conn_his()

    def _sync_tree_to_current(self):
        """ R47 U1: the tree selection follows the entry lift() shows: its row, or none """
        key = getattr(self.current_ent, 'call_str', None)
        self._lifted_key = key
        self._selected = [key] if key else []
        rows = [iid for iid in self._tree.get_children()
                if key and str((self._tree.item(iid, 'values') or [''])[0]) == key]
        if rows:
            self._tree.selection_set(rows[0])
            self._tree.see(rows[0])
        elif self._tree.selection():
            self._tree.selection_remove(*self._tree.selection())

    def destroy_win(self):
        if self._quit:
            return
        self._quit = True
        self._map_retry_cancel()
        self._on_close()
        if hasattr(self.NewUser_ent_win, 'destroy_win'):
            self.NewUser_ent_win.destroy_win()
        self._rights_tab.destroy()
        self._prp_tab.destroy()

        self._map_widget.running = False
        self._map_widget.image_load_queue_tasks = []
        self._map_widget.image_load_queue_results = []
        for thread in self._map_widget.get_threads():
            self._add_thread_gc(thread)
        self._root_win.toplevel_manager.userdb_win = None
        self._root_win.add_win_gc(self)
        #super().destroy()

    def destroy(self):
        self.destroy_win()

    def all_dead(self):
        map_threads = self._map_widget.get_threads()
        return all(not thread.is_alive() for thread in map_threads)
