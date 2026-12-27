import tkinter as tk
from tkinter import ttk, Menu, messagebox

from cfg.popt_config import POPT_CFG
from gui.settings.port_settings.radio_ports import VIRTUAL_PORT_TYPES
from fnc.ax25_fnc import get_list_fm_viaStr
from fnc.socket_fnc import get_ip_by_hostname, check_ip_add_format
from fnc.str_fnc import get_strTab
from gui.guiMain.chan_mine import net_operator, own_calls, remote_system_on
from gui.guiMain.ui_access import core_call, core_query, mirror_of
from gui.guiToplevelBase import PoPTToplevel
from ax25.ax25_l2.ax25_path import duplicate_digi      # R41 3a (DEV-AX25)
from gui.gui_classes.ui_subscribe import subscribe_or_none
from gui.gui_classes.guiCL_tooltip import HelpButton, Tooltip
from gui import new_conn_local as nl

CONN_HISTORY_MAX = 100      # cleanup 13g (user decision 2026-12-18): oldest entries drop out
JOB_POLL_MS = 100           # Fern-GUI S2: how often the dialog looks for the job_done of its connect
HELP_TOPIC = 'newconn'      # data/help/<lang>/topics/newconn.txt (N191)


def radio_port_rows(ports) -> list:
    """ Fern-GUI S2: sorted ids of the radio ports from the 'ports' snapshot {port_id: row}; virtual ports (row
    'virtual', or a type in VIRTUAL_PORT_TYPES) are left out like radio_port_ids did on the live ports """
    out = []
    for port_id, row in dict(ports or {}).items():
        row = row or {}
        if row.get('virtual') or str(row.get('type', '') or '').upper() in VIRTUAL_PORT_TYPES:
            continue
        out.append(port_id)
    return sorted(out)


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
                         size=(660, 230), offset=(0, 0))     # N191: 640x220 cut 6-10 px at 10 % wider fonts
        self._main          = root_gui
        # Fern-GUI S2: the core only through the facade (queries, commands, job_done), never the live handler
        self._ui            = root_gui.get_ui_client()      # None: the core has no UI port (nothing connects)
        self._ui_sub        = subscribe_or_none(self._ui, self._on_ui_event, {'job_done'}, 'new_conn_win')  # R66
        self._pending       = None      # (job id, address string, history entry, ch_id) of the running connect
        self._conn_hist     = self._main.connect_history
        # PRIO 108 d (G4): the remote GUI's operator connects only with its account call (and its SSIDs) on the
        # ports where that is a station, never locally; without gui.remote_system the core refuses any connect
        self._operator      = net_operator(root_gui)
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
        # N191 'Local (internal)': own station -> another own station over the local interlink (no port)
        self._local                      = False
        self._local_btn                  = None
        self._local_stations             = []       # local_stations() of the core, asked when the button is pressed
        self._local_dest                 = {}       # label in the destination list -> call
        #################################################
        main_f = ttk.Frame(self)
        main_f.pack(expand=True, fill=tk.BOTH)
        #################################################
        #
        port_btn_frame   = ttk.Frame(main_f, borderwidth=5)
        dest_call_frame  = ttk.Frame(main_f, borderwidth=5)
        self._axip_frame = ttk.Frame(main_f, borderwidth=5)
        own_call_frame   = ttk.Frame(main_f, borderwidth=5)
        self._own_call_frame = own_call_frame
        lower_btn_frame  = ttk.Frame(main_f, borderwidth=15)

        port_btn_frame.pack(  side=tk.TOP,    fill=tk.X, padx=10)
        dest_call_frame.pack( side=tk.TOP,    fill=tk.X, padx=20)
        self._axip_frame.pack(side=tk.TOP,    fill=tk.X, padx=20)
        own_call_frame.pack(  side=tk.TOP,    fill=tk.X, padx=20)     # was 62: cut 6 px at 10 % wider fonts (vps)
        lower_btn_frame.pack( side=tk.BOTTOM, fill=tk.X)

        ports = self._ports()
        port_list = radio_port_rows(ports)
        if self._operator:
            port_list = [port for port in port_list if self._stat_calls(port)]
            if port_list and self._port_index not in port_list:
                self._port_index = port_list[0]
        for port in port_list:
            btn = tk.Button(port_btn_frame,
                            text=str((ports.get(port) or {}).get('name', '') or ''),
                            bg="red",
                            width=5,
                            height=1,
                            command=lambda l_port=port: self._set_port_index(l_port),

                            relief = "flat",  # Flache Optik für ttk-ähnliches Aussehen
                            highlightthickness = 0,
                            )
            btn.pack(side=tk.LEFT)
            self._port_btn[port] = btn
        # N191: after the port buttons, same look; no port, no path, no frame on air
        self._local_btn = tk.Button(port_btn_frame,
                                    text=self._getTabStr('gtab_newcon_local'),
                                    bg="red",
                                    height=1,
                                    command=self._set_local,
                                    relief="flat",
                                    highlightthickness=0,
                                    )
        self._local_tip = Tooltip(self._local_btn, self._getTabStr('gtab_newcon_local_tip'))
        if self._operator:
            self._local_btn = None              # G4: no local connect from the net (never packed)
        else:
            self._local_btn.pack(side=tk.LEFT, padx=(8, 0))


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
        if self._port_index in self._ports():
            opt = self._stat_calls(self._port_index)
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
        self._own_call_var.trace_add('write', self._own_call_changed)     # N191: the destination list follows
        ################################
        # Own SSID
        ssid_frame = ttk.Frame(own_call_frame)
        if not self._operator:                      # G4: the account's calls come with their SSID
            ssid_frame.pack(side=tk.LEFT, padx=10)
        self._ssid_frame = ssid_frame               # N191: hidden for a local connect (own call = the station)
        ttk.Label(ssid_frame,
                  text='SSID: ',
                  font=("TkFixedFont", 11),
                  ).pack(side=tk.LEFT, padx=15)
        #####
        free_ssid_list = self._free_ssids(self._own_call_var.get())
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
        ch_id_frame.pack(side=tk.LEFT, padx=25)                   # was 50 (same row, same reason)
        self._ch_id_frame = ch_id_frame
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
        self._conn_btn = conn_btn
        self._conn_off_tip = None
        if self._operator and not remote_system_on(root_gui):
            # G4: the station has the remote GUI's connects switched off - grey, the reason on the button
            conn_btn.configure(state='disabled', bg='grey')
            self._conn_off_tip = Tooltip(conn_btn, self._getTabStr('rcon_connect_remote_off'))
        abort_btn = ttk.Button(lower_btn_frame,
                             text=self._getTabStr('cancel'),
                             #font=("TkFixedFont", 13),
                             #height=1,
                             #width=4,
                             command=lambda: self._destroy_new_conn_win())
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E, padx=10)
        help_btn = HelpButton(lower_btn_frame, self._help_text(), title=self._getTabStr('newcon_title'))
        help_btn.pack(side=tk.RIGHT, anchor=tk.E)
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
        port = self._ports().get(index)
        if port:
            if self._local:
                self._leave_local()
            self._port_index = index
            if str(port.get('type', '')) == 'AXIP':

                call_str = self._call_txt_inp_var.get().upper()
                if call_str:
                    call_str = call_str.split(' ')[0]
                self._ax_ip_ip[1].configure(state='normal')
                self._ax_ip_port[1].configure(state='normal')
                mh_ent = self._mh_axip(call_str)
                # Just if u switch after enter in call
                if mh_ent[1]:
                    ip  = mh_ent[0]
                    prt = str(mh_ent[1])
                    self._axip_ip_var.set(ip)
                    self._axip_port_var.set(prt)
                self._call_txt_inp.focus_set()

                opt = self._stat_calls(self._port_index)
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

                opt = self._stat_calls(self._port_index)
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
        if self._local_btn is not None:
            self._local_btn.configure(bg='green' if self._local else 'red')
        for k in self._port_btn.keys():
            btn = self._port_btn[k]
            if k == self._port_index and not self._local:
                btn.configure(bg='green')
            else:
                btn.configure(bg='red')

    def _process_new_conn_win(self):
        if self._pending is not None:
            return                              # Fern-GUI S2: the last connect still waits for its job_done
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
        if self._local:
            self._process_local(ch_id)
            return
        if addrs_str:
            own_call  = self._own_call_var.get()
            if self._operator:
                # G4: the account call exactly as the station has it (the core checks call and SSID)
                own_call, _sep, ssid_str = own_call.partition('-')
                ssid = int(ssid_str) if ssid_str.isdigit() else 0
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
            port = self._ports().get(self._port_index)
            if port:
                if str(port.get('type', '')) == 'AXIP':
                    # Just if u switch after enter in call
                    axip_ip_inp = self._ax_ip_ip[1].get()
                    axip_port   = self._ax_ip_port[1].get()
                    axip_ip     = get_ip_by_hostname(axip_ip_inp)
                    if not axip_ip and not check_ip_add_format(axip_ip_inp):
                        mh_ent = self._mh_axip(dest_call)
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

                        if axip_port.isdigit() and not self._operator:     # the port as int; not from the net
                            self._call('userdb.set_axip', call=str(dest_call), host=str(axip_ip_inp),
                                       port=int(axip_port))

                    if axip_port.isdigit() and check_ip_add_format(axip_ip):
                        axip_address = axip_ip, int(axip_port)
                    else:
                        self._main.sysMsg_to_qso('*** Error. No valid AXIP-Address.', ch_id)
                        return

                hist_ent = getNew_ConnHistory(
                    own_call=hist_call,
                    ssid=int(ssid),
                    dest_call=dest_call,
                    add_str=addrs_str,
                    port_id=self._port_index,
                )
                # Fern-GUI S2: command chan.connect (connection_manager.new_outgoing_connection, exclusive, on
                # channel ch_id); success or the core's message come back as job_done (_on_ui_event)
                job_id = self._call('chan.connect', ch_id=int(ch_id), dest_call=str(dest_call),
                                    own_call=str(own_call), via=[str(c) for c in via_calls],
                                    port_id=int(self._port_index), axip_host=str(axip_address[0]),
                                    axip_port=int(axip_address[1]), ch_msg=ch_id)
                if job_id:
                    self._pending = (job_id, addrs_str, hist_ent, ch_id)
                    self.after(JOB_POLL_MS, self._poll_ui)

    # ------------------------------------------------------------ N191 'Local (internal)'
    def _set_local(self):
        """ the button 'Local (internal)': destination = another own station, no path, no AXIP, no SSID """
        self._local_stations = self._query_local_stations()
        if not self._local:
            self._local = True
            self._axip_frame.pack_forget()
            self._ssid_frame.pack_forget()
        self._fill_menu(self._own_call_dd_men, self._own_call_var, nl.own_calls(self._local_stations) or [''])
        self._fill_local_targets()
        self._set_port_btn()

    def _leave_local(self):
        self._local = False
        self._local_dest = {}
        self._axip_frame.pack(side=tk.TOP, fill=tk.X, padx=20, before=self._own_call_frame)
        self._ssid_frame.pack(side=tk.LEFT, padx=10, before=self._ch_id_frame)
        vals = list(self._conn_hist.keys())
        vals.reverse()
        self._call_txt_inp.configure(state='normal', values=vals)
        self._call_txt_inp_var.set('')

    def _fill_local_targets(self, dest_call: str = ''):
        """ the destination list: every own station but the chosen own one, unreachable ones marked """
        own = self._own_call_var.get()
        rows = nl.local_targets(self._local_stations, own, self._getTabStr('gtab_newcon_no_cli'),
                                self._getTabStr('gtab_newcon_off'))
        self._local_dest = dict(rows)
        labels = [label for label, _call in rows]
        self._call_txt_inp.configure(state='readonly', values=labels)
        want = str(dest_call or '').upper() or nl.first_target(self._local_stations, own) or ''
        self._call_txt_inp_var.set(next((label for label, call in rows if call == want), labels[0] if labels else ''))

    def _own_call_changed(self, *_args):
        if self._local:
            self._fill_local_targets(self._local_dest.get(self._call_txt_inp_var.get(), ''))

    def _query_local_stations(self) -> list:
        return list(core_query(self._main, 'local_stations') or [])

    @staticmethod
    def _fill_menu(option_menu, var, options):
        option_menu['menu'].delete(0, 'end')
        for el in options:
            option_menu['menu'].add_command(label=el, command=tk._setit(var, el))
        var.set(options[0] if options else '')

    def _process_local(self, ch_id: int):
        own_call  = self._own_call_var.get().upper()
        dest_call = self._local_dest.get(self._call_txt_inp_var.get(), '')
        if not own_call or not dest_call:
            self._main.sysMsg_to_qso(f"*** {self._getTabStr('gtab_newcon_no_target')}", ch_id)
            return
        key = nl.hist_key(dest_call, self._getTabStr('gtab_newcon_local_hist'))
        job_id = self._call('chan.connect', ch_id=int(ch_id), dest_call=str(dest_call), own_call=str(own_call),
                            via=[], port_id=nl.LOCAL_PORT_ID, local=True, ch_msg=ch_id)
        if job_id:
            self._pending = (job_id, key, nl.hist_entry(own_call, dest_call, key), ch_id)
            self.after(JOB_POLL_MS, self._poll_ui)

    def _help_text(self) -> str:
        try:
            from gui.msgcenter.signature_win import help_text
            return help_text(POPT_CFG.get_guiCFG_language(), HELP_TOPIC)
        except ImportError:
            return ''

    # ------------------------------------------------------------ facade (Fern-GUI S2)
    def _ports(self) -> dict:
        """ {port_id: row} of the 'ports' snapshot (name, type, running[, virtual]); {} if the core says no """
        return dict(core_query(self._main, 'ports') or {})         # S3.4b: over ui_access (refused: logged, None)

    def _stat_calls(self, port_id) -> list:
        """ own station calls of a port that exists (api.get_stat_calls_fm_port did the same) """
        if port_id not in self._ports():
            return []
        calls = list(mirror_of(self._main).get_stationCalls_fm_port(port_id) or [])     # R65 S2: the mirror
        return own_calls(self._main, calls) if getattr(self, '_operator', False) else calls

    def _free_ssids(self, call: str) -> list:
        return list(core_query(self._main, 'free_ssids', call=str(call or '')) or [])

    def _mh_axip(self, call: str) -> tuple:
        """ (host, port) known for a call (UserDB, MH); ('', 0) if unknown. The query gives a list (JSON) """
        ent = tuple(core_query(self._main, 'mh_axip', call=str(call or '')) or ('', 0))
        return (ent + ('', 0))[:2]

    def _call(self, name: str, ch_msg=None, **args):
        """ a command over ui_access (S3.4b: it logs a refusal and gives 0); refused: said in the QSO of ch_msg,
        returns the job id or 0 """
        job_id = core_call(self._main, name, **args)
        if not job_id and ch_msg is not None:
            self._main.sysMsg_to_qso(f'*** Error. {name} refused (see the log).', ch_msg)
        return job_id

    def _poll_ui(self):
        if self._pending is None or self._ui_sub is None:
            return
        self._ui_sub.drain()
        if self._pending is not None:
            try:
                self.after(JOB_POLL_MS, self._poll_ui)
            except tk.TclError:
                pass

    def _on_ui_event(self, kind, fields):
        if kind != 'job_done' or self._pending is None or fields.get('id') != self._pending[0]:
            return
        _job, addrs_str, hist_ent, ch_id = self._pending
        self._pending = None
        if not fields.get('ok'):
            self._main.sysMsg_to_qso(str(fields.get('error') or '*** Error. No connection.'), ch_id)
            return
        if addrs_str in self._conn_hist:
            del self._conn_hist[addrs_str]      # bring the newest entry up in the list
        self._conn_hist[addrs_str] = hist_ent
        trim_conn_history(self._conn_hist)
        self._main.ch_status_update()
        self._destroy_new_conn_win()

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
        ('MD1XYZ-5'). PRIO 28: the SSID was a string then and never matched the free SSIDs (ints). """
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
        if self._local:
            return                              # N191: the list shows the destinations, not the history
        ent_key  = self._call_txt_inp_var.get().upper()
        if nl.is_local(self._conn_hist.get(ent_key)):
            ent = self._conn_hist[ent_key]
            self._set_local()
            self._own_call_var.set(str(ent.get('own_call', '')))
            self._fill_local_targets(str(ent.get('dest_call', '')))
            return
        port_id  = self._conn_hist.get(ent_key, {}).get('port_id', None)
        own_call, ssid = self.hist_own_call(self._conn_hist.get(ent_key, {}))

        if port_id is not None:
            self._set_port_index(port_id)
        if own_call:
            self._own_call_var.set(own_call)
            self._set_ssid()
            free_ssid_list = self._free_ssids(own_call)
            if ssid in free_ssid_list:
                self._own_ssid_var.set(ssid)

    def _set_ownCall_fm_hist(self):
        ent_key  = self._call_txt_inp_var.get().upper()
        own_call, ssid = self.hist_own_call(self._conn_hist.get(ent_key, {}))

        if own_call:
            self._own_call_var.set(own_call)
            self._set_ssid()
            free_ssid_list = self._free_ssids(own_call)
            if ssid in free_ssid_list:
                self._own_ssid_var.set(ssid)

    def _set_ssid(self, event=None):
        free_ssid_list = self._free_ssids(self._own_call_var.get())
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
        sub, self._ui_sub = getattr(self, '_ui_sub', None), None
        if sub is not None:
            self._ui.unsubscribe(sub)
        self._pending = None
        self.destroy()
        self._main.toplevel_manager.new_conn_win = None

    def destroy_win(self):          # PoPTToplevel close handler (WM_DELETE_WINDOW, shutdown)
        self._destroy_new_conn_win()
