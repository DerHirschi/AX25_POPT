import datetime
import time
from collections import deque
import random
import tkinter as tk

from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
from gui.guiToplevelBase import theme_scrolled_text

from cfg.bundled import bundled
from cfg.constant import APRS_MAX_BUFFER, APRS_MAX_TREE_ITEMS
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.gui_fnc import delete_tree
from fnc.str_fnc import tk_filter_bad_chars, get_strTab
from gui.aprs import aprs_pages, aprs_ui
from gui.aprs.guiAPRS_Monitor.mon_core import MonCore, Symbols
from gui.aprs.guiAPRS_Monitor.mon_text import MonTextQueue
from gui.MapView.tkMapView_override import SafeTkinterMapView
from gui.aprs.guiAPRS_Monitor.guiAPRSmon_DIGI_Tab import APRSmonDIGIMonTree
from gui.aprs.guiAPRS_Monitor.guiAPRSmon_IGate_Tab import IGateTab
from gui.aprs.guiAPRS_Monitor.mon_stats_tab import MonStatsFrame
from gui.aprs.guiAPRS_Monitor.telem_tab import TelemFrame
from gui.aprs.guiAPRS_Monitor.mon_tabs import TABLES, MonDetailFrame, MonFilterBar, load_filter_cfg, \
    make_table, save_filter_cfg, table_add
from gui.aprs.guiAPRS_Monitor.detail_model import newest_packet_of
from gui.aprs.guiAPRS_Monitor.guiAPRSmon_ownIGate_Mon import APRSmonIGateMonTree
from gui.aprs.guiAPRS_SMS_frame import APRSChatFrame
from gui import fonts

FILL_ROUND_S = 0.025            # R77: opening fill per tasker round (Tk step < 100 ms)
APRS_MON_MAX_LINES = 10000      # R47: the monitor text keeps the newest lines only


def trim_text_lines(text_widget, max_lines: int = APRS_MON_MAX_LINES):
    """ delete the oldest lines so that at most max_lines are left """
    last = int(text_widget.index('end-1c').split('.')[0])
    if last > max_lines:
        text_widget.delete('1.0', f'{last - max_lines + 1}.0')


def _pack_key(pack: dict) -> tuple:
    """ one received packet: the same RAW line on the same port at the same time (R77 fill dedup) """
    rx_time = pack.get('rx_time')
    stamp = rx_time.timestamp() if hasattr(rx_time, 'timestamp') else rx_time
    return pack.get('raw'), pack.get('port_id'), stamp


class AISmonitor(tk.Toplevel):
    _rx_next = None                 # R77: offset of the next RX buffer page (None: all there)
    _tab_next = None                # R77: offset of the next aprs.mon_tables page
    _fill_gen = 0                   # A15: see _page
    _live_keys = None               # R77: keys of the packets that came during the fill (shown already)

    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        try:
            self._init_win(root_win)
        except Exception:
            self._abort_init(root_win)
            raise

    def _abort_init(self, root_win):
        """ R47 A6: building failed - no half-built window is left behind. The map may have started its
            tile threads: then the window GC destroys the window once they are gone (tasker, _quit). """
        self._quit = True
        self._withdrawn = True
        self.is_destroyed = False
        try:
            self.withdraw()
        except tk.TclError:
            pass                        # the Toplevel itself is already gone
        map_widget = getattr(self, '_map_widget', None)
        if map_widget is not None:
            map_widget.running = False
            map_widget.image_load_queue_tasks = []
            map_widget.image_load_queue_results = []
            for thread in map_widget.get_threads():
                self._add_thread_gc(thread)
        manager = getattr(root_win, 'toplevel_manager', None)
        if manager is not None and getattr(manager, 'aprs_mon_win', None) is self:
            manager.aprs_mon_win = None
        if self.all_dead():
            self.is_destroyed = True
            tk.Toplevel.destroy(self)
        elif hasattr(root_win, 'add_win_gc'):
            root_win.add_win_gc(self)

    def _init_win(self, root_win):
        self._root_cl       = root_win
        self._getTabStr     = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._text_size     = int(self._root_cl.text_size)
        self._win_height    = 680
        self._win_width     = 1200
        # self.style = self._root_cl.style
        self.title(self._getTabStr('aprs_mon'))
        self.geometry(f"{self._win_width}x"
                      f"{self._win_height}+"
                      f"{self._root_cl.main_win.winfo_x()}+"
                      f"{self._root_cl.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        # self.resizable(False, False)
        super().lift()
        ##############################################
        # Fern-GUI S2 order 5: the core only over the facade (queries of ax25aprs/aprs_ui_port.py, mon_core.py)
        ais_cfg = aprs_ui.cfg(self).get_CFG_aprs_ais() or {}
        self._own_lat, self._own_lon = ais_cfg.get('ais_lat', 0.0), ais_cfg.get('ais_lon', 0.0)
        self._mon_core               = MonCore(self)
        self._symbols                = Symbols()
        self._aprs_icon_tab_16       = root_win.guiIcon.get_aprs_icon_tab_16()
        self._aprs_icon_tab_24       = root_win.guiIcon.get_aprs_icon_tab_24()
        ####
        # Bounded: while the window is hidden nothing is processed (W6). The trees keep at most
        # APRS_MAX_TREE_ITEMS rows, older queued updates would scroll out anyway.
        self._tasker_q               = deque(maxlen=APRS_MAX_TREE_ITEMS)
        self._tasker_q_prio          = deque(maxlen=APRS_MAX_TREE_ITEMS)
        # R47 A2: the opening fill (stations, objects, RX buffer) has its own queue. It is bounded by
        # the sources themselves; in the shared queue the stations were pushed out by the RX buffer.
        self._tasker_q_init          = deque()
        # R77 (TW-P147-8): the RX buffer and the station tables come page by page - the first page at once (first
        # picture), one more page per tasker round. The window keeps its copy of the buffer: a filter change
        # rebuilds from it without asking the core again
        self._rx_local               = deque(maxlen=APRS_MAX_BUFFER)
        self._rx_next                = None     # offset of the next RX buffer page, None: all there
        self._fill_gen               = 0        # A15: the round of the opening fill (a page of an older one: dropped)
        self._tab_next               = None     # offset of the next aprs.mon_tables page
        self._objects_n              = 0
        self._tasker_q_dropped       = 0
        self._tasker_q_drop_log_time = 0.0
        self._10_sec_task_timer      = time.time() + 10
        self._1_sec_task_timer       = 0.0
        ####
        self._marker_timeout         = 30  # Minuten, bis Marker gelöscht wird (anpassen nach Bedarf)
        self._markers                = {}  # {call: {'marker': MarkerObj, 'lat': float, 'lon': float}}
        self._paths                  = []  # Liste von Path-Objekten für Verbindungslinien
        self._current_path           = None
        # Map View Thread Ctrl.
        self._quit                   = False
        self._withdrawn              = False
        # R58: the core writes the monitor text (aprs.mon_text), the window inserts it in packet order
        self._mon_text               = MonTextQueue(self._ask_mon_text, self._insert_mon_text)
        self.is_destroyed            = False
        ##############################################
        self._autoscroll_var        = tk.BooleanVar(self, value=True)
        # IGate/Digi tabs read the port of the monitor filter from here
        self.port_filter_var        = tk.StringVar(self, value='')
        self._paused                = False
        ##############################################
        main_f = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        # G3: one filter for the tables and the text monitor (SKIZZE_APRS_GUI §3.2)
        self._filter_bar = MonFilterBar(main_f, load_filter_cfg(self),
                                        list((aprs_ui.cfg(self).get_port_CFGs() or {}).keys()),
                                        on_apply=self._filter_applied, on_pause=self._set_paused)
        self._filter_bar.pack(fill='x', expand=False, pady=(2, 4))
        self._mon_filter = self._filter_bar.filter
        self.port_filter_var.set(self._mon_filter.cfg['port'])
        ##############################################
        pw      = ttk.PanedWindow(main_f, orient='horizontal')
        pw.pack(fill='both', expand=True)
        tree_f  = ttk.Frame(pw)
        mon_f   = ttk.Frame(pw)
        pw.add(tree_f, weight=1)
        pw.add(mon_f,  weight=1)
        ##############################################
        tab = ttk.Notebook(tree_f)
        tab.pack(fill='both', expand=True)
        self._table_nb = tab
        ##############################################
        igate_list_f = ttk.Frame(tab)
        self._tables        = {table_id: make_table(tab, table_id, icons=self._aprs_icon_tab_16,
                                                    max_rows=APRS_MAX_TREE_ITEMS)
                               for table_id in TABLES}
        self._igate_tab     = IGateTab(self, igate_list_f)
        self._igate_mon_cl  = APRSmonIGateMonTree(tab, self)
        self._digi_mon_cl   = APRSmonDIGIMonTree(tab, self)
        igate_list_f.pack(fill='both', expand=True)
        ##############################################
        tab.add(self._tables['nodes'],    text=self._getTabStr('aprs_mon_tab_nodes'))
        tab.add(igate_list_f,             text="IGate Status")
        for table_id in ('objects', 'wx', 'msg', 'bulletin', 'packets'):
            tab.add(self._tables[table_id], text=self._getTabStr(TABLES[table_id][4]))
        tab.add(self._igate_mon_cl,       text="IGate-Monitor")
        tab.add(self._digi_mon_cl,        text="DIGI-Monitor")
        for table in self._tables.values():
            table.set_filter(self._mon_filter)
            table.row_menu([
                ('copy_rows', 'rm_copy_rows'),
                ('action', 'aprs_mon_m_copy_raw', lambda iid, t=table: self._copy_raw(t, iid), '#iid'),
                ('sep',),
                ('action', 'aprs_mon_m_filter_call', lambda iid, t=table: self._filter_on_row(t, iid), '#iid'),
            ])
            table.tree.bind('<<TreeviewSelect>>', lambda e, t=table: self._row_selected(e, t))
        # PRIO 67 stage 2: IGate status, IGate and DIGI monitor (only open/show, gui/aprs/aprs_row_actions.py)
        from gui.aprs.aprs_row_actions import call_entries
        from gui.gui_classes.guiCL_row_menu import RowMenu
        for tree, column in ((self._igate_tab.tree, 'call'), (self._igate_mon_cl.own_igate_tree, 'node_id'),
                             (self._digi_mon_cl.digi_tree, 'node_id')):
            RowMenu(tree, call_entries(self._root_cl, column), self._getTabStr)
        ##############################################
        # Frame für den linken Bereich
        ##############################################
        # PW für den rechten Bereich
        tab2 = ttk.Notebook(mon_f)
        tab2.pack(fill='both', expand=True)
        ##############################################
        # G4: details of the chosen packet, first tab on the right (SKIZZE_APRS_GUI §3.4)
        self._detail = MonDetailFrame(tab2, get_buffer=self._detail_packets,
                                      get_decisions=self._get_decisions,
                                      on_filter_call=lambda call: self._filter_bar.filter_call(call),
                                      get_telemetry=self._mon_core.telemetry)
        self._mon_core.on_telemetry = self._telemetry_came
        mon_tab_f = ttk.Frame(tab2)
        map_tab_f = ttk.Frame(tab2)
        sms_tab_f = APRSChatFrame(tab2, self)

        mon_tab_f.pack(fill='both', expand=True)
        map_tab_f.pack(fill='both', expand=True)
        sms_tab_f.pack(fill='both', expand=True)

        tab2.add(self._detail, text=self._getTabStr('aprs_mon_tab_details'))
        # G5: analysis (SKIZZE_APRS_GUI §3.5), counters from the core, refreshed once a second while visible
        self._right_tabs = tab2
        self._stats_tab  = MonStatsFrame(tab2, get_stats=self._mon_core.stats)
        tab2.add(self._stats_tab, text=self._getTabStr('aprs_mon_tab_analysis'))
        # PRIO 37 T2: telemetry (receive only), refreshed like the analysis while visible
        self._telem_tab  = TelemFrame(tab2, get_store=self._mon_core.telemetry,
                                      on_filter_call=lambda call: self._filter_bar.filter_call(call),
                                      on_show_map=self._show_call_on_map)
        self._map_tab_f  = map_tab_f
        tab2.add(self._telem_tab, text=self._getTabStr('aprs_mon_tab_telemetry'))
        tab2.add(mon_tab_f, text="Monitor")
        tab2.add(map_tab_f, text="Map")
        tab2.add(sms_tab_f, text="SMS")
        ##############################################
        # Monitor
        left_frame  = ttk.Frame(mon_tab_f)
        l1_frame    = ttk.Frame(mon_tab_f)

        left_frame.pack( padx=5, pady=5, fill='both', expand=True)
        l1_frame   .pack(padx=5,         fill='x',    expand=False)

        self.text_widget = ScrolledText(left_frame,
                                        background='black',
                                        foreground='green',
                                        width=85
                                        )
        self.text_widget.configure(font=fonts.mono(self, self._text_size))
        self.text_widget.pack(fill='both', expand=True)
        theme_scrolled_text(self.text_widget)     # GUI-66: no light scroll bar under awdark

        ttk.Checkbutton(l1_frame   ,
                       variable=self._autoscroll_var,
                       text="Autoscroll  ",
                       command=self._scroll_to_end).pack(side='left', padx=2)
        ttk.Button(l1_frame   ,
                  text=self._getTabStr('delete'),
                  command=self._del_buffer
                  ).pack(side='left', padx=10)
        ##############################################
        # MAP
        f1 = ttk.Frame(map_tab_f)
        f2 = ttk.Frame(map_tab_f)

        f1.pack(padx=5, pady=5, fill='both', expand=True)
        f2.pack(padx=5,         fill='x',    expand=False)
        ##############################################
        # Erstelle das Map-Widget
        self._map_widget = SafeTkinterMapView(root_win=self, master=f1, corner_radius=0)
        self._map_widget.pack(fill="both", expand=True)

        # Setze die anfängliche Position und Zoom-Level (z. B. Europa)
        self._map_widget.set_position(self._own_lat, self._own_lon)  # Paris als Startpunkt
        self._map_widget.set_zoom(8)
        # self._map_widget.bind("<<MapViewZoom>>", self._on_zoom_change)
        ########################################################
        # f2
        ttk.Button(f2,
                   text='Reset Map',
                   command=lambda : self._clear_map_markers()
        ).pack(anchor='w', padx=20)
        ########################################################

        ########################################################
        self.bind('<Control-plus>', lambda event: self._increase_textsize())
        self.bind('<Control-minus>', lambda event: self._decrease_textsize())
        ########################################################
        self.init_ais_mon()             # R77: the packets first - the first picture
        self._init_station_tables()
        self._igate_tab.init_tree()
        self._igate_mon_cl.init_tree()
        self._digi_mon_cl.init_tree()
        sms_tab_f.update_aprs_msg_frame()
        root_win.toplevel_manager.aprs_mon_win = self


    #############################################################
    def add_to_tree(self, tree_data: tuple, tree, add_to_end=True, auto_scroll=True, replace_ent=False, prio=True):
        self._add_tasker_q("_add_to_tree", (tree_data, tree, add_to_end, auto_scroll, replace_ent), prio=prio)

    def _add_to_tree_task(self, tree_data: tuple, tree, add_to_end=True, auto_scroll=True, replace_ent=False):
        """ IGate/Digi tabs (plain Treeviews); the other tables are MonTables (mon_tabs.py) """
        is_scrolled_to_top = tree.yview()[0] == 0.0
        image              = self._aprs_icon_tab_16.get(tree_data[-1], None)
        if replace_ent:
            items = list(tree.get_children())
            for index, item in enumerate(items):
                if tree.set(item, 'node_id') == tree_data[0]:
                    tree.delete(item)
                    break

        if add_to_end:
            index = 'end'
        else:
            index = 0

        tree_data_f = [tk_filter_bad_chars(el) if type(el) == str else el for el in tree_data[:-1]]

        try:
            if image:
                tree.image_ref = image
                tree.insert('', index, values=tree_data_f, image=image)
            else:
                tree.insert('', index, values=tree_data_f)
        except tk.TclError as ex:
            logger.warning("TCL Error in AISmonitor add_to_tree")
            logger.warning(ex)
            return

        tree_items = tree.get_children()
        if len(tree_items) > APRS_MAX_TREE_ITEMS:
            for item in tree_items[APRS_MAX_TREE_ITEMS:]:
                tree.delete(item)

        if not is_scrolled_to_top and not add_to_end and auto_scroll :
            try:
                tree.yview_scroll(1, "units")
            except tk.TclError:
                pass

    # ---------------------------------------------------------------- MonTables (G3)
    def _table_add(self, table_id: str, entry: dict):
        table = self._tables.get(table_id)
        if table is None:
            return
        symbol = None
        if table_id in ('wx', 'msg', 'bulletin'):
            symbol = self._symbols.get(entry.get('from', ''))
        try:
            table_add(table, entry, symbol=symbol)
        except tk.TclError as ex:
            logger.warning(f"APRS-Monitor: table {table_id}: {ex}")

    def _pack_to_tables(self, pack: dict, queued=False, init=False):
        """ a received packet into the packet table and, by type, WX/message/bulletin """
        targets = ['packets']
        if pack.get('weather'):
            targets.append('wx')
        elif pack.get('format', '') == 'message':
            targets.append('msg')
        elif pack.get('format', '') == 'bulletin':
            targets.append('bulletin')
        for table_id in targets:
            if init:
                self._tasker_q_init.append(('table_add', (table_id, pack)))
            elif queued:
                self._add_tasker_q('table_add', (table_id, pack), prio=False)
            else:
                self._table_add(table_id, pack)

    def _init_station_tables(self):
        self._objects_n = 0
        self._tab_next = 0
        self._station_page()

    def _page(self, name: str, offset: int, take):
        """ A15 (N165, R83): one page of a table without waiting - take(page) when its answer came (page None:
        refused or none), in a later collector round; the old waiting read only without query_async. The result
        of take when it ran at once, else -1 (on its way) """
        gen = self._fill_gen

        def done(ok, _error='', value=None):
            if gen != self._fill_gen or self._quit:
                return                  # closed, or the fill started again (filter): an old page
            try:
                take(value if ok else None)
            except tk.TclError:
                pass                    # the window closed meanwhile
        if aprs_ui.query_async(self, name, done, offset=offset):
            return -1
        return take(aprs_ui.query(self, name, offset=offset))

    def _station_page(self):
        """ one page of aprs.mon_tables into the init queue; the next one in a later tasker round (R77) """
        offset, self._tab_next = self._tab_next, None
        return self._page('aprs.mon_tables', offset, lambda page: self._station_page_came(offset, page))

    def _station_page_came(self, offset, page):
        n = aprs_pages.count(page)
        if not n:
            return
        tables = aprs_ui.unpacked(page)
        for ent in tables.get('nodes') or []:
            if ent.get('node_id'):
                self._symbols.node(ent)
                self._tasker_q_init.append(('table_add', ('nodes', ent)))
        for ent in tables.get('objects') or []:
            if ent.get('node_id') and self._objects_n < APRS_MAX_TREE_ITEMS:
                self._objects_n += 1
                self._tasker_q_init.append(('table_add', ('objects', ent)))
        self._tab_next = offset + n

    def _filter_applied(self, flt):
        """ filter bar: the tables re-decide every row, the text monitor is rebuilt from the buffer (M1) """
        old_port = self.port_filter_var.get()
        self._mon_filter = flt
        self.port_filter_var.set(flt.cfg['port'])
        save_filter_cfg(self, flt.cfg)
        for table in self._tables.values():
            table.set_filter(flt)
        self.text_widget.delete(0.0, tk.END)
        self.init_ais_mon(init_tree=False)
        if old_port != flt.cfg['port']:
            self._drop_queued_rows((self._igate_mon_cl.own_igate_tree, self._digi_mon_cl.digi_tree))
            delete_tree(tree=self._igate_mon_cl.own_igate_tree)
            delete_tree(tree=self._digi_mon_cl.digi_tree)
            self._igate_mon_cl.init_tree()
            self._digi_mon_cl.init_tree()
        self._update_counts()

    def _drop_queued_rows(self, trees):
        """ R47 A5: rows already queued for these trees were filtered by the old port - drop them """
        for queue in (self._tasker_q_prio, self._tasker_q):
            keep = [(task, arg) for task, arg in queue if not (task == '_add_to_tree' and arg[1] in trees)]
            if len(keep) != len(queue):
                queue.clear()
                queue.extend(keep)

    def _set_paused(self, paused: bool):
        """ pause: nothing new is shown, the packets wait in the (bounded) queue; resume catches up """
        self._paused = bool(paused)
        if not self._paused and self._tasker_q_dropped:
            logger.info(f"APRS-Monitor: während der Pause wurden {self._tasker_q_dropped} ältere "
                        f"Aktualisierungen verworfen (Warteschlange voll)")
            self._tasker_q_dropped = 0

    def _refresh_stats_tab(self):
        """ analysis and telemetry tab: only the visible one reads the core """
        for tab in (getattr(self, '_stats_tab', None), getattr(self, '_telem_tab', None)):
            if tab is None:
                continue
            try:
                if self._right_tabs.select() != str(tab):
                    continue
            except tk.TclError:
                return
            tab.refresh()

    def _update_counts(self):
        table = self._tables.get('nodes')
        if table is None:
            return
        try:
            self._table_nb.tab(table, text=f"{self._getTabStr('aprs_mon_tab_nodes')} ({table.shown_count()})")
        except tk.TclError:
            pass

    def _get_decisions(self, raw):
        return aprs_ui.query(self, 'aprs.decisions', text=raw) or {}

    def _rx_packets(self, call: str) -> list:
        """ the packets of one sender in the core's RX buffer, oldest first """
        return (aprs_ui.unpacked(aprs_ui.query(self, 'aprs.rx_packets', call=call)) or []) if call else []

    def _detail_packets(self) -> list:
        """ for the detail view: the sender's packets (the same packet seen again) """
        return self._rx_packets((self._detail.pack_data or {}).get('from', ''))

    def _ais_loc(self) -> str:
        """ the own locator as the APRS station takes it (its setting, else the GUI's) """
        mirror = aprs_ui.cfg(self)
        return (mirror.get_CFG_aprs_ais() or {}).get('ais_loc', '') or mirror.get_guiCFG_locator() or ''

    def _row_selected(self, event, table):
        selected = table.tree.selection()
        if selected:
            pack = table.row_pack(selected[0]) or {}
            if not pack.get('raw'):                     # station/object row: its newest packet
                call = table.row_key(selected[0]) or pack.get('node_id', '')
                pack = newest_packet_of(call, self._rx_packets(call)) or pack
            self._detail.show(pack)
        self._draw_connection(event, table)

    def _copy_raw(self, table, iid):
        pack = table.row_pack(iid) or {}
        raw = pack.get('raw', '')
        if raw:
            self.clipboard_clear()
            self.clipboard_append(raw)

    def _filter_on_row(self, table, iid):
        pack = table.row_pack(iid) or {}
        call = table.row_key(iid) or pack.get('from', '') or pack.get('node_id', '')
        if call:
            self._filter_bar.filter_call(call)

    #############################################################
    # IGate Tree
    def igate_tree_update(self, pack: dict):
        # called from the APRS-IS / port RX threads: no Tk access here (T2)
        self._add_tasker_q("igate_tree_update", pack)

    #############################################################
    # DIGI Tree
    def digi_tree_update(self, pack: dict):
        # called from the port RX threads: no Tk access here (T2)
        self._add_tasker_q("digi_tree_update", pack)

    #############################################################
    # Obj Tree
    #############################################################
    def init_ais_mon(self, init_tree=True):
        """ opening (init_tree): the first page of the RX buffer now, the rest in the tasker (R77). A filter
        change: the text monitor again from the window's copy of the buffer, without asking the core """
        self._mon_text.reset()          # texts still under way belong to the old filter
        if not init_tree:
            self._mon_text.add(self._mon_shown(self._rx_local))
            return
        self._rx_local.clear()
        self._rx_next = 0
        self._live_keys = set()
        self._rx_page()                 # A15: without waiting; no APRS: _no_ais() when its answer came

    def _no_ais(self):
        self.text_widget.insert(tk.END, "*** ERROR: No AIS found ***")
        logger.error("*** ERROR: No AIS found ***")

    def _mon_shown(self, packs) -> list:
        flt = self._mon_filter
        if not flt.applies_to_monitor():
            return [el for el in packs if el]
        return [el for el in packs if el and flt.matches(el)]

    def _rx_page(self):
        """ one page of the RX buffer: into the tables (init queue), the copy and the text monitor; the entries
        got, None without APRS, -1 on its way (A15: asked without waiting) """
        offset, self._rx_next = self._rx_next, None
        return self._page('aprs.rx_buffer', offset, lambda page: self._rx_page_came(offset, page))

    def _rx_page_came(self, offset, page):
        if page is None:
            if offset == 0:             # A15: the first page said so before at once (init_ais_mon)
                self._no_ais()
            return None
        packs = [el for el in aprs_ui.unpacked(page) if el]
        if self._live_keys:
            packs = [el for el in packs if _pack_key(el) not in self._live_keys]    # came live, shown already
        for el in packs:
            self._pack_to_tables(el, init=True)
        self._rx_local.extend(packs)
        self._mon_text.add(self._mon_shown(packs))
        if page:
            self._rx_next = offset + len(page)
        else:
            self._live_keys = None      # the fill is through
        return len(page)

    def _telemetry_came(self):
        """ R68: new telemetry (asked without waiting): the visible telemetry list follows at once (not only with
        the 1-s tick, review B1), the packet shown in detail gets its converted values """
        try:
            if self._quit:
                return
            self._refresh_stats_tab()
            stats_tab = getattr(self, '_stats_tab', None)
            if stats_tab is not None and getattr(stats_tab, 'empty', False):
                stats_tab.refresh()         # A15 (R83): its first answer, also while another tab is shown
            if self._detail.winfo_exists() and self._detail.pack_data:
                self._detail.show(self._detail.pack_data)
        except tk.TclError:
            pass                        # the window closed meanwhile

    def _ask_mon_text(self, packs, done):
        return aprs_ui.query_then(self, 'aprs.mon_text', done, packs=aprs_ui.packed(packs), loc=self._ais_loc())

    def _insert_mon_text(self, texts):
        if self._quit or not texts:
            return
        for text in texts:
            self.text_widget.insert(tk.END, tk_filter_bad_chars(text))
        trim_text_lines(self.text_widget)
        self._scroll_to_end()

    ###########################################################
    def tasker(self):
        if self._quit:
            if self.is_destroyed:
                return True
            if self.all_dead():
                self.is_destroyed = True
                tk.Toplevel.destroy(self)
            return True
        if self._withdrawn:
            return False
        ret = False
        if time.time() > self._1_sec_task_timer:
            self._1_sec_task_timer = time.time() + 1
            self._refresh_stats_tab()
        if time.time() > self._10_sec_task_timer:
            self._10_sec_task_timer = time.time() + 10
            self._check_map_timeouts()
            self._update_counts()
            ret = True

        if hasattr(self._map_widget, 'tasker'):
            ret = self._map_widget.tasker()
        self._mon_text.retry()
        busy = False
        if (self._tasker_q or self._tasker_q_prio) and not getattr(self, '_paused', False):
            tasker_n = 20
            while (self._tasker_q_prio or self._tasker_q) and tasker_n:
                queue = self._tasker_q_prio if self._tasker_q_prio else self._tasker_q
                self._run_task(*queue.popleft())
                tasker_n -= 1
            busy = True
        if not getattr(self, '_paused', False):
            self._fill_round()
        return ret or busy or bool(self._mon_text.pending())     # texts waiting: the next batch soon

    def _fill_round(self):
        """ R77: the opening fill in the background - pages and the init queue for at most FILL_ROUND_S per round.
        It does not count as busy: the main loop keeps its normal pace and the window stays responsive, the first
        picture comes with the first page """
        end = time.perf_counter() + FILL_ROUND_S
        while time.perf_counter() < end:
            if self._tasker_q_init:
                self._run_task(*self._tasker_q_init.popleft())
            elif self._rx_next is not None:
                self._rx_page()
            elif self._tab_next is not None:
                self._station_page()
            else:
                return

    def _run_task(self, task, arg):
        if task == 'pack_to_mon':
            self._pack_to_mon_task(arg)
        elif task == 'update_node_tab':
            self._update_node_tab_task(arg)
        elif task == '_add_to_tree':
            tree_data, tree, add_to_end, auto_scroll, replace_ent = arg
            self._add_to_tree_task(tree_data, tree, add_to_end, auto_scroll, replace_ent)
        elif task == 'table_add':
            self._table_add(*arg)
        elif task == 'update_igate_tab':
            self._update_igate_tab_task(arg)
        elif task == 'igate_tree_update':
            self._igate_mon_cl.igate_tree_update(arg)
        elif task == 'digi_tree_update':
            self._digi_mon_cl.digi_tree_update(arg)

    def _add_tasker_q(self, fnc: str, arg, prio=True):
        queue = self._tasker_q_prio if prio else self._tasker_q
        # only argument-less tasks are de-duplicated (no scan over the queue for packets)
        if arg is None and (fnc, None) in queue:
            return
        if len(queue) == queue.maxlen:
            self._log_tasker_q_drop()
        queue.append((fnc, arg))

    def _log_tasker_q_drop(self):
        self._tasker_q_dropped += 1
        if getattr(self, '_paused', False) or self._withdrawn:
            return                  # paused or hidden: counted, reported once on resume / show (R47 A3)
        now = time.time()
        if now < self._tasker_q_drop_log_time:
            return
        self._tasker_q_drop_log_time = now + 60
        logger.warning(f"APRS-Monitor: Warteschlange voll ({APRS_MAX_TREE_ITEMS} Einträge), ältere "
                       f"Aktualisierungen werden verworfen (seit letzter Meldung: {self._tasker_q_dropped})")
        self._tasker_q_dropped = 0

    def pack_to_mon(self, pack):
        self._add_tasker_q("pack_to_mon", pack)

    def _pack_to_mon_task(self, pack):
        if self._rx_next is not None and self._live_keys is not None:
            self._live_keys.add(_pack_key(pack))   # a later page of the buffer holds it too
        self._rx_local.append(pack)
        self._symbols.packet(pack)
        self._pack_to_tables(pack)
        flt = self._mon_filter
        if not flt.applies_to_monitor() or flt.matches(pack):
            self._mon_text.add([pack])

        # Marker aktualisieren/hinzufügen
        if 'latitude' in pack and 'longitude' in pack:
            lat, lon = pack.get('latitude', 0.0), pack.get('longitude', 0.0)
            if lat is not None:
                node_id = pack.get('from', '')
                if pack.get('format', '') == 'object':
                    node_id = pack.get('name', node_id)
                symbol_table = pack.get('symbol_table', '/')
                symbol = pack.get('symbol', ' ')
                last_update = pack.get('rx_time', datetime.datetime.now())
                #comment = pack.get('comment', '') or pack.get('status', '') or pack.get('message_text', '')
                self._update_marker(node_id, lat, lon, symbol_table, symbol, last_update)

    def update_node_tab(self, node_tab_ent: dict, object_ent: dict):
        self._add_tasker_q("update_node_tab", (node_tab_ent, object_ent))

    def _update_node_tab_task(self, arg: tuple):
        node_tab_ent, object_ent = arg
        if node_tab_ent and node_tab_ent.get('node_id'):
            self._symbols.node(node_tab_ent)
            self._table_add('nodes', node_tab_ent)
        if object_ent:
            self._table_add('objects', object_ent)

    def update_igate_tab(self, call: str):
        self._add_tasker_q("update_igate_tab", call)

    def _update_igate_tab_task(self, call: str):
        if hasattr(self, '_igate_tab'):
            self._igate_tab.update_tree(call)

    #######################################
    # MAP
    def _get_station_icon(self, call: str):
        default_icon    = self._aprs_icon_tab_24.get(('\\', 'X'), None)
        symbol   = self.get_symbol_fm_node_tab(call) # ('', '')
        stat_typ = aprs_ui.query(self, 'aprs.userdb_typ', call=call) or ''

        # Beispiel-Implementierung: Zuweisung basierend auf Stationstyp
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

    def _draw_connection(self, event, table):
        """ line from the own position to the station of the chosen row (map tab) """
        selected = table.tree.selection()
        if not selected:
            return
        pack = table.row_pack(selected[0]) or {}
        call = str(table.row_key(selected[0]) or pack.get('from', '') or '').strip()
        self._connect_to_call(call)

    def _show_call_on_map(self, call: str):
        """ PRIO 37 T2: 'show on the map' from the telemetry tab - line to the station, map tab in front;
        -> False when its position is unknown """
        shown = self._connect_to_call(call)
        if shown:
            self._right_tabs.select(self._map_tab_f)
        return shown

    def _connect_to_call(self, call: str) -> bool:
        """ line from the own position to call (position from the user DB); False: no position """
        # Alten Pfad löschen, falls vorhanden
        if self._current_path:
            self._current_path.delete()
            self._current_path = None
            ais_cfg  = aprs_ui.cfg(self).get_CFG_aprs_ais() or {}
            lat, lon = ais_cfg.get('ais_lat', 0.0), ais_cfg.get('ais_lon', 0.0)
            self._map_widget.set_position(lat, lon)
            self._map_widget.set_zoom(8)
        if not call:
            return False

        position = aprs_ui.query(self, 'aprs.userdb_position', call=call)
        if not position:
            return False  # Position unbekannt (or no user DB)
        target_lat, target_lon = position

        # Linie zeichnen
        path_coords = [(self._own_lat, self._own_lon), (target_lat, target_lon)]
        self._current_path = self._map_widget.set_path(path_coords, color="blue", width=2)

        # Marker für eigene Position sicherstellen
        if 'Own' not in self._markers:
            #own_icon = self._get_station_icon('')  # Default Icon, da kein Call
            own_marker = self._map_widget.set_marker(self._own_lat, self._own_lon, text="My Station",)
            self._markers['Own'] = {
                'marker': own_marker,
                'lat': self._own_lat,
                'lon': self._own_lon,
                'last_update': datetime.datetime.now()
            }

        # Marker für Zielstation sicherstellen
        if call not in self._markers:
            target_icon = self._get_station_icon(call)
            target_marker = self._map_widget.set_marker(target_lat, target_lon, text=call, icon=target_icon)
            self._markers[call] = {
                'marker': target_marker,
                'lat': target_lat,
                'lon': target_lon,
                'last_update': datetime.datetime.now()
            }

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
        return True
    #######################################
    def _update_marker(self, node_id, lat, lon, symbol_table, symbol, last_update):
        if not node_id or lat is None or lon is None:
            return
        # Kleiner Random-Offset hinzufügen, wenn neu
        if node_id not in self._markers:
            offset_range = 0.0001  # Ca. 10-11 Meter, anpassen nach Bedarf
            lat += random.uniform(-offset_range, offset_range)
            lon += random.uniform(-offset_range, offset_range)
        else:
            # Bei Update die offsette Position beibehalten
            old_data = self._markers[node_id]
            lat = old_data['lat']
            lon = old_data['lon']

        icon = self._aprs_icon_tab_24.get((symbol_table, symbol), None)
        text = node_id
        #if comment:
        #    text += f" ({tk_filter_bad_chars(comment)})"
        if node_id in self._markers:
            old_data = self._markers[node_id]
            marker = old_data['marker']
            if old_data['lat'] != lat or old_data['lon'] != lon:
                marker.set_position(lat, lon)
                old_data['lat'] = lat
                old_data['lon'] = lon
            old_data['last_update'] = last_update
        else:
            marker = self._map_widget.set_marker(lat, lon, text=text, icon=icon)
            self._markers[node_id] = {
                'marker': marker,
                'lat': lat,
                'lon': lon,
                'last_update': last_update
            }

    def _check_map_timeouts(self):
        now = datetime.datetime.now()
        to_delete = []
        for node_id, data in list(self._markers.items()):
            if (now - data['last_update']).total_seconds() / 60 > self._marker_timeout:
                data['marker'].delete()
                to_delete.append(node_id)
        for d in to_delete:
            del self._markers[d]

    def _clear_map_markers(self):
        """Löscht alle Marker von der Karte und leert das _markers Dictionary."""
        for node_id, data in list(self._markers.items()):
            data['marker'].delete()
            del self._markers[node_id]

    #######################################
    def set_ais_obj(self):
        """ event aprs_ais_changed: the window holds no APRS object any more, every query reads the new one """

    def get_symbol_fm_node_tab(self, node_id: str):
        return self._symbols.get(node_id)


    #######################################

    def _increase_textsize(self):
        self._text_size += 1
        self._text_size = max(self._text_size, 3)
        self.text_widget.configure(font=fonts.mono(self, self._text_size))

    def _decrease_textsize(self):
        self._text_size -= 1
        self._text_size = max(self._text_size, 3)
        self.text_widget.configure(font=fonts.mono(self, self._text_size))

    def _del_buffer(self):
        if messagebox.askokcancel(title=self._getTabStr('msg_box_delete_data'),
                                  message=self._getTabStr('msg_box_delete_data_msg'),
                                  parent=self):
            aprs_ui.call(self, 'aprs.rx_buffer_delete')
            self._rx_local.clear()
            self._rx_next = None
            self._fill_gen += 1             # A15: a page still on its way belongs to the deleted buffer
            self._live_keys = None
            self._mon_text.reset()
            self.text_widget.delete(0.0, tk.END)
            for table in self._tables.values():
                table.clear()

    def _scroll_to_end(self):
        if self._autoscroll_var.get():
            self.text_widget.see(tk.END)

    #####################################################
    def _add_thread_gc(self, thread):
        if hasattr(getattr(self, '_root_cl', None), 'add_thread_gc'):
            self._root_cl.add_thread_gc(thread)

    def _on_close(self):
        if self._withdrawn:
            return
        self._withdrawn = True
        self.withdraw()

    def lift(self):
        if self._withdrawn and self._tasker_q_dropped:
            logger.info(f"APRS-Monitor: im versteckten Fenster wurden {self._tasker_q_dropped} ältere "
                        f"Aktualisierungen verworfen (Warteschlange voll)")
            self._tasker_q_dropped = 0
        self._withdrawn = False
        self.deiconify()
        super().lift()

    def destroy_win(self):
        if self._quit:
            return
        self._quit = True
        self._on_close()

        self._map_widget.running = False
        self._map_widget.image_load_queue_tasks = []
        self._map_widget.image_load_queue_results = []
        for thread in self._map_widget.get_threads():
            self._add_thread_gc(thread)
        # APRS Chat Frame unregister
        for arps_chat_f in list(self._root_cl.toplevel_manager.aprs_pn_msg_frame):
            try:
                self._root_cl.toplevel_manager.aprs_pn_msg_frame.remove(arps_chat_f)
            except ValueError:
                pass

        save_filter_cfg(self, self._mon_filter.cfg)
        for table in self._tables.values():
            table.destroy()
        self._igate_mon_cl.destroy()
        self._digi_mon_cl.destroy()

        self._root_cl.toplevel_manager.aprs_mon_win = None
        self._root_cl.add_win_gc(self)
        #super().destroy()

    def destroy(self):
        self.destroy_win()

    def all_dead(self):
        map_widget = getattr(self, '_map_widget', None)
        if map_widget is None:
            return True
        map_threads = map_widget.get_threads()
        return all(not thread.is_alive() for thread in map_threads)
