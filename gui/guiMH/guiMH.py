import random
import time

import tkinter as tk
from datetime import datetime
from tkinter import ttk, Menu, messagebox
from cfg.constant import CFG_TR_DX_ALARM_BG_CLR, CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_DIGI, CLI_TYP_PIPE, CLI_TYP_BOX, \
    CLI_TYP_TASK_FWD
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiMain.ui_access import mirror_of
from gui.MapView.tkMapView_override import SafeTkinterMapView
from gui.gui_classes.conn_hist_model import ConnHistFeed, MH_MAX_ROWS, mh_row, mh_filter, store_hint, \
    image_key
from gui.gui_classes.guiCL_tables import PagedTree, feed_rows
from gui.guiMH.guiAPRS_be_tracer import BeaconTracer
from gui.guiMH.dx_alarm_model import alarm_row, alarm_ports, parse_int_field, distance_setting_km
from gui.guiMH.station_alarm_fields import StationAlarmFields
from cfg.units import distance_unit, to_display_distance
from gui.gui_classes import call_menu
from gui.gui_classes.guiCL_row_menu import RowMenu, remote_gpio_entry, station_monitor_entry, userdb_entry
from gui.guiMH.gui_ConnPath_plot import ConnPathsPlot
from gui.netmap.frames import LagebildFrame
from gui.guiToplevelBase import PoPTToplevel
from gui.dama.model import mh_dama_label, own_dama
from gui.guiMH.mh_facade import FacadeMH
from gui.dama.window import mh_menu_entry
from gui import gui_modules
from gui.guiMain import module_hint
from gui.gui_classes.guiCL_tooltip import HeadingTip
from gui.ft.ft_rowtip import RowTip
from gui.guiMH import rxq_column as rxc
from gui.guiMain import ui_access
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI


def _dama_own(root_win, mh=None) -> dict:
    """ PRIO 46: {port_id: (our active DAMA master, calls of our master cycle)}, built once per MH refresh, from
        the facade query dama.ports (DEV-AX25, Fern-S2 order 8). Never lets the MH list hang on DAMA: refused,
        missing or odd rows count as off. mh: the window's FacadeMH - PRIO 98 (R68) kept there and renewed
        without waiting """
    get = getattr(root_win, 'get_ui_client', None)
    try:
        if mh is not None:
            rows = mh.dama_ports()
        else:
            ui = get() if callable(get) else None
            rows = ui.query('dama.ports') if ui is not None else []
        return own_dama([(int(r['port_id']), str(r.get('name') or ''), r.get('slave'), r.get('master'))
                         for r in rows or []])
    except Exception:      # noqa: BLE001 - refused (role), no core (start/end, tests): no marks
        return {}

# R46: map marker offsets kept per call (fixed, so markers do not jump); above this only the shown calls stay
JITTER_MAX = 2000
CONN_HIS_OLDER_MAX = 20000     # V1 (R70): older connect history rows of the database the window keeps
# F6 (KOORDINATION>GUI-246): the MH table read the whole MH list every 2 s - with a big MH (3000 stations) about
# 0.2 s in the core's round and 0.2 s in the window, in the Tk thread: 'GUI-Tasker: overload' many times a minute
# while the window was open. A big list is read less often (sort click and port filter still at once)
TAB_REFRESH_S = 2.0            # s: the tabs of the window while shown
MH_ROWS_PER_S = 250            # MH table: one second between reads per this many stations ...
MH_REFRESH_MAX_S = 10.0        # ... at most this long


def mh_refresh_s(rows: int) -> float:
    """ s until the MH table reads the MH list again: TAB_REFRESH_S up to 500 stations, then longer """
    try:
        rows = max(0, int(rows))
    except (TypeError, ValueError):
        rows = 0
    return min(MH_REFRESH_MAX_S, max(TAB_REFRESH_S, rows / MH_ROWS_PER_S))


RXQ_TIP_S = 10.0           # PRIO 162: the row tooltip 'Signal' reads its values again after this


class _RxqTip(RowTip):
    """ PRIO 162: the row tooltip only over the column 'Signal' (column: the column under the mouse) """

    @property
    def column(self) -> str:
        try:
            return self._widget.identify_column(self._pointer[0])
        except tk.TclError:
            return ''


def _row_key(row) -> tuple:
    """ a connect history row as shown (values and its icon: connect / disconnect of one second differ) """
    return tuple(row[0]), str(row[1])


def _cfg(win):
    """ S2: the config mirror of the main window (the MH window's root) """
    return mirror_of(getattr(win, '_root_win', None))



def conn_his_sort_key(flag: str, value):
    """ sort key of one connect history cell (a heading click); the cell as the table shows it (str) """
    value = '' if value is None else str(value)
    if flag in ('channel', 'port', 'dist'):
        try:
            return float(value)
        except ValueError:
            return -1.0 if flag != 'channel' else 0.0
    if flag == 'dauer':
        try:
            h, m, sec = map(int, value.split(':'))      # "--:--:--" (no duration): 0
        except ValueError:
            return 0
        return h * 3600 + m * 60 + sec
    if flag == 'time':
        try:
            return date_fmt.strptime(value, '%d.%m.%y %H:%M:%S')
        except ValueError:
            return datetime.min                         # no time: at the end
    return value


def dama_diag_shown() -> bool:
    """ N131 M2: the row menu entry 'DAMA diagnosis …' only with the GUI module 'node' shown """
    return gui_modules.is_on('window', 'dama_diag', module_hint.modules_cfg())

def _set_inputs_state(frame, on: bool):
    """ TW-176/2: every input under frame on / off (entries, spinboxes, check buttons, combos) """
    for widget in frame.winfo_children():
        if isinstance(widget, (ttk.Entry, ttk.Checkbutton, ttk.Combobox, ttk.Button)):    # Spinbox is an Entry
            try:
                widget.state(['!disabled'] if on else ['disabled'])
            except tk.TclError:
                pass
        _set_inputs_state(widget, on)


class MHWin(PoPTToplevel):
    def __init__(self, root_win):
        # no manager_attr: registers itself once built (mh_window); closing only hides it
        # (destroy_win -> _on_close), lift() shows it again
        super().__init__(root_win, title="MyHeard", size=(1200, 650), offset=(0, 0))
        try:
            self._build(root_win)
        except Exception:
            self._abort_open()
            raise

    def _abort_open(self):
        """ R46: the window failed to build - the map threads (not daemon) started already and kept running: they
            held the program at exit and the next open built a second window. Stopped here, the window goes. """
        map_widget = getattr(self, '_map_widget', None)
        if map_widget is not None:
            try:
                map_widget.destroy()
            except Exception as ex:
                logger.error(f"MH window: map not stopped after a failed open: {ex!r}")
        self.is_destroyed = True
        try:
            tk.Toplevel.destroy(self)
        except tk.TclError:     # Tk already gone
            pass

    def _build(self, root_win):
        self._aprs_icon_tab_16  = root_win.guiIcon.get_aprs_icon_tab_16()
        ###################################
        self._aprs_icon_tab_24      = root_win.guiIcon.get_aprs_icon_tab_24()
        self._conn_typ_icon_tab     = root_win.guiIcon.get_conn_typ_icon_16()
        ###################################
        ###################################
        # Vars
        ais_cfg = _cfg(self).get_CFG_aprs_ais()
        self._own_lat, self._own_lon = ais_cfg.get('ais_lat', 0.0), ais_cfg.get('ais_lon', 0.0)
        self._conn_hist_feed         = ConnHistFeed(MH_MAX_ROWS)   # G3: display limit, reset detection
        get_ui = getattr(root_win, 'get_ui_client', None)
        self._mh = FacadeMH(get_ui() if callable(get_ui) else None,  # Fern-S2 order 8: the MH list over mh.*
                            owner=root_win)                          # PRIO 98 (R68): renewed without waiting
        self._mh.on_refused = lambda: self._get_vars()               # alarm settings refused: stored values back
        self._mh.on_hist = self._on_hist                             # R69 (V2): history entries came (no waiting)
        self._mh.on_rounds = self._on_rounds                         # A15: MH list / DX history came (no waiting)
        # R69 (leak check): destroyed by Tk (end of the program, a failed build) the facade lets go of its
        # subscription and the renewals on the way; hiding (destroy_win) keeps them for the next opening
        self.bind('<Destroy>', lambda e: self._mh.close() if e.widget is self else None, add='+')
        # PRIO 99 a: the column 'quality' - last receive level of a station (Dire Wolf), asked without waiting
        from gui.guiMH.rx_cells import RxCells
        self._rx_cells = RxCells(root_win)
        self.bind('<Destroy>', lambda e: self._rx_cells.close() if e.widget is self else None, add='+')
        self._old_alarm_his_len      = None  # (count, newest key) of the shown DX history
        self._old_mh_data            = {}
        self._rev_ent                = True    # next head click: reverse (default view is 'last' ascending)
        self._mh_sort                = ('last', False)   # PRIO 28: (flag, reverse) of the shown MH table
        self._jitter                 = {}  # call: (dlat, dlon), fixed per call so markers do not jump
        self._rev_conn_his           = False
        self._conn_his_data          = []       # R69: rows of the connect history, newest first (MH_MAX_ROWS)
        self._conn_his_older         = []       # V1 (R70): older rows from the database, newest first
        self._conn_his_sort          = None     # (column, reverse) of the last click on a heading
        self._tree_data              = []
        self._alarm_tree_data        = []
        self._alarm_ports            = {}  # port_id: BooleanVar (GUI-27: keyed by port id)
        self._markers                = {}  # {call: {'marker': MarkerObj, 'lat': float, 'lon': float}}
        self._paths                  = []  # Liste von Path-Objekten für Verbindungslinien
        self._current_path           = None
        self._tab_task_timer         = time.time() + 2
        # MapView Thread Ctrl.
        self._quit                   = False
        self._withdrawn              = False
        self.is_destroyed            = False
        ###################################
        # GUI Vars
        self._conn_hist_label_var       = tk.StringVar(self, value='')
        self._port_filter_var           = tk.StringVar(self, value='')
        self._typ_filter_var            = tk.StringVar(self, value='')
        # self._call_filter_var           = tk.StringVar(self, value='')
        self._alarm_newCall_var         = tk.BooleanVar(self)
        self._alarm_seenSince_var       = tk.StringVar(self)
        self._alarm_distance_var        = tk.StringVar(self)
        self._tracer_duration_var       = tk.StringVar(self)
        self._alarm_autoReset_var       = tk.StringVar(self, value='0')   # GUI-27/STATISTIK-9 (A5)
        self._alarm_directOnly_var      = tk.BooleanVar(self, value=True)  # (A6)
        ports = list(_cfg(self).get_port_CFGs().keys())
        for _por_id in ports:
            self._alarm_ports[_por_id] = tk.BooleanVar(self)
        self._get_vars()
        #####################################################
        self._update_conn_hist_label = lambda n: self._conn_hist_label_var.set(f"Total: {n}")
        # ###################### Filter ######################
        filter_f = ttk.Frame(self)
        filter_f.pack(fill='x', anchor='w')
        ####
        label_f = ttk.Frame(filter_f)
        label_f.pack(side='left', anchor='w', padx=5)
        ttk.Label(label_f, text='Filter: ').pack(side='left', anchor='w')
        #
        port_f = ttk.Frame(filter_f)
        port_f.pack(side='left', anchor='w', padx=20)
        ttk.Label(port_f, text='Port: ').pack(side='left', anchor='w', padx=5)
        opt = ['', ''] + list(_cfg(self).get_port_CFGs().keys())
        ttk.OptionMenu(port_f,
                       self._port_filter_var,
                       *opt,
                       command=lambda e: self._on_port_filter_select()).pack(side='left', anchor='w')
        #
        #call_f = ttk.Frame(filter_f)
        #call_f.pack(side='left', anchor='w', padx=10)
        #ttk.Label(call_f, text='Call: ').pack(side='left', anchor='w', padx=5)
        #ttk.Entry(call_f, textvariable=self._call_filter_var, width=10).pack(side='left', anchor='w')

        # ###################### Notebook ######################
        self._main_pw = ttk.Panedwindow(self)
        self._main_pw.pack(fill='both', expand=True)

        up_frame  = ttk.Frame(self._main_pw)
        map_frame = ttk.Frame(self._main_pw)
        up_frame.pack(fill='both', expand=True)
        map_frame.pack(fill='both', expand=True)
        self._main_pw.add(up_frame,  weight=0)
        self._main_pw.add(map_frame, weight=1)
        #################
        # Map / Net-Graph
        self._map_pw = ttk.Panedwindow(map_frame, orient='horizontal')
        self._map_pw.pack(fill='both', expand=True)

        map1_frame = ttk.Frame(self._map_pw)
        map2_frame = ttk.Frame(self._map_pw)
        map1_frame.pack(fill='both', expand=True)
        map2_frame.pack(fill='both', expand=True)

        self._map_pw.add(map1_frame, weight=1)
        self._map_pw.add(map2_frame, weight=1)
        # ###################### Upper Frame Notebook ####################
        self._tabclt = ttk.Notebook(up_frame, height=300)
        self._tabclt.pack(fill='both', expand=True)

        mh_frame = ttk.Frame(self._tabclt)
        hi_frame = ttk.Frame(self._tabclt)
        tr_frame = ttk.Frame(self._tabclt)
        co_frame = ttk.Frame(self._tabclt)
        np_frame = LagebildFrame(self._tabclt, root_win, compact=True)   # PRIO 101 (N177.4): replaces the Netplan plot
        self._np_frame = np_frame
        mh_frame.pack(fill='both', expand=True)
        hi_frame.pack(fill='both', expand=True)
        tr_frame.pack(fill='both', expand=True)
        co_frame.pack(fill='both', expand=True)
        np_frame.pack(fill='both', expand=True)

        self._tabclt.add(mh_frame, text='MH')
        self._tabclt.add(hi_frame, text='DX-Alarm')
        self._tabclt.add(tr_frame, text='APRS-Tracer')
        self._tabclt.add(co_frame, text=self._getTabStr('connection_history'))
        self._tabclt.add(np_frame, text=np_frame.s('nm_nav_lagebild'))

        # ###################### DX Alarm Settings ######################
        # ALARM
        alarm_frame         = ttk.Frame(hi_frame)
        alarm_tree_frame    = ttk.Frame(hi_frame)
        alarm_frame.pack(     fill='x',    expand=False)
        alarm_tree_frame.pack(fill='both', expand=True)

        alarm_f1 = ttk.Frame(alarm_frame)
        alarm_f2 = ttk.Frame(alarm_frame)
        alarm_f3 = ttk.Frame(alarm_frame)
        alarm_f4 = ttk.Frame(alarm_frame)
        alarm_f1.pack(side='top', padx=30)
        alarm_f2.pack(side='top', fill='x', padx=30)
        alarm_f3.pack(side='top', fill='x', padx=30)
        alarm_f4.pack(side='top', fill='x', padx=30)

        ###########################
        # alarm_f1
        ttk.Label(alarm_f1, text=self._getTabStr('dxa_settings')).pack()
        # TW-176/2 (R82): until the core's alarm values are here, a hint instead of the stand-in values, the fields
        # locked (a save would overwrite the stored values); the tasker asks again (MH facade, ask_again)
        self._alarm_cfg_hint = ttk.Label(alarm_f1, text='', foreground='#c05000')
        self._alarm_cfg_hint.pack()
        self._alarm_lock = [alarm_f2, alarm_f3]
        self._alarm_shown_loaded = None
        # alarm_f2
        a_f1 = ttk.Frame(alarm_f2)
        a_f1.pack(side='left')
        ttk.Label(a_f1, text=self._getTabStr('dxa_activate') + ' ').pack(side='left', )
        ttk.Checkbutton(a_f1,
                        variable=self._root_win.setting_dx_alarm,
                        command=self._root_win.set_dx_alarm,   # GUI-27: like the side frame switch
                        ).pack(side='left', )

        # New Call in List Checkbox
        a_f2 = ttk.Frame(alarm_f2)
        a_f2.pack(side='left')
        ttk.Label(a_f2, text=self._getTabStr('dxa_new_call') + ' ').pack(side='left', )
        ttk.Checkbutton(a_f2,
                        variable=self._alarm_newCall_var,
                        command=self._set_alarm_newCall
                        ).pack(side='left', )

        # Alarm seen since Days
        a_f3 = ttk.Frame(alarm_f2)
        a_f3.pack(side='left', padx=30)

        ttk.Label(a_f3, text=self._getTabStr('dxa_seen_since') + ' ').pack(side='left', )
        spin = ttk.Spinbox(a_f3,
                           from_=0,
                           to=365,
                           increment=1,
                           width=4,
                           textvariable=self._alarm_seenSince_var,
                           command=self._set_alarm_last_seen
                           )
        spin.pack(side='left', )
        self._bind_typed(spin, self._set_alarm_last_seen)

        # Alarm Distance
        a_f4 = ttk.Frame(alarm_f2)
        a_f4.pack(side='left', padx=30)

        ttk.Label(a_f4, text=self._getTabStr('dxa_distance').format(distance_unit()) + ' ').pack(side='left', )
        spin = ttk.Spinbox(a_f4,
                           from_=0,
                           to=20000,
                           increment=1,
                           width=6,
                           textvariable=self._alarm_distance_var,
                           command=self._set_alarm_distance
                           )
        spin.pack(side='left', )
        self._bind_typed(spin, self._set_alarm_distance)
        # P172 S5 point 6: a station key - over the mirror (a remote GUI: the station's value)
        if not mirror_of(self).get_guiCFG_locator():
            # GUI-27/X10: without the own locator no distance is known, so the distance alarm never fires.
            # A line of its own under the settings row: in French, Russian and Ukrainian the row was 50 px too
            # wide at 1280x720 (KOORDINATION>USERDB-26)
            ttk.Label(alarm_frame, text=self._getTabStr('dxa_no_locator'), foreground='#c05000').pack(
                side='top', anchor='w', padx=30, after=alarm_f2)

        # ###################### Ports ############################
        lower_frame_ports = ttk.Frame(alarm_f3)
        lower_frame_ports.pack(fill='x')

        frame_13_label = ttk.Frame(lower_frame_ports)
        frame_13_label.pack(side='left')
        ttk.Label(frame_13_label, text=self._getTabStr('dxa_ports') + ' ').pack(side='left', )
        for _port_id in ports:
            frame = ttk.Frame(lower_frame_ports)
            frame.pack(side='left', padx=7)
            text = f'{_port_id}'
            ttk.Label(frame, text=text, width=3).pack(side='left', padx=1)
            ttk.Checkbutton(frame,
                            variable=self._alarm_ports[_port_id],
                            command=self._set_alarm_ports,
                            ).pack(side='left', padx=1)
        # GUI-27: without a checked port the core never raises a DX alarm - say so
        self._no_port_hint = ttk.Label(lower_frame_ports, text='', foreground='#c05000')
        self._no_port_hint.pack(side='left', padx=10)
        self._show_port_hint()
        # STATISTIK-9 (A5/A6): auto acknowledge and "distance only for directly heard" - cores without these
        # keys (before feature/statistik 42393f22) show the fields disabled
        new_keys = self._has_alarm_keys()
        a_f5 = ttk.Frame(lower_frame_ports)
        a_f5.pack(side='right', padx=10)
        ttk.Label(a_f5, text=self._getTabStr('dxa_direct_only') + ' ').pack(side='left')
        ttk.Checkbutton(a_f5,
                        variable=self._alarm_directOnly_var,
                        command=self._set_alarm_direct_only,
                        state='normal' if new_keys else 'disabled',
                        ).pack(side='left')
        a_f6 = ttk.Frame(lower_frame_ports)
        a_f6.pack(side='right', padx=10)
        ttk.Label(a_f6, text=self._getTabStr('dxa_auto_reset') + ' ').pack(side='left')
        spin = ttk.Spinbox(a_f6,
                           from_=0,
                           to=1440,
                           increment=5,
                           width=5,
                           textvariable=self._alarm_autoReset_var,
                           command=self._set_alarm_auto_reset,
                           state='normal' if new_keys else 'disabled',
                           )
        spin.pack(side='left')
        self._bind_typed(spin, self._set_alarm_auto_reset)
        # U5 (gap audit R42): station alarm R41 S3 - 'rarely heard' (on by default) was not switchable here
        before = set(alarm_f4.winfo_children())
        self._station_alarm = StationAlarmFields(alarm_f4, self._getTabStr, self.get_mh, self._apply_alarm_cfg,
                                                 self._bind_typed)
        if self._station_alarm.supported:      # not supported: its fields stay disabled anyway
            self._alarm_lock += [w for w in alarm_f4.winfo_children() if w not in before]     # its rows
        self._show_alarm_loaded()
        # ###################### Connection History ######################
        # co_frame
        co_lable_f = ttk.Frame(co_frame)
        co_tree_f  = ttk.Frame(co_frame)
        co_lable_f.pack(fill='x')
        co_tree_f.pack( fill='both', expand=True)
        # L18 (GUI-115): history without database - a line above the table, only while it holds
        self._co_tree_f = co_tree_f
        self._hist_hint = ttk.Label(co_frame, foreground='#c62828', wraplength=900, justify='left')
        self._hist_hint_text = ''
        ###
        f1 = ttk.Frame(co_lable_f)
        f2 = ttk.Frame(co_lable_f)
        f1.pack(side='left',  anchor='w', padx=10)
        f2.pack(side='right', anchor='e', padx=100)

        # f1
        ttk.Label(f1, text='Filter: ').pack(side='left', anchor='w', padx=10)
        ttk.Label(f1, text='Typ: ').pack(side='left', anchor='w', padx=15)
        opt = [self._typ_filter_var.get(), '', CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_DIGI, CLI_TYP_BOX, 'FWD', CLI_TYP_PIPE]
        ttk.OptionMenu(f1,
                       self._typ_filter_var,
                       *opt,
                       command=lambda e: self._on_filter_select()
                       ).pack(side='left', anchor='w', )
        #
        # f2
        ttk.Label(f2, textvariable=self._conn_hist_label_var). pack(padx=30)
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

        self._conn_his_tab.column("#0",         anchor='w', stretch=tk.NO, width=45)
        self._conn_his_tab.column("channel",    anchor='center', stretch=tk.NO, width=40)
        self._conn_his_tab.column("call",       anchor='w', stretch=tk.NO, width=90)
        self._conn_his_tab.column("own_call",   anchor='w', stretch=tk.NO, width=90)
        self._conn_his_tab.column("port",       anchor='center', stretch=tk.NO, width=50)
        self._conn_his_tab.column("dist",       anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("loc",        anchor='w', stretch=tk.NO, width=100)
        self._conn_his_tab.column("typ",        anchor='w', stretch=tk.NO, width=110)
        self._conn_his_tab.column("via",        anchor='w', stretch=tk.YES, width=90)
        self._conn_his_tab.column("dauer",      anchor='center', stretch=tk.NO, width=90)
        self._conn_his_tab.column("tx_bytes_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("rx_bytes_n", anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("tx_pack_n",  anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("rx_pack_n",  anchor='w', stretch=tk.NO, width=50)
        self._conn_his_tab.column("time",       anchor='w', stretch=tk.NO, width=130)
        self._conn_his_tab.pack(side='left', fill='both', expand=True)

        scrollbar_y = ttk.Scrollbar(co_tree_f, orient='vertical', command=self._conn_his_tab.yview)
        self._conn_his_rows = PagedTree(self._conn_his_tab, scroll_set=scrollbar_y.set,  # R69: pages
                                        on_end=self._load_older_hist)                   # V1: then the database
        scrollbar_y.pack(side='left', fill='y')

        # self._conn_his_tab.tag_configure("bell", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        # self._connects_tree.bind('<<TreeviewSelect>>', self._connects_entry_selected)
        # ###################### Auto Tracer ######################
        # Tracer
        auto_tracer_state = {
            True:  'disabled',
            False: 'normal'
        }.get(self._root_win.get_tracer(), 'disabled')
        lower_frame_tracer = ttk.Frame(alarm_f4)
        lower_frame_tracer.pack(fill='x')

        frame_12_label = ttk.Frame(lower_frame_tracer)
        frame_12_label.pack(side='left')
        ttk.Label(frame_12_label, text=self._getTabStr('dxa_tracer') + ' ').pack(side='left', )
        ###
        # activ Checkbox
        frame_22_active = ttk.Frame(lower_frame_tracer)
        frame_22_active.pack(side='left')

        ttk.Label(frame_22_active, text=self._getTabStr('dxa_activate') + ' ').pack(side='left')
        ttk.Checkbutton(frame_22_active,
                        variable=self._root_win.setting_auto_tracer,
                        command=self._root_win.set_auto_tracer,
                        state=auto_tracer_state
                        ).pack(side='left')
        # duration
        frame_22_duration = ttk.Frame(lower_frame_tracer)
        frame_22_duration.pack(side='left', padx=30)

        ttk.Label(frame_22_duration, text=self._getTabStr('dxa_duration') + ' ').pack(side='left')
        spin = ttk.Spinbox(frame_22_duration,
                           from_=5,
                           to=1440,
                           increment=5,
                           width=5,
                           textvariable=self._tracer_duration_var,
                           state=auto_tracer_state,
                           command=self._set_auto_tracer,
                           )
        spin.pack(side='left')
        self._bind_typed(spin, self._set_auto_tracer)

        # #### DX Alarm TREE
        columns = (
            'mh_call',
            'mh_alarm_ts',      # G7
            'mh_alarm_reason',  # G7
            'mh_port',
            'mh_loc',
            'mh_dist',
            'mh_nPackets',
            'mh_route',
            'mh_first_seen',
            'mh_last_seen',
        )
        alarm_tree_f = ttk.Frame(alarm_tree_frame)
        alarm_tree_f.pack(fill='both', expand=True)
        self._alarm_tree = ttk.Treeview(alarm_tree_f, columns=columns, show='headings')
        self._alarm_tree.pack(side='left', fill='both', expand=True)
        # add a scrollbar
        scrollbar = ttk.Scrollbar(alarm_tree_f, orient='vertical', command=self._alarm_tree.yview)
        self._alarm_pages = PagedTree(self._alarm_tree, scroll_set=scrollbar.set)       # R69: pages
        scrollbar.pack(side='left', fill='y', expand=False)

        self._alarm_tree.heading('mh_call',       text='Call',          )
        self._alarm_tree.heading('mh_alarm_ts',   text=self._getTabStr('dxa_col_time'))
        self._alarm_tree.heading('mh_alarm_reason', text=self._getTabStr('dxa_col_reason'))
        self._alarm_tree.heading('mh_port',       text='Port',          )
        self._alarm_tree.heading('mh_loc',        text='LOC',           )
        self._alarm_tree.heading('mh_dist',       text=distance_unit())
        self._alarm_tree.heading('mh_nPackets',   text=self._getTabStr('dxa_col_packets'))
        self._alarm_tree.heading('mh_route',      text='Route',         )
        self._alarm_tree.heading('mh_first_seen', text=self._getTabStr('dxa_col_first'))
        self._alarm_tree.heading('mh_last_seen',  text=self._getTabStr('dxa_col_last'))
        #self._tree.heading('mh_ip_fail', text='Fail', command=lambda: self._sort_entry('axipfail'))
        self._alarm_tree.column("mh_call",        anchor='w', stretch=tk.NO,  width=90)
        self._alarm_tree.column("mh_alarm_ts",    anchor='w', stretch=tk.NO,  width=140)
        self._alarm_tree.column("mh_alarm_reason", anchor='w', stretch=tk.NO, width=180)
        self._alarm_tree.column("mh_port",        anchor='w', stretch=tk.NO,  width=60)
        self._alarm_tree.column("mh_loc",         anchor='w', stretch=tk.NO,  width=80)
        self._alarm_tree.column("mh_dist",        anchor='w', stretch=tk.NO,  width=60)
        self._alarm_tree.column("mh_nPackets",    anchor='w', stretch=tk.NO,  width=80)
        self._alarm_tree.column("mh_route",       anchor='w', stretch=tk.YES, width=180)
        self._alarm_tree.column("mh_first_seen",  anchor='w', stretch=tk.NO,  width=140)
        self._alarm_tree.column("mh_last_seen",   anchor='w', stretch=tk.NO,  width=140)
        #self._tree.tag_configure("dx_alarm", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        #self._tree.bind('<<TreeviewSelect>>', self.entry_selected)

        # ###################### MH-TREE Frame ######################
        # mh_frame
        filter_frame  = ttk.Frame(mh_frame)
        tree_frame    = ttk.Frame(mh_frame)
        filter_frame.pack(fill='x',    expand=False)
        tree_frame.pack(  fill='both', expand=True)
        # gap audit R43 (STATISTIK-52): the MH limits (mh_cfg) had no local field
        ttk.Button(filter_frame, text=self._getTabStr('mh_lim_button'), command=self._mh_limits).pack(
            side='right', padx=4, pady=2)


        # #### MH-TREE

        columns = (
            'mh_call',
            'mh_port',
            'mh_loc',
            'mh_dist',
            'mh_nPackets',
            'mh_REJ',
            'mh_proto',
            'mh_route',
            'mh_last_ip',
            'mh_ip_fail',
            'mh_first_seen',
            'mh_last_seen',
            'mh_rxq',                   # PRIO 99 a: last of the values (indexes stay), shown after EAX/DAMA
        )
        #tree_f = ttk.Frame(tree_frame)
        #tree_f.pack(fill='both', expand=True)
        self._tree = ttk.Treeview(tree_frame, columns=columns, show='tree headings')
        self._tree.pack(side='left', fill='both', expand=True)
        # add a scrollbar
        scrollbar = ttk.Scrollbar(tree_frame, orient='vertical', command=self._tree.yview)
        self._mh_pages = PagedTree(self._tree, scroll_set=scrollbar.set, key='mh_call')  # R69: pages
        scrollbar.pack(side='left', fill='y', expand=False)

        self._tree.heading('mh_call',       text='Call',            command=lambda: self._sort_entry('call'))
        self._tree.heading('mh_port',       text='Port',            command=lambda: self._sort_entry('port'))
        self._tree.heading('mh_loc',        text='LOC',             command=lambda: self._sort_entry('loc'))
        self._tree.heading('mh_dist',       text='km',              command=lambda: self._sort_entry('dist'))
        self._tree.heading('mh_nPackets',   text=self._getTabStr('dxa_col_packets'), command=lambda: self._sort_entry('pack'))
        self._tree.heading('mh_REJ',        text='REJs',            command=lambda: self._sort_entry('rej'))
        # EAX.25 / DAMA seen on air (PLAN_PROTOKOLL P0): 'EAX', 'DAMA-M' master, 'DAMA-S?' likely slave
        self._tree.heading('mh_proto',      text='EAX/DAMA',        command=lambda: self._sort_entry('proto'))
        self._tree.heading('mh_route',      text='Route',           command=lambda: self._sort_entry('route'))
        self._tree.heading('mh_last_ip',    text='AXIP',            command=lambda: self._sort_entry('axip'))
        self._tree.heading('mh_ip_fail',    text='Fail',            command=lambda: self._sort_entry('axipfail'))
        self._tree.heading('mh_first_seen', text=self._getTabStr('dxa_col_first'), command=lambda: self._sort_entry('first'))
        self._tree.heading('mh_last_seen',  text=self._getTabStr('dxa_col_last'), command=lambda: self._sort_entry('last'))

        self._tree.column("#0",             anchor='w', stretch=tk.NO,  width=45)
        self._tree.column("mh_call",        anchor='w', stretch=tk.NO,  width=90)
        self._tree.column("mh_port",        anchor='w', stretch=tk.NO,  width=60)
        self._tree.column("mh_loc",         anchor='w', stretch=tk.NO,  width=80)
        self._tree.column("mh_dist",        anchor='w', stretch=tk.NO,  width=60)
        self._tree.column("mh_nPackets",    anchor='w', stretch=tk.NO,  width=80)
        self._tree.column("mh_REJ",         anchor='w', stretch=tk.NO,  width=55)
        self._tree.column("mh_proto",       anchor='w', stretch=tk.NO,  width=85)
        self._tree.column("mh_route",       anchor='w', stretch=tk.YES, width=125)
        self._tree.column("mh_last_ip",     anchor='w', stretch=tk.YES, width=130)
        self._tree.column("mh_ip_fail",     anchor='w', stretch=tk.NO,  width=50)
        self._tree.column("mh_first_seen",  anchor='w', stretch=tk.NO,  width=140)
        self._tree.column("mh_last_seen",   anchor='w', stretch=tk.NO,  width=140)
        self._tree.column("mh_rxq",         anchor='w', stretch=tk.NO,  width=rxc.WIDTH)
        self._tree.heading('mh_rxq',        text=self._getTabStr('mh_col_rxq'),
                           command=lambda: self._sort_entry(rxc.SORT_FLAG))          # PRIO 162: empty last
        shown = list(columns[:-1])
        self._cols_plain = tuple(shown)
        shown.insert(shown.index('mh_proto') + 1, 'mh_rxq')
        self._cols_rxq = tuple(shown)
        self._tree.configure(displaycolumns=shown)
        self._rxq_any = False
        self._rxq_tips = {}             # (call, port) -> (monotonic, text) of the row tooltip 'Signal'
        self._rxq_tip = _RxqTip(self._tree, self._rxq_tip_text)
        self._tree.tag_configure("dx_alarm", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        self._tree.bind('<<TreeviewSelect>>', self.entry_selected)
        # PRIO 46: heading tip of 'EAX/DAMA' explains the marks of our own ports (DAMA-M●, DAMA-S)
        self._proto_tip = HeadingTip(self._tree, lambda col: self._getTabStr(
            {'mh_proto': 'dd_mh_tip', 'mh_rxq': 'mh_tip_rxq'}[col]) if col in ('mh_proto', 'mh_rxq') else '')
        # ###################### MH-TREE Frame ######################
        # tr_frame
        self._be_tracer = BeaconTracer(tr_frame, self)
        #############################################################################
        # ###################### MAP ################################################
        # map1_frame
        f1 = ttk.Frame(map2_frame)
        f2 = ttk.Frame(map2_frame)

        f1.pack(padx=5, pady=5, fill='both', expand=True)
        f2.pack(padx=5, fill='x', expand=False)

        # Erstelle das Map-Widget
        self._map_widget = SafeTkinterMapView(root_win=self, master=f1, corner_radius=0)
        self._map_widget.pack(fill="both", expand=True)
        ais_cfg  = _cfg(self).get_CFG_aprs_ais()
        lat, lon = ais_cfg.get('ais_lat', 0.0), ais_cfg.get('ais_lon', 0.0)

        # Setze die anfängliche Position und Zoom-Level (z. B. Europa)
        self._map_widget.set_position(lat, lon)
        self._map_widget.set_zoom(6)
        #############################################################################
        # ###################### M-Graph ##########################################
        # map2_frame
        self._mh_graph = ConnPathsPlot(map1_frame, self)

        ###############################################
        # Bindings für TreeviewSelect hinzufügen (nach Erstellen der Treeviews)
        tracer_tree = self._be_tracer.get_tracer_tree()
        tracer_tree.bind(       '<<TreeviewSelect>>',   lambda e: self._draw_connection(e, tracer_tree))
        self._tree.bind(        '<<TreeviewSelect>>',   lambda e: self._draw_connection(e, self._tree))
        self._alarm_tree.bind(  '<<TreeviewSelect>>',   lambda e: self._draw_connection(e, self._alarm_tree))
        self._conn_his_tab.bind('<<TreeviewSelect>>',   lambda e: self._draw_connection(e, self._conn_his_tab))
        # RM1 right-click menus: copy / open only, selection unchanged
        userdb = lambda column: userdb_entry(self._root_win, column)        # noqa: E731 - P149: greyed without entry
        from gui.netmap.open import lagebild_available, show_in_lagebild     # PRIO 101 R71 B1

        def lagebild(column):
            return ('action', 'rm_show_lagebild', lambda call: show_in_lagebild(self._root_win, call), column,
                    lambda _values: lagebild_available())
        stmon = lambda column: station_monitor_entry(self._root_win, column)    # PRIO 65 D4
        # PRIO 149 stage 2: connect (New connection prefilled, nothing sent) and the route audit at the call
        calls = lambda column, port='', actions=('connect', 'route'): call_menu.call_entries(
            self._root_win, column, actions, port_column=port)
        # PRIO 46 rest (R42): rows with a DAMA mark open the DAMA window on their port
        dama_diag = mh_menu_entry(self._root_win)
        if not dama_diag_shown():
            dama_diag = ('sep',)            # N131 M2: module 'node' hidden, no 'DAMA diagnosis …' (seps fold)
        else:
            # the MH window is only hidden on close: hidden later, the entry is greyed (GUI-2 NIT 1)
            dama_diag = dama_diag[:4] + (lambda values, has=dama_diag[4]: dama_diag_shown() and has(values),)
        self._row_menus = [
            RowMenu(self._tree, (
                ('copy', 'rm_copy_call', 'mh_call'), ('copy', 'rm_copy_loc', 'mh_loc'),
                ('copy', 'rm_copy_route', 'mh_route'), ('copy', 'rm_copy_axip', 'mh_last_ip'),
                ('copy_rows', 'rm_copy_rows'), ('sep',), *calls('mh_call', 'mh_port'), userdb('mh_call'),
                stmon('mh_call'), lagebild('mh_call'), remote_gpio_entry(self._root_win, 'mh_call'), dama_diag),
                self._getTabStr),
            RowMenu(self._alarm_tree, (
                ('copy', 'rm_copy_call', 'mh_call'), ('copy', 'rm_copy_loc', 'mh_loc'),
                ('copy', 'rm_copy_route', 'mh_route'), ('copy_rows', 'rm_copy_rows'), ('sep',),
                *calls('mh_call', 'mh_port'), userdb('mh_call'), stmon('mh_call'), lagebild('mh_call'),
                remote_gpio_entry(self._root_win, 'mh_call')), self._getTabStr),
            RowMenu(self._conn_his_tab, (
                ('copy', 'rm_copy_call', 'call'), ('copy', 'rm_copy_station', 'own_call'),
                ('copy', 'rm_copy_via', 'via'), ('copy', 'rm_copy_loc', 'loc'), ('copy_rows', 'rm_copy_rows'),
                ('sep',), *calls('call', 'port'), userdb('call'), stmon('call'), lagebild('call')),
                self._getTabStr),
            RowMenu(tracer_tree, (                                  # RM2: APRS beacon tracer
                ('copy', 'rm_copy_call', 'call'), ('copy', 'rm_copy_path', 'path'),
                ('copy', 'rm_copy_loc', 'locator'), ('copy_rows', 'rm_copy_rows'), ('sep',),
                *calls('call', actions=('route',)), userdb('call'), stmon('call')), self._getTabStr),
        ]
        #################################
        self._init_menubar()
        #################################
        # Tasker
        self._tasker_dict = {
            0: self._refresh_mh,            # PRIO 28: the MH table follows the MH list (was never refreshed)
            1: self._update_dx_his,         # GUI-27: new alarms appear while the tab is open
            2: self._be_tracer.refresh,     # R46: the tracer was the state of the first opening
            3: self._update_conn_his,
            4: self._np_frame.start,        # PRIO 101: the Lagebild asks once shown, then on a new net.version
        }
        #################################
        self._root_win.toplevel_manager.mh_window = self
        self._refresh_mh()
        self._update_dx_his()
        self._update_conn_his()


    ##########################
    def _init_menubar(self):
        menubar = Menu(self, tearoff=False)
        self.config(menu=menubar)
        MenuMH = Menu(menubar, tearoff=False)
        MenuMH.add_command(label=self._getTabStr('delete_mh_history'), command=self._reset_mh_list)
        MenuMH.add_separator()

        MenuMH.add_command(label=self._getTabStr('delete_dx_history'), command=self._reset_dx_history)
        MenuMH.add_separator()

        MenuMH.add_command(label=self._getTabStr('delete_tracer_history'), command=self._reset_tracer_history)

        MenuMH.add_separator()
        MenuMH.add_command(label=self._getTabStr('delete_conn_history'), command=self._reset_conn_history)

        menubar.add_cascade(label='MyHeard', menu=MenuMH, underline=0)

    def _alarm_loaded(self) -> bool:
        ready = getattr(self.get_mh(), 'alarm_cfg_ready', None)
        return bool(ready()) if callable(ready) else True       # MHList (no facade): its own values

    def _show_alarm_loaded(self):
        """ TW-176/2: the alarm fields locked with a hint until the real values are loaded; then filled once """
        loaded = self._alarm_loaded()
        if loaded == getattr(self, '_alarm_shown_loaded', None):
            return
        self._alarm_shown_loaded = loaded
        hint = getattr(self, '_alarm_cfg_hint', None)
        if hint is not None:
            hint.configure(text='' if loaded else self._getTabStr('dxa_cfg_unknown'))
        for frame in getattr(self, '_alarm_lock', ()):
            _set_inputs_state(frame, loaded)
        if loaded:
            self._get_vars()

    def _get_vars(self):
        mh = self.get_mh()
        if not self._alarm_loaded():
            self._clear_alarm_vars()
            return
        self._alarm_newCall_var.set(bool(mh.parm_new_call_alarm))
        self._alarm_seenSince_var.set(str(mh.parm_lastseen_alarm))
        self._alarm_distance_var.set(str(round(to_display_distance(mh.parm_distance_alarm))))
        ais_cfg = _cfg(self).get_CFG_aprs_ais()
        tracer_duration = ais_cfg.get('be_auto_tracer_duration', 60)
        self._tracer_duration_var.set(str(tracer_duration))
        for port_id, var in self._alarm_ports.items():
            var.set(port_id in mh.parm_alarm_ports)
        if self._has_alarm_keys():
            self._alarm_autoReset_var.set(str(mh.parm_alarm_auto_reset_min))
            self._alarm_directOnly_var.set(bool(mh.parm_distance_direct_only))
        if getattr(self, '_station_alarm', None) is not None:
            self._station_alarm.load()

    def _clear_alarm_vars(self):
        """ TW-176/2: no stand-in shown as a real value - the fields empty / unchecked until the answer """
        for var in (self._alarm_seenSince_var, self._alarm_distance_var, self._alarm_autoReset_var):
            var.set('')
        self._alarm_newCall_var.set(False)
        for var in self._alarm_ports.values():
            var.set(False)
        ais_cfg = _cfg(self).get_CFG_aprs_ais()
        self._tracer_duration_var.set(str(ais_cfg.get('be_auto_tracer_duration', 60)))

    def _has_alarm_keys(self) -> bool:
        """STATISTIK-9: the core knows auto acknowledge / direct only (feature/statistik 42393f22)"""
        mh = self.get_mh()
        return hasattr(mh, 'parm_alarm_auto_reset_min') and hasattr(mh, 'parm_distance_direct_only')

    ##########################
    def tasker(self):
        if self._quit:
            if self.is_destroyed:
                return True
            map_threads = self._map_widget.get_threads()
            if all(not t.is_alive() for t in map_threads):
                self.is_destroyed = True
                self._mh.close()            # PRIO 98 (R68): its renewals on the way
                tk.Toplevel.destroy(self)
            return True
        self._mh.drain()                    # job_done of mh.set_alarm_cfg (refused: fields back); also hidden (R69)
        self._show_alarm_loaded()           # TW-176/2: asked again until the alarm values are here
        if self._withdrawn:
            return False
        ret = False
        if hasattr(self._map_widget, 'tasker'):
            ret = self._map_widget.tasker()

        ret = any((self._tab_tasker(), ret))
        return ret

    def _tab_tasker(self):
        if time.time() < self._tab_task_timer:
            return False
        self._tab_task_timer = time.time() + TAB_REFRESH_S
        try:
            ind = self._tabclt.index(self._tabclt.select())
        except tk.TclError:
            return False
        else:
            if ind in self._tasker_dict.keys():
                self._tasker_dict[ind]()
                if ind == 0:            # F6: the MH table after its own time, from the list just read
                    self._tab_task_timer = time.time() + getattr(self, '_mh_refresh_s', TAB_REFRESH_S)
                return True
        return False

    def _on_port_filter_select(self):
        self._refresh_mh()          # PRIO 28: re-filter the MH table; the sort direction stays
        self._update_dx_his(True)
        self._on_filter_select()

    ##########################
    @staticmethod
    def _bind_typed(spin, setter):
        """GUI-27: a Spinbox command only runs for the arrows - typed values count too."""
        for seq in ('<KeyRelease>', '<FocusOut>', '<Return>', '<KP_Enter>'):
            spin.bind(seq, setter, add='+')

    def _mh_limits(self):
        """ MH limits (mh_cfg parm_mh_max_*): one dialog; the MH takes saved values over at its next run """
        from gui.guiMH.mh_limits_dlg import MHLimitsDialog
        dlg = getattr(self, '_mh_lim_dlg', None)
        if dlg is not None and dlg.winfo_exists():
            dlg.lift()
            return dlg
        self._mh_lim_dlg = MHLimitsDialog(self, self._getTabStr)       # R67: the core's mh_cfg (cfg.get / cfg.set)
        return self._mh_lim_dlg

    def _apply_alarm_cfg(self, cfg: dict) -> bool:
        """GUI-27: through MHList.set_alarm_cfg (DEV-Statistik: checks, applies and stores at once);
        cores without it: set the attributes. Rejected -> fields show the stored values again."""
        mh = self.get_mh()
        if not self._alarm_loaded():
            return False                    # TW-176/2: never over the stored values with stand-ins
        setter = getattr(mh, 'set_alarm_cfg', None)
        if callable(setter):
            if setter(cfg):
                return True
            self._get_vars()
            return False
        for key, value in cfg.items():
            setattr(mh, key, value)
        return True

    def _set_alarm_ports(self, event=None):
        # real port ids (GUI-27: was the position of the check box); a new list, the core reads the attribute
        self._apply_alarm_cfg({'parm_alarm_ports': alarm_ports({p: v.get() for p, v in self._alarm_ports.items()})})
        self._show_port_hint()

    def _show_port_hint(self):
        mh = self.get_mh()
        none = not getattr(mh, 'parm_alarm_ports', None) and getattr(mh, 'alarm_loaded', True) is not False
        self._no_port_hint.configure(text=self._getTabStr('dxa_no_port') if none else '')

    def _set_alarm_distance(self, event=None):
        mh = self.get_mh()
        km = distance_setting_km(self._alarm_distance_var.get(), mh.parm_distance_alarm)
        if km is None:
            return
        self._apply_alarm_cfg({'parm_distance_alarm': km})

    def _set_alarm_last_seen(self, event=None):
        var = parse_int_field(self._alarm_seenSince_var.get(), 0, 365)
        if var is None or var == self.get_mh().parm_lastseen_alarm:
            return
        self._apply_alarm_cfg({'parm_lastseen_alarm': var})

    def _set_alarm_auto_reset(self, event=None):
        var = parse_int_field(self._alarm_autoReset_var.get(), 0, 1440)
        if var is None or not self._has_alarm_keys() or var == self.get_mh().parm_alarm_auto_reset_min:
            return
        self._apply_alarm_cfg({'parm_alarm_auto_reset_min': var})

    def _set_alarm_direct_only(self, event=None):
        if not self._has_alarm_keys():
            return
        self._apply_alarm_cfg({'parm_distance_direct_only': bool(self._alarm_directOnly_var.get())})

    def _set_alarm_newCall(self, event=None):
        self._apply_alarm_cfg({'parm_new_call_alarm': bool(self._alarm_newCall_var.get())})

    def _set_auto_tracer(self, event=None):
        dur = parse_int_field(self._tracer_duration_var.get(), 5, 1440)
        if dur is None:
            return
        self._root_win.set_auto_tracer_duration(dur)

    ##########################
    # Connection History
    def _update_conn_his(self):
        rebuild, entries = self._conn_hist_feed.poll(self.get_mh())
        rows = feed_rows(entries, mh_row, self._conn_typ_icon_tab, image_key)
        rows.reverse()                                  # newest first
        if rebuild:
            self._conn_his_data = rows
            self._conn_his_older = []               # V1: older pages again from the newest one
            reset = getattr(self.get_mh(), 'conn_hist_older_reset', None)
            if callable(reset):
                reset()
        elif rows:
            self._conn_his_data = (rows + self._conn_his_data)[:MH_MAX_ROWS]
        if rebuild or rows:
            self._show_conn_his(first_page=rebuild)
            self._update_conn_hist_label(len(self._conn_his_data) + len(self._conn_his_older))
        self._show_hist_hint()

    def _load_older_hist(self):
        """ V1 (R70): the view reached the end of every row - the next older page from the database
            (mh.conn_hist_page over query_async: the Tk thread never waits); nothing while one is on its way """
        if self._withdrawn or self._quit or len(self._conn_his_older) >= CONN_HIS_OLDER_MAX:
            return
        load = getattr(self.get_mh(), 'conn_hist_older', None)
        if callable(load):
            load(self._on_older_hist)

    def _on_older_hist(self, entries):
        """ a page of older entries (newest first): those passing the filter and not shown yet go below """
        if self._quit or not self.winfo_exists():
            return
        keep = self._conn_hist_feed.row_filter
        rows = feed_rows([e for e in entries if keep is None or keep(e)], mh_row, self._conn_typ_icon_tab,
                         image_key)
        known = {_row_key(row) for row in self._conn_his_data + self._conn_his_older}
        rows = [row for row in rows if _row_key(row) not in known][:CONN_HIS_OLDER_MAX - len(self._conn_his_older)]
        if rows:
            self._conn_his_older += rows
            self._show_conn_his()
            self._update_conn_hist_label(len(self._conn_his_data) + len(self._conn_his_older))
        else:
            self.after_idle(self._load_older_hist)  # all filtered out or known: the next page, the view is at the end

    def _show_conn_his(self, first_page: bool = False):
        """ R69: the rows (sorted as last clicked) into the paged table; V1: the older ones of the database below """
        rows = self._conn_his_data + self._conn_his_older
        if self._conn_his_sort is not None:
            flag, reverse = self._conn_his_sort
            col = list(self._conn_his_tab['columns']).index(flag)
            rows = sorted(rows, key=lambda row: conn_his_sort_key(flag, row[0][col]), reverse=reverse)
        self._conn_his_rows.show(rows, first_page=first_page)

    def _on_rounds(self):
        """ A15 (N165, R83): an answer of the MH list, AXIP, DAMA or DX history came - the shown tab is read again
        in the next tasker round (not after TAB_REFRESH_S) """
        self._tab_task_timer = 0

    def _on_hist(self):
        if not hasattr(self, '_conn_his_rows') or self._withdrawn or self._quit:
            return                  # hidden (lift shows the history), closing, or not built yet
        self._update_conn_his()

    def _show_hist_hint(self):
        text = store_hint(self.get_mh(), self._getTabStr)
        if text == self._hist_hint_text:
            return
        self._hist_hint_text = text
        if text:
            self._hist_hint.configure(text=text)
            self._hist_hint.pack(fill='x', padx=10, pady=(0, 2), before=self._co_tree_f)
        else:
            self._hist_hint.pack_forget()

    def _sort_conn_his(self, flag: str):
        """ Click on a column head: all rows sorted by flag (R69: not only the shown page); every click turns
            the direction """
        self._conn_his_sort = (flag, self._rev_conn_his)
        self._rev_conn_his = not self._rev_conn_his
        self._show_conn_his()

    def _on_filter_select(self):
        self._conn_hist_feed.set_filter(mh_filter(self._port_filter_var.get(), self._typ_filter_var.get()))
        self._update_conn_his()
    ##########################
    # DX History
    def _update_dx_his(self, force_update=False):
        # GUI-27: rebuild only on a change (runs every 2 s while the tab is shown)
        if self._format_alarm_tree_data(force_update):
            self._update_alarm_tree()
        # self._update_map()

    def _update_alarm_tree(self):
        self._alarm_pages.show((ret_ent[0], None, ()) for ret_ent in self._alarm_tree_data)

    def _format_alarm_tree_data(self, force_update: bool):
        mh = self.get_mh()
        if not hasattr(mh, 'get_dx_alarm_perma_his') or not hasattr(mh, 'mh_get_data_fm_call'):
            logger.error("Attribute Error: mh.get_dx_alarm_perma_his()")
            return False
        dx_alarm_his = mh.get_dx_alarm_perma_his()
        """
          return {
        'ts': now,
        'port_id': port_id,
        'call_str': call_str,
        'via': via,
        'path': path,
        'loc': locator,
        'dist': distance,
        'typ': typ,
        'key': f"{conv_time_for_key(now)}{call_str}",
              """
        his_keys = list(dx_alarm_his.keys())
        # count and newest key: the history is bounded, the count alone stays the same when it is full
        sig = (len(his_keys), his_keys[-1] if his_keys else None)
        if sig == self._old_alarm_his_len and not force_update:
            return False
        self._old_alarm_his_len = sig
        his_keys.reverse()
        self._alarm_tree_data = []
        # one mh.list read for all rows instead of one mh.station per row (Fern-S2)
        heard = {(e.own_call, e.port_id): e for e in mh.get_sort_mh_entry().values()}
        for k in his_keys:
            ent = dx_alarm_his.get(k, {})
            port = ent.get('port_id', -1)
            if self._port_filter_var.get() != str(port) and self._port_filter_var.get():
                continue
            if len(self._alarm_tree_data) >= MH_MAX_ROWS:     # G3: display limit, newest first
                break
            mh_ent = heard.get((ent.get('call_str', ''), port))
            # G7: alarm time and reason columns (gui/guiMH/dx_alarm_model.py)
            self._alarm_tree_data.append((alarm_row(ent, mh_ent, self._getTabStr, date_fmt.de_str), None))
        return True
    ##########################
    def entry_selected(self, event):
        pass
    """
    def entry_selected(self, event):
        for selected_item in self._tree.selection():
            item = self._tree.item(selected_item)
            record = item['values']
            # show a message
            call = record[3]
            vias = record[8]
            vias = vias.split(' ')
            vias.reverse()
            vias = ' '.join(vias)
            port = record[2]
            if type(port) is str:
                port = int(port.split(' ')[0])
            if vias:
                call = f'{call} {vias}'
            if not self._root_win.new_conn_win:
                self._root_win.open_new_conn_win()
            if self._root_win.new_conn_win:
                self._root_win.new_conn_win.preset_ent(call, port)
            self._close_me()
    """
    def _update_mh(self):
        #self._sort_entry('last')
        if self._tree_data == self._old_mh_data:
            return
        self._old_mh_data = list(self._tree_data)    # a list like _tree_data (a dict never compared equal)
        self._update_tree()
        self._update_map()

    def _update_tree(self):
        # PRIO 28: refreshed every 2 s while shown -> keep the chosen rows (by call) and the scroll position;
        # R69: shown a page at a time (PagedTree), the pages already loaded stay
        rows = []
        for values, dx_alarm in self._tree_data:
            image = lambda call=values[0]: self._aprs_icon_tab_16.get(self._symbol(call), None)    # shown rows only
            rows.append((values, image, ('dx_alarm',) if dx_alarm else ()))
        self._mh_pages.show(rows)

    def _sort_entry(self, flag: str):
        """ Click on a column head: sort by flag; every click turns the direction. """
        self._mh_sort = (flag, self._rev_ent)
        self._rev_ent = not self._rev_ent
        self._refresh_mh()

    def _refresh_mh(self):
        """ PRIO 28: current MH list with the shown sort and port filter; the tree is rebuilt only on a change. """
        mh = self.get_mh()
        if mh is None:
            return
        rx = getattr(self, '_rx_cells', None)
        if rx is not None:
            rx.ask()                        # PRIO 99 a: a new answer shows at the next refresh
        flag, reverse = self._mh_sort
        entries = mh.get_sort_mh_entry(flag_str=flag, reverse=reverse)
        self._mh_refresh_s = mh_refresh_s(len(entries) if hasattr(entries, '__len__') else 0)
        self._format_tree_ent(entries)
        MHWin._rxq_visibility(self)         # PRIO 162 (as a function: stand-in windows of the tests have none)
        self._update_mh()

    def _format_tree_ent(self, mh_list: dict):
        self._tree_data = []
        rx = getattr(self, '_rx_cells', None)        # PRIO 99 a (a stand-in window has none: empty cells)
        rx_live = rx.live if rx is not None and hasattr(rx, 'live') else (lambda _call, _port: None)
        rx_text = rx.cell if rx is not None else (lambda _call, _port: '')       # an older core: no rxq_cell
        any_cell = False
        dama_own = _dama_own(getattr(self, '_root_win', None), getattr(self, '_mh', None))  # PRIO 46: our active DAMA master / master cycle per port, once per refresh
        port_filter = self._port_filter_var.get()        # R75 TW-P147-7: read once, not per row
        times = {}

        def when(value):
            got = times.get(value)
            if got is None:
                got = times[value] = f'{date_fmt.de_str(value)}'
            return got
        for k, ent in mh_list.items():

            if port_filter and port_filter != str(ent.port_id):
                continue
            if len(self._tree_data) >= MH_MAX_ROWS:      # PRIO 28: display limit like the other tabs
                break
            if ent.axip_add[1]:
                axip_str = '{} - {}'.format(ent.axip_add[0], ent.axip_add[1])
            else:
                axip_str = ''
            dx_alarm = ent.dx_alarm             # the row of mh.list brings the UserDB and alarm fields
            locator  = ent.locator
            distance = ent.distance
            proto    = mh_dama_label(ent.proto, ent.own_call, ent.port_id, dama_own)
            rxq      = rxc.cell_text(ent, rx_live(ent.own_call, ent.port_id)) \
                or rx_text(ent.own_call, ent.port_id)                                   # PRIO 162
            any_cell = any_cell or bool(rxq)

            self._tree_data.append(((
                                        f'{ent.own_call}',
                                        f'{ent.port_id} {ent.port}',
                                        f'{locator}',
                                        f'{distance}',
                                        f'{ent.pac_n}',
                                        f'{ent.rej_n}',
                                        proto,
                                        ' '.join(ent.route),
                                        f'{axip_str}',
                                        f'{ent.axip_fail}',
                                        when(ent.first_seen),
                                        when(ent.last_seen),
                                        rxq,
                                    ), dx_alarm))
        self._rxq_any = any_cell

    # ---------------------------------------------------------------- PRIO 162: the column 'Signal'
    def _rxq_visibility(self):
        """ show the column 'Signal' only for a Dire Wolf port or a value (displaycolumns, no rebuild) """
        tree = getattr(self, '_tree', None)
        if tree is None or not hasattr(self, '_cols_rxq'):
            return
        try:
            cfgs = _cfg(self).get_port_CFGs() or {}
        except Exception:       # noqa: BLE001 - no config mirror (a closing window): the values decide
            cfgs = {}
        rx = getattr(self, '_rx_cells', None)
        show = rxc.shown(cfgs, [self._rxq_any], live_any=bool(getattr(rx, 'any_live', False)),
                         port_filter=self._port_filter_var.get())
        want = self._cols_rxq if show else self._cols_plain
        if tuple(tree.cget('displaycolumns')) != want:
            tree.configure(displaycolumns=want)

    def _rxq_tip_text(self, iid) -> str:
        """ the row tooltip of the column 'Signal': read once per row and RXQ_TIP_S (mh.rxq, ext.rx_quality) """
        cols = tuple(self._tree.cget('displaycolumns'))
        if cols in ((), ('#all',)):
            cols = tuple(self._tree.cget('columns'))
        if 'mh_rxq' not in cols or self._rxq_tip.column != f"#{cols.index('mh_rxq') + 1}":
            return ''                   # only over the column 'Signal'
        call = str(self._tree.set(iid, 'mh_call') or '')
        try:
            port = int(str(self._tree.set(iid, 'mh_port') or '').split()[0])
        except (ValueError, IndexError):
            return ''
        if not call or not str(self._tree.set(iid, 'mh_rxq') or ''):
            return ''
        key = (call, port)
        got = self._rxq_tips.get(key)
        now = time.monotonic()
        if got is None or now - got[0] > RXQ_TIP_S:
            self._rxq_tips[key] = (now, got[1] if got else '')
            self._rxq_ask(call, port)
        return self._rxq_tips[key][1]

    def _rxq_ask(self, call: str, port: int):
        parts = {}
        rx = getattr(self, '_rx_cells', None)
        live_dec = rx.dec(call, port) if rx is not None and hasattr(rx, 'dec') else None

        def done(name, ok, _error='', value=None):
            parts[name] = value if ok else None
            if len(parts) < 2:
                return
            text = rxc.tip_text(self._getTabStr, stored=parts.get('mh.rxq'), summary=parts.get('ext.rx_quality'),
                                live_dec=live_dec)
            self._rxq_tips[(call, port)] = (time.monotonic(), text)
        for name, args in (('mh.rxq', {'call': call, 'port_id': port}), ('ext.rx_quality', {'call': call,
                                                                                          'port': port})):
            if not ui_access.core_query_async(self, name, lambda ok, error='', value=None, n=name:
                                              done(n, ok, error, value), **args):
                done(name, False)

    ######################################################
    # MAP
    def _station(self, call: str):
        """ the MH entry of a call (last mh.list read, else mh.station), None if not heard """
        mh = self.get_mh()
        heard = mh.get_sort_mh_entry()
        if heard is not getattr(self, '_station_src', None):     # R69: an index per list read, not a search per call
            index = {}
            for ent in heard.values():
                index.setdefault(ent.own_call, ent)                 # the first one, as the search was
            self._station_src, self._station_idx = heard, index
        ent = self._station_idx.get(call)
        if ent is not None:
            return ent
        return mh.mh_get_data_fm_call(call)

    def _symbol(self, call: str):
        ent = self._station(call)
        return ent.aprs_symbol if ent is not None else None

    def _location(self, call: str) -> tuple:
        """ (lat, lon) of a station from its mh.list row (UserDB position; unknown: 0, 0) """
        ent = self._station(call)
        if ent is None or not (ent.lat or ent.lon):
            return 0, 0
        return ent.lat or 0, ent.lon or 0

    def _get_station_icon(self, call: str):
        default_icon    = self._aprs_icon_tab_24.get(('\\', 'X'), None)
        ent             = self._station(call)
        symbol   = ent.aprs_symbol if ent is not None else None
        stat_typ = ent.typ if ent is not None else ''

        # Zuweisung basierend auf Stationstyp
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
        """Aktualisiert die Karte mit Stationen und deren Routen als Verbindungslinien.
        KOORDINATION>USERDB-26: only markers that are new, gone or moved are changed. Before, every change of
        the MH list (every 2 s with traffic, every sort) deleted and set all markers again: with 5 000 MH
        entries seconds of a blocked GUI each time."""
        mh_list = self.get_mh().get_sort_mh_entry(flag_str='last', reverse=False)
        port_filter = self._port_filter_var.get()
        offset_range = 0.0002  # Ca. 10-11 Meter, anpassen nach Bedarf
        want = {}
        for ent in mh_list.values():
            call = ent.own_call
            if call in want or (port_filter and port_filter != str(ent.port_id)):
                continue
            lat, lon = self._location(call)
            if not lat and not lon:
                continue
            # PRIO 28: the same offset for a call every time, so refreshed markers do not jump
            dlat, dlon = self._jitter.setdefault(call, (random.uniform(-offset_range, offset_range),
                                                        random.uniform(-offset_range, offset_range)))
            want[call] = (lat + dlat, lon + dlon, self._get_station_icon(call))
        if len(self._jitter) > JITTER_MAX:     # R46: one entry per call ever heard - keep the shown ones
            self._jitter = {call: self._jitter[call] for call in want if call in self._jitter}
        for call, data in list(self._markers.items()):
            if want.get(call) != (data['lat'], data['lon'], data.get('icon')):     # gone, moved or new type
                data['marker'].delete()
                del self._markers[call]
        for call, (lat, lon, icon) in want.items():
            if call in self._markers:
                continue
            # Marker für die Station setzen
            marker = self._map_widget.set_marker(lat, lon, text=call, icon=icon)
            self._markers[call] = {'marker': marker, 'lat': lat, 'lon': lon, 'icon': icon}
        # Route zeichnen (disabled before, kept as it was)
        """
            route = ent.route
            if route:
                prev_coords = (own_lat, own_lon)  # Startpunkt ist eigene Position
                for via_call in route:
                    # Locator der Via-Station aus MyHeard-Tabelle holen

                    via_lat, via_lon, via_loc = user_db.get_location(via_call)
                    via_lat += random.uniform(-offset_range, offset_range)
                    via_lon += random.uniform(-offset_range, offset_range)
                    if via_lat or via_lon:
                        icon = self._get_station_icon(via_call)
                        # Marker für die Station setzen
                        if via_call not in self._markers:
                            marker = self._map_widget.set_marker(lat, lon, text=via_call, icon=icon)
                            self._markers[via_call] = {'marker': marker, 'lat': lat, 'lon': lon}

                        # Verbindungslinie zeichnen
                        path = self._map_widget.set_path([prev_coords, (via_lat, via_lon)],
                                                         width=2)
                        self._paths.append(path)
                        prev_coords = (via_lat, via_lon)

                # Linie zur Zielstation

                path = self._map_widget.set_path([prev_coords, (lat, lon)], width=2)
                self._paths.append(path)
            """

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
            ais_cfg  = _cfg(self).get_CFG_aprs_ais()
            lat, lon = ais_cfg.get('ais_lat', 0.0), ais_cfg.get('ais_lon', 0.0)
            self._map_widget.set_position(lat, lon)
            self._map_widget.set_zoom(6)

        # Bestimme Indizes je nach Treeview
        if tree in (self._tree, self._alarm_tree):
            call_index = 0  # mh_call
        elif tree == self._conn_his_tab:
            call_index = 1  # call (To)
        elif tree == self._be_tracer.get_tracer_tree():
            call_index = 1  # call (To)
        else:
            return

        call = values[call_index].strip()
        if not call:
            return

        target_lat, target_lon = self._location(call)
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
            target_icon = self._get_station_icon(call)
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
    def _reset_mh_list(self):
        if messagebox.askokcancel(title=self._getTabStr('msg_box_mh_delete'),
                                  message=self._getTabStr('msg_box_mh_delete_msg'), parent=self):
            mh = self.get_mh()
            mh.reset_mainMH()
            self._old_mh_data = None
            self._mh_pages.show([], first_page=True)
            self._refresh_mh()          # PRIO 28: was _update_mh() with the old rows -> they came back

    def _reset_dx_history(self):
        if messagebox.askokcancel(title=self._getTabStr('msg_box_delete_data'),
                                  message=self._getTabStr('msg_box_delete_data_msg'), parent=self):
            mh = self.get_mh()
            mh.reset_dxHistory()
            self._old_alarm_his_len = None
            self._alarm_pages.show([], first_page=True)
            self._update_dx_his()

    def _reset_conn_history(self):
        if messagebox.askokcancel(title=self._getTabStr('msg_box_delete_data'),
                                  message=self._getTabStr('msg_box_delete_data_msg'), parent=self):
            mh = self.get_mh()
            mh.reset_conn_hist()
            self._conn_hist_feed.reset()
            self._update_conn_his()

    def _reset_tracer_history(self):
        if messagebox.askokcancel(title=self._getTabStr('msg_box_delete_data'),
                                  message=self._getTabStr('msg_box_delete_data_msg'), parent=self):

            self._be_tracer.delete_all_data()

    ##########################
    """
    def get_MapView_cache(self):
        if hasattr(self._root_win, 'get_MapView_cache'):
            return self._root_win.get_MapView_cache()
        return {}

    def set_MapView_cache(self, cache: dict):
        if hasattr(self._root_win, 'set_MapView_cache'):
            self._root_win.set_MapView_cache(cache)
    """
    ##########################

    def get_mh(self):
        """ the MH list as the window, its station alarm fields and the enhanced path plot read it (FacadeMH) """
        return self._mh

    ##########################
    def _add_thread_gc(self, thread):
        if hasattr(self._root_win, 'add_thread_gc'):
            self._root_win.add_thread_gc(thread)

    def _on_close(self):
        if self._withdrawn:
            return
        self._withdrawn = True
        self.withdraw()
        self._clear_alarm_marks()

    def _clear_alarm_marks(self):
        """ bug 2.127.91 (R74): closing the MH window clears the DX alarm marks (the green rows here and in the side
            MH) again, as it did before the window was only hidden (2026-06: destroy_win had mh.reset_dx_alarm_his).
            Not when PoPT ends (the marks are kept in the config) and not in a remote window (mh.reset is
            local only). The alarm itself went off when the window was opened (ToplevelManager.open_MH_win) """
        root = self._root_win
        if getattr(root, '_quit', False):
            return
        from gui.guiMain.ui_access import remote
        if remote(root):
            return
        self._mh.reset_dx_alarm_his()

    def lift(self):
        self._withdrawn = False
        # PRIO 98 (R68): hidden for long - renewed at once; A15 (N165): without waiting, the last list shown meanwhile
        self._mh.invalidate(keep=True)
        self._refresh_mh()                  # PRIO 28: the MH table was the state of the first opening
        self._update_conn_his()
        self._update_dx_his(force_update=True)
        self._be_tracer.refresh()           # R46
        self.deiconify()
        super().lift()

    def destroy_win(self):
        self._on_close()
    """
    def destroy_win(self):
        if self._quit:
            return
        self._quit = True
        self._on_close()
        mh = self.get_mh()
        mh.reset_dx_alarm_his()
        self._mh_graph.destroy_plot()
        self._clear_map()

        self._map_widget.running = False
        self._map_widget.image_load_queue_tasks = []
        self._map_widget.image_load_queue_results = []
        for thread in self._map_widget.get_threads():
            self._add_thread_gc(thread)
        self._root_win.toplevel_manager.mh_window = None
        #self._root_win.add_win_gc(self)
        super().destroy()
    """
    """
    def destroy(self):
        self.destroy_win()
        pass
    """

    def all_dead(self):
        map_threads = self._map_widget.get_threads()
        return all(not thread.is_alive() for thread in map_threads)