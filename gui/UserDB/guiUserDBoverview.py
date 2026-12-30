import random
import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.MapView.tkMapView_override import SafeTkinterMapView
from gui.UserDB import overview_model as ovm
from gui.UserDB.userdb_access import UserDbAccess
from gui.guiMain.ui_access import gui_cfg_merge
from gui.gui_classes import call_menu
from gui.gui_classes.guiCL_row_menu import RowMenu, open_userdb, remote_gpio_entry, station_monitor_entry


class UserDBtreeview(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win.main_win)
        self._root_win              = root_win
        self._user_db               = UserDbAccess(root_win)     # Fern-S2 order 7: only the facade
        self._getTabStr             = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._aprs_icon_tab_24      = root_win.guiIcon.get_aprs_icon_tab_24()
        self._aprs_icon_tab_16      = root_win.guiIcon.get_aprs_icon_tab_16()
        ###################################
        # Vars
        self.title(self._getTabStr('mb_userdb_tree'))      # R43 N141: was 'User-DB' in every language
        self.style = self._root_win.style
        # self.geometry("1250x700")
        # R43 N141: 700 px plus the title bar did not fit 1280x720
        self.geometry(f"1200x"
                      f"640+"
                      f"{self._root_win.main_win.winfo_x()}+"
                      f"{self._root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.attributes("-topmost", True)
        self.attributes("-topmost", False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        super().lift()
        ############################################################
        self._sort_flag         = ''
        self._rev_ent           = False
        self._selected          = []
        self._tree_data         = []
        self._data              = []            # rows of userdb.overview
        self._loaded            = None          # R75 TW-P147-7: (flag, reverse) of _data
        self._symbols           = {}            # call -> APRS symbol, asked once per call
        self._shown             = {}            # iid (call) -> values shown in the tree
        self._fill_job          = None          # after() of the next chunk of a rebuild
        self._fill_data         = []            # the rows the chunks put in (self._tree_data)
        self._fill_pos          = 0
        self._more              = -1            # start of the next page of userdb.overview_page, -1: all there
        self._more_job          = None
        self._gen               = 0             # one per fresh list: a late page of an old one is dropped
        self._map_job           = None
        self._map_ask           = 0             # one per map question: an older answer is dropped
        self._sort_flag_loaded, self._rev_loaded = '', False
        self._key_is_pressed    = False
        self._filter_var        = tk.StringVar(self, value='')
        self._map_max_var       = tk.StringVar(self, value=str(ovm.norm_map_max(
            POPT_CFG.get_guiPARM_main_param_by_key(ovm.MAP_MAX_KEY))))
        self._map_shown_var     = tk.StringVar(self, value='')
        #
        self._own_lat, self._own_lon = self._user_db.own_position()
        self._markers       = {}  # {call: {'marker': MarkerObj, 'lat': float, 'lon': float}}
        self._paths         = []  # Liste von Path-Objekten für Verbindungslinien
        self._current_path  = None
        # MapView Thread Ctrl.
        self._quit        = False
        self._withdrawn   = False
        self.is_destroyed = False
        ############################################################
        main_f = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        # live filter of the list and the map cap (KOORDINATION>USERDB-34 b, c)
        head_f = ttk.Frame(main_f)
        head_f.pack(fill='x', padx=10, pady=(6, 4))
        ttk.Label(head_f, text=self._getTabStr('userdb_ov_filter')).pack(side='left')
        filter_ent = ttk.Entry(head_f, textvariable=self._filter_var, width=20)
        filter_ent.pack(side='left', padx=5)
        filter_ent.bind('<KeyRelease>', lambda e: self._update_tree())
        ttk.Label(head_f, textvariable=self._map_shown_var).pack(side='right', padx=(10, 0))
        map_max = ttk.Spinbox(head_f, textvariable=self._map_max_var, from_=ovm.MAP_MAX_LIMITS[0],
                              to=ovm.MAP_MAX_LIMITS[1], increment=100, width=6, command=self._map_max_changed)
        map_max.pack(side='right')
        map_max.bind('<Return>', lambda e: self._map_max_changed())
        map_max.bind('<FocusOut>', lambda e: self._map_max_changed())
        ttk.Label(head_f, text=self._getTabStr('userdb_ov_map_max')).pack(side='right', padx=5)
        ##########################################################################################
        self._main_pw = ttk.Panedwindow(main_f, orient='vertical')
        self._main_pw.pack(fill='both', expand=True)
        tree_f = ttk.Frame(self._main_pw)
        map_f  = ttk.Frame(self._main_pw)
        tree_f.pack(fill='both', expand=True)
        map_f.pack( fill='both', expand=True)

        self._main_pw.add(tree_f, weight=1)                  # N141: the list keeps its share
        self._main_pw.add(map_f, weight=1)
        ##########################################################################################
        # TREE
        columns = (
            'uDB_call',
            'uDB_sysop',
            'uDB_typ',
            'uDB_loc',
            'uDB_dist',
            'uDB_qth',
            'uDB_land',
            'uDB_lastconn',
            # 'uDB_lastseen', # TODO Get from MH
        )
        self._tree = ttk.Treeview(tree_f, columns=columns, show='tree headings', height=14)   # N141: more rows
        self._tree.pack(side='left', fill='both', expand=True)
        # add a scrollbar
        scrollbar = ttk.Scrollbar(tree_f, orient='vertical', command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='left', fill='y')

        self._tree.heading('uDB_call', text=self._getTabStr('call'), command=lambda: self._sort_entry('call'))
        self._tree.heading('uDB_sysop', text='Sysop', command=lambda: self._sort_entry('sysop'))
        self._tree.heading('uDB_typ', text=self._getTabStr('udb_col_type'), command=lambda: self._sort_entry('typ'))
        self._tree.heading('uDB_loc', text='Locator', command=lambda: self._sort_entry('loc'))
        self._tree.heading('uDB_dist', text=self._getTabStr('udb_col_dist'), command=lambda: self._sort_entry('dist'))
        self._tree.heading('uDB_qth', text='QTH', command=lambda: self._sort_entry('qth'))
        self._tree.heading('uDB_land', text=self._getTabStr('udb_col_country'), command=lambda: self._sort_entry('land'))
        self._tree.heading('uDB_lastconn', text=self._getTabStr('udb_last_conn'), command=lambda: self._sort_entry('last_conn'))
        # self.tree.heading('uDB_lastseen', text='Last seen', command=lambda: self.sort_entry('last_seen')) # TODO Get from MH

        self._tree.column('#0', anchor='w', stretch=False, width=30)     # N141: the 16 px APRS symbol (was 45)
        self._tree.column("uDB_call", anchor='w', stretch=tk.NO, width=130)
        self._tree.column("uDB_sysop", anchor='w', stretch=tk.NO, width=130)
        self._tree.column("uDB_typ", anchor='w', stretch=tk.NO, width=150)
        self._tree.column("uDB_loc", anchor='w', stretch=tk.NO, width=100)
        self._tree.column("uDB_dist", anchor='w', stretch=tk.NO, width=90)
        self._tree.column("uDB_qth", anchor='w', stretch=tk.YES, width=190)
        self._tree.column("uDB_land", anchor='w', stretch=tk.NO, width=60)
        self._tree.column("uDB_lastconn", anchor='w', stretch=tk.NO, width=190)
        # self.tree.column("uDB_lastseen", anchor='w', stretch=tk.NO, width=190) # TODO Get from MH
        # self.tree.column("# 2", anchor=tk.CENTER, stretch=tk.YES)
        # tree.column(1, stretch=True)
        ##########################################################################################
        # MAP
        self._map_widget = SafeTkinterMapView(root_win=self, master=map_f, corner_radius=0)
        self._map_widget.pack(fill="both", expand=True)
        lat, lon = self._own_lat, self._own_lon

        # Setze die anfängliche Position und Zoom-Level (z. B. Europa)
        self._map_widget.set_position(lat, lon)
        self._map_widget.set_zoom(6)
        ##########################################################################################
        self._root_win.toplevel_manager.userDB_tree_win = self
        self._init_tree_data()          # sorts by call and builds the tree once
        # R75 TW-P147-7: the markers after the first picture of the list
        self._map_job = self.after(250, self._first_map)
        self.bind('<Key>', lambda event: self._on_key_press(event))
        self.bind('<KeyRelease>', lambda event: self._on_key_release(event))
        #self._tree.bind('<<TreeviewSelect>>', self._entry_selected)
        self._tree.bind('<<TreeviewSelect>>', lambda e: self._draw_connection(e, self._tree))
        self._init_RClick_menu()

    #####################################################
    def _init_RClick_menu(self):
        """ PRIO 67 stage 2 (N5): open and show only, the row under the mouse; deleting is done in the user DB
            window (button with its question) """
        self._row_menu = RowMenu(self._tree, (
            ('action', 'rm_open_userdb', lambda call: open_userdb(self._root_win, call), 'uDB_call'),
            station_monitor_entry(self._root_win, 'uDB_call'),
            remote_gpio_entry(self._root_win, 'uDB_call'), ('sep',),
            *call_menu.call_entries(self._root_win, 'uDB_call', ('connect', 'route')),      # PRIO 149 stage 2
        ), self._getTabStr)

    #####################################################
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

    ######################################################
    # MAP
    def _get_station_icon(self, call: str, symbol=None, stat_typ=None):
        """ marker icon (overview_model.marker_icon); symbol/typ: given by a caller that has them (map_points) """
        if symbol is None or stat_typ is None:
            _lat, _lon, _loc, stat_typ, symbol = self._user_db.location(call)
        return ovm.marker_icon(self._aprs_icon_tab_24, tuple(symbol) if isinstance(symbol, list) else (symbol or ('', '')), stat_typ)

    def _first_map(self):
        self._map_job = None
        if not self._quit:
            self._update_map()

    def _update_map(self):
        """Aktualisiert die Karte mit Stationen und deren Routen als Verbindungslinien."""
        # at most the cap, the stations connected last first; the label says when it cuts (USERDB-34 c).
        # The core picks them (userdb.map_points) - R75 TW-P147-7: without waiting in the Tk thread where the
        # client can (x20: 0.3 s); the markers when the answer is there
        limit = ovm.norm_map_max(self._map_max_var.get())
        self._map_ask += 1
        ask = self._map_ask

        def done(points, total):
            if ask == self._map_ask and not self._quit:
                self._draw_points(points, total)
        if not self._user_db.map_points_async(limit, done):
            self._draw_points(*self._user_db.map_points(limit))

    def _draw_points(self, points: list, total: int):
        self._clear_map()  # Vorherige Marker und Pfade löschen
        self._map_shown_var.set(self._getTabStr('userdb_ov_map_shown').format(len(points), total)
                                if total > len(points) else '')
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

    def _map_max_changed(self):
        """ new cap: stored (gui_main_parm) and the map drawn again """
        value = ovm.norm_map_max(self._map_max_var.get())
        self._map_max_var.set(str(value))
        if POPT_CFG.get_guiPARM_main_param_by_key(ovm.MAP_MAX_KEY) != value:
            gui_cfg_merge(self._root_win, 'gui_main_parm', {ovm.MAP_MAX_KEY: value})     # GUI config (mirror)
            self._update_map()

    def _clear_map(self):
        """Löscht alle Marker und Pfade von der Karte."""
        for call, data in list(self._markers.items()):
            data['marker'].delete()
            del self._markers[call]
        for path in self._paths:
            path.delete()
        self._paths.clear()

    def _draw_connection(self, event, tree):
        # By Grok-AK
        selected = tree.selection()
        self._entry_selected(event)
        if not selected:
            return

        item = tree.item(selected[0])
        values = item['values']
        if not values:
            return

        # Alten Pfad löschen, falls vorhanden
        if self._current_path:
            self._current_path.delete()
            self._current_path = None
            lat, lon = self._own_lat, self._own_lon
            self._map_widget.set_position(lat, lon)
            self._map_widget.set_zoom(6)

        # Bestimme Indizes je nach Treeview
        call_index = 0      # mh_call
        call = values[call_index].strip()
        if not call:
            return

        target_lat, target_lon, _target_loc, target_typ, target_symbol = self._user_db.location(call)
        if not target_lat or not target_lon:
            return  # Position unbekannt

        # Linie zeichnen
        path_coords = [(self._own_lat, self._own_lon), (target_lat, target_lon)]
        self._current_path = self._map_widget.set_path(path_coords, color="blue", width=2)

        # Marker für eigene Position sicherstellen
        if 'Own' not in self._markers:
            #own_icon = self._get_station_icon('')  # Default Icon, da kein Call
            own_marker = self._map_widget.set_marker(self._own_lat, self._own_lon, text="My Station",)
            self._markers['Own'] = {'marker': own_marker, 'lat': self._own_lat, 'lon': self._own_lon}

        # Marker für Zielstation sicherstellen
        if call not in self._markers:
            target_icon = self._get_station_icon(call, target_symbol, target_typ)
            target_marker = self._map_widget.set_marker(target_lat, target_lon, text=call, icon=target_icon)
            self._markers[call] = {'marker': target_marker, 'lat': target_lat, 'lon': target_lon}

        # Karte anpassen: Bounding Box mit Padding
        self._map_widget.fit_bounding_box(*ovm.path_frame((self._own_lat, self._own_lon), (target_lat, target_lon)))
    ##########################
    #####################################################
    def _init_tree_data(self):
        self._sort_entry('call')

    def _update_tree(self):
        """ R75 TW-P147-7: the same rows in another order are only moved (one set_children); else the tree is
            built anew, the first FILL_CHUNK rows at once and the rest in chunks after it (each Tk call short) """
        self._format_tree_ent()
        rows = {str(r[0]): r for r in self._tree_data}
        if self._fill_job is None and len(rows) == len(self._tree_data) and len(rows) == len(self._shown) \
                and all(self._shown.get(k) == v for k, v in rows.items()):
            self._tree.set_children('', *[str(r[0]) for r in self._tree_data])
            return
        self._cancel_fill()
        children = self._tree.get_children()
        if children:
            self._tree.delete(*children)
        self._shown = {}
        self._fill_data, self._fill_pos = self._tree_data, 0
        self._fill()

    FILL_CHUNK = 150         # rows a Tk step (ws2 x20: 300 rows and a sort came to 110 ms)
    NEXT_MS = 20            # the next chunk or page this much later: Tk draws and takes clicks in between

    def _fill(self):
        """ the next FILL_CHUNK rows of _fill_data into the tree; again after Tk drew, until all are in """
        self._fill_job = None
        data, pos = self._fill_data, self._fill_pos
        part = data[pos:pos + self.FILL_CHUNK]
        self._fill_pos = pos + len(part)
        missing = [str(r[0]) for r in part if str(r[0]).upper() not in self._symbols]
        if missing:
            got = self._user_db.symbols(missing)
            for call in missing:
                self._symbols[call.upper()] = got.get(call.upper(), got.get(call, ''))
        for ret_ent in part:
            call = str(ret_ent[0])
            if call in self._shown:             # a call twice: once only (the iid is the call)
                continue
            symbol = self._symbols.get(call.upper(), '')
            symbol = tuple(symbol) if isinstance(symbol, list) else symbol
            image = self._aprs_icon_tab_16.get(symbol, None)
            if image:
                self._tree.insert('', 'end', iid=call, values=ret_ent, image=image)
            else:
                self._tree.insert('', 'end', iid=call, values=ret_ent)
            self._shown[call] = ret_ent
        if self._fill_pos < len(data):
            self._later('_fill_job', self._fill)

    def _load_more(self, gen: int):
        """ the next page of the list asked last; its rows the filter lets through go to the end of the tree """
        self._more_job = None
        if gen != self._gen or self._more < 0 or self._quit:
            return
        rows, self._more = self._user_db.overview_page(self._sort_flag_loaded, self._rev_loaded, self._more, lead=True)
        if gen != self._gen:
            return
        self._data.extend(rows)
        self._tree_data.extend(ovm.facade_rows(rows, self._filter_var.get()))
        if self._fill_data is self._tree_data and self._fill_job is None:
            self._fill()
        if self._more >= 0:
            self._later('_more_job', self._load_more, gen)

    def _later(self, attr: str, fnc, *args):
        """ fnc(*args) NEXT_MS after Tk drew what is there (after_idle, then after): the window shows the rows and
            takes clicks between two chunks; the job id in attr (after_cancel takes both) """
        def arm():
            setattr(self, attr, self.after(self.NEXT_MS, fnc, *args))
        setattr(self, attr, self.after_idle(arm))

    def _cancel_fill(self):
        if self._fill_job is not None:
            try:
                self.after_cancel(self._fill_job)
            except tk.TclError:
                pass
            self._fill_job = None

    def _on_key_press(self, event: tk.Event):
        self._key_is_pressed = True

    def _on_key_release(self, event: tk.Event):
        self._key_is_pressed = False

    def _entry_selected(self, event: tk.Event):
        #r_key = ''
        self._selected = []
        for selected_item in self._tree.selection():
            item = self._tree.item(selected_item)
            record = item['values']
            # show a message
            #r_key = record[0]
            self._selected.append(record[0])
        #if self._key_is_pressed or not r_key:
        #    return
        #self._root_win.open_user_db_win(ent_key=r_key)

    def _open_main_UserDB(self, event=None):
        if not self._selected:
            return
        if self._key_is_pressed:
            return
        selected = self._selected[-1]
        self._root_win.toplevel_manager.open_user_db_win(ent_key=selected)


    def _sort_entry(self, flag: str):
        """ header click: sorted by flag in the current direction, the next click the other way """
        self._sort_flag = flag
        self._load_sorted()
        self._rev_ent = not self._rev_ent
        self._update_tree()

    def _update_entry(self):
        self._symbols = {}                  # asked anew with the fresh list
        self._load_sorted(fresh=True)
        self._update_tree()

    def _load_sorted(self, fresh: bool = False):
        """ R75 TW-P147-7: the other direction of the loaded order is the loaded list reversed (the core
            reverses its whole sorted list, ties too) - no new question; a new flag or fresh asks the core """
        want = (self._sort_flag, bool(self._rev_ent))
        if not fresh and self._more < 0 and self._loaded is not None and self._loaded[0] == want[0] \
                and self._loaded[1] != want[1]:
            self._data = list(reversed(self._data))
        elif fresh or self._loaded != want or self._more >= 0:
            # the first small page now, the others one by one after it (_load_more): each Tk call short
            self._gen += 1
            self._cancel_more()
            self._sort_flag_loaded, self._rev_loaded = want
            self._data, self._more = self._user_db.overview_page(self._sort_flag, self._rev_ent, 0, lead=True)
            if self._more >= 0:
                self._later('_more_job', self._load_more, self._gen)
        self._loaded = want

    def _cancel_more(self):
        if self._more_job is not None:
            try:
                self.after_cancel(self._more_job)
            except tk.TclError:
                pass
            self._more_job = None

    def _format_tree_ent(self):
        self._tree_data = ovm.facade_rows(self._data, self._filter_var.get())

    #################################################
    def _add_thread_gc(self, thread):
        if hasattr(self._root_win, 'add_thread_gc'):
            self._root_win.add_thread_gc(thread)

    def _on_close(self):
        if self._withdrawn:
            return
        self._withdrawn = True
        self.withdraw()

    def lift(self):
        self._withdrawn = False
        self.deiconify()
        super().lift()

    def destroy_win(self):
        if self._quit:
            return
        self._quit = True
        self._cancel_fill()
        self._cancel_more()
        if self._map_job is not None:
            try:
                self.after_cancel(self._map_job)
            except tk.TclError:
                pass
            self._map_job = None
        self._on_close()
        self._clear_map()
        self._map_widget.running = False
        self._map_widget.image_load_queue_tasks = []
        self._map_widget.image_load_queue_results = []
        for thread in self._map_widget.get_threads():
            self._add_thread_gc(thread)
        self._root_win.toplevel_manager.userDB_tree_win = None
        self._root_win.add_win_gc(self)
        #super().destroy()

    def destroy(self):
        self.destroy_win()

    def all_dead(self):
        map_threads = self._map_widget.get_threads()
        return all(not thread.is_alive() for thread in map_threads)
