import time
from collections import deque
import tkinter as tk
from datetime import datetime
from tkinter import ttk, messagebox, Menu

from cfg.bundled import bundled
from cfg.constant import CLI_TYP_BOX, CLI_TYP_TASK_FWD
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab, format_number, conv_timestamp_delta
from gui.bbs_gui import bbs_async_snap
from gui.bbs_gui import bbs_t346_model as t346
from gui.bbs_gui.bbs_async_snap import AsyncSnap, call_soon
from gui.bbs_gui.bbs_fwd_jump import show_in_route_audit
from gui.bbs_gui.bbs_pages import PageReader
from gui.bbs_gui.guiBBS_fwd_start import StartWatch, partner_rows_soon, pick_calls, result_text
from gui.gui_classes.guiCL_popup import popup_menu
from gui.guiMain import ui_access
from gui.gui_classes.guiCL_row_menu import bind_menu
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

# R46 (PRIO 28): the connection history table keeps the newest rows only - it grew for as long as the window
# was open (days in live operation), and every sort moved all rows
CONN_HIS_MAX_ROWS = 2000
NOTE_WRAP = 140             # GUI-281: the reroute note under the buttons (the button column is 150 px)
FWD_Q_POLL_S = 5            # R46: seconds between two reads of the forward queue (a filter change reads at once)
CONN_HIST_QUERY = 'mh.conn_hist'    # DEV-Statistik's query (Fern-GUI S2); BOX / FWD are filtered here
CONN_HIST_PAGES = 10                # pages of mh.conn_hist read in one update
CONN_PARTNER_KEEP = 500             # newest BOX/FWD connections kept for the partner view of the routes tab
# PRIO 87 R4: the tabs and the views of the switches. PRIO 101 c: the tab 'routes' shows the partners (its title
# 'Partner'; the id stays for the jumps of the route audit), the routes are in the route audit
TAB_QUEUE, TAB_ROUTES, TAB_STAT = 'queue', 'routes', 'statistic'
TAB_PARTNER = TAB_ROUTES
INFO_NAMES = ('speed', 'runs', 'fail_since', 'last_good', 'balance', 'bl_group')
NO_VALUE = '–'
VIEW_NEXT_Q, VIEW_FWD_Q, VIEW_CONN = 'next_q', 'fwd_q', 'conns'
STAT_PARTNER, STAT_HIST = 'partner', 'history'
# TW-P147-3 (R75): the queue table (bbs.fwd_queue: 1.2 MB at 7000 rows) and the partner queues broke off over the
# network; they come in pages now (bbs.fwd_queue_page, bbs.fwd_q_partner), the newest first, so the first rows
# show at once
QUEUE_PAGE = 500
QUEUE_PAGES = 20                    # 10000 rows, bbs_ui_port.QUEUE_ROWS_MAX
PARTNER_PAGES = 20


START_WIDTH, START_HEIGHT = 1430, 420
SCREEN_MARGIN = 40                  # px kept free beside the window at its start


def start_geometry(screen_w, main_x, main_y) -> tuple:
    """ (width, x, y) at the start: at most START_WIDTH, never wider than the screen less SCREEN_MARGIN, moved
        left so it stays on the screen (at the main window's place where that fits) """
    try:
        screen_w = int(screen_w)
    except (TypeError, ValueError):
        screen_w = 0
    width = min(START_WIDTH, screen_w - SCREEN_MARGIN) if screen_w > SCREEN_MARGIN else START_WIDTH
    x = max(0, min(int(main_x or 0), screen_w - width)) if screen_w else int(main_x or 0)
    return width, x, max(0, int(main_y or 0))


def _base(call) -> str:
    """ MD2BBS-3 -> MD2BBS (the partner list knows the calls without SSID) """
    return str(call or '').split('-')[0].upper()


def conn_hist_entry(packed) -> dict:
    """ one mh.conn_hist entry as the table reads it: times unpacked (datetime), a duration given in seconds
        as timedelta again """
    from datetime import timedelta
    from core.ui_port.plain import thaw
    from core.ui_port.streams import unpack
    ent = unpack(thaw(packed))
    if not hasattr(ent, 'get'):
        return {}
    dur = ent.get('duration')
    if isinstance(dur, (int, float)) and not isinstance(dur, bool):
        ent['duration'] = timedelta(seconds=dur)
    return ent


# Fern-GUI S2 order 6: the window reads the BBS only through the facade (bbs/bbs_ui_port.py): the snapshots
# bbs.fwd_q_state (ports, partners), bbs.fwd_queue (table, loaded by bbs.fwd_queue_load), bbs.fwd_partners and
# the commands bbs.fwd_start / fwd_q_delete / timeout_reset / port_block_reset / statistic_reset.
# Left: the connection history reads the MH list of the core (an MH query of DEV-Core is asked for).

# KOORDINATION Mac finding (R83): on aqua a page of the BBS window has 1164 px at 1280 (Linux about 1250); the 19
# columns of the statistic asked 1240 px and made every tab of the window too wide. The count columns start at the
# width of their heading (heading_widths), the stretch columns share what is left; the kB headings are short
# ('M-kB-RX' = mail data, 'kB-RX' = all data of the sessions, 'Err-RX'): 'Mail-RX (kB)' made it 18 px too wide
# (vps: the kB columns at a fixed 80 px made the German page 81 px too wide at +10 %; they start at their heading)
# and every count heading is one letter + RX/TX (M mail, P personal, B bulletin, H held, R rejected, E error; C-E
# connects with error), explained in the help of the BBS window: vps fonts made the page 55 px too wide at +10 %
STAT_COUNT_W = 40
HEAD_PAD = 16          # px around a heading text: the theme's padding and the separator (TESTWACHE-166)


def heading_widths(tree, pad: int = HEAD_PAD):
    """ KOORDINATION>BBS-253 (TESTWACHE-166): no heading is cut - every column is at least as wide as its
        heading text in the heading font of the theme (+10 % fonts, every language and theme), and minwidth keeps it
        so when the stretch columns share a narrower list """
    import tkinter.font as tkfont
    try:
        name = ttk.Style(tree).lookup('Treeview.Heading', 'font') or 'TkHeadingFont'
        font = tkfont.nametofont(name) if isinstance(name, str) and name in tkfont.names(tree) else \
            tkfont.Font(root=tree, font=name)
    except tk.TclError:
        return
    for col in tree.cget('columns'):
        text = str(tree.heading(col, 'text') or '')
        need = font.measure(text) + pad
        if int(tree.column(col, 'width')) < need:
            tree.column(col, width=need)
        tree.column(col, minwidth=need)


GIVEN_UP_FILTER = 'given up'              # R83: the filter of the rows 'Offer again' takes
GIVEN_UP_FLAGS = ('EL', 'EO', 'EE')       # = BBS.FWD_GIVEN_UP (test keeps them equal)

class FwdQPanel:
    """ PRIO 120 cut 2: the three tabs of the forward queue (Queue, Partner/Routes, Statistic) and their logic, built
        into frames the host gives - the old window BBS_fwd_Q (own notebook) and the BBS window (Operation >
        Queue / Partner / Statistics). The host is a Tk widget (master of the variables and dialogs). """
    _READ_AT_START = True           # the old window: the statistic view reads at once

    def _init_vars(self, root_win):
        self._root_win              = root_win
        self._start_watch           = StartWatch(self, root_win)
        self._getTabStr             = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._conn_typ_icon_tab     = root_win.guiIcon.get_conn_typ_icon_16()
        self._fwd_Q_icon_tab        = root_win.guiIcon.get_fwd_q_icon_16()
        # Vars
        self._partner_ports         = {}    # call -> port id of the partners shown (bbs.fwd_q_state)
        self._route_vars            = {}    # name -> StringVar of the routes tab (port block, partner counters)
        self._tree_data             = []
        self._stat_tree_data        = []
        self._data                  = []
        self._rev_ent               = False
        self._last_sort             = {}    # tree name: column - the FWD list and the statistics sort apart (R46)
        self._selected_bbs          = []
        self._selected_fwdid        = []
        self._old_conn_hist_len     = 0     # sequence number of the next entry (mh.get_conn_hist_seq)
        self._conn_hist_gen         = None  # generation of the MH history (changes at a reset)
        self._conn_ticket           = 0     # PRIO 98 (R71): the open mh.conn_hist page ticket, 0 = none
        self._conn_round            = 0     # a reset (filter) makes an answer of the round before stale
        self._conn_closed           = False
        self._rev_conn_his          = False
        self._shown_rows            = {}        # tree name: rows shown (_fill_if_changed)
        self._conn_his_iids         = deque()   # rows of the connection history, oldest first (CONN_HIS_MAX_ROWS)
        self._conn_entries          = deque(maxlen=CONN_PARTNER_KEEP)  # R4: BOX/FWD entries, unfiltered, oldest first
        ##########################################################################################
        self._fwd_q_filter_var          = tk.StringVar(self, value='')
        self._fwd_q_polled              = -FWD_Q_POLL_S     # monotonic time of the last read
        # PRIO 98 (R71): the two snapshots without waiting in the Tk thread (query_async when the version changed)
        self._snap_state                = AsyncSnap(root_win, 'bbs.fwd_q_state')
        self._q_reader                  = PageReader(root_win, 'bbs.fwd_queue_page', QUEUE_PAGE, QUEUE_PAGES)
        self._q_shown                   = None      # (active_only, ts) of the table shown
        self._q_version                 = None      # version of bbs.fwd_queue the last round read
        self._p_reader                  = PageReader(root_win, 'bbs.fwd_q_partner', QUEUE_PAGE, PARTNER_PAGES)
        self._p_key                     = None      # (call, view, counts) the partner table was read for
        self._p_rows                    = {}        # view -> rows of the partner read last
        self._p_counters                = {}        # call -> counters of bbs.fwd_q_partner (view 'counters')
        self._p_counter_ticket          = 0         # the open counters ask, 0 = none
        self._s_reader                  = PageReader(root_win, 'bbs.fwd_q_stats', QUEUE_PAGE, PARTNER_PAGES)
        self._s_rows                    = []        # [[call, statistic]] of the last bbs.fwd_q_stats round
        self._s_polled                  = -FWD_Q_POLL_S
        self._conn_hist_label_var       = tk.StringVar(self, value='')
        self._port_filter_var           = tk.StringVar(self, value='')
        self._typ_filter_var            = tk.StringVar(self, value='')
        ##########################################################################################
        # R46: the rows shown (was the number added in the last round: 'Total: 1' after one new connection)
        self._update_conn_hist_label = lambda n=None: self._conn_hist_label_var.set(
            f"Total: {len(self._conn_his_tab.get_children())}")

    def _make_info(self, parent):
        """ R50 (BBS-83): status line under all tabs - why a forward did (not) start """
        self.fwd_info = ttk.Label(parent, text='', anchor='w', justify='left')
        self.fwd_info.pack(side='bottom', fill='x', pady=(4, 0))
        self.fwd_info.bind('<Configure>', lambda e: self.fwd_info.configure(wraplength=max(200, e.width - 4)))
        return self.fwd_info

    def _init_panel(self, frames: dict):
        """ the content of the three tabs into frames {TAB_QUEUE: .., TAB_ROUTES: .., TAB_STAT: ..} """
        self._tab_frames = dict(frames)
        self._tabctl_i = TAB_QUEUE
        tree_frame, route_frame, stat_frame = frames[TAB_QUEUE], frames[TAB_ROUTES], frames[TAB_STAT]
        ##########################################################################################
        # TREE
        columns = (
            'FWDID',
            'BID',
            'from',
            'to',
            'fwd_bbs_call',
            'type',
            'sub',
            'size',
            'flag',
            'tx_timer',
        )

        # R42 fit: buttons and scrollbar are packed first (right side), the list takes the room left; packed after
        # the list they were pushed 6 px out of the window by its fixed column widths (theme clam, +10 %)
        btn_frame = ttk.Frame(tree_frame, width=150)
        btn_frame.pack(side='right', fill='y', expand=False)
        # R83 user finding: a mail given up after '=' / no answer too long (EL, EO, EE) goes out again. A bar under
        # the list (it takes the height from the list), not in the button column: that one is full at 1280x720
        reoffer_bar = ttk.Frame(tree_frame)
        reoffer_bar.pack(side='bottom', fill='x', pady=(4, 0))
        self._reoffer_btn = ttk.Button(reoffer_bar, text=self._getTabStr('bbs_fq_reoffer'), command=self._reoffer)
        self._reoffer_btn.pack(side='left')
        self._tree = ttk.Treeview(tree_frame, columns=columns, show='tree headings')
        # add a scrollbar
        scrollbar = ttk.Scrollbar(tree_frame, orient='vertical', command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y', expand=False)
        self._tree.pack(side='left', fill='both', expand=True)

        self._tree.heading('FWDID', text='FWD-ID', command=lambda: self._sort_entry(self._tree, 'FWDID'))
        self._tree.heading('BID', text='BID', command=lambda: self._sort_entry(self._tree, 'BID'))
        self._tree.heading('from', text=self._getTabStr('from'), command=lambda: self._sort_entry(self._tree, 'from'))
        self._tree.heading('to', text=self._getTabStr('to'), command=lambda: self._sort_entry(self._tree, 'to'))
        self._tree.heading('fwd_bbs_call', text=f"{self._getTabStr('to').strip()} BBS", command=lambda: self._sort_entry(self._tree, 'fwd_bbs_call'))
        self._tree.heading('type', text='Type', command=lambda: self._sort_entry(self._tree, 'type'))
        self._tree.heading('sub', text=self._getTabStr('subject'), command=lambda: self._sort_entry(self._tree, 'sub'))
        self._tree.heading('size', text='Msg-Size', command=lambda: self._sort_entry(self._tree, 'size'))
        self._tree.heading('flag', text='Flag', command=lambda: self._sort_entry(self._tree, 'flag'))
        self._tree.heading('tx_timer', text='TX-Time', command=lambda: self._sort_entry(self._tree, 'tx_timer'))

        # R45 tree fit (GUI-2 TREE_FIT_R45): 990 px in all, they were 1295 px in a list of about 1040 px at
        # 1280x720, the right columns were cut off without a scroll bar; stretch columns take the room above that
        self._tree.column("#0", anchor='w', stretch=tk.NO, width=30)
        self._tree.column("FWDID", anchor='w', stretch=tk.NO, width=150)
        self._tree.column("BID", anchor='w', stretch=tk.NO, width=110)
        # R82 (BBS-253): the stretch columns start small so the fixed columns can take their heading width; they
        # stretch into the room anyway (KOORDINATION>BBS-273: NL, classic, DejaVu at 1280 were 8 px over, +10 % 15)
        self._tree.column("from", anchor='w', stretch=tk.YES, width=85)
        self._tree.column("to", anchor='w', stretch=tk.YES, width=85)
        self._tree.column("fwd_bbs_call", anchor='w', stretch=tk.YES, width=70)
        self._tree.column("type", anchor='center', stretch=tk.NO, width=50)
        self._tree.column("sub", anchor='w', stretch=tk.YES, width=80)
        self._tree.column("size", anchor='w', stretch=tk.NO, width=60)
        self._tree.column("flag", anchor='w', stretch=tk.NO, width=45)
        self._tree.column("tx_timer", anchor='w', stretch=tk.NO, width=125)
        heading_widths(self._tree)
        self._tree.bind('<<TreeviewSelect>>', self._entry_selected)
        ###
        ttk.Button(btn_frame,
                  text=self._getTabStr('start_fwd'),
                  command=self._do_fwd
                  ).pack(padx=5, pady=5)
        ttk.Button(btn_frame,
                   text=self._getTabStr('delete'),
                   command=self._del_fwd_id
                   ).pack(padx=5)
        # KOORDINATION>GUI-281 (R80): BBS T4 (WP query runs) and T6 (possible "no route" answers) - dialogs over a
        # button, no new tab
        ttk.Button(btn_frame, text=self._getTabStr('bbs_fq_wp_btn'), command=self.open_wp_ask).pack(padx=5, pady=(5, 0))
        ttk.Button(btn_frame, text=self._getTabStr('bbs_fq_hints_btn'),
                   command=self.open_noroute_hints).pack(padx=5, pady=(5, 0))
        filter_f = ttk.Frame(btn_frame)
        filter_f.pack(fill='x', padx=5)
        ttk.Label(filter_f, text='Filter: ').pack(side='left', anchor='w')
        opt = ['active', 'active', ' all', GIVEN_UP_FILTER]
        ttk.OptionMenu(filter_f,
                       self._fwd_q_filter_var,
                       *opt,
                       command=lambda e: self._update_fwdQ_tree(force_update=True)).pack(side='left')
        # GUI-281 (BBS T3): what the core says of the chosen row's automatic reroute
        self._note_label = ttk.Label(btn_frame, text='', wraplength=NOTE_WRAP, justify='left')
        self._note_label.pack(fill='x', padx=5, pady=(8, 0))
        self._build_routes(route_frame)
        ##########################################################################################
        # Statistic/Counter TREE
        columns = (
            'BBS',
            'MAILRX',
            'MAILTX',
            'PNRX',
            'PNTX',
            'BLRX',
            'BLTX',
            'HELDRX',
            'HELDTX',
            'REJRX',
            'REJTX',
            'MERX',
            'METX',
            'MAILDATARX',
            'MAILDATATX',
            'DATARX',
            'DATATX',
            'CONN',
            'CONNE',
        )

        stat_bar = ttk.Frame(stat_frame)
        stat_bar.pack(side='top', fill='x', pady=(4, 4))
        ttk.Label(stat_bar, text=self._getTabStr('bbs_fwdw_view')).pack(side='left', padx=(0, 4))
        self._stat_view_names = {STAT_PARTNER: self._getTabStr('bbs_fwdw_per_partner'),
                                 STAT_HIST: self._getTabStr('connection_history')}
        self._stat_view_var = tk.StringVar(self, value=self._stat_view_names[STAT_PARTNER])
        self._stat_view_box = ttk.Combobox(stat_bar, textvariable=self._stat_view_var, state='readonly',
                                           values=list(self._stat_view_names.values()),
                                           width=max(len(v) for v in self._stat_view_names.values()) + 2)
        self._stat_view_box.pack(side='left')
        self._stat_view_box.bind('<<ComboboxSelected>>', lambda _e: self._show_stat_view())
        # PRIO 120 sketch: the menu "Statistic > Delete all" is a button with a question (the BBS window has no menu)
        ttk.Button(stat_bar, text=self._getTabStr('bw_stat_reset'),
                   command=self._reset_fwd_statistic).pack(side='right')
        self._stat_views = {STAT_PARTNER: ttk.Frame(stat_frame), STAT_HIST: ttk.Frame(stat_frame)}
        part_f = self._stat_views[STAT_PARTNER]
        cohi_frame = self._stat_views[STAT_HIST]
        self._stat_tree = ttk.Treeview(part_f, columns=columns, show='headings')
        self._stat_tree.pack(side='left', fill='both', expand=True)
        # add a scrollbar
        stat_scrollbar = ttk.Scrollbar(part_f, orient='vertical', command=self._stat_tree.yview)
        self._stat_tree.configure(yscrollcommand=stat_scrollbar.set)
        stat_scrollbar.pack(side='left', fill='y', expand=False)

        self._stat_tree.heading('BBS', text='BBS', command=lambda: self._sort_entry(self._stat_tree, 'BBS'))
        self._stat_tree.heading('MAILRX', text='M-RX', command=lambda: self._sort_entry(self._stat_tree, 'MAILRX'))
        self._stat_tree.heading('MAILTX', text='M-TX', command=lambda: self._sort_entry(self._stat_tree, 'MAILTX'))
        self._stat_tree.heading('PNRX', text='P-RX', command=lambda: self._sort_entry(self._stat_tree, 'PNRX'))
        self._stat_tree.heading('PNTX', text='P-TX', command=lambda: self._sort_entry(self._stat_tree, 'PNTX'))
        self._stat_tree.heading('BLRX', text='B-RX', command=lambda: self._sort_entry(self._stat_tree, 'BLRX'))
        self._stat_tree.heading('BLTX', text='B-TX', command=lambda: self._sort_entry(self._stat_tree, 'BLTX'))
        self._stat_tree.heading('HELDRX', text='H-RX', command=lambda: self._sort_entry(self._stat_tree, 'HELDRX'))
        self._stat_tree.heading('HELDTX', text='H-TX', command=lambda: self._sort_entry(self._stat_tree, 'HELDTX'))
        self._stat_tree.heading('REJRX', text='R-RX', command=lambda: self._sort_entry(self._stat_tree, 'REJRX'))
        self._stat_tree.heading('REJTX', text='R-TX', command=lambda: self._sort_entry(self._stat_tree, 'REJTX'))
        self._stat_tree.heading('MERX', text='E-RX', command=lambda: self._sort_entry(self._stat_tree, 'MERX'))
        self._stat_tree.heading('METX', text='E-TX', command=lambda: self._sort_entry(self._stat_tree, 'METX'))

        self._stat_tree.heading('MAILDATARX', text='M-kB-RX', command=lambda: self._sort_entry(self._stat_tree, 'MAILDATARX'))
        self._stat_tree.heading('MAILDATATX', text='M-kB-TX', command=lambda: self._sort_entry(self._stat_tree, 'MAILDATATX'))
        self._stat_tree.heading('DATARX', text='kB-RX', command=lambda: self._sort_entry(self._stat_tree, 'DATARX'))
        self._stat_tree.heading('DATATX', text='kB-TX', command=lambda: self._sort_entry(self._stat_tree, 'DATATX'))
        self._stat_tree.heading('CONN', text='Conn', command=lambda: self._sort_entry(self._stat_tree, 'CONN'))
        self._stat_tree.heading('CONNE', text='C-E', command=lambda: self._sort_entry(self._stat_tree, 'CONNE'))

        self._stat_tree.column("BBS", anchor='w', stretch=tk.NO, width=80)
        self._stat_tree.column("MAILRX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("MAILTX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("PNRX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("PNTX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("BLRX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("BLTX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("HELDRX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("HELDTX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("REJRX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("REJTX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("MERX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("METX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)

        self._stat_tree.column("MAILDATARX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("MAILDATATX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("DATARX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("DATATX", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("CONN", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        self._stat_tree.column("CONNE", anchor='w', stretch=tk.YES, width=STAT_COUNT_W)
        heading_widths(self._stat_tree)       # no heading cut; the counts start narrow (see STAT_COUNT_W)
        ##########################################################################################
        # Connection History TREE
        co_lable_f = ttk.Frame(cohi_frame)
        co_tree_f  = ttk.Frame(cohi_frame)
        co_lable_f.pack(fill='x',    pady=5)
        co_tree_f.pack( fill='both', expand=True)
        ###
        f1 = ttk.Frame(co_lable_f)
        f2 = ttk.Frame(co_lable_f)
        f1.pack(side='left', anchor='w', padx=10)
        f2.pack(side='left', anchor='w', padx=50)

        # f1
        ttk.Label(f1, text='Filter: ').pack(side='left', anchor='w', padx=10)
        ttk.Label(f1, text='Port: '  ).pack(side='left', anchor='w', padx=0)
        opt = ['', ''] + list(ui_access.mirror_of(self._root_win).get_port_CFGs().keys())
        ttk.OptionMenu(f1,
                       self._port_filter_var,
                       *opt,
                       command=lambda e: self._on_filter_select()
                       ).pack(side='left', anchor='w', )

        ttk.Label(f1, text='Typ: ').pack(side='left', anchor='w', padx=15)
        opt = ['', '', 'FWD', CLI_TYP_BOX]
        ttk.OptionMenu(f1,
                       self._typ_filter_var,
                       *opt,
                       command=lambda e: self._on_filter_select()
                       ).pack(side='left', anchor='w', )
        #
        # f2
        ttk.Label(f2, textvariable=self._conn_hist_label_var).pack()
        ###
        columns = (
            'channel',
            'call',
            'own_call',
            'port',
            'dist',
            'loc',
            'typ',
            'via',
            'dauer',
            'tx_bytes_n',
            'rx_bytes_n',
            'tx_pack_n',
            'rx_pack_n',
            'time',
        )

        self._conn_his_tab = ttk.Treeview(co_tree_f, columns=columns, show='tree headings')

        self._conn_his_tab.heading('channel', text='CH', command=lambda: self._sort_conn_his('channel'))
        self._conn_his_tab.heading('call', text='To', command=lambda: self._sort_conn_his('call'))
        self._conn_his_tab.heading('own_call', text='Station', command=lambda: self._sort_conn_his('own_call'))
        self._conn_his_tab.heading('port', text='Port', command=lambda: self._sort_conn_his('port'))
        self._conn_his_tab.heading('dist', text='km', command=lambda: self._sort_conn_his('dist'))
        self._conn_his_tab.heading('loc', text='Locator', command=lambda: self._sort_conn_his('loc'))
        self._conn_his_tab.heading('typ', text='Typ', command=lambda: self._sort_conn_his('typ'))
        self._conn_his_tab.heading('via', text='VIA', command=lambda: self._sort_conn_his('via'))
        self._conn_his_tab.heading('dauer', text='Duration', command=lambda: self._sort_conn_his('dauer'))
        self._conn_his_tab.heading('tx_bytes_n', text='Bytes TX', command=lambda: self._sort_conn_his('tx_bytes_n'))
        self._conn_his_tab.heading('rx_bytes_n', text='Bytes RX', command=lambda: self._sort_conn_his('rx_bytes_n'))
        self._conn_his_tab.heading('tx_pack_n', text='Pac. TX', command=lambda: self._sort_conn_his('tx_pack_n'))
        self._conn_his_tab.heading('rx_pack_n', text='Pac. RX', command=lambda: self._sort_conn_his('rx_pack_n'))
        self._conn_his_tab.heading('time', text='Time', command=lambda: self._sort_conn_his('time'))

        self._conn_his_tab.column("#0", anchor='w', stretch=tk.NO, width=45)
        self._conn_his_tab.column("channel", anchor='center', stretch=tk.NO, width=40)
        self._conn_his_tab.column("call", anchor='w', stretch=tk.NO, width=90)
        self._conn_his_tab.column("own_call", anchor='w', stretch=tk.NO, width=90)
        self._conn_his_tab.column("port", anchor='center', stretch=tk.NO, width=50)
        self._conn_his_tab.column("dist", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("loc", anchor='w', stretch=tk.NO, width=100)
        self._conn_his_tab.column("typ", anchor='w', stretch=tk.NO, width=110)
        self._conn_his_tab.column("via", anchor='w', stretch=tk.YES, width=90)
        self._conn_his_tab.column("dauer", anchor='center', stretch=tk.NO, width=90)
        self._conn_his_tab.column("tx_bytes_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("rx_bytes_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("tx_pack_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("rx_pack_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("time", anchor='w', stretch=tk.NO, width=130)
        self._conn_his_tab.pack(side='left', fill='both', expand=True)

        scrollbar_y = ttk.Scrollbar(co_tree_f, orient='vertical', command=self._conn_his_tab.yview)
        self._conn_his_tab.configure(yscrollcommand=scrollbar_y.set)
        scrollbar_y.pack(side='left', fill='y')
        # self._conn_his_tab.tag_configure("bell", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        # self._connects_tree.bind('<<TreeviewSelect>>', self._connects_entry_selected)

        self._show_stat_view(STAT_PARTNER, read=self._READ_AT_START)

    ##################################################
    def tasker(self):
        {
            TAB_QUEUE : self._update_fwdQ_tree,
            TAB_ROUTES: self._update_routes,
            TAB_STAT  : self._update_stat_tab,
        }.get(self._tabctl_i, self._dummy_task)()

    def _dummy_task(self):
        pass
    ###########################################
    def _update_stat_tree(self):
        new_data = self._update_stat_tree_data()
        if new_data == self._stat_tree_data:
            return
        for i in self._stat_tree.get_children():
            self._stat_tree.delete(i)
        for ret_ent in new_data:
            self._stat_tree.insert('', "end", values=ret_ent)
        self._stat_tree_data = new_data

    def _state(self) -> dict:
        """ the snapshot bbs.fwd_q_state: {'ports': {port_id: {...}}, 'partners': {call: port_id}} """
        state = self._snap_state.get()
        return state if hasattr(state, 'get') else {}

    def _update_stat_tree_data(self):
        ret = []
        # TW-P147-3: the statistic of all partners in pages (bbs.fwd_q_stats), read every FWD_Q_POLL_S seconds
        now = time.monotonic()
        if now - self._s_polled >= FWD_Q_POLL_S and not self._s_reader.busy:
            self._s_polled = now

            def done(rows, _page):
                self._s_rows = [list(row) for row in rows if isinstance(row, (list, tuple)) and len(row) == 2]
                self._update_stat_tree()
            self._s_reader.start({}, done=done)
        for bbs_call, statistics in self._s_rows:
            statistics = statistics if hasattr(statistics, 'get') else {}
            mail_rx_sum = statistics.get('mail_pn_rx', 0) + statistics.get('mail_bl_rx', 0)
            mail_tx_sum = statistics.get('mail_pn_tx', 0) + statistics.get('mail_bl_tx', 0)
            ret.append((
                bbs_call,
                mail_rx_sum,
                mail_tx_sum,
                statistics.get('mail_pn_rx', -1),
                statistics.get('mail_pn_tx', -1),
                statistics.get('mail_bl_rx', -1),
                statistics.get('mail_bl_tx', -1),
                statistics.get('mail_rx_hold', -1),
                statistics.get('mail_tx_hold', -1),
                statistics.get('mail_rx_rej', -1),
                statistics.get('mail_tx_rej', -1),
                statistics.get('mail_rx_error', -1),
                statistics.get('mail_tx_error', -1),

                statistics.get('mail_bytes_rx', -1)
                if statistics.get('mail_bytes_rx', -1) < 1
                else round((statistics.get('mail_bytes_rx', -1) / 1024), 1),

                statistics.get('mail_bytes_tx', -1)
                if statistics.get('mail_bytes_tx', -1) < 1
                else round((statistics.get('mail_bytes_tx', -1) / 1024), 1),

                statistics.get('bytes_rx', -1)
                if statistics.get('bytes_rx', -1) < 1
                else round((statistics.get('bytes_rx', -1) / 1024), 1),

                statistics.get('bytes_tx', -1)
                if statistics.get('bytes_tx', -1) < 1
                else round((statistics.get('bytes_tx', -1) / 1024), 1),

                statistics.get('connect_c', -1),
                statistics.get('connect_e', -1),
            ))
        return ret

    ###########################################
    # Routes tab (PRIO 87 R4): one port and one partner at a time, chosen in two switches
    def _build_routes(self, frame):
        s = self._getTabStr
        bar = ttk.Frame(frame)
        bar.pack(side='top', fill='x', pady=(4, 2))
        ttk.Label(bar, text='Port:').pack(side='left')
        self._port_sel_var = tk.StringVar(self, value='')
        self._port_box = ttk.Combobox(bar, textvariable=self._port_sel_var, state='readonly', width=5)
        self._port_box.pack(side='left', padx=(2, 10))
        self._port_box.bind('<<ComboboxSelected>>', lambda _e: self._port_chosen())
        ttk.Label(bar, text='BBS:').pack(side='left')
        self._bbs_sel_var = tk.StringVar(self, value='')
        self._bbs_box = ttk.Combobox(bar, textvariable=self._bbs_sel_var, state='readonly', width=10)
        self._bbs_box.pack(side='left', padx=(2, 10))
        self._bbs_box.bind('<<ComboboxSelected>>', lambda _e: self._partner_chosen())
        menu = Menu(self, tearoff=False)
        menu.add_command(label=s('bbs_fwdw_audit'), command=self._show_in_audit)
        self._partner_menu = menu
        for widget in (self._bbs_box, frame):
            bind_menu(widget, self._partner_menu_at, add=None)     # GUI-2-166 (Mac M2)
        ttk.Button(bar, text="Reset Block", command=self._do_block_reset).pack(side='left', padx=2)
        ttk.Button(bar, text="Reset Timeout", command=self._do_timeout_reset).pack(side='left', padx=2)
        ttk.Button(bar, text=s('start_fwd'), command=self._do_fwd_to).pack(side='left', padx=2)
        ttk.Button(bar, text=s('bbs_fwdw_audit'), command=self._show_in_audit).pack(side='left', padx=2)

        grid = ttk.Frame(frame)
        grid.pack(side='top', fill='x', pady=(2, 4))
        columns = (
            ('block_timer', 'block_limit', 'block_tasks', 'byte_c', 'error_c', 'timeout'),
            ('q', 'q_done', 'next_q', 'connect_c', 'connect_e', 'bytes_rx'),
            ('mail_pn_rx', 'mail_pn_tx', 'mail_bl_rx', 'mail_bl_tx', 'mail_bytes_rx', 'bytes_tx'),
            ('mail_rx_hold', 'mail_tx_hold', 'mail_rx_rej', 'mail_tx_rej', 'mail_rx_error', 'mail_tx_error'),
        )
        for col, names in enumerate(columns):
            grid.columnconfigure(col, weight=1, uniform='route_counters')
            for row, name in enumerate(names):
                var = self._route_vars[name] = tk.StringVar(self, value='')
                ttk.Label(grid, textvariable=var, anchor='w').grid(row=row, column=col, sticky='w', padx=(0, 12))
        # PRIO 101 c: the values of the partner (BBS.fwd_partner_info) in two rows of their own under the counters,
        # own columns - a fifth counter column, or the counters' columns, made the tab too wide for 1280 px
        info = ttk.Frame(frame)
        info.pack(side='top', fill='x', pady=(0, 4))
        for col in range(3):
            info.columnconfigure(col, weight=1, uniform='route_info')
        for n, name in enumerate(INFO_NAMES):
            var = self._route_vars[name] = tk.StringVar(self, value='')
            ttk.Label(info, textvariable=var, anchor='w').grid(row=n // 3, column=n % 3, sticky='w', padx=(0, 12))

        view_bar = ttk.Frame(frame)
        view_bar.pack(side='top', fill='x', pady=(2, 2))
        ttk.Label(view_bar, text=s('bbs_fwdw_view')).pack(side='left', padx=(0, 4))
        self._route_view_names = {VIEW_NEXT_Q: 'Next-Q', VIEW_FWD_Q: 'FWD-Q', VIEW_CONN: s('bbs_fwdw_conns')}
        self._route_view_var = tk.StringVar(self, value=self._route_view_names[VIEW_NEXT_Q])
        self._route_view_box = ttk.Combobox(view_bar, textvariable=self._route_view_var, state='readonly',
                                            values=list(self._route_view_names.values()),
                                            width=max(len(v) for v in self._route_view_names.values()) + 2)
        self._route_view_box.pack(side='left')
        self._route_view_box.bind('<<ComboboxSelected>>', lambda _e: self._show_route_view())
        self._no_partner_lbl = ttk.Label(view_bar, text='', anchor='w')
        self._no_partner_lbl.pack(side='left', padx=10)

        self._route_views = {}
        self._route_trees = {}
        specs = {
            VIEW_NEXT_Q: (('bid', 'BID', 160, 'w'),),
            VIEW_FWD_Q: (('bid', 'BID', 160, 'w'), ('typ', 'Typ', 60, 'center'),
                         ('msgsize', 'Msg Size(B)', 140, 'w'), ('tosend', 'Bytes to send', 140, 'w')),
            VIEW_CONN: (('time', 'Time', 130, 'w'), ('port', 'Port', 50, 'center'), ('typ', 'Typ', 110, 'w'),
                        ('dauer', 'Duration', 90, 'center'), ('tx', 'Bytes TX', 80, 'w'),
                        ('rx', 'Bytes RX', 80, 'w'), ('via', 'VIA', 120, 'w')),
        }
        for view, cols in specs.items():
            box = ttk.Frame(frame)
            tree = ttk.Treeview(box, columns=tuple(c[0] for c in cols), show='headings', height=5)
            for name, text, width, anchor in cols:
                tree.heading(name, text=text)
                tree.column(name, anchor=anchor, stretch=tk.YES, width=width)
            bar_y = ttk.Scrollbar(box, orient='vertical', command=tree.yview)
            tree.configure(yscrollcommand=bar_y.set)
            bar_y.pack(side='right', fill='y')
            tree.pack(side='left', fill='both', expand=True)
            self._route_views[view], self._route_trees[view] = box, tree
        self._route_view = None
        self._show_route_view(VIEW_NEXT_Q)

    def _route_view_id(self) -> str:
        text = self._route_view_var.get()
        return next((k for k, v in self._route_view_names.items() if v == text), VIEW_NEXT_Q)

    def _show_route_view(self, view=None):
        view = view or self._route_view_id()
        self._route_view_var.set(self._route_view_names[view])
        if view == self._route_view:
            return
        for key, box in self._route_views.items():
            if key == view:
                box.pack(side='top', fill='both', expand=True)
            else:
                box.pack_forget()
        self._route_view = view
        self._update_route_table()

    def _port_values(self, state) -> list:
        return [str(p) for p in sorted(state.get('ports', {}), key=lambda p: (str(type(p)), p))]

    def _partners_of(self, state, port: str) -> list:
        return sorted(call for call, port_id in state.get('partners', {}).items() if str(port_id) == port)

    def _fill_route_choices(self, state):
        """ the two switches follow the config (a partner added or moved shows at once, nothing grows) """
        self._partner_ports = {call: str(port_id) for call, port_id in state.get('partners', {}).items()}
        ports = self._port_values(state)
        self._port_box.configure(values=ports)
        if self._port_sel_var.get() not in ports:
            self._port_sel_var.set(ports[0] if ports else '')
        calls = self._partners_of(state, self._port_sel_var.get())
        self._bbs_box.configure(values=calls)
        if self._bbs_sel_var.get() not in calls:
            self._bbs_sel_var.set(calls[0] if calls else '')
        self._no_partner_lbl.configure(text='' if calls else self._getTabStr('bbs_fwdw_no_partner'))

    def _port_chosen(self):
        self._bbs_sel_var.set('')
        self._update_routes()

    def _partner_chosen(self):
        self._update_routes()

    def select_partner(self, call: str) -> bool:
        """ the routes tab on this partner (its port chosen as well); False if it is no partner shown here """
        state = self._state()
        self._fill_route_choices(state)
        port = self._partner_ports.get(str(call or '').upper())
        if port is None:
            return False
        self._port_sel_var.set(port)
        self._bbs_sel_var.set(str(call).upper())
        self.select_tab(TAB_ROUTES)
        self._update_routes()
        return True

    def select_tab(self, tab: str) -> bool:
        frame = self._tab_frames.get(tab)
        if frame is None:
            return False
        self._select_frame(frame)
        self._tabctl_i = tab
        return True

    def _select_frame(self, frame):
        """ the host shows the tab frame (own notebook; the BBS window selects its Operation tab) """
        self._tabctl.select(frame)

    def _update_routes(self):
        state = self._state()
        self._fill_route_choices(state)
        self._update_port_block(state)
        self._update_partner_counters(state)
        self._update_route_table(state)

    def _update_port_block(self, state):
        var = self._route_vars
        port = self._port_sel_var.get()
        fwd_port_var = next((v for p, v in state.get('ports', {}).items() if str(p) == port), None)
        if fwd_port_var is None:
            for name in ('block_timer', 'block_limit', 'block_tasks'):
                var[name].set('')
            return
        fwd_port_cfg = next((v for p, v in ui_access.mirror_of(self._root_win).get_BBS_cfg().get(
            'fwd_port_cfg', {}).items() if str(p) == port), {}) or {}
        try:
            block_timer = int(fwd_port_var.get('block_timer', 0))
            block_byte_c = int(fwd_port_var.get('block_byte_c', 0))
            block_tasks = int(fwd_port_var.get('block_tasks', 0))
        except (TypeError, ValueError):
            return
        var['block_timer'].set(f"Block Timer: {round(((time.time() - block_timer) / 60), 1)}/"
                               f"{fwd_port_cfg.get('block_time', 3)} Min")
        var['block_limit'].set(f"Block Limit: {round((block_byte_c / 1024), 2)}/{fwd_port_cfg.get('send_limit', 1)} kB")
        var['block_tasks'].set(f"Block Tasks: {block_tasks}")

    @staticmethod
    def _kb(value) -> str:
        return str(round(value / 1024, 1)) if isinstance(value, int) and not isinstance(value, bool) else str(value)

    def _update_partner_counters(self, state):
        var = self._route_vars
        bbs_var = self._counters_of(self._bbs_sel_var.get())
        names = ('byte_c', 'error_c', 'timeout', 'q', 'q_done', 'next_q', 'connect_c', 'connect_e', 'bytes_rx',
                 'bytes_tx', 'mail_pn_rx', 'mail_pn_tx', 'mail_bl_rx', 'mail_bl_tx', 'mail_bytes_rx',
                 'mail_rx_hold', 'mail_tx_hold', 'mail_rx_rej', 'mail_tx_rej', 'mail_rx_error', 'mail_tx_error')
        if not bbs_var:
            for name in names + INFO_NAMES:
                var[name].set('')
            return
        try:
            timeout = max(0.0, round(((bbs_var.get('timeout', 0) - time.time()) / 60), 1))
        except TypeError:
            timeout = 0
        st = bbs_var.get('statistic', {}) or {}
        texts = {
            'byte_c': f"Mail sent: {round(float(bbs_var.get('byte_c', 0) or 0) / 1024, 2)} kB",
            'error_c': f"Errors: {bbs_var.get('error_c', 0)}",
            'timeout': f"Timeout: {timeout} Min",
            'q': f"FWD-Q: {int(bbs_var.get('queue_n', 0) or 0)}",
            'q_done': f"FWD-Q Done: {int(bbs_var.get('done', 0) or 0)}",
            'next_q': f"Next-Q: {int(bbs_var.get('next_n', 0) or 0)}",
            'connect_c': f"Connects: {st.get('connect_c', 'Error')}",
            'connect_e': f"Connect Errors: {st.get('connect_e', 'Error')}",
            'bytes_rx': f"Total RX: {self._kb(st.get('bytes_rx', 'Error'))} kB",
            'bytes_tx': f"Total TX: {self._kb(st.get('bytes_tx', 'Error'))} kB",
            'mail_pn_rx': f"Private RX: {st.get('mail_pn_rx', 'Error')}",
            'mail_pn_tx': f"Private TX: {st.get('mail_pn_tx', 'Error')}",
            'mail_bl_rx': f"Bulletin RX: {st.get('mail_bl_rx', 'Error')}",
            'mail_bl_tx': f"Bulletin TX: {st.get('mail_bl_tx', 'Error')}",
            'mail_bytes_rx': f"Mails RX/TX: {self._kb(st.get('mail_bytes_rx', 'Error'))}/"
                             f"{self._kb(st.get('mail_bytes_tx', 'Error'))} kB",
            'mail_rx_hold': f"Held RX: {st.get('mail_rx_hold', 'Error')}",
            'mail_tx_hold': f"Held TX: {st.get('mail_tx_hold', 'Error')}",
            'mail_rx_rej': f"Rejected RX: {st.get('mail_rx_rej', 'Error')}",
            'mail_tx_rej': f"Rejected TX: {st.get('mail_tx_rej', 'Error')}",
            'mail_rx_error': f"Error RX: {st.get('mail_rx_error', 'Error')}",
            'mail_tx_error': f"Error TX: {st.get('mail_tx_error', 'Error')}",
        }
        for name in names:
            var[name].set(texts[name])
        for name, text in self._info_texts(bbs_var.get('info') or {}).items():
            var[name].set(text)

    def _info_texts(self, info) -> dict:
        """ the column of the partner values: speed, sessions/aborts, down since, last good session, PN
            spreading, BL group; '–' where nothing is known """
        s = self._getTabStr
        info = info if hasattr(info, 'get') else {}
        bps = info.get('bps')
        speed = f'{bps} B/s' if isinstance(bps, (int, float)) and not isinstance(bps, bool) else NO_VALUE
        return {
            'speed': s('bbs_fwdw_speed').format(speed),
            'runs': s('bbs_fwdw_runs').format(int(info.get('runs', 0) or 0), int(info.get('aborts', 0) or 0)),
            'fail_since': s('bbs_fwdw_fail_since').format(self._when(info.get('fail_since'))),
            'last_good': s('bbs_fwdw_last_good').format(self._when(info.get('last_good'))),
            'balance': s('bbs_fwdw_balance').format(s('bbs_fwdw_on') if info.get('balance_pn') is True
                                                    else s('bbs_fwdw_off')),
            'bl_group': s('bbs_fwdw_bl_group').format(str(info.get('bl_group') or '') or NO_VALUE),
        }

    @staticmethod
    def _when(epoch) -> str:
        if not isinstance(epoch, (int, float)) or isinstance(epoch, bool) or epoch <= 0:
            return NO_VALUE
        try:
            return date_fmt.strftime('%d.%m.%y %H:%M', datetime.fromtimestamp(epoch))
        except (OverflowError, OSError, ValueError):
            return NO_VALUE

    def _update_route_table(self, state=None):
        view = self._route_view
        tree = self._route_trees.get(view)
        if tree is None:
            return
        call = self._bbs_sel_var.get()
        if view == VIEW_CONN:
            self._update_conn_his()
            rows = [self._partner_conn_row(ent) for ent in reversed(self._conn_entries)
                    if _base(ent.get('from_call', '')) == call] if call else []
        else:
            rows = self._partner_rows(view, call, self._counters_of(call))
        self._fill_if_changed(tree, rows)

    def _counters_of(self, call: str) -> dict:
        """ TW-P147-3: the counters of the partner chosen (bbs.fwd_q_partner, view 'counters'), asked again in
            every round (one ticket at a time); the values of the last answer until then, {} before the first """
        if not call:
            return {}
        if not self._p_counter_ticket:
            def came(ok, _error, value=None):
                self._p_counter_ticket = 0
                if self._conn_closed or not ok or not hasattr(value, 'get'):
                    return
                got = value.get('partner')
                self._p_counters = {str(value.get('call', '')): dict(got)} if hasattr(got, 'get') else {}
            self._p_counter_ticket = 1                  # an answer at once (stand-in) clears it in came()
            ticket = bbs_async_snap.ask_soon(self._root_win, 'bbs.fwd_q_partner', came, call=call, view='counters')
            if self._p_counter_ticket:
                self._p_counter_ticket = ticket if ticket > 0 else 0
        return self._p_counters.get(call, {})

    def _partner_rows(self, view: str, call: str, bbs_var) -> list:
        """ TW-P147-3: the partner's queue / next queue in pages (bbs.fwd_q_partner), read again when the
            partner, the view or its counts changed; the rows read last until then """
        if not call:
            return []
        name = 'next_q' if view == VIEW_NEXT_Q else 'queue'
        key = (call, name, bbs_var.get('queue_n'), bbs_var.get('next_n'), bbs_var.get('queue_bytes'))
        if key != self._p_key:
            self._p_key = key
            self._p_rows[name] = []

            def done(rows, _page, k=key):
                if k == self._p_key:
                    self._p_rows[name] = [tuple(row) for row in rows]
                    self._update_route_table()
            self._p_reader.start({'call': call, 'view': name}, done=done)
        return self._p_rows.get(name, [])

    @staticmethod
    def _partner_conn_row(ent) -> tuple:
        duration = conv_timestamp_delta(ent.get('duration')) if ent.get('disco', False) else "--:--:--"
        return (date_fmt.de_str(ent.get('time')), ent.get('port_id', -1), ent.get('typ', ''), duration,
                format_number(ent.get('tx_bytes_n', 0)), format_number(ent.get('rx_bytes_n', 0)),
                '>'.join(ent.get('via', [])))

    def _partner_menu_at(self, event):
        if not self._bbs_sel_var.get():
            return
        popup_menu(self._partner_menu, event.x_root, event.y_root)     # the shared helper (X11 keeps its grab)

    def _show_in_audit(self):
        """ BBS -> audit (sketch 5): the route audit on its area 'BBS routes', filtered to the partner shown """
        call = self._bbs_sel_var.get()
        if call:
            show_in_route_audit(self._root_win, call)

    ###########################################
    # Statistic tab: per partner / connection history
    def _stat_view_id(self) -> str:
        text = self._stat_view_var.get()
        return next((k for k, v in self._stat_view_names.items() if v == text), STAT_PARTNER)

    def _show_stat_view(self, view=None, read=True):
        view = view or self._stat_view_id()
        self._stat_view_var.set(self._stat_view_names[view])
        for key, box in self._stat_views.items():
            if key == view:
                box.pack(side='top', fill='both', expand=True)
            else:
                box.pack_forget()
        if read:
            self._update_stat_tab()

    def _update_stat_tab(self):
        if self._stat_view_id() == STAT_HIST:
            self._update_conn_his()
        else:
            self._update_stat_tree()

    def _fill_if_changed(self, tree, rows) -> bool:
        """ R46: the Next-Q / FWD-Q lists of a BBS were rebuilt every second - selection and scrolling jumped; now
            only when their rows changed, and the selected rows stay selected """
        rows = [tuple(row) for row in rows]
        key = str(tree)
        if self._shown_rows.get(key) == rows:
            return False
        selected = {tuple(tree.item(i, 'values')) for i in tree.selection()}
        top = tree.yview()[0]
        for i in tree.get_children():
            tree.delete(i)
        keep = []
        for row in rows:
            iid = tree.insert('', 'end', values=row)
            if tuple(tree.item(iid, 'values')) in selected:
                keep.append(iid)
        if keep:
            tree.selection_set(keep)
        tree.yview_moveto(top)
        self._shown_rows[key] = rows
        return True

    def _update_tree(self):
        for i in self._tree.get_children():
            self._tree.delete(i)
        for ret_ent in self._tree_data:
            if ret_ent[1]:
                self._tree.insert('', 'end', values=ret_ent[0], image=ret_ent[1])
            else:
                self._tree.insert('', 'end', values=ret_ent[0])

    def _update_fwdQ_tree(self, force_update=False):
        # R46 (KOORDINATION>BBS-71): the DB filters by flag, and the list is read every FWD_Q_POLL_S seconds, not every
        # second (the window stays open for days, the queue table keeps its history)
        now = time.monotonic()
        active_only = self._fwd_q_filter_var.get() == 'active'
        if force_update or now - self._fwd_q_polled >= FWD_Q_POLL_S:
            self._fwd_q_polled = now
            call_soon(self._root_win, 'bbs.fwd_queue_load', active_only=active_only)    # DB: worker, no wait
        # TW-P147-3: the loaded table in pages, newest first; a new round when the table was built again (its
        # version), at every poll without versions, at once for a filter change or a delete
        version = ui_access.snapshot_version(self._root_win, 'bbs.fwd_queue')
        due = version != self._q_version if version else now == self._fwd_q_polled
        if not (force_update or due) or (self._q_reader.busy and not force_update):
            return                                      # a filter change or a delete starts a new round at once
        self._q_version = version
        shown = self._q_shown

        def on_page(rows, page):
            this = (bool(page.get('active_only')), page.get('ts'))
            if this[0] != active_only or not this[1]:
                return False                            # the load of this filter is not there yet
            if this == shown and not force_update:
                return False                            # the table shown: nothing new
            if not self._data and rows:
                self._show_queue(rows, force_update, self._q_reader.notes)  # the first page at once
            return True

        def done(rows, page):
            self._q_shown = (bool(page.get('active_only')), page.get('ts'))
            self._show_queue(rows, force_update, self._q_reader.notes)
        self._q_reader.start({'newest_first': True}, on_page=on_page, done=done)

    def _show_queue(self, rows, force_update=False, notes=()):
        """ GUI-281: each row gets the note of bbs.fwd_queue_page (T3: refused_by / rerouted_from) as its 13th field """
        notes = list(notes or ())
        data = [list(row)[:12] + [notes[i] if i < len(notes) and isinstance(notes[i], dict) else {}]
                for i, row in enumerate(rows)]
        if self._data != data or force_update:
            self._data = data
            self._format_tree_data()
            self._update_tree()
            last_sort = self._last_sort.get(str(self._tree))
            if last_sort:
                self._rev_ent = not self._rev_ent
                self._sort_entry(self._tree, last_sort)

    def _format_tree_data(self):
        self._tree_data = []
        active_filter = self._fwd_q_filter_var.get()
        for el in self._data:
            if el[10] == 'DL':
                continue
            if all((
                active_filter == 'active',
                el[10] not in ['F', 'S=', 'SW', '$']
            )):
                continue
            if active_filter == GIVEN_UP_FILTER and el[10] not in GIVEN_UP_FLAGS:
                continue                                # R83: only what 'Offer again' can take

            image = self._fwd_Q_icon_tab.get(el[10], None)

            from_call = f"{el[2]}@{el[3]}"
            to_call   = f"{el[4]}@{el[5]}"
            self._tree_data.append(
                ((
                    f'{el[0]}',
                    f'{el[1]}',
                    f'{from_call}',
                    f'{to_call}',
                    f'{el[6]}',   # fwd BBS
                    f'{el[7]}',   # typ
                    f'{el[8]}',   # sub
                    f'{el[9]}',   # size
                    f'{el[10]}{t346.note_mark(el[12])}',  # flag (GUI-281: MARK when rerouted)
                    f'{el[11]}',  # tx-time
                ), image))

    ##########################
    # Connection History
    def _read_conn_his(self):
        """ (end, new entries) of the connection history, None if there is nothing to read. Through the facade
            query mh.conn_hist (DEV-Statistik): pages of at most 500 by sequence number, a new gen (reset) clears
            the table and reads again from 0 """
        since, entries = self._old_conn_hist_len, []
        for _ in range(CONN_HIST_PAGES):
            page = ui_access.core_query(self._root_win, CONN_HIST_QUERY, since=since)
            if not hasattr(page, 'get'):
                return None
            if page.get('gen') != self._conn_hist_gen:
                self._clear_conn_his()
                self._conn_hist_gen = page.get('gen')
                if since:
                    since, entries = 0, []
                    continue
            entries.extend(conn_hist_entry(ent) for ent in page.get('entries') or ())
            since = int(page.get('seq') or 0)
            if not page.get('more'):
                break
        return since, entries

    def _update_conn_his(self):
        """ PRIO 98 (R71): with a polling collector the pages come over query_async, one ticket at a time, the
            next page asked when one came; the table is filled when the last came. A stand-in without one (tests,
            a client without query_async) reads at once as before """
        if bbs_async_snap._async_ok(self._root_win):      # one switch for the window (tests patch it there)
            if not self._conn_ticket and not self._conn_closed:
                self._ask_conn_page(self._conn_round, self._old_conn_hist_len, [], CONN_HIST_PAGES)
            return
        got = self._read_conn_his()
        if got is not None:
            self._apply_conn_his(*got)

    def _ask_conn_page(self, rnd: int, since: int, entries: list, left: int):
        def came(ok, _error, page=None):
            self._conn_ticket = 0
            if self._conn_closed or rnd != self._conn_round or not ok or not hasattr(page, 'get'):
                return
            if page.get('gen') != self._conn_hist_gen:
                self._clear_conn_his()
                self._conn_hist_gen = page.get('gen')
                if since:
                    if left > 1:
                        self._ask_conn_page(rnd, 0, [], left - 1)
                    return
            entries.extend(conn_hist_entry(ent) for ent in page.get('entries') or ())
            seq = int(page.get('seq') or 0)
            if page.get('more') and left > 1:
                self._ask_conn_page(rnd, seq, entries, left - 1)
                return
            self._apply_conn_his(seq, entries)
        self._conn_ticket = int(ui_access.core_query_async(self._root_win, CONN_HIST_QUERY, came, since=since) or 0)

    def _drop_conn_ask(self):
        """ an open page ask is stale (filter reset, closing): cancelled, its answer would change nothing """
        self._conn_round += 1
        if self._conn_ticket:
            ui_access.core_query_cancel(self._root_win, self._conn_ticket)
            self._conn_ticket = 0

    def _apply_conn_his(self, end: int, new_entries: list):
        if end == self._old_conn_hist_len and not new_entries:
            return
        port_filter_var = self._port_filter_var.get()
        typ_filter_var  = self._typ_filter_var.get()
        n = 0
        for ent in new_entries:  # Reversed, um neueste zuerst einzufügen
            ent: dict
            port = ent.get('port_id', -1)
            typ  = ent.get('typ', '')
            if typ not in (CLI_TYP_BOX, CLI_TYP_TASK_FWD):
                continue
            self._conn_entries.append(ent)

            if port_filter_var and port_filter_var != str(port):
                continue

            if typ_filter_var and typ != {
                'FWD': CLI_TYP_TASK_FWD,
            }.get(typ_filter_var, typ_filter_var):
                continue

            image_typ = str(ent.get('image_typ', ''))
            image = self._conn_typ_icon_tab.get(image_typ, None)
            tags = ()  # Optional: tags = ('disco',) if ent.disco else ()

            # Formatiere Dauer (dauer: Time)
            if ent.get('disco', False):
                duration_str = conv_timestamp_delta(ent.get('duration'))
            else:
                duration_str = "--:--:--"

            # Formatiere Startzeit (time: Duration)
            time_str = date_fmt.de_str(ent.get('time'))

            ent_values = (
                ent.get('ch_id', 0),  # channel
                ent.get('from_call', ''),  # call (To)
                ent.get('own_call', ''),  # own_call (Station)
                port,  # port
                ent.get('distance', -1),  # Distance
                ent.get('locator', ''),
                typ,  # typ
                '>'.join(ent.get('via', [])),
                duration_str,  # dauer (Time)
                format_number(ent.get('tx_bytes_n', 0)),  #
                format_number(ent.get('rx_bytes_n', 0)),  #
                format_number(ent.get('tx_pack_n', 0)),  #
                format_number(ent.get('rx_pack_n', 0)),  #
                time_str,  # time (Duration)
            )
            if image:
                iid = self._conn_his_tab.insert('', 0, values=ent_values, tags=tags, image=image)
            else:
                iid = self._conn_his_tab.insert('', 0, values=ent_values, tags=tags)
            self._conn_his_iids.append(iid)
            n += 1
        while len(self._conn_his_iids) > CONN_HIS_MAX_ROWS:
            self._conn_his_tab.delete(self._conn_his_iids.popleft())

        self._update_conn_hist_label(n)
        self._old_conn_hist_len = end

    def _sort_conn_his(self, flag: str):
        # Thanks Grok-AI
        # Alle Einträge aus dem Treeview holen
        items = [(self._conn_his_tab.set(k, flag), k) for k in self._conn_his_tab.get_children('')]

        # Sortierfunktion basierend auf Flag definieren
        def sort_key(item):
            value = item[0]
            if flag == 'channel':
                return int(value) if value else 0
            elif flag == 'port':
                return int(value) if value else -1
            elif flag == 'dist':
                # R46: distances are floats ('123.4'): int() raised and the column did not sort
                try:
                    return float(value)
                except ValueError:
                    return -1.0
            elif flag == 'dauer':
                # Dauer als Sekunden umwandeln (z.B. "--:--:--" ignorieren, sonst HH:MM:SS)
                if value == "--:--:--":
                    return 0
                try:
                    h, m, s = map(int, value.split(':'))
                    return h * 3600 + m * 60 + s
                except ValueError:
                    return 0
            elif flag == 'time':
                # Deutsches Format parsen: DD.MM.YYYY HH:MM:SS
                try:
                    return date_fmt.strptime(value, '%d.%m.%y %H:%M:%S')
                except ValueError:
                    return datetime.min  # Ungültige Zeiten ans Ende sortieren
            else:
                # Für Strings: lexikographisch, leere Strings ans Ende
                return value if value else ''

        # Sortieren
        items.sort(key=sort_key, reverse=self._rev_conn_his)

        # Richtungswechsel für nächsten Klick
        self._rev_conn_his = not self._rev_conn_his

        # Einträge neu einfügen
        for index, (val, k) in enumerate(items):
            self._conn_his_tab.move(k, '', index)

    def _clear_conn_his(self):
        for i in self._conn_his_tab.get_children():
            self._conn_his_tab.delete(i)
        self._conn_his_iids.clear()
        self._conn_entries.clear()

    def _on_filter_select(self):
        self._drop_conn_ask()
        self._clear_conn_his()
        self._old_conn_hist_len = 0
        self._update_conn_his()

    #######################################
    def _sort_entry(self, tree, col):
        """ Source: https://stackoverflow.com/questions/1966929/tk-treeview-column-sort """
        self._last_sort[str(tree)] = col

        def convert_value(val):
            try:
                return float(val)
            except (ValueError, TypeError):
                return val

        tmp = [(convert_value(tree.set(k, col)), k) for k in tree.get_children('')]
        tmp.sort(reverse=self._rev_ent)
        self._rev_ent = not self._rev_ent
        for index, (value, k) in enumerate(tmp):
            tree.move(k, '', int(index))

    def _entry_selected(self, event=None):
        self._selected_bbs     = []
        self._selected_fwdid = []
        for selected_item in self._tree.selection():
            item = self._tree.item(selected_item)
            fwd_id   = item['values'][0]
            bbs_call = item['values'][4]
            if fwd_id not in self._selected_fwdid:
                self._selected_fwdid.append(fwd_id)
            if bbs_call not in self._selected_bbs:
                self._selected_bbs.append(bbs_call)
        self._show_note()

    def _show_note(self):
        """ GUI-281 (BBS T3): the reroute of the one chosen row in words; nothing for none or several """
        text = ''
        if len(self._selected_fwdid) == 1:
            fwd_id = str(self._selected_fwdid[0])
            rows = [(str(el[1]), str(el[6]), el[12]) for el in self._data if len(el) > 12]
            for el in self._data:
                if len(el) > 12 and str(el[0]) == fwd_id:
                    text = t346.note_text(el[12], el[10], str(el[1]), rows, self._getTabStr)
                    break
        try:
            self._note_label.configure(text=text)
        except (AttributeError, tk.TclError):
            pass    # closed meanwhile: nothing to show

    # ---- GUI-281: BBS T4 / T6 dialogs (one each per window, a second click lifts it)
    def _dialog(self, attr: str, make):
        old = getattr(self, attr, None)
        try:
            if old is not None and old.winfo_exists():
                old.lift()
                return old
        except tk.TclError:
            pass    # closed meanwhile: nothing to show
        dlg = make()
        setattr(self, attr, dlg)
        return dlg

    def open_wp_ask(self):
        from gui.bbs_gui.guiBBS_wp_ask import WpAskDialog
        return self._dialog('_wp_dialog', lambda: WpAskDialog(self, self._root_win, partners=self._partner_calls))

    def open_noroute_hints(self):
        from gui.bbs_gui.guiBBS_noroute import NorouteHintsDialog
        return self._dialog('_nr_dialog', lambda: NorouteHintsDialog(
            self, self._root_win, subjects=lambda: t346.subjects_of(self._data, 1, 8)))

    def _partner_calls(self) -> list:
        """ the forward partners this window knows (statistic rows, queue rows) for the WP dialog """
        calls = [str(row[0]).upper() for row in self._s_rows if row]
        calls += [str(el[6]).upper() for el in self._data if len(el) > 6]
        return sorted({c for c in calls if c and c != 'NONE'})

    def _reoffer(self):
        """ R83 user finding: 'Offer again' for the chosen rows that were given up (EL / EO / EE); others stay """
        chosen = {str(f) for f in self._selected_fwdid}
        fwd_ids = sorted({str(el[0]) for el in self._data if len(el) > 10 and str(el[0]) in chosen
                          and el[10] in GIVEN_UP_FLAGS})
        if not fwd_ids:
            return False
        call_soon(self._root_win, 'bbs.fwd_q_reoffer', fwd_ids=fwd_ids)
        self._update_fwdQ_tree(force_update=True)
        return True

    def _del_fwd_id(self):
        if not self._selected_fwdid:
            return
        # PRIO 98 (R71): the clicks send over call_async (call_soon), no wait for the job id; the snapshot follows
        call_soon(self._root_win, 'bbs.fwd_q_delete', fwd_ids=[str(f) for f in self._selected_fwdid],
                  calls=[str(c) for c in self._selected_bbs])
        self._selected_fwdid = []
        self._selected_bbs   = []
        self._update_fwdQ_tree(force_update=True)

    def _do_fwd_to(self):
        bbs_call = self._get_bbs_tab()
        if not bbs_call:
            return
        self._start_watch.start([bbs_call], self._show_fwd_result)

    def _do_fwd(self):
        if not self._selected_bbs:
            self._do_fwd_all()
            return
        self._start_watch.start([str(c) for c in self._selected_bbs], self._show_fwd_result)

    def _do_fwd_all(self):
        """ every partner with outgoing connect (as BBS.fwd_start_all); PRIO 98: the list over query_async """
        partner_rows_soon(self._root_win,
                          lambda rows: self._start_watch.start(pick_calls(rows, True), self._show_fwd_result))

    def _show_fwd_result(self, results: dict):
        self.fwd_info.configure(text=result_text(results, self._getTabStr).replace('\n', '   ·   '))

    def _do_timeout_reset(self):
        bbs_call = self._get_bbs_tab()
        if bbs_call:
            call_soon(self._root_win, 'bbs.timeout_reset', call=bbs_call)

    def _do_block_reset(self):
        port = self._port_sel_var.get()
        try:
            port_id = int(port)
        except ValueError:
            return
        call_soon(self._root_win, 'bbs.port_block_reset', port_id=port_id)

    ###############################
    def _reset_fwd_statistic(self):
        if messagebox.askokcancel(title=self._getTabStr('msg_box_delete_data'),
                                  message=self._getTabStr('msg_box_delete_data_msg'),
                                  parent=self):
            call_soon(self._root_win, 'bbs.statistic_reset')     # the snapshot follows (bbs_changed)

    ###############################
    #
    def _get_bbs_tab(self):
        """ the partner chosen in the routes tab ('' if none) """
        call = self._bbs_sel_var.get()
        return call if call in self._partner_ports else ''

    ###########################################
    #
    def _on_mainTab_change(self, event=None):
        try:
            current = self._tabctl.select()
        except tk.TclError:
            return
        self._tabctl_i = next((k for k, f in self._tab_frames.items() if str(f) == str(current)), TAB_QUEUE)

    def _close_panel(self):
        """ the readers and asks of the tabs stop (the host closes) """
        self._conn_closed = True
        self._drop_conn_ask()
        self._start_watch.close()
        self._snap_state.close()
        self._q_reader.close()
        self._p_reader.close()
        self._s_reader.close()
        if self._p_counter_ticket > 0:
            ui_access.core_query_cancel(self._root_win, self._p_counter_ticket)
        self._p_counter_ticket = 0


class BBS_fwd_Q(FwdQPanel, tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        self._init_vars(root_win)
        ###################################
        self.title(self._getTabStr('fwd_list'))
        self.style = self._root_win.style
        # self.geometry("1250x700")
        # R66 (GUI-2>BBS-12): 1430 px wide stuck out 150 px on a 1280 screen; the content fits at 1280
        width, x, y = start_geometry(self.winfo_screenwidth(), self._root_win.main_win.winfo_x(),
                                     self._root_win.main_win.winfo_y())
        self.geometry(f"{width}x{START_HEIGHT}+{x}+{y}")
        self.protocol("WM_DELETE_WINDOW", self._close)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        ##########################################################################################
        # Tab-ctl - PRIO 87 R4 (N166, user 26.12.): three tabs, switches instead of sub tabs (they grew with the
        # partners and did not fit at 1280): Queue, Routes (port and partner chosen, was one tab per port and BBS),
        # Statistic (per partner / connection history)
        root_frame   = ttk.Frame(self, borderwidth=10)
        root_frame.pack(side='top', fill='both', expand=True)
        self._make_info(root_frame)
        self._tabctl = ttk.Notebook(root_frame)
        self._tabctl.bind("<<NotebookTabChanged>>", self._on_mainTab_change)
        self._tabctl.pack(side='top', fill='both', expand=True)

        tree_frame  = ttk.Frame(self._tabctl)
        route_frame = ttk.Frame(self._tabctl)
        stat_frame  = ttk.Frame(self._tabctl)
        self._tabctl.add(tree_frame, text=self._getTabStr('fwd_list'))
        self._tabctl.add(route_frame, text=self._getTabStr('bbs_fwdw_partner'))
        self._tabctl.add(stat_frame, text=self._getTabStr('statistic'))
        self._init_panel({TAB_QUEUE: tree_frame, TAB_ROUTES: route_frame, TAB_STAT: stat_frame})
        self._init_menubar()
        self._root_win.toplevel_manager.BBS_fwd_q_list = self
        self.tasker()

    ##################################################
    def _init_menubar(self):
        menubar = Menu(self, tearoff=False)
        self.config(menu=menubar)
        MenuVerb = Menu(menubar, tearoff=False)
        MenuVerb.add_command(label=self._getTabStr('del_all'), command=lambda : self._reset_fwd_statistic())
        menubar.add_cascade(label=self._getTabStr('statistic'), menu=MenuVerb, underline=0)

    def _close(self):
        self._close_panel()
        self._root_win.toplevel_manager.BBS_fwd_q_list = None
        self.destroy()


class FwdQEmbed(FwdQPanel, ttk.Frame):
    """ PRIO 120 cut 2: the tabs in the BBS window - frames of its Operation notebook, the info line under them;
        select(tab_frame) is the host's way to show a tab (a jump to a partner) """
    _READ_AT_START = False          # a tab reads when it comes to the front, not when the window opens

    def __init__(self, master, root_win, frames: dict, info_parent, select):
        ttk.Frame.__init__(self, master)
        self._init_vars(root_win)
        self._select_host = select
        self._make_info(info_parent)
        self._init_panel(frames)

    def _select_frame(self, frame):
        self._select_host(frame)

    def busy(self) -> bool:
        """ PRIO 176: a page read of the tabs is out """
        readers = (self._q_reader, self._p_reader, self._s_reader)
        return any(getattr(r, 'busy', False) for r in readers) or self._conn_ticket > 0 \
            or self._p_counter_ticket > 0

    def close(self):
        self._close_panel()
