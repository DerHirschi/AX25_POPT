import tkinter as tk
from tkinter import ttk, Menu, messagebox

from UserDB.UserDBmain import USER_DB
from cfg.popt_config import POPT_CFG
from gui.settings.port_settings.radio_ports import radio_port_ids
from fnc.ax25_fnc import get_list_fm_viaStr
from fnc.socket_fnc import get_ip_by_hostname, check_ip_add_format
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import PoPTToplevel
try:
    from ax25.ax25_l2.ax25_path import duplicate_digi      # R41 3a (DEV-AX25)
except ImportError:         # before R41: the same rule here (same call and SSID, SSID 0 = none, case and '*' ignored)
    def duplicate_digi(via_calls) -> str:
        seen = set()
        for via in via_calls or ():
            call = str(getattr(via, 'call_str', via) or '').strip().upper().rstrip('*')
            call = call[:-2] if call.endswith('-0') else call
            if call and call in seen:
                return call
            seen.add(call)
        return ''

CONN_HISTORY_MAX = 100      # cleanup 13g (user decision 2026-12-18): oldest entries drop out


def trim_conn_history(hist: dict, limit: int = CONN_HISTORY_MAX) -> dict:
    """ Keep the newest `limit` entries in place (dict insertion order: oldest first). """
    for key in list(hist.keys())[:max(0, len(hist) - limit)]:
        del hist[key]
    return hist


def getNew_ConnHistory(own_call: str,
                       ssid: int,
                       dest_call: str,
                       add_str: str,
                       port_id: int):
    return {
        'own_call': str(own_call),
        'ssid': int(ssid),
        'dest_call': str(dest_call),
        'address_str': str(add_str),
        'port_id': int(port_id),
    }


class NewConnWin(PoPTToplevel):
    def __init__(self, root_gui):
        # AP-9b: only the window boilerplate comes from PoPTToplevel; registration (new_conn_win, once
        # built) and closing (_destroy_new_conn_win, destroy_win is its alias) are unchanged
        super().__init__(root_gui, title=get_strTab('newcon_title', POPT_CFG.get_guiCFG_language()),
                         size=(640, 220), offset=(0, 0))
        self._main          = root_gui
        self._popt_handler  = root_gui.get_PH_mainGUI()
        self._conn_hist     = self._main.connect_history
        self.attributes("-topmost", True)
        #################################################
        # Vars
        ch_id = self._main.guiChannels.get_free_channel(self._main.channel_index)
        self._port_index                 = 0
        self._port_btn: {int: tk.Button} = {}
        self._call_txt_inp_var           = tk.StringVar(self)
        self._own_call_var               = tk.StringVar(self)
        self._own_ssid_var               = tk.StringVar(self)
        self._ch_id_var                  = tk.StringVar(self, value=str(ch_id))
        self._axip_ip_var                = tk.StringVar(self)
        self._axip_port_var              = tk.StringVar(self)
        self._ax_ip_ip                   = None
        self._ax_ip_port                 = None
        #################################################
        main_f = ttk.Frame(self)
        main_f.pack(expand=True, fill=tk.BOTH)
        #################################################
        #
        port_btn_frame   = ttk.Frame(main_f, borderwidth=5)
        dest_call_frame  = ttk.Frame(main_f, borderwidth=5)
        self._axip_frame = ttk.Frame(main_f, borderwidth=5)
        own_call_frame   = ttk.Frame(main_f, borderwidth=5)
        lower_btn_frame  = ttk.Frame(main_f, borderwidth=15)

        port_btn_frame.pack(  side=tk.TOP,    fill=tk.X, padx=10)
        dest_call_frame.pack( side=tk.TOP,    fill=tk.X, padx=20)
        self._axip_frame.pack(side=tk.TOP,    fill=tk.X, padx=20)
        own_call_frame.pack(  side=tk.TOP,    fill=tk.X, padx=62)
        lower_btn_frame.pack( side=tk.BOTTOM, fill=tk.X)

        port_list = radio_port_ids(self._popt_handler.get_all_ports())
        port_list.sort()
        for port in port_list:
            btn = tk.Button(port_btn_frame,
                            text=self._popt_handler.get_all_ports()[port].portname,
                            bg="red",
                            width=5,
                            height=1,
                            command=lambda l_port=port: self._set_port_index(l_port),

                            relief = "flat",  # Flache Optik für ttk-ähnliches Aussehen
                            highlightthickness = 0,
                            )
            btn.pack(side=tk.LEFT)
            self._port_btn[port] = btn


        call_label = ttk.Label(dest_call_frame,
                              text=f"{self._getTabStr('ziel')}:",
                              font=("TkFixedFont", 11),
                              # height=1,
                              )
        call_label.pack(side=tk.LEFT)

        vals = list(self._conn_hist.keys())
        vals.reverse()
        # self._chiefs = []
        self._call_txt_inp = ttk.Combobox(dest_call_frame,
                                             font=("TkFixedFont", 11),
                                             # height=1,
                                             values=vals,
                                             # width=40,
                                             textvariable=self._call_txt_inp_var
                                             )
        self._call_txt_inp.bind("<<ComboboxSelected>>", self._set_fm_conn_hist)
        # self._call_txt_inp.bind('<KeyRelease>',
        #                         lambda event: get_typed(event, self._chiefs, self.call_txt_inp_var, self._call_txt_inp))
        # self._call_txt_inp.bind('<Key>', lambda event: detect_pressed(event, self._call_txt_inp))
        self._call_txt_inp.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10)
        ############
        # AXIP
        self._ax_ip_ip = \
            (
                ttk.Label(self._axip_frame,
                         text='IP:',
                         font=("TkFixedFont", 11)),
                ttk.Entry(self._axip_frame,
                         textvariable=self._axip_ip_var,
                         font=("TkFixedFont", 11),
                         width=15),
            )
        self._ax_ip_ip[0].pack(side=tk.LEFT)
        self._ax_ip_ip[1].pack(side=tk.LEFT, padx=10)
        self._ax_ip_port = \
            (
                ttk.Label(self._axip_frame,
                         text='Port:',
                         font=("TkFixedFont", 11)),
                ttk.Entry(self._axip_frame,
                         textvariable=self._axip_port_var,
                         font=("TkFixedFont", 11),
                         width=6)
            )
        self._ax_ip_port[0].pack(side=tk.LEFT, padx=25)
        self._ax_ip_port[1].pack(side=tk.LEFT, padx=10)

        ############
        # Own Call
        opt = ['NOCALL']
        if self._port_index in self._popt_handler.get_all_ports().keys():
            # opt = PORT_HANDLER.get_all_ports()[self._port_index].my_stations
            opt = self._popt_handler.api.get_stat_calls_fm_port(self._port_index)
            if not opt:
                opt = ['NOCALL']
        opt = [opt[0]] + opt
        self._own_call_dd_men = ttk.OptionMenu(own_call_frame,
                                              self._own_call_var,
                                              *opt,
                                               #command=lambda e: self.set_ssid()
                                               )
        self._own_call_dd_men.pack(side=tk.LEFT)
        self._own_call_dd_men.bind("<ButtonRelease-1>", self._set_ssid)
        self._own_call_var.set(opt[0])
        ################################
        # Own SSID
        ssid_frame = ttk.Frame(own_call_frame)
        ssid_frame.pack(side=tk.LEFT, padx=10)
        ttk.Label(ssid_frame,
                  text='SSID: ',
                  font=("TkFixedFont", 11),
                  ).pack(side=tk.LEFT, padx=15)
        #####
        free_ssid_list = self._popt_handler.connection_manager.get_free_ssid_s_fm_call(self._own_call_var.get())
        if not free_ssid_list:
            free_ssid_list = ['', '']
        else:
            free_ssid_list = [free_ssid_list[0]] + free_ssid_list
        self._own_ssid_men = ttk.OptionMenu(ssid_frame,
                                               self._own_ssid_var,
                                               *free_ssid_list)
        self._own_ssid_men.pack(side=tk.LEFT, padx=2)
        self._own_ssid_var.set(free_ssid_list[0])
        ##################################################
        # CH-ID
        ch_id_frame = ttk.Frame(own_call_frame)
        ch_id_frame.pack(side=tk.LEFT, padx=50)
        ch_opt = self._main.guiChannels.get_all_free_channels()
        if not ch_opt:
            ch_opt = ['']
        ch_opt = [ch_id] + ch_opt

        ttk.Label(ch_id_frame,
                 text=self._getTabStr('channel'),
                 font=("TkFixedFont", 11),
                 ).pack(side=tk.LEFT, padx=15)
        ch_id_opt = ttk.OptionMenu(ch_id_frame,
                                              self._ch_id_var,
                                              *ch_opt)
        ch_id_opt.pack(side=tk.LEFT)
        #self._ch_id_var.set(value=str(ch_id))
        ############
        # BTN
        conn_btn = tk.Button(lower_btn_frame,
                             text=self._getTabStr('go'),
                             font=("TkFixedFont", 13),
                             bg="green",
                             #height=1,
                             #width=4,

                             relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                             highlightthickness=0,
                             command=self._process_new_conn_win)
        conn_btn.pack(side=tk.LEFT, padx=10)
        abort_btn = ttk.Button(lower_btn_frame,
                             text=self._getTabStr('cancel'),
                             #font=("TkFixedFont", 13),
                             #height=1,
                             #width=4,
                             command=lambda: self._destroy_new_conn_win())
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E, padx=10)
        ##############
        # KEY BINDS
        self.bind('<Return>',   lambda event: self._process_new_conn_win())
        self.bind('<KP_Enter>', lambda event: self._process_new_conn_win())
        self.bind('<Escape>',   lambda event: self._destroy_new_conn_win())
        ##############
        # Menubar
        self._init_menubar()
        self._main.toplevel_manager.new_conn_win = self
        ##############
        self._set_port_btn()

        self._call_txt_inp.focus_set()
        self._set_port_index(self._port_index)

    def _init_menubar(self):
        menubar     = Menu(self, tearoff=False)
        self.config(menu=menubar)
        MenuVerb    = Menu(menubar, tearoff=False)
        MenuVerb.add_command(label=self._getTabStr('delete'), command=self._reset_conn_history)
        menubar.add_cascade( label=self._getTabStr('newcon_history'), menu=MenuVerb, underline=0)

    def _set_port_index(self, index: int):
        port = self._popt_handler.get_port_by_index(index)
        if port:
            index = port.port_id
            self._port_index = index
            if port.port_typ == 'AXIP':

                call_str = self._call_txt_inp_var.get().upper()
                if call_str:
                    call_str = call_str.split(' ')[0]
                self._ax_ip_ip[1].configure(state='normal')
                self._ax_ip_port[1].configure(state='normal')
                mh_ent = self._popt_handler.get_MH.get_AXIP_fm_DB_MH(call_str, 0)
                # Just if u switch after enter in call
                if mh_ent[1]:
                    ip  = mh_ent[0]
                    prt = str(mh_ent[1])
                    self._axip_ip_var.set(ip)
                    self._axip_port_var.set(prt)
                self._call_txt_inp.focus_set()

                port = self._popt_handler.get_port_by_index(self._port_index)
                if not port:
                    opt = ['']
                else:
                    opt = self._popt_handler.api.get_stat_calls_fm_port(self._port_index)
                if not opt:
                    opt = ['']

                self._own_call_var.set('')
                self._own_call_dd_men['menu'].delete(0, 'end')

                # Insert list of new options (tk._setit hooks them up to var)
                for el in opt:
                    self._own_call_dd_men['menu'].add_command(label=el,
                                                              command=tk._setit(self._own_call_var, el))
                if opt:
                    self._own_call_var.set(opt[0])

            else:
                if self._ax_ip_ip is not None:
                    self._ax_ip_ip[1].configure(state='disabled')
                    self._ax_ip_port[1].configure(state='disabled')

                port = self._popt_handler.get_port_by_index(self._port_index)
                if not port:
                    opt = ['']
                else:
                    opt = self._popt_handler.api.get_stat_calls_fm_port(self._port_index)
                if not opt:
                    opt = ['']
                self._own_call_var.set('')
                self._own_call_dd_men['menu'].delete(0, 'end')

                # Insert list of new options (tk._setit hooks them up to var)
                for el in opt:
                    self._own_call_dd_men['menu'].add_command(label=el,
                                                              command=tk._setit(self._own_call_var, el))

                if opt:
                    self._own_call_var.set(opt[0])

            self._set_ssid()
            self._set_port_btn()

    def _set_port_btn(self):
        for k in self._port_btn.keys():
            btn = self._port_btn[k]
            if k == self._port_index:
                btn.configure(bg='green')
            else:
                btn.configure(bg='red')

    def _process_new_conn_win(self):
        axip_address    = ('', 0)
        addrs_str       = self._call_txt_inp_var.get().upper()
        # ch_id           = self._main.get_free_channel(self._main.channel_index)
        try:
            ch_id       = int(self._ch_id_var.get())
        except ValueError:
            ch_id        = self._main.guiChannels.get_free_channel(self._main.channel_index)
        try:
            ssid        = int(self._own_ssid_var.get())
        except ValueError:
            ssid        = 0


        if ch_id is None:
            self._main.sysMsg_to_monitor('*** Error. No free Channel.')
            return
        if addrs_str:
            own_call  = self._own_call_var.get()
            if '-' in own_call:
                own_call = own_call.split('-')[0]
            hist_call = str(own_call)
            if ssid:
                own_call = f"{own_call}-{ssid}"

            call_list = get_list_fm_viaStr(addrs_str)
            if not call_list:
                self._main.sysMsg_to_qso('*** Error. No valid Address.', ch_id)
                return
            dest_call = call_list[0]
            via_calls = call_list[1:]
            if self._refuse_dup_digi(via_calls, ch_id):
                return
            port = self._popt_handler.get_port_by_index(self._port_index)
            if port:
                if port.port_typ == 'AXIP':
                    # Just if u switch after enter in call
                    axip_ip_inp = self._ax_ip_ip[1].get()
                    axip_port   = self._ax_ip_port[1].get()
                    axip_ip     = get_ip_by_hostname(axip_ip_inp)
                    if not axip_ip and not check_ip_add_format(axip_ip_inp):
                        mh_ent = self._popt_handler.get_MH.get_AXIP_fm_DB_MH(dest_call)
                        if mh_ent[0]:
                            ip = mh_ent[0]
                            prt = str(mh_ent[1])
                            # PRIO 28: the fields are ttk.Entry - delete('1.0') (Text syntax) raised a TclError
                            self._axip_ip_var.set(ip)
                            self._axip_port_var.set(prt)
                            axip_port = prt
                            if check_ip_add_format(ip):
                                axip_ip = ip
                            else:
                                axip_ip = get_ip_by_hostname(ip)     # was the empty axip_ip
                    else:

                        USER_DB.set_AXIP(str(dest_call), (axip_ip_inp, axip_port))

                    if axip_port.isdigit() and check_ip_add_format(axip_ip):
                        axip_address = axip_ip, int(axip_port)
                    else:
                        self._main.sysMsg_to_qso('*** Error. No valid AXIP-Address.', ch_id)
                        return

                # conn = PORT_HANDLER.get_all_ports()[self.port_index].new_connection(ax25_frame=ax_frame)
                #msg =  f'\r*** Link Setup to {dest_call} > Port {self._port_index}\r'
                #self._main.sysMsg_to_qso(msg, ch_id)

                conn, msg = self._popt_handler.connection_manager.new_outgoing_connection(
                    dest_call=dest_call,
                    own_call=own_call,
                    via_calls=via_calls,  # Auto lookup in MH if not exclusive Mode
                    port_id=self._port_index,  # -1 Auto lookup in MH list
                    axip_add=axip_address,  # AXIP Adress
                    exclusive=True,  # True = no lookup in MH list
                    link_conn=None,  # Linked Connection AX25Conn
                    channel=int(ch_id)  # Channel/Connection Index = Channel-ID
                )

                if conn:
                    if addrs_str in list(self._conn_hist.keys()):
                        # Bring the newest Entry up in the List
                        del self._conn_hist[addrs_str]
                    self._conn_hist[addrs_str] = getNew_ConnHistory(
                        own_call=hist_call,
                        ssid=int(ssid),
                        dest_call=dest_call,
                        add_str=addrs_str,
                        port_id=self._port_index,
                    )
                    trim_conn_history(self._conn_hist)
                    self._main.ch_status_update()
                    self._destroy_new_conn_win()
                else:
                    self._main.sysMsg_to_qso(msg, ch_id)

    def _refuse_dup_digi(self, via_calls, ch_id) -> bool:
        """ R41 3a (DEV-AX25: build_new_connection refuses it): the same digi twice in the path sends every frame
        twice over it. Said here in the dialog, which stays open to fix the path (before: 'Busy. No free SSID'). """
        dup = duplicate_digi(via_calls)
        if not dup:
            return False
        text = get_strTab('gtab_newcon_dup_digi', POPT_CFG.get_guiCFG_language()).format(dup)
        self._main.sysMsg_to_qso(f'*** {text}', ch_id)
        try:
            messagebox.showerror(get_strTab('newcon_title', POPT_CFG.get_guiCFG_language()), text, parent=self)
        except tk.TclError:
            pass
        return True

    @staticmethod
    def hist_own_call(ent: dict):
        """ (own call, ssid as int) of a connect history entry; old entries keep the SSID in the call
        ('MD1TES-5'). PRIO 28: the SSID was a string then and never matched the free SSIDs (ints). """
        own_call = str(ent.get('own_call', '') or '')
        ssid = ent.get('ssid', 0)
        if '-' in own_call:
            own_call, ssid = own_call.split('-', 1)
        try:
            ssid = int(ssid)
        except (TypeError, ValueError):
            ssid = 0
        return own_call, ssid

    def _set_fm_conn_hist(self, event):
        ent_key  = self._call_txt_inp_var.get().upper()
        port_id  = self._conn_hist.get(ent_key, {}).get('port_id', None)
        own_call, ssid = self.hist_own_call(self._conn_hist.get(ent_key, {}))

        if port_id is not None:
            self._set_port_index(port_id)
        if own_call:
            self._own_call_var.set(own_call)
            self._set_ssid()
            free_ssid_list = self._popt_handler.connection_manager.get_free_ssid_s_fm_call(own_call)
            if ssid in free_ssid_list:
                self._own_ssid_var.set(ssid)

    def _set_ownCall_fm_hist(self):
        ent_key  = self._call_txt_inp_var.get().upper()
        own_call, ssid = self.hist_own_call(self._conn_hist.get(ent_key, {}))

        if own_call:
            self._own_call_var.set(own_call)
            self._set_ssid()
            free_ssid_list = self._popt_handler.connection_manager.get_free_ssid_s_fm_call(own_call)
            if ssid in free_ssid_list:
                self._own_ssid_var.set(ssid)

    def _set_ssid(self, event=None):
        free_ssid_list = self._popt_handler.connection_manager.get_free_ssid_s_fm_call(self._own_call_var.get())
        if not free_ssid_list:
            free_ssid_list = ['']


        self._own_ssid_var.set('')
        self._own_ssid_men['menu'].delete(0, 'end')

        # Insert list of new options (tk._setit hooks them up to var)
        for el in free_ssid_list:
            self._own_ssid_men['menu'].add_command(label=el,
                                                      command=tk._setit(self._own_ssid_var, el))
        if free_ssid_list:
            self._own_ssid_var.set(free_ssid_list[0])

    def preset_ent(self, call: str, port_id: int):
        if not call:
            return
        self._call_txt_inp_var.set(call.upper())
        self._set_port_index(port_id)
        self._set_ownCall_fm_hist()

    def _reset_conn_history(self, event=None):
        self._conn_hist            = {}
        self._main.connect_history = {}
        vals = list(self._conn_hist.keys())
        vals.reverse()
        self._call_txt_inp.config(values=vals)

    def _destroy_new_conn_win(self):
        self.destroy()
        self._main.toplevel_manager.new_conn_win = None

    def destroy_win(self):          # PoPTToplevel close handler (WM_DELETE_WINDOW, shutdown)
        self._destroy_new_conn_win()
