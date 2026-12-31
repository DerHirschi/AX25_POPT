""" Converse window (CONVERSE>KOORDINATION-56, variant B of N118): a tree on the left (host links with
one node per partner, channels with one node per channel, destinations, users, rights, protection,
statistics, trace), the details on the right. Menu 'Network' (DEV-GUI), ToplevelManager.open_converse_win().

Everything from the core is read by model.Poller in a thread of its own; actions run in short daemon
threads too: the Tk thread takes no core lock. Buttons that need sysop rights carry a lock; red ones
cut something off (disconnect, kick, ban, reconnect all). What goes to other hosts (topic, mode, op,
kick, a line to a channel) is shown once per window before it is sent.
The trace hides user texts (decision F4): in the window and in a saved file alike; memory only,
emptied on close.
"""
import logging
from collections.abc import Mapping
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog

from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from gui.converse_win import model
from gui.guiMain.ui_access import core_call, core_call_result, core_query_then
from gui.gui_classes.guiCL_row_menu import RowMenu, station_monitor_entry, userdb_entry
from gui.gui_classes.guiCL_flow import FlowColumns, side_by_side
from gui.gui_classes.guiCL_tooltip import CellTip, Tooltip
from gui.guiToplevelBase import PoPTToplevel

REFRESH_MS = 2000


def rows_to_select(kept: list, rows: list) -> set:
    """ R47: indices of the new rows that keep the old selection. A kept row (its cells as strings)
    is found again by all its cells; if they changed, by its first cell, but only when that is unique
    (filter and ban rows start with their kind, so the first cell alone picked the wrong row) """
    texts = [tuple(str(v) for v in row) for row in rows]
    ret = set()
    for old in kept:
        if old in texts:
            ret.add(texts.index(old))
            continue
        same_first = [i for i, row in enumerate(texts) if row and old and row[0] == old[0]]
        if len(same_first) == 1:
            ret.add(same_first[0])
    return ret
TRACE_MS   = 500
DANGER     = 'CwDanger.TButton'

LINK_COLS  = (('cv_name', 90), ('cv_call', 90), ('cv_mode', 120), ('cw_col_state', 150), ('cw_col_since', 60),
              ('cw_col_tries', 80), ('cw_col_ping', 95), ('cw_col_lines', 90), ('cw_col_bytes', 120),
              ('cw_col_dropped', 70), ('cw_col_users', 60), ('cw_col_reason', 200))
HIST_COLS  = (('cw_col_time', 80), ('cw_col_event', 160), ('cw_col_reason', 220))
COND_COLS  = (('cw_col_since', 80), ('cw_col_problem', 380))
BEHIND_COLS = (('cv_name', 160), ('cw_col_rtt', 140), ('cw_col_rev', 120))
DEST_COLS  = (('cw_col_dest', 120), ('cw_col_via', 120), ('cw_col_rtt', 120), ('cw_col_rev', 120))
REM_COLS   = (('cv_name', 120), ('cw_col_host', 120), ('cw_col_channels', 160), ('cw_col_via', 120),
              ('cw_col_away', 70))
USER_COLS  = (('cv_call', 100), ('cw_col_nick', 120), ('cw_col_channels', 160), ('cw_col_idle', 70),
              ('cw_col_away', 70), ('cw_col_lines', 90), ('cw_col_dropped', 70))
CHAN_COLS  = (('cw_col_number', 70), ('cw_col_flags', 80), ('cw_col_members', 90), ('cw_col_topic', 260),
              ('cw_col_topic_by', 170))
MEMBER_COLS = (('cv_name', 120), ('cw_col_host', 120), ('cw_col_op', 50), ('cw_col_idle', 70), ('cw_col_away', 70))
STAT_COLS  = (('cw_col_value_of', 260), ('cw_col_value', 200))
ADMIN_COLS = (('cv_call', 140),)
CHANOP_COLS = (('cv_call', 120), ('cw_bk_channel', 80))
FILTER_COLS = (('cw_col_kind', 110), ('cw_col_pattern', 200), ('cw_col_dir', 100), ('cw_col_action', 100),
               ('cw_col_switch', 70))
BAN_COLS   = (('cw_col_kind', 100), ('cw_col_value', 140), ('cw_col_ends', 100), ('cw_col_reason', 220))
FILTER_KINDS = (('word', 'cw_fk_word'), ('regex', 'cw_fk_regex'), ('len', 'cw_fk_len'), ('ctrl', 'cw_fk_ctrl'))
FILTER_DIRS  = (('both', 'cw_fd_both'), ('from_net', 'cw_fd_from_net'), ('to_net', 'cw_fd_to_net'),
                ('all', 'cw_fd_all'))
FILTER_ACTS  = (('drop', 'cw_fa_drop'), ('count', 'cw_fa_count'))
BAN_KINDS    = (('call', 'cw_bk_call'), ('host', 'cw_bk_host'), ('channel', 'cw_bk_channel'))
PAGES = ('schema', 'links', 'link', 'channels', 'chan', 'dests', 'users', 'rights', 'guard', 'stats', 'trace')
TREE_KEYS = ('cw_tab_schema', 'cw_tab_links', 'cw_channels', 'cw_tab_dests', 'cw_local_users', 'cw_node_rights', 'cw_node_guard',
             'cw_tab_stats', 'cw_tab_trace')
CHANNEL_SAMPLE = 32767
# 470: the link page with its key figures in one column and 10 % wider fonts (GUI-2, KOORDINATION>CONVERSE-45)
MIN_SIZE = (760, 470)


def lock_image(master):
    """ Small drawn lock (no emoji: some fonts show a box): 'needs sysop/admin' """
    rows = ('...####...', '..#....#..', '.#......#.', '.#......#.', '##########', '##########',
            '####..####', '####..####', '#####.####', '##########', '##########')
    img = tk.PhotoImage(master=master, width=10, height=len(rows))
    for y, row in enumerate(rows):
        for x, c in enumerate(row):
            if c == '#':
                img.put('#806020', (x, y))
    return img


_NAV_WIDTH = {}                 # P147-8: font key -> width of the navigation (ConverseWin._nav_width)

class ConverseWin(PoPTToplevel):

    def __init__(self, root_win, source=None, start=None):
        """ source: callable -> model.collect() picture (tests); start(target): how the poller runs
        a read (tests: at once; default: a daemon thread) """
        tr = root_win_tr()
        super().__init__(root_win, title=tr('cw_title'), size=(1180, 680), manager_attr='converse_win')
        self.minsize(*MIN_SIZE)
        self._tr = tr
        self._root_win = root_win
        # R64: the picture over the facade (converse.win_state); source: a stand-in of tests
        self._poller = model.Poller(source, start=start) if source else StatePoller(self)
        self._data = None
        self._selected = ''             # partner of the link page
        self._channel = None            # channel of the channel page
        self._page = ''
        self._send_ok = False           # the sysop confirmed sending to other hosts (once per window)
        self._rates_shown = {}          # rate values last put into the fields
        self._result = None             # (name, ok, text, plain) of the last action, from its thread
        self._trace = model.TraceBuffer()
        self._trace_shown = 0
        self._ltrace_shown = 0
        self._ltrace_name = ''
        self._trace_seq = 0             # R64: last sequence number of converse.trace read
        self._trace_asking = False      # a converse.trace query is on its way
        self._trace_sel = ''            # C2: link of the trace filter ('' = all), kept while it is out of the buffer
        self._pending = {}              # C1: key -> (list, time) of an action not yet in the picture
        self._after_id = None
        self._trace_after = None
        self._closed = False
        self._lock_img = lock_image(self)
        ttk.Style(self).configure(DANGER, foreground='#b00000')
        try:
            self._build()
            self._row_menus = self._call_menus()
            self._show_page('links')
        except Exception:
            # R47 P2: the window registered itself already; a half built one must not stay (the next
            # open would only lift it)
            self.destroy_win()
            raise
        self._after_id = self.after(50, self._refresh)

    ##########################################################
    def _build(self):
        # the status line first: when the height is short the tables shrink, the status line is never cut
        bottom = ttk.Frame(self)
        bottom.pack(side='bottom', fill='x', padx=6, pady=(0, 4))
        outer = ttk.Frame(self)
        outer.pack(fill='both', expand=True, padx=4, pady=4)
        self._nav = ttk.Treeview(outer, show='tree', selectmode='browse')
        self._nav.column('#0', width=self._nav_width(), stretch=False)
        self._nav.pack(side='left', fill='y')
        self._nav.bind('<<TreeviewSelect>>', self._on_nav)
        self._body = ttk.Frame(outer)
        self._body.pack(side='left', fill='both', expand=True, padx=(6, 0))
        self._pages = {}
        for name in PAGES:
            self._pages[name] = getattr(self, f'_build_{name}')(self._body)
        # GCV-20: named as the note of the other windows (unread_note.NOTE_NAME) - its refusal text is that note
        self._state = ttk.Label(bottom, anchor='w', name='gcv20_unread_note')
        self._state.pack(side='left')
        self._action = ttk.Label(bottom, anchor='w')
        self._action.pack(side='left', fill='x', expand=True, padx=12)
        self._sync_nav()

    def _nav_width(self) -> int:
        """ Fixed: the longest node name of all languages (and the widest channel node). P147-8: about 530 texts
            measured - once per font (family, size, weight ...), not at every window build """
        font = tkfont.nametofont('TkDefaultFont')
        key = tuple(sorted(font.actual().items()))
        if key not in _NAV_WIDTH:
            _NAV_WIDTH.clear()          # one font at a time: a new size (fit test, +10 %) measures again
            _NAV_WIDTH[key] = self._nav_width_measured(font)
        return _NAV_WIDTH[key]

    @staticmethod
    def _nav_width_measured(font) -> int:
        from cfg.string_tab_converse import STR_TABLE_CONVERSE
        texts = [t for k in TREE_KEYS for t in STR_TABLE_CONVERSE[k]]
        widest = max(font.measure(t) for t in texts)
        child = max(font.measure(t.format(CHANNEL_SAMPLE)) for t in STR_TABLE_CONVERSE['cw_node_channel'])
        child = max(child, font.measure('w' * 10))      # partner names (a-z 0-9 . -), 15 chars mostly narrow
        return max(widest + 24, child + 44)

    def _call_menus(self) -> list:
        """ PRIO 67 stage 2: host links and local users get 'open in user DB' and 'station monitor' on the
        call; copy cell / row(s) come from the base menu. """
        root = self._root_win
        entries = [userdb_entry(root, 'cv_call'),          # P149: greyed for a call without entry
                   station_monitor_entry(root, 'cv_call')]
        return [RowMenu(frame.tree, entries, self._tr) for frame in (self._links, self._users)]

    def _table(self, parent, cols, height=6, title_key=''):
        frame = ttk.Frame(parent)
        if title_key:
            label = ttk.Label(frame, text=self._tr(title_key))
            label.pack(anchor='w')
            frame.title_label = label
        tree = ttk.Treeview(frame, columns=[k for k, _w in cols], show='headings', height=height,
                            selectmode='browse')
        for key, width in cols:
            tree.heading(key, text=self._tr(key), anchor='w')
            tree.column(key, width=width, minwidth=40, anchor='w', stretch=True)
        bar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        tree.pack(side='left', fill='both', expand=True)
        # the columns share the width of the table: at 1280x720 the 12 columns of the host links (1225 px) were
        # 152-168 px wider than the table and the right ones cut off unseen (GUI-2 tree fit R45)
        tree.bind('<Configure>', lambda e: self._fit_columns(tree, cols, e.width - 4), add='+')   # border
        frame.tree = tree
        return frame

    @staticmethod
    def column_widths(cols, avail: int, least: int = 40) -> list:
        """ widths of cols [(key, width)] scaled to avail px, none below least; pure (tests) """
        total = sum(w for _k, w in cols)
        if avail <= 1 or total <= 0:
            return [w for _k, w in cols]
        widths = [max(least, int(w * avail / total)) for _k, w in cols]
        while sum(widths) > avail and any(w > least for w in widths):
            i = widths.index(max(widths))           # too wide by the minimum widths: take it from the widest
            widths[i] -= min(widths[i] - least, sum(widths) - avail)
        return widths

    @staticmethod
    def _fit_columns(tree, cols, width: int):
        try:
            for (key, _w), new in zip(cols, ConverseWin.column_widths(cols, width)):
                tree.column(key, width=new)
        except tk.TclError:
            pass                                    # closed meanwhile

    def _button(self, parent, key, command, lock=False, danger=False):
        kw = dict(image=self._lock_img, compound='left') if lock else {}
        return ttk.Button(parent, text=self._tr(key), command=command, style=DANGER if danger else 'TButton', **kw)

    @staticmethod
    def _flow(parent, gap=6):
        """ FlowColumns whose groups wrap with the width (minimum size, KOORDINATION>CONVERSE-45);
        make the groups as children of flow.frame, add() them, then call flow.start() """
        flow = FlowColumns(parent, gap=gap, vgap=2)
        flow.frame.bind('<Configure>', lambda e: flow.reflow(e.width), add='+')
        flow.start = lambda: flow.reflow(10 ** 4)
        return flow

    @staticmethod
    def _figures(parent, columns=3):
        """ Frame for (label, value) pairs in at most `columns` pairs per row: fewer when the width is short
        (minimum size of the window, GUI-2 / KOORDINATION>CONVERSE-45) """
        frame = ttk.Frame(parent)
        frame.cells = []
        frame.columns = frame.max_columns = columns
        for c in range(columns):
            frame.columnconfigure(2 * c + 1, weight=1)
        frame.bind('<Configure>', lambda e: ConverseWin._fit_figures(frame, e.width), add='+')
        return frame

    @staticmethod
    def figure_columns(sizes, avail: int, most: int) -> int:
        """ Pairs per row: the most (up to `most`) whose widest name and value per column fit avail.
        sizes: [(name px, value px)] in order; pure (tests) """
        for cols in range(most, 1, -1):
            need = sum(max(n for n, _v in sizes[c::cols]) + 6 + max(v for _n, v in sizes[c::cols]) + 16
                       for c in range(min(cols, len(sizes))))
            if need <= avail:
                return cols
        return 1

    @staticmethod
    def _grid_figures(frame):
        for i, (name, value) in enumerate(frame.cells):
            row, col = divmod(i, frame.columns)
            name.grid(row=row, column=2 * col, sticky='w', padx=(0, 6))
            value.grid(row=row, column=2 * col + 1, sticky='w', padx=(0, 16))

    @staticmethod
    def _fit_figures(frame, width: int):
        if width <= 1 or not frame.cells:
            return
        sizes = [(n.winfo_reqwidth(), v.winfo_reqwidth()) for n, v in frame.cells]
        cols = ConverseWin.figure_columns(sizes, width, frame.max_columns)
        if cols != frame.columns:
            frame.columns = cols
            ConverseWin._grid_figures(frame)

    @staticmethod
    def _set_figures(frame, pairs):
        while len(frame.cells) < len(pairs):
            i = len(frame.cells)
            row, col = divmod(i, frame.columns)
            name = ttk.Label(frame, anchor='w')
            value = ttk.Label(frame, anchor='w')
            name.grid(row=row, column=2 * col, sticky='w', padx=(0, 6))
            value.grid(row=row, column=2 * col + 1, sticky='w', padx=(0, 16))
            frame.cells.append((name, value))
        for i, (name, value) in enumerate(frame.cells):
            label, text = pairs[i] if i < len(pairs) else ('', '')
            name.configure(text=f'{label}:' if label else '')
            value.configure(text=text)
        if frame.columns < frame.max_columns:
            frame.columns = frame.max_columns       # longer or shorter texts: fit again from the most
            ConverseWin._grid_figures(frame)
        ConverseWin._fit_figures(frame, frame.winfo_width())

    # B0: all links
    def _build_schema(self, parent):
        """ Network plan (N140): the frame and the model of the detail schema D3 (gui/schema/detail_frame.py,
        detail_converse.py), a channel filter in its toolbar """
        from gui.schema.detail_frame import DetailSchemaFrame, LABEL_MIN_WIDTH
        tab = ttk.Frame(parent)
        self._schema = DetailSchemaFrame(tab, self._tr, on_goto=self._schema_goto, label_min_width=LABEL_MIN_WIDTH)
        self._schema.pack(fill='both', expand=True)
        ttk.Label(self._schema.bar, text=self._tr('cw_schema_channel')).pack(side='left')
        self._schema_chan = ttk.Combobox(self._schema.bar, width=9, state='readonly')
        self._schema_chan.pack(side='left', padx=(4, 0))
        self._schema_chan.bind('<<ComboboxSelected>>', lambda _e: self._show_schema())
        Tooltip(self._schema_chan, lambda: self._tr('cw_tip_schema_chan'))
        return tab

    def _schema_goto(self, goto):
        """ double-click on a partner: its link page """
        if goto and goto[0] == 'converse' and len(goto) > 1:
            self._goto(f'link:{goto[1]}')

    def _show_schema(self):
        from gui.schema import detail_converse
        data, tr = self._data, self._tr
        snap = (data or {}).get('snapshot', {})
        numbers = sorted({c['number'] for c in snap.get('channels', [])})
        values = [tr('cw_schema_all')] + [str(n) for n in numbers]
        if tuple(self._schema_chan.cget('values') or ()) != tuple(values):
            self._schema_chan.configure(values=values)
        if self._schema_chan.get() not in values:
            self._schema_chan.set(values[0])
        pick = self._schema_chan.get()
        channel = int(pick) if pick.isdigit() else None
        src = None if not data else {
            'hostname': data['status'].get('hostname', ''), 'partners': data['rows'],
            'links': snap.get('links'), 'dests': snap.get('dests'),
            'users': snap.get('users'), 'remote_users': snap.get('remote_users')}
        self._schema.set_view(detail_converse.build(src, tr, channel=channel))

    def _build_links(self, parent):
        tab = ttk.Frame(parent)
        self._links = self._table(tab, LINK_COLS, height=9)
        self._links.pack(fill='both', expand=True)
        self._links.tree.bind('<<TreeviewSelect>>', self._on_select)
        self._links.tree.bind('<Double-1>', lambda _e: self._goto(f'link:{self._selected}'))
        # the buttons wrap at the minimum size instead of being cut (long texts, e.g. PL /restart; GUI-2)
        flow = self._flow(tab)
        flow.frame.pack(fill='x', pady=(4, 4))
        flow.add(self._button(flow.frame, 'cw_reconnect', self._reconnect, lock=True))
        flow.add(self._button(flow.frame, 'cw_disconnect', self._disconnect, lock=True, danger=True))
        flow.add(self._button(flow.frame, 'cw_restart', self._restart, lock=True, danger=True))
        flow.start()
        self._conds = self._table(tab, COND_COLS, height=5, title_key='cw_problems')
        self._conds.pack(fill='both', expand=True)
        return tab

    # B1: one link
    def _build_link(self, parent):
        tab = ttk.Frame(parent)
        self._link_title = ttk.Label(tab, anchor='w', font='TkHeadingFont')
        self._link_title.pack(fill='x')
        self._link_figs = self._figures(tab)
        self._link_figs.pack(fill='x', pady=(2, 4))
        flow = self._flow(tab)
        flow.frame.pack(fill='x', pady=(0, 4))
        flow.add(self._button(flow.frame, 'cw_reconnect', self._reconnect, lock=True))
        flow.add(self._button(flow.frame, 'cw_disconnect', self._disconnect, lock=True, danger=True))
        flow.add(self._button(flow.frame, 'cw_ping_now', self._ping, lock=True))
        flow.start()
        sub = ttk.Notebook(tab)
        sub.pack(fill='both', expand=True)
        box = ttk.Frame(sub)
        self._ltrace_text = tk.Text(box, height=8, wrap='none', state='disabled')
        bar = ttk.Scrollbar(box, orient='vertical', command=self._ltrace_text.yview)
        self._ltrace_text.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self._ltrace_text.pack(side='left', fill='both', expand=True)
        sub.add(box, text=self._tr('cw_tab_trace'))
        self._history = self._table(sub, HIST_COLS, height=8)
        sub.add(self._history, text=self._tr('cw_sub_history'))
        self._behind = self._table(sub, BEHIND_COLS, height=8)
        sub.add(self._behind, text=self._tr('cw_sub_behind'))
        self._link_sub = sub
        return tab

    def _build_channels(self, parent):
        tab = ttk.Frame(parent)
        self._chans = self._table(tab, CHAN_COLS, height=12, title_key='cw_channels')
        self._chans.pack(fill='both', expand=True)
        self._chans.tree.bind('<Double-1>', self._chan_open)
        # the whole topic over its cut cell (Nutzer 27.12.); the channel page shows it whole as well
        CellTip(self._chans.tree, self._chan_topic_tip)
        return tab

    def _chan_topic_tip(self, row, col) -> str:
        if col != 'cw_col_topic':
            return ''
        try:
            number = int(str(row).split(':', 1)[1])
        except (IndexError, ValueError):
            return ''
        text = model.channel_topic(self._data, number)
        return text if len(text) > model.TOPIC_SHORT else ''      # not cut: the cell shows it already

    # B2: one channel
    def _build_chan(self, parent):
        tr = self._tr
        tab = ttk.Frame(parent)
        self._chan_title = ttk.Label(tab, anchor='w', font='TkHeadingFont')
        self._chan_title.pack(fill='x')
        self._chan_figs = self._figures(tab)
        self._chan_figs.pack(fill='x', pady=(2, 4))
        # the whole topic, wrapped to the width of the page (no window scroll; long topics take lines)
        self._chan_topic = ttk.Label(tab, anchor='w', justify='left')
        self._chan_topic.pack(fill='x', pady=(0, 4))
        self._chan_topic.bind('<Configure>', lambda e: self._chan_topic.configure(wraplength=max(200, e.width - 8)),
                              add='+')
        self._members = self._table(tab, MEMBER_COLS, height=5)       # R72: room for the command line (min size)
        self._members.pack(fill='both', expand=True)
        flow = self._flow(tab, gap=4)               # wraps at the minimum size (vps DejaVu)
        flow.frame.pack(fill='x', pady=(4, 0))
        flow.add(self._button(flow.frame, 'cw_give_op', self._give_op, lock=True))
        flow.add(self._button(flow.frame, 'cw_kick', self._kick_member, lock=True, danger=True))
        flow.start()
        self._build_cmd(tab)
        row = ttk.Frame(tab)
        row.pack(fill='x', pady=(4, 0))
        # buttons first: when the width is short the text field shrinks, not the buttons
        self._button(row, 'cw_say', self._say, lock=True).pack(side='right')
        self._button(row, 'cw_topic_set', self._set_topic, lock=True).pack(side='right', padx=4)
        ttk.Label(row, text=tr('cw_text')).pack(side='left', padx=(0, 4))
        self._chan_text = ttk.Entry(row, width=10)
        self._chan_text.pack(side='left', fill='x', expand=True)
        return tab

    def _build_cmd(self, tab):
        """ R72 (user wish): "Befehl: [Dropdown] Parameter: [Feld] [Senden]" - the console commands without topic
        and say (model.COMMANDS), a hint what parameter is expected, for mode the flags to tick (tooltip: their
        meaning). Sent over _console with the question and the lock as before """
        tr = self._tr
        flow = self._flow(tab, gap=10)              # two groups that wrap at the minimum size
        flow.frame.pack(fill='x', pady=(4, 0))
        cmd = ttk.Frame(flow.frame)
        ttk.Label(cmd, text=tr('cw_cmd_label')).pack(side='left', padx=(0, 4))
        texts = [tr(model.CMD_KEY[c]) for c in model.COMMANDS]
        self._cmd_var = tk.StringVar(self, value=texts[0])
        self._cmd_box = ttk.Combobox(cmd, textvariable=self._cmd_var, values=texts, state='readonly',
                                     width=max(12, min(34, max(len(t) for t in texts))))
        self._cmd_box.pack(side='left')
        self._cmd_box.bind('<<ComboboxSelected>>', lambda _e: self._cmd_changed())
        flow.add(cmd)
        par = ttk.Frame(flow.frame)
        ttk.Label(par, text=tr('cw_par_label')).pack(side='left', padx=(0, 4))
        self._par_entry = ttk.Entry(par, width=16)
        self._par_entry.pack(side='left', padx=(0, 4))
        self._par_entry.bind('<Return>', lambda _e: self._send_cmd())
        self._button(par, 'cw_cmd_send', self._send_cmd, lock=True).pack(side='left')
        flow.add(par)
        flow.start()
        under = ttk.Frame(tab)
        under.pack(fill='x')
        self._flag_box = ttk.Frame(under)
        self._flag_vars = {}
        for flag in model.FLAGS:
            var = tk.BooleanVar(self, value=False)
            btn = ttk.Checkbutton(self._flag_box, text=f'+{flag}', variable=var, style='Toolbutton',
                                  command=self._flags_ticked)
            btn.pack(side='left', padx=(0, 2))
            Tooltip(btn, lambda f=flag: self._tr(model.FLAG_KEY[f]))
            self._flag_vars[flag] = var
        self._par_hint = ttk.Label(under, anchor='w', justify='left')
        self._par_hint.pack(side='left', fill='x', expand=True, padx=(4, 0))
        self._par_hint.bind('<Configure>', lambda e: self._par_hint.configure(wraplength=max(200, e.width - 8)),
                            add='+')
        self._flag_chan = None              # the channel the ticks show (set again on a channel or command change)
        self._cmd_changed()

    def _cmd(self) -> str:
        texts = [self._tr(model.CMD_KEY[c]) for c in model.COMMANDS]
        text = self._cmd_var.get()
        return model.COMMANDS[texts.index(text)] if text in texts else model.COMMANDS[0]

    def _cmd_changed(self):
        cmd = self._cmd()
        self._par_hint.configure(text=self._tr(model.PAR_KEY[cmd]))
        self._par_entry.delete(0, 'end')
        if cmd == 'mode':
            self._flag_box.pack(side='left', before=self._par_hint)
            self._sync_flags(force=True)
        else:
            self._flag_box.pack_forget()

    def _sync_flags(self, force=False):
        """ the ticks show the flags the channel has (on a new channel or command, not while ticking) """
        if self._cmd() != 'mode' or (not force and self._flag_chan == self._channel):
            return
        self._flag_chan = self._channel
        have = model.channel_flags(self._data, self._channel)
        for flag, var in self._flag_vars.items():
            var.set(flag in have)
        self._par_entry.delete(0, 'end')

    def _flags_ticked(self):
        have = model.channel_flags(self._data, self._channel)
        wanted = ''.join(f for f, var in self._flag_vars.items() if var.get())
        self._par_entry.delete(0, 'end')
        self._par_entry.insert(0, model.flag_param(have, wanted))

    def _send_cmd(self):
        line, why = model.console_line(self._cmd(), self._channel, self._par_entry.get())
        if why:
            self._say_status(why)
            return
        if self._console(line):
            self._par_entry.delete(0, 'end')     # the ticks stay: once the picture has the flags they are no change

    def _build_dests(self, parent):
        tab = ttk.Frame(parent)
        self._dests = self._table(tab, DEST_COLS, height=8, title_key='cw_dests')
        self._dests.pack(fill='both', expand=True)
        self._remote = self._table(tab, REM_COLS, height=8, title_key='cw_remote')
        self._remote.pack(fill='both', expand=True, pady=(6, 0))
        return tab

    def _build_users(self, parent):
        tab = ttk.Frame(parent)
        self._users = self._table(tab, USER_COLS, height=14, title_key='cw_local_users')
        self._users.pack(fill='both', expand=True)
        row = ttk.Frame(tab)
        row.pack(fill='x', pady=(4, 0))
        self._button(row, 'cw_kick', self._kick_user, lock=True, danger=True).pack(side='left')
        # R73 (user): the stored nicks and texts in a window of their own (gui/converse_win/user_store)
        self._store_btn = self._button(row, 'cus_open', self._open_user_store, lock=True)
        self._store_btn.pack(side='left', padx=(12, 0))
        return tab

    def _open_user_store(self):
        from gui.settings import open_from_page
        open_from_page.open_window(self, 'open_converse_store_win', front='converse_store_win',
                                   what=self._tr('cus_title'))

    # B3: rights
    def _build_rights(self, parent):
        tr = self._tr
        tab = ttk.Frame(parent)
        hint = ttk.Label(tab, text=tr('cw_rights_hint'), anchor='w', wraplength=700, justify='left')
        hint.pack(fill='x')
        hint.bind('<Configure>', lambda e: hint.configure(wraplength=max(200, min(700, e.width - 8))))
        cols = ttk.Frame(tab)
        cols.pack(fill='both', expand=True, pady=(6, 0))
        left = ttk.Frame(cols)
        left.grid(row=0, column=0, sticky='nsew')
        self._admins = self._table(left, ADMIN_COLS, height=10, title_key='cw_admins')
        self._admins.pack(fill='both', expand=True)
        row = ttk.Frame(left)
        row.pack(fill='x', pady=(4, 0))
        self._admin_call = ttk.Entry(row, width=10)
        self._admin_call.pack(side='left')
        self._button(row, 'cw_add', self._admin_add, lock=True).pack(side='left', padx=4)
        self._button(row, 'cw_remove', self._admin_del, lock=True).pack(side='left')
        self._needs_sys = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text=self._tr('cw_admin_needs_sys'), variable=self._needs_sys, image=self._lock_img,
                        compound='left', command=self._needs_sys_switch).pack(anchor='w', pady=(4, 0))
        right = ttk.Frame(cols)
        self._chanops = self._table(right, CHANOP_COLS, height=10, title_key='cw_chanops')
        self._chanops.pack(fill='both', expand=True)
        row = ttk.Frame(right)
        row.pack(fill='x', pady=(4, 0))
        self._chanop_call = ttk.Entry(row, width=10)
        self._chanop_call.pack(side='left')
        self._chanop_chan = ttk.Spinbox(row, from_=0, to=32766, width=6)
        self._chanop_chan.set('0')
        self._chanop_chan.pack(side='left', padx=4)
        self._button(row, 'cw_add', self._chanop_add, lock=True).pack(side='left')
        self._button(row, 'cw_remove', self._chanop_del, lock=True).pack(side='left', padx=4)
        # the two lists side by side while both fit, else the operators below the admins (minimum size)
        cols.columnconfigure(0, weight=1)

        def place(event=None):
            width = event.width if event is not None else 10 ** 4
            fits = width >= left.winfo_reqwidth() + right.winfo_reqwidth() + 8
            side_by_side(left, right, fits)
            cols.columnconfigure(1, weight=1 if fits else 0)
            cols.rowconfigure(0, weight=1)
            cols.rowconfigure(1, weight=0 if fits else 1)
        cols.bind('<Configure>', place, add='+')
        place()
        return tab

    # Protection (A24): rates, filters, bans
    def _build_guard(self, parent):
        tr = self._tr
        tab = ttk.Notebook(parent)
        first = ttk.Frame(tab)
        tab.add(first, text=tr('cw_filters'))
        rates = ttk.LabelFrame(first, text=tr('cw_rates'))
        rates.pack(fill='x')
        flow = self._flow(rates, gap=10)
        flow.frame.pack(fill='x', padx=6, pady=4)
        self._rate_vars = {}
        self._rate_boxes = {}
        for key in model.RATE_KEYS:
            pair = ttk.Frame(flow.frame)
            ttk.Label(pair, text=tr(f'cw_{key}')).pack(side='left', padx=(0, 4))
            var = tk.StringVar()
            low, high = model.RATE_RANGES[key]
            box = ttk.Spinbox(pair, from_=low, to=high, width=6, textvariable=var)
            box.pack(side='left')
            self._rate_vars[key] = var
            self._rate_boxes[key] = box
            flow.add(pair)
        flow.add(self._button(flow.frame, 'cw_apply', self._rates_apply, lock=True))
        flow.start()
        self._filters = self._table(first, FILTER_COLS, height=7)
        self._filters.pack(fill='both', expand=True, pady=(6, 0))
        # two rows, the second wraps: in one row the long choices of FR/IT/PT/ES cut the last button with wider
        # fonts (vps DejaVu)
        row = ttk.Frame(first)
        row.pack(fill='x', pady=(4, 0))
        self._f_kind = self._choice(row, FILTER_KINDS)
        self._f_value = ttk.Entry(row, width=18)
        self._f_value.pack(side='left', fill='x', expand=True, padx=4)
        flow = self._flow(first, gap=4)
        flow.frame.pack(fill='x', pady=(4, 0))
        self._f_dir = flow.add(self._choice(flow.frame, FILTER_DIRS, pack=False))
        self._f_act = flow.add(self._choice(flow.frame, FILTER_ACTS, pack=False))
        flow.add(self._button(flow.frame, 'cw_add', self._filter_add, lock=True))
        flow.add(self._button(flow.frame, 'cw_filter_toggle', self._filter_toggle, lock=True))    # R74 L4
        flow.add(self._button(flow.frame, 'cw_remove', self._filter_del, lock=True))
        flow.start()
        second = ttk.Frame(tab)
        tab.add(second, text=tr('cw_bans'))
        self._bans = self._table(second, BAN_COLS, height=9)
        self._bans.pack(fill='both', expand=True)
        flow = self._flow(second, gap=6)            # wraps at the minimum size (vps DejaVu)
        flow.frame.pack(fill='x', pady=(4, 0))
        self._b_kind = flow.add(self._choice(flow.frame, BAN_KINDS, pack=False))
        self._b_value = flow.add(ttk.Entry(flow.frame, width=12))
        minutes = ttk.Frame(flow.frame)
        ttk.Label(minutes, text=tr('cw_minutes')).pack(side='left', padx=(0, 4))
        self._b_minutes = ttk.Spinbox(minutes, from_=0, to=525600, width=7)
        self._b_minutes.set('0')
        self._b_minutes.pack(side='left')
        flow.add(minutes)
        flow.start()
        row2 = ttk.Frame(second)
        row2.pack(fill='x', pady=(4, 0))
        ttk.Label(row2, text=tr('cw_reason')).pack(side='left', padx=(0, 4))
        self._b_reason = ttk.Entry(row2)
        self._b_reason.pack(side='left', fill='x', expand=True)
        self._button(row2, 'cw_ban_add', self._ban_add, lock=True, danger=True).pack(side='left', padx=4)
        self._button(row2, 'cw_lift', self._ban_lift, lock=True).pack(side='left')
        self._guard_tabs = tab
        self._guard_tips()
        return tab

    def _guard_tips(self):
        """ R74 H4 (GUI audit R72): what each field of the protection page does (converse/guard.py) """
        fields = list(self._rate_boxes.items()) + [
            ('f_kind', self._f_kind), ('f_value', self._f_value), ('f_dir', self._f_dir), ('f_act', self._f_act),
            ('b_kind', self._b_kind), ('b_value', self._b_value), ('b_minutes', self._b_minutes),
            ('b_reason', self._b_reason)]
        self._guard_tip = {key: Tooltip(widget, self._tr(f'cw_tip_{key}')) for key, widget in fields}

    def _choice(self, parent, items, pack=True):
        """ items: (value, text key); box.value() gives the chosen value; pack=False for a FlowColumns """
        texts = [self._tr(key) for _v, key in items]
        box = ttk.Combobox(parent, state='readonly', values=texts, width=max(len(t) for t in texts) + 1)
        box.current(0)
        box.value = lambda: items[max(0, box.current())][0]
        if pack:
            box.pack(side='left', padx=(0, 4))
        return box

    def _build_stats(self, parent):
        tab = ttk.Frame(parent)
        self._stats = self._table(tab, STAT_COLS, height=14)
        self._stats.pack(fill='both', expand=True)
        return tab

    # B4: trace
    def _build_trace(self, parent):
        tr = self._tr
        tab = ttk.Frame(parent)
        flow = self._flow(tab, gap=12)
        flow.frame.pack(fill='x')
        row = flow.frame
        self._trace_on = tk.BooleanVar(value=False)
        flow.add(ttk.Checkbutton(row, text=tr('cw_trace_on'), variable=self._trace_on, command=self._trace_switch))
        pick = ttk.Frame(row)
        ttk.Label(pick, text=tr('cw_trace_link')).pack(side='left', padx=(0, 4))
        self._trace_link = ttk.Combobox(pick, state='readonly', width=14, values=[tr('cw_trace_all')])
        self._trace_link.current(0)
        self._trace_link.bind('<<ComboboxSelected>>', lambda _e: self._trace_pick())
        self._trace_link.pack(side='left')
        flow.add(pick)
        self._trace_pause = tk.BooleanVar(value=False)
        flow.add(ttk.Checkbutton(row, text=tr('cw_trace_pause'), variable=self._trace_pause,
                                 command=self._trace_redraw))
        flow.add(ttk.Button(row, text=tr('cw_trace_clear'), command=self._trace_clear))
        flow.add(ttk.Button(row, text=tr('cw_trace_save'), command=self._trace_save))
        flow.start()
        hint = ttk.Label(tab, text=tr('cw_trace_hint_b'), anchor='w', justify='left')
        hint.pack(fill='x', pady=(4, 4))
        hint.bind('<Configure>', lambda e: hint.configure(wraplength=max(200, e.width - 8)))
        box = ttk.Frame(tab)
        box.pack(fill='both', expand=True)
        self._trace_text = tk.Text(box, height=20, wrap='none', state='disabled')
        bar = ttk.Scrollbar(box, orient='vertical', command=self._trace_text.yview)
        self._trace_text.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self._trace_text.pack(side='left', fill='both', expand=True)
        return tab

    ##########################################################
    # Navigation
    def _sync_nav(self):
        """ Tree nodes as model.tree_nodes() gives them; selection and open state stay """
        nav = self._nav
        want = model.tree_nodes(self._data, self._tr)
        keep = {iid for iid, _p, _t in want}
        for parent in ('',) + tuple(i for i, p, _t in want if not p and nav.exists(i)):
            for iid in nav.get_children(parent):
                if iid not in keep:
                    nav.delete(iid)
        pos = {}
        for iid, parent, text in want:
            index = pos.get(parent, 0)
            pos[parent] = index + 1
            if nav.exists(iid):
                if nav.item(iid, 'text') != text:
                    nav.item(iid, text=text)
                if nav.parent(iid) != parent or nav.index(iid) != index:
                    nav.move(iid, parent, index)
            else:
                nav.insert(parent, index, iid=iid, text=text, open=True)
        if not nav.selection() and nav.exists(self._page_iid()):
            nav.selection_set(self._page_iid())

    def _page_iid(self) -> str:
        if self._page == 'link':
            return f'link:{self._selected}'
        if self._page == 'chan':
            return f'chan:{self._channel}'
        return self._page or 'links'

    def _goto(self, iid: str):
        if iid and self._nav.exists(iid):
            self._nav.selection_set(iid)
            self._nav.see(iid)

    def _on_nav(self, _event=None):
        sel = self._nav.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith('link:'):
            self._selected = iid[5:]
            self._show_page('link')
        elif iid.startswith('chan:'):
            self._channel = int(iid[5:])
            self._show_page('chan')
        elif iid in self._pages:
            self._show_page(iid)

    def _show_page(self, name: str):
        if name == self._page:
            self._show_current()
            return
        for page in self._pages.values():
            page.pack_forget()
        self._pages[name].pack(fill='both', expand=True)
        self._page = name
        self._show_current()

    def _chan_open(self, _event=None):
        sel = self._chans.tree.selection()
        if sel:
            self._goto(f"chan:{self._chans.tree.set(sel[0], 'cw_col_number')}")

    ##########################################################
    # Refresh
    @staticmethod
    def _fill(tree, rows):
        """ The selection stays on the same row (see rows_to_select) """
        keep = [tuple(str(v) for v in tree.item(i, 'values')) for i in tree.selection() if tree.item(i, 'values')]
        tree.delete(*tree.get_children())
        select = rows_to_select(keep, rows)
        for i, row in enumerate(rows):
            iid = f'{i}:{row[0]}'
            tree.insert('', 'end', iid=iid, values=row)
            if i in select:
                tree.selection_set(iid)

    def _refresh(self):
        self._after_id = None
        if self._closed:
            return
        try:
            self._data = self._poller.get()
            self._show()
        except tk.TclError:
            return
        except Exception as ex:     # R47: one bad snapshot must not stop the refresh for good
            log_throttled(logger, logging.WARNING, ('converse_win_refresh', type(ex).__name__),
                          f"Converse window: refresh failed: {ex!r}")
        self._after_id = self.after(REFRESH_MS, self._refresh)

    def _show(self):
        tr, data = self._tr, self._data
        loading = not data and getattr(self._poller, 'loading', False)     # GUI-2-118: 'loading', not 'not running'
        reason = '' if data or loading else model.empty_reason(self._poller.error)
        self._state.configure(text='' if data else tr('cw_loading' if loading else reason))
        if reason in ('cw_need_admin', 'cw_local_only') and not getattr(self, '_refused_locked', False):
            # GCV-20: refused for this login for good - its switches and numbers show defaults, not the core's
            from gui.guiMain import unread_note
            unread_note.lock_inputs(self, unread_note.SETTING_CLASSES)
            self._refused_locked = True
        names = [r['name'] for r in (data or {}).get('rows', [])]
        if self._selected not in names:
            self._selected = names[0] if names else ''
        self._sync_nav()
        self._width_for(names)
        tree = self._links.tree
        tree.delete(*tree.get_children())
        for row in model.link_rows(data, tr):
            tree.insert('', 'end', iid=row[0], values=row)
        if self._selected and tree.exists(self._selected):
            tree.selection_set(self._selected)
        self._fill(self._conds.tree, model.condition_rows(data, tr) or [('', tr('cw_no_problems'))])
        self._show_link()
        self._fill(self._chans.tree, model.channel_rows(data))
        self._show_chan()
        self._fill(self._dests.tree, model.dest_rows(data, tr))
        self._fill(self._remote.tree, model.remote_rows(data))
        self._fill(self._users.tree, model.user_rows(data))
        self._fill(self._admins.tree, model.admin_rows(data))
        self._fill(self._chanops.tree, model.chanop_rows(data))
        self._needs_sys.set(bool(((data or {}).get('roles') or {}).get('admin_needs_sys')))
        self._fill(self._filters.tree, model.filter_rows(data, tr))
        self._fill(self._bans.tree, model.ban_rows(data, tr))
        for key, value in model.guard_rates(data).items():
            var = self._rate_vars[key]
            # a field the sysop is typing into keeps its text until Apply
            if value is not None and var.get() in ('', self._rates_shown.get(key)):
                var.set(str(value))
                self._rates_shown[key] = str(value)
        self._fill(self._stats.tree, model.stat_rows(data, tr))
        if self._page == 'schema':
            # R74 (user, 2.127.91): the plan with each refresh too, not only on a page change - opened before the
            # converse links were up it stayed empty until the user switched tabs (set_view: nothing if unchanged)
            self._show_schema()
        if self._result is not None:
            name, ok, text, plain = self._result
            self._result = None
            self._action.configure(text=self._result_text(name, ok, text, plain))

    def _width_for(self, names):
        font = tkfont.nametofont('TkDefaultFont')
        need = max([font.measure(n) + 44 for n in names] + [self._nav_width()])
        if need != int(self._nav.column('#0', 'width')):
            self._nav.column('#0', width=need)

    def _show_current(self):
        if self._page == 'schema':
            self._show_schema()
        elif self._page == 'link':
            self._show_link()
        elif self._page == 'chan':
            self._show_chan()

    def _show_link(self):
        name, data, tr = self._selected, self._data, self._tr
        self._link_title.configure(text=name or '-')
        self._set_figures(self._link_figs, model.link_detail(data, name, tr))
        self._fill(self._history.tree, model.history_rows(data, name, tr))
        self._fill(self._behind.tree, model.behind_rows(data, name))
        if name != self._ltrace_name:
            self._ltrace_name = name
            self._ltrace_redraw()

    def _show_chan(self):
        number, data, tr = self._channel, self._data, self._tr
        if number is None:
            return
        self._chan_title.configure(text=tr('cw_node_channel').format(number))
        self._set_figures(self._chan_figs, model.channel_detail(data, number, tr))
        topic = model.channel_topic(data, number)
        self._chan_topic.configure(text=f"{tr('cw_col_topic')}: {topic}" if topic else '')
        self._fill(self._members.tree, model.member_rows(data, number))
        self._sync_flags()

    def _on_select(self, _event=None):
        sel = self._links.tree.selection()
        if sel and sel[0] != self._selected:
            self._selected = sel[0]
            self._show_link()

    ##########################################################
    # Actions (short threads: they take core locks)
    def _run(self, name, fnc, *args, plain=False):
        """ R64: an action as a converse.* command of the facade (the core runs them in the order given); its
        answer {ok, text} comes back in the Tk thread """
        command, kwargs = action_command(fnc, args)

        def done(ok, error, result=None):
            if ok and isinstance(result, dict):
                ok, text = bool(result.get('ok')), str(result.get('text', ''))
            else:
                ok, text = False, str(error or '')
            if ok and plain and fnc != 'console':
                text = ''           # 'Done.'; only the engine's answer to a command is worth showing
            self._result = (name, ok, text, plain)
        if not core_call_result(self, command, done, **kwargs):
            self._action.configure(text=self._tr('cw_no_converse'))
            return
        self._poll_result()

    def _result_text(self, name, ok, text, plain) -> str:
        if not plain:
            return model.result_text(name, ok, text, self._tr)
        lines = [ln.strip() for ln in str(text or '').replace('\r', '\n').split('\n') if ln.strip()]
        if ok:
            return lines[-1] if lines else self._tr('cw_done')
        return self._tr('cw_failed').format(lines[-1] if lines else '-')

    def _poll_result(self, tries=20):
        """ Show the answer soon, not only at the next refresh """
        if self._closed:
            return
        if self._result is None and tries:
            self.after(100, self._poll_result, tries - 1)
            return
        try:
            self._data = self._poller.get()
            self._show()
        except tk.TclError:
            pass            # window closed in between

    def _say_status(self, key):
        self._action.configure(text=self._tr(key))

    def _partner(self) -> str:
        if not self._selected:
            self._say_status('cw_select_partner')
        return self._selected

    def _reconnect(self):
        name = self._partner()
        if name:
            self._run(name, 'reconnect_link', name)

    def _disconnect(self):
        name = self._partner()
        if name and messagebox.askyesno(self._tr('cw_disconnect'), self._tr('cw_disconnect_ask').format(name),
                                        parent=self):
            self._run(name, 'disconnect_link', name)

    def _restart(self):
        self._run('', 'restart_links')

    def _ping(self):
        name = self._partner()
        if name:
            self._run(name, 'ping_link', name, plain=True)

    def _confirm_send(self, line: str) -> bool:
        """ Before the first line of this window to other hosts: show it, ask once """
        if self._send_ok:
            return True
        self._send_ok = messagebox.askyesno(self._tr('cw_send_title'), self._tr('cw_send_ask').format(line),
                                            parent=self)
        return self._send_ok

    def _console(self, line: str) -> bool:
        if not self._confirm_send(line):
            return False
        self._run('', 'console', line, plain=True)
        return True

    def _member(self) -> tuple:
        sel = self._members.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return None
        return self._members.tree.item(sel[0], 'values')

    def _give_op(self):
        member = self._member()
        if member and self._channel is not None:
            self._console(f'mode {self._channel} +o {converse_name(member[0])}')

    def _kick_member(self):
        member = self._member()
        if not member:
            return
        host = (self._data or {}).get('status', {}).get('hostname') or ''
        if member[1] != host:
            self._say_status('cw_only_local')
            return
        self._kick(member[0])

    def _kick_user(self):
        sel = self._users.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return
        self._kick(self._users.tree.item(sel[0], 'values')[0])

    def _kick(self, call):
        if messagebox.askyesno(self._tr('cw_kick'), self._tr('cw_kick_ask').format(call), parent=self) \
                and self._confirm_send(f'USER {converse_name(call)} -1'):
            self._run(call, 'kick_user', call, '', plain=True)

    def _set_topic(self):
        if self._channel is not None:
            self._console(f'topic {self._channel} {self._chan_text.get().strip()}'.rstrip())

    def _say(self):
        text = self._chan_text.get().strip()
        if text and self._channel is not None and self._console(f'say {self._channel} {text}'):
            self._chan_text.delete(0, 'end')

    # rights
    PENDING_S = 10      # an action not in the picture after this long counts as failed

    def _wanted(self, key, current: list) -> list:
        """ C1: the list of key as the last action sent it, until the picture shows it (or PENDING_S passed):
        two quick adds or removes build on each other instead of on the picture of up to 2 s before """
        pend = self._pending.get(key)
        if pend is None:
            return current
        value, since = pend
        if value == current or time.monotonic() - since > self.PENDING_S:
            self._pending.pop(key, None)
            return current
        return [dict(v) if isinstance(v, dict) else v for v in value]

    def _expect(self, key, value: list):
        self._pending[key] = ([dict(v) if isinstance(v, dict) else v for v in value], time.monotonic())

    def _roles(self) -> dict:
        roles = (self._data or {}).get('roles') or {}
        return {'admins': self._wanted('admins', list(roles.get('admins', []))),
                'chanops': self._wanted('chanops', [dict(c) for c in roles.get('chanops', [])])}

    @staticmethod
    def _call_ok(text: str) -> str:
        from cfg.converse_cfg import normalize_admins
        found = normalize_admins([text])
        return found[0] if found else ''

    def _admin_add(self):
        call = self._call_ok(self._admin_call.get())
        if not call:
            self._say_status('cw_err_call')
            return
        roles = self._roles()
        admins = roles['admins'] + ([] if call in roles['admins'] else [call])
        self._expect('admins', admins)
        self._run('', 'set_roles', admins, None, plain=True)
        self._admin_call.delete(0, 'end')

    def _admin_del(self):
        sel = self._admins.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return
        call = self._admins.tree.item(sel[0], 'values')[0]
        admins = [c for c in self._roles()['admins'] if c != call]
        self._expect('admins', admins)
        self._run('', 'set_roles', admins, None, plain=True)

    def _needs_sys_switch(self):
        self._run('', 'set_admin_needs_sys', self._needs_sys.get(), plain=True)

    def _chanop_add(self):
        call = self._call_ok(self._chanop_call.get())
        if not call:
            self._say_status('cw_err_call')
            return
        try:
            channel = int(self._chanop_chan.get())
        except ValueError:
            channel = -1
        if not 0 <= channel < CHANNEL_SAMPLE:
            self._say_status('cw_err_channel')
            return
        ops = self._roles()['chanops'] + [{'call': call, 'channel': channel}]
        self._expect('chanops', ops)
        self._run('', 'set_roles', None, ops, plain=True)
        self._chanop_call.delete(0, 'end')

    def _chanop_del(self):
        sel = self._chanops.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return
        call, channel = self._chanops.tree.item(sel[0], 'values')[:2]
        ops = [c for c in self._roles()['chanops'] if (c['call'], str(c['channel'])) != (call, str(channel))]
        self._expect('chanops', ops)
        self._run('', 'set_roles', None, ops, plain=True)

    # protection
    def _guard_cfg(self) -> dict:
        cfg = dict(((self._data or {}).get('guard') or {}).get('cfg') or {})
        cfg['filters'] = self._wanted('filters', [dict(f) for f in cfg.get('filters', [])])
        return cfg

    def _rates_apply(self):
        rates = {}
        for key, var in self._rate_vars.items():
            try:
                rates[key] = int(var.get())
            except ValueError:
                self._action.configure(text=self._tr('cw_failed').format(self._tr(f'cw_{key}')))
                return
        # C4: the applied text counts as shown, so the field follows later changes of the config again
        self._rates_shown.update({key: var.get() for key, var in self._rate_vars.items()})
        self._run('', 'set_guard_rules', rates, None, plain=True)

    def _filter_add(self):
        value = self._f_value.get()
        kind = self._f_kind.value()
        rule = {'kind': kind, 'value': int(value) if kind == 'len' and value.strip().isdigit() else value,
                'dir': self._f_dir.value(), 'action': self._f_act.value()}
        filters = list(self._guard_cfg().get('filters', [])) + [rule]
        self._expect('filters', filters)
        self._run('', 'set_guard_rules', None, filters, plain=True)
        self._f_value.delete(0, 'end')

    def _filter_del(self):
        sel = self._filters.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return
        index = self._filters.tree.index(sel[0])
        filters = [f for i, f in enumerate(self._guard_cfg().get('filters', [])) if i != index]
        self._expect('filters', filters)
        self._run('', 'set_guard_rules', None, filters, plain=True)

    def _filter_toggle(self):
        """ R74 L4 (GUI audit R72): a rule off and on again without deleting it (before: only by hand) """
        sel = self._filters.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return
        filters = model.filter_toggled(self._guard_cfg().get('filters', []), self._filters.tree.index(sel[0]))
        if filters is None:
            return
        self._expect('filters', filters)
        self._run('', 'set_guard_rules', None, filters, plain=True)

    def _ban_add(self):
        kind = self._b_kind.value()
        value = self._b_value.get().strip()
        try:
            minutes = max(0, int(self._b_minutes.get() or 0))
        except ValueError:
            minutes = 0
        if value and messagebox.askyesno(self._tr('cw_ban_add'), f'{self._b_kind.get()} {value}?', parent=self):
            self._run(value, 'ban_set', kind, value, self._b_reason.get().strip(), minutes, True, plain=True)
            self._b_value.delete(0, 'end')

    def _ban_lift(self):
        sel = self._bans.tree.selection()
        if not sel:
            self._say_status('cw_select_member')
            return
        index = self._bans.tree.index(sel[0])
        bans = ((self._data or {}).get('guard') or {}).get('bans', [])
        if index < len(bans):
            ban = bans[index]
            self._run(ban['value'], 'ban_set', ban['kind'], ban['value'], '', 0, False, plain=True)

    ##########################################################
    # Trace
    def _trace_switch(self):
        on = self._trace_on.get()
        if not on:
            self._trace_off()
        elif self._trace_after is None and not self._closed:
            self._trace_after = self.after(TRACE_MS, self._trace_tick)

    def _trace_off(self):
        """ R64: the core unsubscribes and empties its ring at once (it would after TRACE_IDLE_S anyway) """
        core_call(self, 'converse.trace_off')

    def _trace_ask(self):
        """ R64: the new trace lines from the core (converse.trace), into the window's buffer """
        if self._trace_asking:
            return

        def done(ok, _error, result=None):
            self._trace_asking = False
            if self._closed or not ok or not isinstance(result, dict):
                return
            for e in result.get('entries', []):
                self._trace.add(e.get('time'), e.get('dir', ''), e.get('link', ''), e.get('line', ''))
            self._trace_seq = int(result.get('seq', self._trace_seq) or 0)
        self._trace_asking = True
        if not core_query_then(self, 'converse.trace', done, since=self._trace_seq):
            self._trace_asking = False

    def _trace_pick(self):
        i = self._trace_link.current()
        self._trace_sel = '' if i <= 0 else self._trace_link.get()
        self._trace_redraw()

    def _trace_filter(self) -> str:
        """ C2: the chosen link, also when its lines left the buffer (current() was -1 then: 'all') """
        return self._trace_sel

    def _trace_tick(self):
        self._trace_after = None
        if self._closed:
            return
        self._trace_ask()
        try:
            links = [self._tr('cw_trace_all')] + self._trace.links()
            if self._trace_sel and self._trace_sel not in links:
                links.append(self._trace_sel)       # C2: the chosen link stays chosen without lines
            if list(self._trace_link.cget('values')) != links:
                self._trace_link.configure(values=links)
                self._trace_link.current(links.index(self._trace_sel) if self._trace_sel else 0)
            if not self._trace_pause.get():
                self._trace_append(self._trace_text, self._trace.lines(self._trace_shown, self._trace_filter()),
                                   'all')
            if self._ltrace_name:
                self._trace_append(self._ltrace_text, self._trace.lines(self._ltrace_shown, self._ltrace_name),
                                   'link')
        except tk.TclError:
            return
        if self._trace_on.get():
            self._trace_after = self.after(TRACE_MS, self._trace_tick)

    def _trace_append(self, text, entries, which):
        if not entries:
            return
        if which == 'all':
            self._trace_shown = entries[-1][0]
        else:
            self._ltrace_shown = entries[-1][0]
        at_end = text.yview()[1] >= 0.999
        text.configure(state='normal')
        text.insert('end', ''.join(model.TraceBuffer.text(e) + '\n' for e in entries))
        over = int(text.index('end-1c').split('.')[0]) - model.TRACE_MAX
        if over > 0:
            text.delete('1.0', f'{over + 1}.0')
        text.configure(state='disabled')
        if at_end:
            text.see('end')

    @staticmethod
    def _clear_text(text):
        text.configure(state='normal')
        text.delete('1.0', 'end')
        text.configure(state='disabled')

    def _trace_redraw(self):
        """ Filter changed or pause off: draw the kept lines anew """
        self._clear_text(self._trace_text)
        self._trace_shown = 0
        if not self._trace_pause.get():
            self._trace_append(self._trace_text, self._trace.lines(0, self._trace_filter()), 'all')

    def _ltrace_redraw(self):
        self._clear_text(self._ltrace_text)
        self._ltrace_shown = 0
        if self._ltrace_name:
            self._trace_append(self._ltrace_text, self._trace.lines(0, self._ltrace_name), 'link')

    def _trace_clear(self):
        self._trace.clear()
        self._trace_redraw()
        self._ltrace_redraw()

    def _trace_save(self):
        """ Only on this click; user texts hidden like in the window (F4) """
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.txt',
                                            filetypes=[('Text', '*.txt')], title=self._tr('cw_trace_save'))
        if not path:
            return
        lines = self._trace.lines(0, self._trace_filter())
        try:
            with open(path, 'w', encoding='utf-8') as out:
                out.write(''.join(model.TraceBuffer.text(e) + '\n' for e in lines))
        except OSError as ex:
            self._action.configure(text=self._tr('cw_failed').format(ex.strerror or ex))
            return
        self._action.configure(text=self._tr('cw_saved').format(path))

    ##########################################################
    def destroy_win(self):
        self._closed = True
        for aid in (self._after_id, self._trace_after):
            if aid is not None:
                try:
                    self.after_cancel(aid)
                except tk.TclError:
                    pass    # already run or window gone
        self._after_id = self._trace_after = None
        self._trace_off()               # R64: the core's ring is emptied too
        self._trace.clear()             # never kept after the window
        super().destroy_win()


ACTIONS = {          # R64: the window's actions -> (converse.* command, argument names)
    'reconnect_link':      ('converse.link_reconnect', ('name',)),
    'disconnect_link':     ('converse.link_disconnect', ('name',)),
    'restart_links':       ('converse.links_restart', ()),
    'ping_link':           ('converse.link_ping', ('name',)),
    'console':             ('converse.console', ('line',)),
    'kick_user':           ('converse.kick', ('call', 'reason')),
    'set_roles':           ('converse.roles_set', ('admins', 'chanops')),
    'set_admin_needs_sys': ('converse.admin_needs_sys', ('on',)),
    'set_guard_rules':     ('converse.guard_set', ('rates', 'filters')),
    'ban_set':             ('converse.ban_set', ('kind', 'value', 'reason', 'minutes', 'on')),
}


def action_command(fnc: str, args) -> tuple:
    """ (command, kwargs) of a window action """
    command, names = ACTIONS[fnc]
    return command, dict(zip(names, args))


class StatePoller:
    """ R64: the window's picture over converse.win_state (slow query); get() never waits: it asks when no answer
    is on its way and returns the last one (None until the first, and without a converse) """

    def __init__(self, owner):
        self._owner = owner
        self._busy = False
        self._value = None
        self.error = ''             # R73 (gap audit R1): why the last answer did not come ('' = it came)
        self.loading = True         # GUI-2-118: no picture came yet (first answer on its way, or no picture in it)

    def get(self):
        if not self._busy:
            self._busy = True
            if not core_query_then(self._owner, 'converse.win_state', self._done):
                self._busy = False
        return self._value

    def _done(self, ok, error, result=None):
        self._busy = False
        if not ok:
            log_throttled(logger, logging.WARNING, ('converse_win_state', str(error)[:40]),
                          f"Converse window: reading the converse failed: {error}")
        if ok and result is not None and not isinstance(result, Mapping):
            # GUI-2-118: never a picture from an answer that is none (the job id of a slow query asked the plain way)
            log_throttled(logger, logging.WARNING, ('converse_win_state', 'type'),
                          f"Converse window: converse.win_state answered with {type(result).__name__}, not a picture")
            self._value, self.error, self.loading = None, '', True
            return
        self._value = result if ok else None
        self.error = '' if ok else str(error or '')
        self.loading = False


def converse_name(call) -> str:
    """ name of a user in the converse: call without SSID, lower case (a local member row shows the call) """
    return str(call or '').split('-')[0].strip().lower()


def root_win_tr():
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return lambda k: get_strTab(k, POPT_CFG.get_guiCFG_language())
