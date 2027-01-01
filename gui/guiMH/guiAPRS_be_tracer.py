import tkinter as tk
from datetime import datetime
from tkinter import ttk

from cfg.logger_config import logger
from cfg.constant import CFG_TR_DX_ALARM_BG_CLR
from cfg.popt_config import POPT_CFG
from fnc.ax25_fnc import get_list_fm_viaStr
from fnc.str_fnc import get_strTab
from gui.aprs import aprs_ui
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI


class BeaconTracer(ttk.Frame):
    def __init__(self, root_frame, root_win):
        ttk.Frame.__init__(self, root_frame)
        self.pack(fill='both', expand=True)
        self._root_win     = root_win
        # Fern-GUI S2 order 5: the core only over the facade (gui/aprs/aprs_ui, ax25aprs/aprs_ui_port)
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        ais_cfg            = aprs_ui.cfg(self).get_CFG_aprs_ais()
        ##############################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ##############################################
        upper_frame = ttk.Frame(main_f)  # Setting
        # upper_frame2 = tk.Frame(self)  # Setting
        middle_frame = ttk.Frame(main_f)  # Tree
        lower_frame = ttk.Frame(main_f)  # Selected Info
        upper_frame.pack(side=tk.TOP, fill=tk.BOTH, pady=10)
        # upper_frame2.pack(side=tk.TOP, fill=tk.BOTH, pady=10)
        middle_frame.pack(side=tk.TOP, fill=tk.BOTH, pady=10, expand=True)
        lower_frame.pack(side=tk.TOP, fill=tk.BOTH, pady=10)

        ##########################
        # Upper Frame ( Settings )
        frame_1_label = ttk.Frame(upper_frame)
        frame_1_label.pack(side=tk.TOP)
        ttk.Label(frame_1_label, text='Beacon Setting').pack()

        frame_2 = ttk.Frame(upper_frame)
        frame_2.pack(side=tk.TOP, fill=tk.BOTH)
        frame_2_port = ttk.Frame(upper_frame)
        frame_2_port.pack(side=tk.LEFT, fill=tk.BOTH, padx=4)

        # Port
        self._be_port_var = tk.StringVar(self)
        options = aprs_ui.radio_port_ids(self)
        if ais_cfg.get('be_tracer_port', 0) in options:
            self._be_port_var.set(ais_cfg.get('be_tracer_port', 0))
        if not options:
            options = [0]
        ttk.Label(frame_2_port, text='Port ').pack(side=tk.LEFT, padx=5)
        options = [self._be_port_var.get()] + options
        ttk.OptionMenu(frame_2_port, self._be_port_var, *options, command=self._chk_port).pack(side=tk.LEFT, )

        # Station / Call
        frame_2_stat = ttk.Frame(upper_frame)
        frame_2_stat.pack(side=tk.LEFT, fill=tk.BOTH, padx=4)
        self._be_stat_var = tk.StringVar(self)
        # options = list(PORT_HANDLER.ge)
        options = self._port_calls(ais_cfg.get('be_tracer_port', 0))

        self._be_stat_var.set(ais_cfg.get('be_tracer_station', 'NOCALL'))
        ttk.Label(frame_2_stat, text='Station ').pack(side=tk.LEFT, )
        self._be_stat_opt = ttk.Combobox(frame_2_stat,
                                            width=10,
                                            textvariable=self._be_stat_var,
                                            values=options)
        self._be_stat_opt.pack(side=tk.LEFT, )

        # VIA
        frame_2_via = ttk.Frame(upper_frame)
        frame_2_via.pack(side=tk.LEFT, fill=tk.BOTH, padx=4)
        self._be_via_var = tk.StringVar(self)
        path = ' '.join(ais_cfg.get('be_tracer_via', []))
        self._be_via_var.set(path)
        ttk.Label(frame_2_via, text='via ').pack(side=tk.LEFT, )
        ttk.Entry(frame_2_via, textvariable=self._be_via_var, width=25).pack(side=tk.LEFT, )

        # WIDE
        frame_2_wide = ttk.Frame(upper_frame)
        frame_2_wide.pack(side=tk.LEFT, fill=tk.BOTH, padx=4)
        self._be_wide_var = tk.StringVar(self)

        self._be_wide_var.set(str(ais_cfg.get('be_tracer_wide', 1)))
        ttk.Label(frame_2_wide, text='via WIDE ').pack(side=tk.LEFT, )
        ttk.Spinbox(frame_2_wide,
                   from_=1,
                   to=7,
                   increment=1,
                   width=3,
                   textvariable=self._be_wide_var,
                   # command=self.change_settings
                   ).pack(side=tk.LEFT, )

        # Interval
        frame_2_interval = ttk.Frame(upper_frame)
        frame_2_interval.pack(side=tk.LEFT, fill=tk.BOTH, padx=4)
        self._be_interval_var = tk.StringVar(self)

        self._be_interval_var.set(str(ais_cfg.get('be_tracer_interval', 5)))
        ttk.Label(frame_2_interval, text='Interval ').pack(side=tk.LEFT, )
        ttk.Spinbox(frame_2_interval,
                   from_=1,
                   to=60,
                   increment=1,
                   width=3,
                   textvariable=self._be_interval_var,
                   # command=self.change_settings
                   ).pack(side=tk.LEFT, )

        # activ Checkbox
        frame_2_active = ttk.Frame(upper_frame)
        frame_2_active.pack(side=tk.LEFT, fill=tk.BOTH, padx=4)
        self._be_active_var = tk.BooleanVar(self)
        self._be_active_var.set(ais_cfg.get('be_tracer_active', False))
        ttk.Label(frame_2_active, text='Activate ').pack(side=tk.LEFT, )
        ttk.Checkbutton(frame_2_active,
                       variable=self._be_active_var,
                       command=self._chk_active
                       ).pack(side=tk.LEFT, )

        # Save / Send: own row under the settings (fit: wider buttons in clam/alt, GUI-2>USERDB-7)
        btn_row = ttk.Frame(main_f)
        btn_row.pack(side=tk.TOP, fill=tk.X, after=upper_frame)
        # Save Button

        ttk.Button(
            btn_row,
            text='SAVE',
            command=self._save_btn
        ).pack(side=tk.LEFT, fill=tk.BOTH, padx=6)

        # Send Button

        ttk.Button(
            btn_row,
            text='SEND',
            command=self._send_btn
        ).pack(side=tk.LEFT, fill=tk.BOTH, padx=6)
        # ALARM
        frame_11_label = ttk.Frame(lower_frame)
        frame_11_label.pack(side=tk.TOP)
        ttk.Label(frame_11_label, text='Alarm Setting').pack()
        ###
        # activ Checkbox
        frame_21_active = ttk.Frame(lower_frame)
        frame_21_active.pack(side=tk.LEFT, fill=tk.BOTH, padx=30)
        self._alarm_active_var = tk.BooleanVar(self)
        self._alarm_active_var.set(ais_cfg.get('be_tracer_alarm_active', False))
        ttk.Label(frame_21_active, text='Activate ').pack(side=tk.LEFT, )
        ttk.Checkbutton(frame_21_active,
                       variable=self._alarm_active_var,
                       command=self._chk_alarm_active
                       ).pack(side=tk.LEFT, )

        # Alarm Distance
        frame_21_distance = ttk.Frame(lower_frame)
        frame_21_distance.pack(side=tk.LEFT, fill=tk.BOTH, padx=30)
        self._alarm_distance_var = tk.StringVar(self)

        self._alarm_distance_var.set(str(ais_cfg.get('be_tracer_alarm_range', 50)))
        ttk.Label(frame_21_distance, text='Distance ').pack(side=tk.LEFT, )
        ttk.Spinbox(frame_21_distance,
                   from_=1,
                   to=20000,
                   increment=1,
                   width=6,
                   textvariable=self._alarm_distance_var,
                   command=self._set_alarm_distance
                   ).pack(side=tk.LEFT, )

        ##########################
        # Middle Frame ( Treeview )
        tree_Frame = ttk.Frame(middle_frame)
        tree_Frame.pack(fill=tk.BOTH, expand=True)
        tree_Frame.grid_rowconfigure(0, weight=1)
        tree_Frame.grid_columnconfigure(0, weight=1)
        self._tree_data = []
        columns = (
            'rx_time',
            'call',
            'port',
            'path',
            'rtt',
            'locator',
            'distance',
        )
        self._tree = ttk.Treeview(tree_Frame, columns=columns, show='headings')
        self._tree.grid(row=0, column=0, sticky='nsew')
        # add a scrollbar
        scrollbar = ttk.Scrollbar(tree_Frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self._tree.heading('rx_time', text='RX-TIME', )
        self._tree.heading('call', text='CALL', )
        self._tree.heading('port', text='Port', )
        self._tree.heading('path', text='Path', )
        self._tree.heading('rtt', text='RTT', )
        self._tree.heading('locator', text='LOC', )
        self._tree.heading('distance', text='Distance', )
        self._tree.column("rx_time", anchor=tk.CENTER, stretch=tk.YES, width=100)
        self._tree.column("call", anchor=tk.CENTER, stretch=tk.YES, width=90)
        self._tree.column("port", anchor=tk.CENTER, stretch=tk.YES, width=60)
        self._tree.column("path", anchor=tk.CENTER, stretch=tk.YES, width=180)
        self._tree.column("rtt", anchor=tk.CENTER, stretch=tk.YES, width=60)
        self._tree.column("locator", anchor=tk.CENTER, stretch=tk.YES, width=80)
        self._tree.column("distance", anchor=tk.CENTER, stretch=tk.YES, width=80)
        ##########################
        # Lower Frame ( Infos )

        ##########################
        # self._chk_port()
        self._update_tree_data()

    def _update_tree_data(self):
        self._format_tree_data()
        self._update_tree()

    def refresh(self) -> bool:
        """ R46: new traces while the MH window is open (it lives the whole session, the tab showed the state of
            the first opening); the table is rebuilt only when its rows changed (selection and scrolling stay) """
        old = self._tree_data
        self._format_tree_data()
        if self._tree_data == old:
            return False
        self._update_tree()
        return True

    def _update_tree(self):
        for i in self._tree.get_children():
            self._tree.delete(i)
        self._tree.tag_configure("tr_alarm", background=CFG_TR_DX_ALARM_BG_CLR, foreground='black')
        for ret_ent in self._tree_data:
            if ret_ent[1]:
                self._tree.insert('', tk.END, values=ret_ent[0], tags=('tr_alarm',))
            else:
                self._tree.insert('', tk.END, values=ret_ent[0], )

    def _format_tree_data(self):
        """ query aprs.tracer_rows (last traced first; an alarm is shown once) """
        self._tree_data = []
        for row in aprs_ui.kept(self, 'aprs.tracer_rows', None, self._rows_came) or []:   # R68: no waiting
            rx_time = row.get('rx_time') or ''
            if rx_time:
                rx_time = date_fmt.strftime('%d.%m.%y %H:%M:%S', datetime.fromtimestamp(rx_time))
            self._tree_data.append(((
                rx_time,
                row.get('call', ''),
                row.get('port_id', -1),
                ', '.join(row.get('path', [])),
                f"{row.get('rtt', 0):.2f}",
                row.get('locator', ''),
                row.get('distance', 0),
            ), bool(row.get('alarm', False))))

    def _rows_came(self):
        """ R68: new tracer rows from the core (asked without waiting) """
        try:
            if self.winfo_exists():
                self.refresh()
        except tk.TclError:
            pass                        # the window closed meanwhile

    def _port_calls(self, port_id, on_new=True, choose=False) -> list:
        """ the own station calls on a port (query port_calls; R68: the last answer, no waiting) """
        try:
            port_id = int(port_id)
        except (TypeError, ValueError):
            return []
        redraw = None
        if on_new:                  # one callback per port and kind (review N3: a new lambda each read piles up)
            redraw = self.__dict__.setdefault('_redraw_of_port', {}).setdefault(
                (port_id, choose), lambda: self._new_port_calls(port_id, choose))
        return list(aprs_ui.kept(self, 'port_calls', None, redraw, port_id=port_id) or [])

    def _new_port_calls(self, port_id, choose=False):
        """ R68: the calls of the port came (asked without waiting): the station list follows; after a port
        change (choose) its first call is taken and saved, as when the answer came at once """
        opt = getattr(self, '_be_stat_opt', None)
        try:
            if opt is None or not opt.winfo_exists():
                return
            vals = self._port_calls(port_id, on_new=False)
            opt.configure(values=vals)
            if choose and vals and str(self._be_port_var.get()) == str(port_id):
                self._be_stat_var.set(vals[0])
                self._save_vars()
        except tk.TclError:
            pass                        # the window closed meanwhile

    def _save_btn(self):
        self._save_vars()
        #self._save_to_cfg()

    def _save_vars(self, then=None):
        """ the tracer settings over cfg.set; then() only when the core took them (a stale copy is refused:
        nothing is sent or switched with the old settings) """
        ais_cfg = dict(aprs_ui.cfg(self).get_CFG_aprs_ais())        # the mirror's copy is shared: never in place
        ais_cfg['be_tracer_port']           = int(self._be_port_var.get())
        ais_cfg['be_tracer_station']        = self._be_stat_var.get()
        ais_cfg['be_tracer_wide']           = int(self._be_wide_var.get())     # GCV-8: a number, as stored
        path = get_list_fm_viaStr(self._be_via_var.get())
        ais_cfg['be_tracer_via']            = list(path)
        ais_cfg['be_tracer_interval']       = int(self._be_interval_var.get())
        ais_cfg['be_tracer_active']         = self._be_active_var.get()
        ais_cfg['be_tracer_alarm_active']   = bool(self._alarm_active_var.get())
        ais_cfg['be_tracer_alarm_range']    = int(self._alarm_distance_var.get())

        if then is None:
            aprs_ui.cfg_set(self, 'aprs_ais', ais_cfg)
            return

        def done(ok, error=''):
            if ok:
                then()
            else:
                logger.warning(f"APRS tracer: settings not taken ({error}), nothing sent - please try again")
        aprs_ui.cfg_set_then(self, 'aprs_ais', ais_cfg, done)

    def _send_btn(self):
        self._save_vars(then=lambda: aprs_ui.call(self, 'aprs.tracer_send'))

    def _chk_alarm_active(self, event=None):
        self._save_vars()

    def _set_alarm_distance(self, event=None):
        self._save_vars()

    def _chk_port(self, event=None):
        try:
            port_id = int(self._be_port_var.get())
        except ValueError:
            pass
        else:
            vals = self._port_calls(port_id, choose=True)
            if vals:
                self._be_stat_var.set(vals[0])
            self._be_stat_opt.configure(values=vals)
            self._save_vars()

    def _chk_active(self, event=None):
        on = bool(self._be_active_var.get())
        self._save_vars(then=lambda: aprs_ui.call(self, 'aprs.tracer_active', on=on))
        # self._root_win.set_tracer_icon()

    def delete_all_data(self):
        aprs_ui.call(self, 'aprs.tracer_traces_delete')
        self._tree_data = []                # the command runs in the next core round: the table is empty now
        self._update_tree()

    def get_tracer_tree(self):
        return self._tree
