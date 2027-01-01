"""
PRIO 120: the BBS window (menu PMS/BBS > "BBS window ...", sketch DEV-Plan-Wizard/berichte/SKIZZE_PRIO120_BBS_FENSTER.md,
KOORDINATION>BBS-588), cut 1: the frame (areas over sub tabs, status line with time, show(area, tab, select)),
Operation > Overview (the BBS status view, large) and the Diagnostics tabs Events (bbs.events), Hold log
(bbs.hold_log), Receive errors (bbs.rx_errors / rx_error_read / rx_error_delete) and Counters (bbs.passive_stats,
bbs.fwd_q_state ports). Cut 2: Operation > Queue / Partner / Statistics - the tabs of the forward queue window
(gui/bbs_gui/guiBBS_fwd_q.FwdQPanel, the same code; the old window goes once this is green in the remote GUI).
Cut 3: Coordination > WP (the WP query, guiBBS_wp_ask.WpAskEmbed) and PoPT boxes (FWDNEG runs, steps and drafts;
'Negotiate ...' opens the dialog of the BBS settings) - coord.CoordTabs.

Data only over the facade, without waiting in the Tk thread (core_query_async; the overview from the snapshot
bbs.state); only the tab in front is asked, every REFRESH_MS, one query at a time per tab. No window scroll:
tables and texts scroll in themselves, fixed table heights, PanedWindow between table and detail. Everything is
admin (a remote admin gets the window, operator and viewer are refused by WINDOW_NEEDS). Row logic: model.py.
"""
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import messagebox, ttk

from gui.bbs_gui.bbs_status_view import BBSStatusView
from gui.bbs_gui.bbs_window import model as bm
from gui.bbs_gui.bbs_window.coord import CoordTabs
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain import ui_access
from gui.guiToplevelBase import PoPTToplevel
from gui.routing.common import SortableTree

REFRESH_MS = 2000
OVERVIEW_AGAIN_MS = 150     # GCV-33: the overview again once the remote fetch of bbs.state is out
STATUS_TIME = '%H:%M:%S'
TABLE_H = 12                    # rows of a diagnose table (fits 1280x720 with the detail below)
DETAIL_H = 6
NOTE_S = 5.0                    # an action's answer stays this long in the status line


class BBSWindow(CoordTabs, PoPTToplevel):
    def __init__(self, root_win, manager_attr: str = 'bbs_win'):
        super().__init__(root_win, manager_attr=manager_attr)
        main = root_win.main_win
        width = min(1280, self.winfo_screenwidth() - 40)
        height = min(760, self.winfo_screenheight() - 60)
        self.geometry(f'{width}x{height}+{main.winfo_x()}+{main.winfo_y()}')
        self.minsize(900, 480)
        self.title(self._getTabStr('bw_title'))
        tr = self._tr = self._getTabStr
        self._pending = {}              # tab key -> ticket of its query out
        self._after = None
        self._events = bm.EventBuffer()
        self._events_paused = False
        self._ev_filter = None          # (kinds, partner, severity) the buffer holds
        self._hold_offset = 0
        self._hold_answer = {}
        self._rx_shown = ''             # file name whose text is shown
        self._rx_select = ''            # show(..., select): the file to select once the list came
        self._tabs = {}                 # (area, key) -> frame
        self._sub = {}                  # area -> sub notebook
        self._status_var = tk.StringVar(self, value='')
        self._note_until = 0.0
        ttk.Label(self, textvariable=self._status_var, anchor='w').pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 4))
        self._areas = ttk.Notebook(self)
        self._areas.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        build = {'overview': self._build_overview, 'events': self._build_events, 'hold': self._build_hold,
                 'rx': self._build_rx, 'counters': self._build_counters, 'wp': self._build_wp,
                 'boxes': self._build_boxes}
        build.update({key: lambda _frame: None for key in bm.FWDQ_TABS})        # the panel below fills them
        for area, title, tabs in bm.AREAS:
            sub = ttk.Notebook(self._areas)
            self._areas.add(sub, text=tr(title))
            self._sub[area] = sub
            for key, tab_title in tabs:
                frame = ttk.Frame(sub, padding=4)
                sub.add(frame, text=tr(tab_title))
                self._tabs[(area, key)] = frame
                build[key](frame)
            sub.bind('<<NotebookTabChanged>>', lambda _e: self.refresh(), add='+')
        self._areas.bind('<<NotebookTabChanged>>', lambda _e: self.refresh(), add='+')
        self._fwdq = self._build_fwdq()
        self.refresh()

    # ------------------------------------------------------------------ frame
    def busy(self) -> bool:
        """ PRIO 176: a query of this window is out """
        return bool(self._pending) or bool(getattr(self, '_fwdq', None) and self._fwdq.busy()) \
            or getattr(self, '_overview_wait', False) \
            or ui_access.snapshot_pending(self._root_win, 'bbs.state') \
            or (getattr(self, '_counters_wait', False) and self.visible_tab() == ('diag', 'counters')) \
            or self._coord_busy()

    def visible_tab(self) -> tuple:
        try:
            area, _title, tabs = bm.AREAS[self._areas.index('current')]
            return area, tabs[self._sub[area].index('current')][0]
        except (tk.TclError, IndexError, KeyError, ValueError):
            return bm.TABS[0]

    def show(self, area: str, key: str = '', select: str = ''):
        """ jump from outside (side panel, route audit, message center): area > tab, select a row by its id """
        if area not in self._sub:
            return
        self._areas.select(self._sub[area])
        if (area, key) in self._tabs:
            self._sub[area].select(self._tabs[(area, key)])
        self.refresh()
        if select and key == 'rx':
            self._rx_select = select

    def set_status(self, text: str, note: bool = False):
        """ note: the answer of an action (delete, a failure) - a following 'loaded' does not hide it for NOTE_S """
        now = time.monotonic()
        if not note and now < self._note_until:
            return
        self._note_until = now + NOTE_S if note else 0.0
        self._status_var.set(f"{time.strftime(STATUS_TIME)}  {text}" if text else '')

    def _loaded(self):
        self.set_status(self._tr('bw_loaded'))

    def refresh(self):
        """ ask the tab in front now and every REFRESH_MS """
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass                    # the window goes: nothing to cancel
            self._after = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        area, key = self.visible_tab()
        getattr(self, f'_ask_{key}')()
        if key != 'overview' and getattr(self, '_overview', None) is not None:
            # the overview reads a snapshot (no core round): kept current behind the other tabs too, so a tab
            # change shows no old counts (PRIO 176: local and remote show the same once both have it)
            self._ask_overview()
        self._after = self.after(REFRESH_MS, self.refresh)

    def _ask(self, tab: str, query: str, done, **args) -> bool:
        """ one query of a tab at a time; done(value) in the Tk thread; a failure in the status line """
        if tab in self._pending:
            return False

        def came(ok, error, value):
            self._pending.pop(tab, None)
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            if ok:
                done(value)
            else:
                self.set_status(self._tr('bw_failed').format(str(error or '')[:120]), note=True)
        self._pending[tab] = -1         # before the ask: an answer may come at once (came() takes it out)
        ticket = ui_access.core_query_async(self._root_win, query, came, **args)
        if not ticket:
            self._pending.pop(tab, None)
            self.set_status(self._tr('bw_no_conn'), note=True)
            return False
        if tab in self._pending:
            self._pending[tab] = ticket
        return True

    def destroy_win(self):
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass                    # already gone with the window
            self._after = None
        for name in ('_overview_again', '_counters_again'):
            again = getattr(self, name, None)
            setattr(self, name, None)
            if again is not None:
                try:
                    self.after_cancel(again)
                except tk.TclError:
                    pass
        for ticket in list(self._pending.values()):
            if ticket > 0:
                ui_access.core_query_cancel(self._root_win, ticket)
        self._pending.clear()
        if getattr(self, '_overview', None) is not None:
            self._overview.destroy()
        if getattr(self, '_fwdq', None) is not None:
            self._fwdq.close()
        self._close_coord()
        super().destroy_win()

    def _table(self, parent, cols, height=TABLE_H):
        return SortableTree(parent, [(k, self._tr(t), w, *a) for k, t, w, *a in cols], height=height,
                            translate=False)

    def _text(self, parent, height=DETAIL_H):
        box = ttk.Frame(parent)
        text = tk.Text(box, height=height, wrap=tk.WORD, state=tk.DISABLED, borderwidth=0, highlightthickness=0)
        ysb = ttk.Scrollbar(box, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=ysb.set)
        text.grid(row=0, column=0, sticky='nsew')
        ysb.grid(row=0, column=1, sticky='ns')
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        return box, text

    @staticmethod
    def _put(text: tk.Text, value: str):
        text.configure(state=tk.NORMAL)
        text.delete('1.0', tk.END)
        text.insert('1.0', value or '')
        text.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------ Operation > Overview
    def _build_overview(self, frame):
        self._overview = BBSStatusView(frame, on_select=self._overview_select, on_action=self._overview_action,
                                       height=24)
        self._overview.pack(fill=tk.BOTH, expand=True)

    def _ask_overview(self):
        snap = ui_access.snapshot(self._root_win, 'bbs.state')
        self._overview_wait = snap is None      # PRIO 176: the remote GUI's first snapshot is still out
        if ui_access.snapshot_pending(self._root_win, 'bbs.state') and not getattr(self, '_overview_again', None):
            # GCV-33: the remote GUI showed the held snapshot (its login's, without the counts) until the next
            # refresh - its newer version is out: drawn as soon as it is here, not 2 s later
            self._overview_again = self.after(OVERVIEW_AGAIN_MS, self._overview_once_more)
        if snap is None:
            return
        self._overview.update_snapshot(snap if snap.get('on') else None)
        if not snap.get('on') and self.visible_tab()[1] == 'overview':
            self.set_status(self._tr('bw_off'))

    def _overview_once_more(self):
        self._overview_again = None
        try:
            self._ask_overview()
        except tk.TclError:
            pass                                # closed meanwhile

    def _overview_select(self, area: str, key: str):
        manager = getattr(self._root_win, 'toplevel_manager', None)
        folder = {'new': 'pms_in', 'hold': 'hold'}.get(area)
        if manager is None:
            return
        if folder and hasattr(manager, 'open_msg_center'):
            manager.open_msg_center(folder)
        elif area == 'partner' and key:
            self.select_partner(key)
        else:
            self.show('operation', 'queue')

    def _overview_action(self, action: str, call: str):
        from gui.bbs_gui.bbs_status_view import ACT_NOW
        if action == ACT_NOW:
            from gui.bbs_gui.guiBBS_fwd_start import StartWatch, result_text
            watch = getattr(self, '_start_watch', None)
            if watch is None:
                watch = self._start_watch = StartWatch(self._overview, self._root_win)
            watch.start([call], lambda results: self._overview.set_note(result_text(results, self._tr)))
            return
        ui_access.core_call_then(self._root_win, 'bbs.action', lambda _ok, _err: self._ask_overview(),
                                 action=action, call=call)

    # ------------------------------------------------------------------ Operation > Queue / Partner / Statistics
    def _build_fwdq(self):
        from gui.bbs_gui.guiBBS_fwd_q import FwdQEmbed
        frames = {bm.FWDQ_TABS[key]: self._tabs[('operation', key)] for key in bm.FWDQ_TABS}
        # the info line (why a forward did / did not start) above the window status line
        info = ttk.Frame(self)
        info.pack(side=tk.BOTTOM, fill=tk.X, padx=6, before=self._areas)
        return FwdQEmbed(self, self._root_win, frames, info, self._fwdq_select)

    def _fwdq_select(self, frame):
        key = next((k for k in bm.FWDQ_TABS if self._tabs.get(('operation', k)) is frame), 'queue')
        self._areas.select(self._sub['operation'])
        self._sub['operation'].select(frame)
        self._fwdq_tab(key)

    def _fwdq_tab(self, key: str):
        self._fwdq._tabctl_i = bm.FWDQ_TABS[key]

    def _ask_fwdq(self, key: str):
        self._fwdq_tab(key)
        self._fwdq.tasker()

    def _ask_queue(self):
        self._ask_fwdq('queue')

    def _ask_partner(self):
        self._ask_fwdq('partner')

    def _ask_statistic(self):
        self._ask_fwdq('statistic')

    def select_partner(self, call: str) -> bool:
        """ Operation > Partner on this partner (side panel, route audit, net map) """
        return self._fwdq.select_partner(call)

    def fwdq(self):
        """ the panel of the three tabs (tests, the forward jump) """
        return self._fwdq

    # ------------------------------------------------------------------ Diagnostics > Events
    def _build_events(self, frame):
        tr = self._tr
        bar = self._ev_bar = ttk.Frame(frame)
        bar.pack(fill=tk.X)
        self._kinds = bm.kind_choices(tr)
        self._sevs = bm.sev_choices(tr)
        ttk.Label(bar, text=tr('bw_c_kind')).pack(side=tk.LEFT)
        self._ev_kind = ttk.Combobox(bar, state='readonly', width=14, values=[t for _v, t in self._kinds])
        self._ev_kind.current(0)
        self._ev_kind.pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(bar, text=tr('bw_c_partner')).pack(side=tk.LEFT)
        self._ev_partner = tk.StringVar(self)
        ttk.Entry(bar, textvariable=self._ev_partner, width=10).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Label(bar, text=tr('bw_c_sev')).pack(side=tk.LEFT)
        self._ev_sev = ttk.Combobox(bar, state='readonly', width=12, values=[t for _v, t in self._sevs])
        self._ev_sev.current(0)
        self._ev_sev.pack(side=tk.LEFT, padx=(2, 8))
        self._ev_pause = tk.BooleanVar(self, value=False)
        ttk.Checkbutton(bar, text=tr('bw_pause'), variable=self._ev_pause).pack(side=tk.LEFT)
        ttk.Button(bar, text=tr('bw_clear'), command=self.clear_events).pack(side=tk.LEFT, padx=6)
        self._ev_count = ttk.Label(bar, text='')
        self._ev_count.pack(side=tk.RIGHT)
        for box in (self._ev_kind, self._ev_sev):
            box.bind('<<ComboboxSelected>>', lambda _e: self._ask_events(), add='+')
        pane = ttk.PanedWindow(frame, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._ev_table = self._table(pane, (('time', 'bw_c_time', 120), ('kind', 'bw_c_kind', 100),
                                            ('partner', 'bw_c_partner', 90), ('text', 'bw_c_text', 560),
                                            ('sev', 'bw_c_sev', 90)))
        pane.add(self._ev_table, weight=3)
        box, self._ev_detail = self._text(pane, height=4)
        pane.add(box, weight=1)
        self._ev_table.tree.bind('<<TreeviewSelect>>', lambda _e: self._event_selected(), add='+')

    def event_filter(self) -> tuple:
        kind = self._kinds[max(self._ev_kind.current(), 0)][0]
        sev = self._sevs[max(self._ev_sev.current(), 0)][0]
        return ([kind] if kind else []), self._ev_partner.get().strip().upper()[:12], sev

    def _ask_events(self):
        if self._ev_pause.get():
            return
        filt = self.event_filter()
        if filt != self._ev_filter:
            self._ev_filter = filt
            self._events.reset()
            self._ev_table.set_rows([])
        kinds, partner, sev = filt
        self._ask('events', 'bbs.events', self._events_came, kinds=kinds, partner=partner, severity=sev,
                  since_seq=self._events.last_seq, limit=bm.EVENTS_LIMIT)

    def _events_came(self, value):
        if self._ev_filter != self.event_filter():
            return                      # the filter changed meanwhile: the next ask starts anew
        if self._events.add(value):
            self._ev_table.set_rows([bm.event_row(e, self._tr) for e in reversed(self._events.events)])
        self._ev_count.configure(text=self._tr('bw_count').format(len(self._events.events)))
        self._loaded()

    def clear_events(self):
        self._events.clear()
        self._ev_table.set_rows([])
        self._put(self._ev_detail, '')
        self._ev_count.configure(text=self._tr('bw_count').format(0))

    def _event_selected(self):
        self._put(self._ev_detail, bm.event_detail(self._events.by_iid(self._ev_table.selected()), self._tr))

    # ------------------------------------------------------------------ Diagnostics > Hold log
    def _build_hold(self, frame):
        tr = self._tr
        bar = self._hold_bar = ttk.Frame(frame)
        bar.pack(fill=tk.X)
        self._hold_newer = ttk.Button(bar, text=tr('bw_newer'), command=lambda: self._hold_page(-1))
        self._hold_newer.pack(side=tk.LEFT)
        self._hold_older = ttk.Button(bar, text=tr('bw_older'), command=lambda: self._hold_page(1))
        self._hold_older.pack(side=tk.LEFT, padx=4)
        self._hold_label = ttk.Label(bar, text='')
        self._hold_label.pack(side=tk.LEFT, padx=8)
        ttk.Button(bar, text=tr('bw_hold_open'), command=self.open_hold).pack(side=tk.RIGHT)
        self._hold_table = self._table(frame, (('time', 'bw_c_time', 120), ('bid', 'bw_c_bid', 130),
                                               ('action', 'bw_c_action', 110), ('reason', 'bw_c_reason', 380),
                                               ('by', 'bw_c_by', 90), ('via', 'bw_c_via', 90)), height=TABLE_H + 4)
        self._hold_table.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._hold_table.tree.bind('<Double-1>', lambda _e: self.open_hold(), add='+')

    def _ask_hold(self):
        self._ask('hold', 'bbs.hold_log', self._hold_came, offset=self._hold_offset, limit=100)

    def _hold_came(self, value):
        self._hold_answer = value if isinstance(value, dict) else {}
        rows = list(self._hold_answer.get('rows') or [])
        self._hold_table.set_rows([bm.hold_row(r, i, self._tr) for i, r in enumerate(rows)])
        self._hold_label.configure(text=bm.page_text(self._hold_answer, self._tr))
        self._hold_newer.state(['!disabled' if self._hold_offset > 0 else 'disabled'])
        self._hold_older.state(['!disabled' if self._hold_answer.get('next') is not None else 'disabled'])
        self._loaded()

    def _hold_page(self, step: int):
        if step > 0 and self._hold_answer.get('next') is not None:
            self._hold_offset = int(self._hold_answer['next'])
        elif step < 0:
            self._hold_offset = max(0, self._hold_offset - 100)
        self._ask_hold()

    def open_hold(self):
        manager = getattr(self._root_win, 'toplevel_manager', None)
        if manager is not None and hasattr(manager, 'open_msg_center'):
            manager.open_msg_center('hold')

    # ------------------------------------------------------------------ Diagnostics > Receive errors
    def _build_rx(self, frame):
        tr = self._tr
        bar = self._rx_bar = ttk.Frame(frame)
        bar.pack(fill=tk.X)
        self._rx_view_btn = ttk.Button(bar, text=tr('bw_rx_view'), command=self.view_rx)
        self._rx_view_btn.pack(side=tk.LEFT)
        self._rx_del_btn = ttk.Button(bar, text=tr('bw_rx_delete'), command=self.delete_rx)
        self._rx_del_btn.pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text=tr('bw_reload'), command=self._ask_rx).pack(side=tk.LEFT)
        info = ttk.Label(bar, text='ⓘ')
        info.pack(side=tk.RIGHT)
        Tooltip(info, lambda: tr('bw_rx_tip'))
        self._rx_label = ttk.Label(bar, text='')
        self._rx_label.pack(side=tk.RIGHT, padx=8)
        pane = ttk.PanedWindow(frame, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._rx_table = self._table(pane, (('time', 'bw_c_time', 120), ('partner', 'bw_c_partner', 90),
                                            ('bid', 'bw_c_bid', 130), ('reason', 'bw_c_reason', 420),
                                            ('size', 'bw_c_size', 80, tk.E)), height=8)
        pane.add(self._rx_table, weight=1)
        box, self._rx_text = self._text(pane, height=DETAIL_H)
        self._rx_text.configure(font='TkFixedFont', wrap=tk.NONE)
        pane.add(box, weight=2)
        self._rx_table.tree.bind('<Double-1>', lambda _e: self.view_rx(), add='+')
        self._rx_table.tree.bind('<<TreeviewSelect>>', lambda _e: self._rx_buttons(), add='+')
        self._rx_buttons()

    def _rx_buttons(self):
        state = '!disabled' if self._rx_table.selected() else 'disabled'
        for btn in (self._rx_view_btn, self._rx_del_btn):
            btn.state([state])

    def _ask_rx(self):
        self._ask('rx', 'bbs.rx_errors', self._rx_came)

    def _rx_came(self, value):
        rows = [bm.rx_row(r) for r in (value if isinstance(value, list) else []) if isinstance(r, dict)]
        self._rx_table.set_rows(rows)
        self._rx_label.configure(text='' if rows else self._tr('bw_rx_none'))
        wanted = getattr(self, '_rx_select', '')
        if wanted and any(iid == wanted for iid, _v, _t in rows):
            self._rx_table.tree.selection_set(wanted)
            self._rx_select = ''
        self._rx_buttons()
        self._loaded()

    def view_rx(self):
        name = self._rx_table.selected()
        if not name:
            return
        self._ask('rx_read', 'bbs.rx_error_read', lambda got, n=name: self._rx_read_came(n, got), name=name)

    def _rx_read_came(self, name, got):
        self._rx_shown = name
        self._put(self._rx_text, bm.rx_text(got, self._tr))

    def delete_rx(self):
        name = self._rx_table.selected()
        if not name or not messagebox.askyesno(self._tr('bw_tab_rx'), self._tr('bw_rx_ask').format(name),
                                               parent=self):
            return

        def done(ok, error, result):
            if not ok:
                self.set_status(self._tr('bw_failed').format(str(error or '')[:120]), note=True)
                return
            self.set_status(self._tr('bw_rx_deleted' if result else 'bw_rx_gone').format(name), note=True)
            if self._rx_shown == name:
                self._put(self._rx_text, '')
            self._ask_rx()
        if not ui_access.core_call_result(self._root_win, 'bbs.rx_error_delete', done, name=name):
            self.set_status(self._tr('bw_no_conn'), note=True)

    # ------------------------------------------------------------------ Diagnostics > Counters
    def _build_counters(self, frame):
        tr = self._tr
        left = ttk.LabelFrame(frame, text=tr('bw_cnt_passive'), padding=4)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))
        self._cnt_sum = ttk.Label(left, text='')
        self._cnt_sum.pack(fill=tk.X)
        self._cnt_table = self._table(left, (('name', 'bw_c_name', 220), ('value', 'bw_c_value', 90, tk.E)),
                                      height=TABLE_H + 2)
        self._cnt_table.pack(fill=tk.BOTH, expand=True)
        right = ttk.LabelFrame(frame, text=tr('bw_cnt_ports'), padding=4)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._port_table = self._table(right, (('port', 'bw_c_port', 60), ('block', 'bw_c_block', 140),
                                               ('bytes', 'bw_c_bytes', 90, tk.E), ('tasks', 'bw_c_tasks', 80, tk.E)),
                                       height=TABLE_H + 3)
        self._port_table.pack(fill=tk.BOTH, expand=True)

    def _ask_counters(self):
        self._ask('counters', 'bbs.passive_stats', self._counters_came)
        state = ui_access.snapshot(self._root_win, 'bbs.fwd_q_state')
        # GCV-37: the remote GUI's first answer (or a newer version) is out - busy, drawn again as soon as it is here
        pending = ui_access.snapshot_pending(self._root_win, 'bbs.fwd_q_state')
        self._counters_wait = state is None or pending
        if pending and not getattr(self, '_counters_again', None):
            self._counters_again = self.after(OVERVIEW_AGAIN_MS, self._counters_once_more)
        if isinstance(state, Mapping):      # GCV-37: locally frozen (mappingproxy), remotely a dict
            self._port_table.set_rows(bm.port_rows(state, self._tr))

    def _counters_once_more(self):
        self._counters_again = None
        try:
            if self.visible_tab() == ('diag', 'counters'):
                state = ui_access.snapshot(self._root_win, 'bbs.fwd_q_state')
                pending = ui_access.snapshot_pending(self._root_win, 'bbs.fwd_q_state')
                self._counters_wait = state is None or pending
                if isinstance(state, Mapping):
                    self._port_table.set_rows(bm.port_rows(state, self._tr))
                if pending:                             # only while a fetch is out (a refusal stays None: no loop)
                    self._counters_again = self.after(OVERVIEW_AGAIN_MS, self._counters_once_more)
            else:
                self._counters_wait = False             # another tab: nothing of it waits
        except tk.TclError:
            pass                                        # closed meanwhile

    def _counters_came(self, value):
        stats = value if isinstance(value, dict) else {}
        self._cnt_table.set_rows(bm.counter_rows(stats))
        self._cnt_sum.configure(text=bm.counter_sum(stats, self._tr))
        self._loaded()
