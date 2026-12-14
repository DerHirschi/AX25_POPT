import datetime
import tkinter as tk
from collections import deque
from tkinter import ttk

from ax25.ax25_util.ax25monitor import monitor_frame_inp
from cfg.constant import FONT, PARAM_MAX_MON_LEN, PARAM_MAX_MON_TREE_ITEMS, ENCODINGS
from gui.prp.guiPRP_control import PRP_ControlFrame
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab, tk_filter_bad_chars


class PRP_Tab(ttk.Frame):
    def __init__(self, root, tabclt: ttk.Notebook, mon_data: list, uid: str):
        super().__init__(tabclt)
        self._gui_root_cl     = root
        self._uid         = uid
        self._getTabStr   = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._rx_tx_icons = root.guiIcon.get_rx_tx_icons()
        ###############################################
        # Vars
        self._mon_color_bg_rx = 'black'
        self._mon_color_fg_rx = '#1ed760'
        self._mon_color_bg_tx = 'black'
        self._mon_color_fg_tx = '#d9ded7'
        self._text_size    = POPT_CFG.get_guiCFG_text_size()
        ###############################################
        # GUI Vars
        # == Tree Mon Filter
        self._mon_tree_port_filter_var    = tk.StringVar(self, value='')
        self._mon_tree_fm_call_filter_var = tk.StringVar(self, value='')
        self._mon_tree_to_call_filter_var = tk.StringVar(self, value='')

        # == Text Mon Opt
        # self._mon_dec_dist_var      = tk.BooleanVar(self, value=True)
        self._mon_dec_aprs_var      = tk.BooleanVar(self, value=True)
        self._mon_dec_nr_var        = tk.BooleanVar(self, value=True)
        self._mon_dec_hex_var       = tk.BooleanVar(self, value=False)
        self._setting_mon_encoding  = tk.StringVar( self, value='Auto')
        self._mon_scroll_var        = tk.BooleanVar(self, value=True)

        # ==== Remote States
        # == Remote Mon Filter
        self._incl_filter_var       = tk.StringVar(self, value='')
        self._excl_filter_var       = tk.StringVar(self, value='')
        self._port_filter_var       = tk.StringVar(self, value='0')

        # == PRP Options
        self._prp_batch_mode_var    = tk.StringVar(self,  value='auto')
        self._prp_batch_timer_var   = tk.StringVar(self,  value='40')

        ###############################################
        # Vertikal PW
        paned_window1 = ttk.PanedWindow(self, orient='horizontal')
        paned_window1.pack(fill='both', expand=True)

        left_frame  = ttk.Frame(paned_window1)
        right_frame = ttk.Frame(paned_window1)

        left_frame.pack( fill='both', expand=False)
        right_frame.pack(fill='both', expand=False)
        paned_window1.add(left_frame,  weight=2)
        paned_window1.add(right_frame, weight=1)
        ###############################################
        # Horizontal PW left
        paned_window_mon = ttk.PanedWindow(left_frame, orient='vertical')
        paned_window_mon.pack(fill='both', expand=True)

        upper_frame = ttk.Frame(paned_window_mon)
        lower_frame = ttk.Frame(paned_window_mon)

        upper_frame.pack(fill='both', expand=False)
        lower_frame.pack(fill='both', expand=False)
        paned_window_mon.add(upper_frame, weight=2)
        paned_window_mon.add(lower_frame, weight=1)
        ###############################################
        # Text Monitor  -   upper_frame
        self._init_txt_mon_frame(upper_frame)
        ###############################################
        # Monitor Tab   -   lower_frame
        self._init_mon_tree(lower_frame)
        ###############################################
        # CTRL Stuff -   right_frame
        self._prp_control = PRP_ControlFrame(
            right_frame,
            main_gui=self._gui_root_cl._gui_root,
            get_conn=lambda: self._gui_root_cl.get_conn_by_uid(self._uid),
            frame_title='Remote Monitor',
            state_provider=self._get_monitor_state_updates,
            on_remote_states=self._sync_monitor_vars_fm_remote,
        )
        self._prp_control.pack(fill='x', expand=False, anchor='n')
        self._init_monitor_options_frame(right_frame)
        ###############################################
        # Init Data
        for pack in mon_data:
            self._update_mon_txt(pack)
            self._update_mon_tab(pack, is_init=True)
        # Scroll up
        try:
            self._mon_tree.yview_scroll(1, "units")
        except tk.TclError:
            pass
        except Exception as e:
            null = e
            # logger.warning(e)
            pass

    #######################################
    # CTL Frames - rechte Seite
    def _get_monitor_state_updates(self):
        try:
            port_filter = int(self._port_filter_var.get())
        except ValueError:
            port_filter = 0
        batch_mode_var = self._prp_batch_mode_var.get()
        if batch_mode_var not in ['auto', 'on', 'off']:
            batch_mode_var = 'auto'
        try:
            batch_timer_var = int(self._prp_batch_timer_var.get())
        except ValueError:
            batch_timer_var = 40
        incl_filter = [str(x).upper() for x in self._incl_filter_var.get().split(' ') if x]
        excl_filter = [str(x).upper() for x in self._excl_filter_var.get().split(' ') if x]
        return dict(
            rem_mon_port=port_filter,
            rem_mon_incl=incl_filter,
            rem_mon_excl=excl_filter,
            batch_mode=batch_mode_var,
            batch_wait=batch_timer_var,
        )

    def _sync_monitor_vars_fm_remote(self, remote_states):
        if not isinstance(remote_states, dict):
            return
        self._port_filter_var.set(str(remote_states.get('rem_mon_port', 0)))
        self._incl_filter_var.set(' '.join(remote_states.get('rem_mon_incl', [])))
        self._excl_filter_var.set(' '.join(remote_states.get('rem_mon_excl', [])))
        self._prp_batch_mode_var.set(remote_states.get('batch_mode', 'auto'))
        self._prp_batch_timer_var.set(str(remote_states.get('batch_wait', 40)))


    def _init_monitor_options_frame(self, frame: ttk.Frame):
        rem_mon_f = ttk.Frame(frame)
        rem_mon_f.pack(padx=10, pady=(0, 10), anchor='w')

        filter_f = ttk.LabelFrame(rem_mon_f, text='Filter')
        filter_f.pack(padx=5, pady=5)
        port_f = ttk.Frame(filter_f)
        incl_f = ttk.Frame(filter_f)
        excl_f = ttk.Frame(filter_f)
        port_f.pack(padx=5, pady=5, anchor='w')
        incl_f.pack(padx=5, pady=5, anchor='w')
        excl_f.pack(padx=5, pady=5, anchor='w')

        ttk.Label(port_f, text='Port:').pack(side='left')
        port_val = [str(x) for x in range(20)]
        ttk.Combobox(port_f,
                     values=port_val,
                     width=4,
                     textvariable=self._port_filter_var).pack(side='left', padx=5)
        ttk.Label(incl_f, text='Include:').pack(side='left')
        ttk.Entry(incl_f,
                  width=30,
                  textvariable=self._incl_filter_var).pack(side='left')
        ttk.Label(excl_f, text='Exclude:').pack(side='left')
        ttk.Entry(excl_f,
                  width=30,
                  textvariable=self._excl_filter_var).pack(side='left')

        opt_f = ttk.LabelFrame(rem_mon_f, text='Batch')
        opt_f.pack(padx=5, pady=5)
        batch_mode_f = ttk.Frame(opt_f)
        batch_timer_f = ttk.Frame(opt_f)
        batch_mode_f.pack(side='top', padx=10, pady=3, anchor='w', fill='x')
        batch_timer_f.pack(side='top', padx=10, pady=3, anchor='w', fill='x')
        ttk.Label(batch_mode_f, text='Batch Mode:').pack(side='left')
        ttk.Combobox(batch_mode_f,
                     textvariable=self._prp_batch_mode_var,
                     values=['auto', 'on', 'off']).pack(side='left', padx=5)
        ttk.Label(batch_timer_f, text='Batch Timer:').pack(side='left')
        ttk.Spinbox(batch_timer_f,
                    textvariable=self._prp_batch_timer_var,
                    from_=30,
                    to=120,
                    increment=10).pack(side='left', padx=5)

    def _init_txt_mon_ctl_frame(self, frame: ttk.Frame):
        ############################
        # Monitor opt mon_ctf_f
        mon_ctf_f     = ttk.LabelFrame(frame, text="Monitor")
        mon_ctf_f.pack(    padx=10, pady=10, anchor='w')
        ttk.Checkbutton(mon_ctf_f, text='Auto Scroll',   variable=self._mon_scroll_var).pack(anchor='w', padx=5, pady=5)
        ttk.Checkbutton(mon_ctf_f, text='APRS',   variable=self._mon_dec_aprs_var).pack(anchor='w', padx=5, pady=5)
        ttk.Checkbutton(mon_ctf_f, text='NetROM', variable=self._mon_dec_nr_var).pack(anchor='w', padx=5, pady=5)
        ttk.Checkbutton(mon_ctf_f, text='HEX',    variable=self._mon_dec_hex_var).pack(anchor='w', padx=5, pady=5)
        #
        dec_f = ttk.Frame(mon_ctf_f)
        dec_f.pack(padx=5, pady=5)
        ttk.Label(dec_f, text='Decoding:').pack(side='left', padx=5)
        dec_val = ['Auto'] + list(ENCODINGS)
        ttk.Combobox(dec_f,
                     width=9,
                     textvariable=self._setting_mon_encoding,
                     values=dec_val).pack(side='left')

    #######################################
    # Mon Tree
    def _init_mon_tree(self, frame: ttk.Frame):
        columns = (
            'time',
            'port',
            'from',
            'to',
            'via',
            'typ',
            'pid',
            'nr_ns',
            'cmd_poll',
            'size',
            'data',
        )
        mon_tree_pw = ttk.Panedwindow(frame, orient='horizontal')
        mon_tree_pw.pack(fill='both', expand=True)
        #
        mon_f_main = ttk.Frame(mon_tree_pw)
        mon_f_1 = ttk.Frame(mon_f_main)
        mon_f_2 = ttk.Frame(mon_f_main)
        mon_f_1.pack(fill='both', expand=True)
        mon_f_2.pack(fill='x', expand=False)
        #
        mon_filter_f = ttk.Frame(mon_tree_pw)
        mon_filter_f.pack(fill='x', expand=False)
        #
        mon_tree_pw.add(mon_f_main, weight=0)
        mon_tree_pw.add(mon_filter_f, weight=1)

        ###################################################
        self._mon_tree = ttk.Treeview(mon_f_1, columns=columns, show='tree headings', height=2)
        self._mon_tree.pack(side='left', fill='both', expand=True)

        self._mon_tree.heading('#0', text="RX/TX")
        self._mon_tree.heading('time', text=self._getTabStr('time'))
        self._mon_tree.heading('port', text='Port')
        self._mon_tree.heading('from', text=self._getTabStr('from'))
        self._mon_tree.heading('to', text=self._getTabStr('to'))
        self._mon_tree.heading('via', text='Via')
        self._mon_tree.heading('typ', text='CTL')
        self._mon_tree.heading('pid', text='PID')
        self._mon_tree.heading('nr_ns', text='NS/NR')
        self._mon_tree.heading('cmd_poll', text='CMD/POLL')
        self._mon_tree.heading('size', text='Bytes')
        self._mon_tree.heading('data', text='Data')

        self._mon_tree.column("#0", anchor='w', stretch=False, width=50)
        self._mon_tree.column("time", anchor='w', stretch=False, width=70)
        self._mon_tree.column("port", anchor='center', stretch=False, width=30)
        self._mon_tree.column("from", anchor='w', stretch=False, width=85)
        self._mon_tree.column("to", anchor='w', stretch=False, width=85)
        self._mon_tree.column("via", anchor='w', stretch=False, width=120)
        self._mon_tree.column("typ", anchor='center', stretch=False, width=50)
        self._mon_tree.column("pid", anchor='center', stretch=False, width=100)
        self._mon_tree.column("nr_ns", anchor='center', stretch=False, width=45)
        self._mon_tree.column("cmd_poll", anchor='center', stretch=False, width=50)
        self._mon_tree.column("size", anchor='center', stretch=False, width=45)
        self._mon_tree.column("data", anchor='w', stretch=False, width=700)

        # for el in list(range(100)):
        #    mon_tree.insert('', 'end', values=(el,))
        # Vertikale Scrollbar
        scrollbar_y = ttk.Scrollbar(mon_f_1, orient='vertical', command=self._mon_tree.yview)
        self._mon_tree.configure(yscrollcommand=scrollbar_y.set)
        scrollbar_y.pack(side='left', fill='y')

        # Horizontale Scrollbar
        scrollbar_x = ttk.Scrollbar(mon_f_2, orient='horizontal', command=self._mon_tree.xview)
        self._mon_tree.configure(xscrollcommand=scrollbar_x.set)
        scrollbar_x.pack(fill='x')
        ###################################################
        ttk.Label(mon_filter_f, text="Filter").pack()
        port_f = ttk.Frame(mon_filter_f)
        fm_call_f = ttk.Frame(mon_filter_f)
        to_call_f = ttk.Frame(mon_filter_f)
        btn_pack_f = ttk.Frame(mon_filter_f)
        port_f.pack(fill='x', expand=False, pady=5)
        fm_call_f.pack(fill='x', expand=False, pady=5)
        to_call_f.pack(fill='x', expand=False, pady=5)
        btn_pack_f.pack(fill='x', expand=False, pady=5)
        # Port
        ttk.Label(port_f, text='Port').pack(side='left', anchor='w', padx=5)
        opt = ['', ''] + [str(x) for x in list(POPT_CFG.get_port_CFGs().keys())]
        ttk.OptionMenu(port_f,
                       self._mon_tree_port_filter_var,
                       *opt,
                       command=lambda e: self._monitor_tree_on_filter_chg()).pack(side='left', anchor='w')
        # FM Call
        ttk.Label(fm_call_f, text='From Call').pack(side='left', anchor='w', padx=5)
        ttk.Entry(fm_call_f,
                  textvariable=self._mon_tree_fm_call_filter_var,
                  width=30).pack(side='left', anchor='w', expand=True)
        # TO Call
        ttk.Label(to_call_f, text='To Call      ').pack(side='left', anchor='w', padx=5)
        ttk.Entry(to_call_f,
                  textvariable=self._mon_tree_to_call_filter_var,
                  width=30).pack(side='left', anchor='w', expand=True)
        # BTN
        ttk.Button(btn_pack_f,
                   text='Update',
                   command=lambda: self._monitor_tree_on_filter_chg()
                   ).pack(side='left', anchor='w', padx=10)
        ttk.Button(btn_pack_f,
                   text='Reset',
                   command=lambda: self._monitor_tree_on_filter_reset()
                   ).pack(side='right', anchor='e', padx=10)

    def _monitor_tree_on_filter_chg(self):
        # TODO
        pass

    def _monitor_tree_on_filter_reset(self):
        # TODO
        pass

    #######################################
    # Text Mon
    def _init_txt_mon_frame(self, frame: ttk.Frame):
        # == PW
        pw_win = ttk.PanedWindow(frame, orient='horizontal')
        pw_win.pack(fill='both', expand=True)

        # == PW-Frame
        mon_frame = ttk.Frame(pw_win)
        opt_frame = ttk.Frame(pw_win)
        mon_frame.pack(fill='both', expand=True)
        opt_frame.pack(             expand=False)
        pw_win.add(mon_frame, weight=0)
        pw_win.add(opt_frame, weight=1)

        # == Monitor Optionen
        self._init_txt_mon_ctl_frame(opt_frame)

        # == Text Monitor
        self._mon_txt = tk.Text(mon_frame,
                                background=self._mon_color_bg_rx,
                                foreground=self._mon_color_fg_rx,
                                font=(FONT, self._text_size),
                                height=30,
                                width=100,
                                bd=0,
                                borderwidth=0,
                                relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                                highlightthickness=0,
                                )
        mon_scrollbar = ttk.Scrollbar(
            mon_frame,
            orient='vertical',
            command=self._mon_txt.yview
        )
        self._mon_txt.pack(side='left', fill='both', expand=True)
        # == Scrollbar
        mon_scrollbar.pack(side='left', fill='y', expand=False)
        self._mon_txt.config(yscrollcommand=mon_scrollbar.set)

        # == Tags
        self._mon_txt.tag_config('TX',
                                 foreground=self._mon_color_fg_tx,
                                 background=self._mon_color_bg_tx,
                                 selectbackground=self._mon_color_fg_tx,
                                 selectforeground=self._mon_color_bg_tx,
                                 )
        self._mon_txt.tag_config('RX',
                                 foreground=self._mon_color_fg_rx,
                                 background=self._mon_color_bg_rx,
                                 selectbackground=self._mon_color_fg_rx,
                                 selectforeground=self._mon_color_bg_rx,
                                 )

    def _clear_monitor_data(self):
        self._mon_txt.configure(state='normal')
        self._mon_txt.delete('1.0', tk.END)
        self._mon_txt.configure(state='disabled')

    #######################################
    # Update Remote Monitor
    # == Text Monitor
    def _update_mon_txt(self, rem_mon_pack: dict):
        end_idx = self._mon_txt.index('end-1c')  # Cache Index
        # Get Data fm packet
        tx      = rem_mon_pack.get('tx', False)
        port_id = rem_mon_pack.get('port', 0)
        mon_conf = {
            "distance":  False,
            "port_name": f'P:{port_id}',
            "aprs_dec":  bool(self._mon_dec_aprs_var.get()),
            "nr_dec":    bool(self._mon_dec_nr_var.get()),
            "hex_out":   bool(self._mon_dec_hex_var.get()),
            "decoding":  str(self._setting_mon_encoding.get()),
        }
        # Get fancy Monitor Output
        mon_str  = monitor_frame_inp(rem_mon_pack, mon_conf)
        mon_text = tk_filter_bad_chars(mon_str)
        # Insert
        self._mon_txt.configure(state="normal")
        self._mon_txt.insert(tk.END, mon_text)
        # Add Tag
        tag = 'TX' if tx else 'RX'
        self._mon_txt.tag_add(tag, end_idx, self._mon_txt.index('end-1c'))
        # Cleanup
        cut_len = int(self._mon_txt.index('end-1c').split('.')[0]) - PARAM_MAX_MON_LEN + 1
        if cut_len > 0:
            self._mon_txt.delete('1.0', f"{cut_len}.0")
        # Autoscroll
        tr = float(self._mon_txt.index(tk.END)) - float(self._mon_txt.index(tk.INSERT)) < 15
        if tr or self._mon_scroll_var.get():
            self._mon_txt.see("end")
        self._mon_txt.configure(state="disabled", exportselection=True)

    # == Tab Monitor
    def _update_mon_tab(self, ax25pack_conf: dict, is_init=False):
        is_scrolled_to_top = self._mon_tree.yview()[0] == 0.0
        #user_db = self._port_handler.get_userDB()
        #mh = self._get_mh()

        port_filter = self._mon_tree_port_filter_var.get()
        fm_call_filter = self._mon_tree_fm_call_filter_var.get().split(' ')
        to_call_filter = self._mon_tree_to_call_filter_var.get().split(' ')

        fm_call_filter = [str(x.upper()).replace(' ', '') for x in list(fm_call_filter)]
        to_call_filter = [str(x.upper()).replace(' ', '') for x in list(to_call_filter)]

        via = [f"{call}{'*' if c_bit else ''}" for call, c_bit in ax25pack_conf.get('via_calls_str_c_bit', [])]
        ns_nr = f"{'' if ax25pack_conf.get('ctl_nr', -1) == -1 else ax25pack_conf.get('ctl_nr', -1)}"
        ns_nr += f"/{'' if ax25pack_conf.get('ctl_ns', -1) == -1 else ax25pack_conf.get('ctl_ns', -1)}"
        cmd_pl = f"{'+' if ax25pack_conf.get('ctl_cmd', False) else '-'}"
        cmd_pl += f"/{'+' if ax25pack_conf.get('ctl_pf', False) else '-'}"
        pay_size = len(ax25pack_conf.get('payload', b''))
        payload = ax25pack_conf.get('payload', b'').decode('UTF-8', 'ignore')
        payload = tk_filter_bad_chars(payload)
        payload = payload.replace('\n', ' ')
        #from_dist = user_db.get_distance(ax25pack_conf.get('from_call_str', -1))
        #to_dist = user_db.get_distance(ax25pack_conf.get('to_call_str', -1))
        from_call = ax25pack_conf.get('from_call_str', '')
        to_call = ax25pack_conf.get('to_call_str', '')
        port = ax25pack_conf.get('port', -1)
        ctl = ax25pack_conf.get('ctl_flag', '')
        pid = ax25pack_conf.get('pid_flag', '')

        while '' in fm_call_filter:
            fm_call_filter.remove('')
        while '' in to_call_filter:
            to_call_filter.remove('')
        # ctl_pack_filter  = self._mon_tree_ctl_packet_filter_var.get()
        # pid_pack_filter  = self._mon_tree_pid_packet_filter_var.get()

        if (
                (port_filter and port_filter != str(port)) or
                (fm_call_filter and from_call not in fm_call_filter) or
                (to_call_filter and to_call not in to_call_filter)

        ): return
        #raw_from_call = str(from_call)
        #raw_to_call = str(to_call)


        tree_data = (
            ax25pack_conf.get('rx_time', datetime.datetime.now()).strftime('%H:%M:%S'),
            port,
            from_call,
            to_call,
            '>'.join(via),
            ctl,
            pid,
            ns_nr,
            cmd_pl,
            pay_size,
            payload,
        )
        index = 0

        is_tx = ax25pack_conf.get('tx', True)
        icon_k = {
            True:  'tx',
            False: 'rx',
        }.get(is_tx, True)


        # Get Icon
        image = self._rx_tx_icons.get(icon_k)
        tree_data_f = [tk_filter_bad_chars(el) if type(el) == str else el for el in tree_data]
        try:
            self._mon_tree.image_ref = image
            self._mon_tree.insert('', index, values=tree_data_f, image=image)

        except tk.TclError as ex:
            logger.warning("TCL Error in guiMain _monitor_tree_update")
            logger.warning(ex)
            return

        # Begrenze die Anzahl der Einträge

        tree_items = self._mon_tree.get_children()
        if len(tree_items) > PARAM_MAX_MON_TREE_ITEMS:
            # Entferne die ältesten Einträge (am Ende der Liste)
            for item in tree_items[PARAM_MAX_MON_TREE_ITEMS:]:
                self._mon_tree.delete(item)

        if not is_scrolled_to_top and not is_init:
            try:
                self._mon_tree.yview_scroll(1, "units")
            except tk.TclError:
                pass
            except Exception as e:
                null = e
                # logger.warning(e)
                pass
    ########################################
    # PRP I/O
    def update_rem_mon(self, rem_mon_pack: dict):
        self._update_mon_txt(rem_mon_pack)
        self._update_mon_tab(rem_mon_pack)

    def rx_response(self, response: str):
        self._prp_control.rx_response(response)

    ########################################
    # Status Frame Tasker
    def tab_tasker(self):
        return self._prp_control.tasker()


class PRP_remoteGUI(tk.Toplevel):
    def __init__(self, root_cl):
        super().__init__(master=root_cl.main_win)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._gui_root      = root_cl
        self.style      = self._gui_root.style
        self.guiIcon    = self._gui_root.guiIcon
        # ========================================
        self.title('PRP-Remote')
        self.geometry(f"1200x600+{self._gui_root.main_win.winfo_x()}+{self._gui_root.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self._destroy_win)
        self.resizable(True, True)
        # self.attributes("-topmost", True)
        try:
            self.iconbitmap("favicon.ico")
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file='popt.png'))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        ##################################################################
        self._rem_mon_data: dict = self._gui_root.get_remote_monitor_pack_buffer()
        self._tab_list           = {}
        ##################################################################
        main_f = ttk.Frame(self)
        main_f.pack(expand=True, fill='both')
        ##################################################################
        frame_1 = ttk.Frame(main_f)
        frame_1.pack(expand=True, fill='both', padx=5, pady=5)
        ##################################################################
        self._tabctl = ttk.Notebook(frame_1)
        self._tabctl.pack(expand=True, fill='both')

        for uid, mon_data in self._rem_mon_data.items():
            label_txt = uid
            tab = PRP_Tab(self, self._tabctl, mon_data, uid)
            self._tabctl.add(tab, text=label_txt)
            self._tab_list[uid] = tab

        ################################
        self._gui_root.toplevel_manager.prp_remote_win = self

    ####################################################
    def tasker(self):
        """ fm guiMain 0.25 Sec"""
        for uid, tab in self._tab_list.items():
            tab.tab_tasker()
        return True

    ####################################################
    def prp_connection_init(self, remote_uid: str):
        if remote_uid in self._rem_mon_data:
            self.gui_prp_response_handler('', remote_uid)
            return
        self._rem_mon_data[remote_uid] = deque([] * 10000, maxlen=10000)
        label_txt = remote_uid
        tab = PRP_Tab(self, self._tabctl, self._rem_mon_data[remote_uid], remote_uid)
        self._tabctl.add(tab, text=label_txt)
        self._tab_list[remote_uid] = tab

    def rem_mon_update(self, rem_mon_ax25conf: dict, remote_uid: str):
        if remote_uid not in self._rem_mon_data:
            self._rem_mon_data[remote_uid] = deque([] * 10000, maxlen=10000)
        self._rem_mon_data[remote_uid].append(rem_mon_ax25conf)

        if remote_uid not in self._tab_list:
            label_txt = remote_uid
            tab = PRP_Tab(self, self._tabctl, self._rem_mon_data[remote_uid], remote_uid)
            self._tabctl.add(tab, text=label_txt)
            self._tab_list[remote_uid] = tab
        else:
            #try:
            self._tab_list[remote_uid].update_rem_mon(rem_mon_ax25conf)
            #except Exception as ex:
            #    logger.error("Remote Mon > rem_mon_update")
            #    logger.error(ex)

    def gui_prp_response_handler(self, response: str, remote_uid: str):
        try:
            self._tab_list[remote_uid].rx_response(response)
        except Exception as ex:
            logger.warning("guiRemoteMon")
            logger.warning(ex)

    ####################################################
    def get_rx_tx_icons(self):
        return self.guiIcon.get_rx_tx_icons()

    def get_conn_by_uid(self, uid: str):
        ph = self._gui_root.get_PH_mainGUI()
        if (hasattr(ph, 'connection_manager') and
            hasattr(ph.connection_manager, 'get_connections_by_uid')):
            return ph.connection_manager.get_connections_by_uid(uid)
        return None
    ####################################################
    #
    def _destroy_win(self):
        self.destroy()
        self._gui_root.toplevel_manager.prp_remote_win = None

    def close(self):
        self._destroy_win()