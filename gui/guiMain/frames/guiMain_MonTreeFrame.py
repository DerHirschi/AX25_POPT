import tkinter as tk
from datetime import datetime
from tkinter import ttk

from cfg.constant import PARAM_MAX_MON_TREE_ITEMS, MON_BATCH_TO_PROCESS
from gui.guiMain.mon_history import MonHistory, frame_filter, replay_plan
from cfg.logger_config import logger
from ax25.ax25_util.ax25monitor import eax_mon_view
from cfg.popt_config import POPT_CFG
from fnc.mon_decode import payload_text
from fnc.str_fnc import tk_filter_bad_chars, get_strTab
from gui.gui_classes import call_menu
from gui.gui_classes.guiCL_row_menu import RowMenu, station_monitor_entry, userdb_entry
from gui.guiMain.mon_filter_model import only_call_config
from gui.guiMain.ui_access import core_query, mirror_of, remote, snapshot

DIST_CALLS_MAX = 200        # userdb.distance takes at most so many calls a query (DEV-UserDB, USERDB-67)


def batch_lookups(owner, calls, confs=()) -> tuple:
    """ S2 (GUI-177): ({call: km or None}, {calls in DX alarm}) for a monitor batch - the distances over
        userdb.distance (one query per DIST_CALLS_MAX calls), the DX alarm from the snapshot mh_recent (the
        stations heard last; refreshed every 2 s). Empty without an answer: the rows show no km, no DX icon.
        A12 (GUI-2-178): the remote GUI takes the distances the core put into each monitor entry ('mon_dist',
        core.ui_port.dualport.mon_distances) - no query waited for in the Tk thread per tree update """
    calls = sorted({str(c).upper() for c in calls if c})
    dist = {}
    if remote(owner):
        for conf in confs:
            for call, km in (conf.get('mon_dist') or {}).items():
                dist.setdefault(str(call).upper(), km)
        calls = ()
    for i in range(0, len(calls), DIST_CALLS_MAX):
        got = core_query(owner, 'userdb.distance', calls=calls[i:i + DIST_CALLS_MAX])
        if got:
            dist.update(got)
    dx = {str(row.get('call', '')) for row in (snapshot(owner, 'mh_recent') or ()) if row.get('dx_alarm')}
    return dist, dx


def mon_encoding_of(gui_root) -> str:
    """ the encoding chosen for the text monitor (Auto when not there) """
    var = getattr(gui_root, 'setting_mon_encoding', None)
    try:
        return str(var.get()) if var is not None else 'Auto'
    except (AttributeError, tk.TclError):
        return 'Auto'


class MonitorTreeFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent)
        # self.pack(side='bottom', fill='both', expand=True)
        # ================================
        self._gui_root     = gui_root_cl
        # ================================
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        # ================================
        self._mon_tree_port_filter_var    = tk.StringVar(self, value='')
        self._mon_tree_to_call_filter_var = tk.StringVar(self, value='')
        self._mon_tree_fm_call_filter_var = tk.StringVar(self, value='')
        # ================================
        # PRIO 111: the main window's monitor history (raw frames, shared with the text monitor), else an own one
        hist = getattr(gui_root_cl, 'mon_history', None)
        self.mon_pack_buff = hist if isinstance(hist, MonHistory) else MonHistory()
        # ================================
        self._init_frame()

    # ================================
    def _init_frame(self):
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
        mon_tree_pw = ttk.PanedWindow(self, orient='horizontal')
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
        # RM1 right-click menu: copy / open / filter only, selection unchanged
        self._row_menu = RowMenu(self._mon_tree, (
            ('copy', 'rm_copy_from', 'from'), ('copy', 'rm_copy_to', 'to'), ('copy', 'rm_copy_via', 'via'),
            ('copy', 'rm_copy_data', 'data'), ('copy_rows', 'rm_copy_rows'), ('sep',),
            *call_menu.call_entries(self._gui_root, 'from', ('connect', 'route')),           # PRIO 149 stage 2
            userdb_entry(self._gui_root, 'from'),           # P149: greyed for a call without entry
            ('action', 'rm_filter_call', self._filter_only_call, 'from'),
            station_monitor_entry(self._gui_root, 'from'),
        ), self._getTabStr)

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
        opt = ['', ''] + [str(x) for x in list(mirror_of(self._gui_root).get_port_CFGs().keys())]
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

    # ================================
    def _filter_only_call(self, call: str):
        """RM1: monitor filter 'show only this call' (frame type / PID filter kept)."""
        self._gui_root.set_mon_filter(only_call_config(self._gui_root.mon_filter.to_config(), call))

    def monitor_tree_update_task(self, ax25pack_batch: list):
        is_scrolled_to_top = self._mon_tree.yview()[0] == 0.0
        port_filter = self._mon_tree_port_filter_var.get()
        fm_call_filter = self._mon_tree_fm_call_filter_var.get().split(' ')
        to_call_filter = self._mon_tree_to_call_filter_var.get().split(' ')

        fm_call_filter = [x.upper() for x in fm_call_filter if x]
        to_call_filter = [x.upper() for x in to_call_filter if x]

        # Filter first: a frame that does not match skips only itself, not the rest of the batch
        shown = [conf for conf in ax25pack_batch if not (
            (port_filter and port_filter != str(conf.get('port', -1))) or
            (fm_call_filter and conf.get('from_call_str', '') not in fm_call_filter) or
            (to_call_filter and conf.get('to_call_str', '') not in to_call_filter))]
        distances, dx_calls = batch_lookups(self._gui_root, [c.get(k) for c in shown
                                                             for k in ('from_call_str', 'to_call_str')], shown) \
            if shown else ({}, set())
        for ax25pack_conf in shown:
            from_call = ax25pack_conf.get('from_call_str', '')
            to_call = ax25pack_conf.get('to_call_str', '')
            port = ax25pack_conf.get('port', -1)

            # EAX.25 (modulo 128) of other stations: N(R)/N(S), P/F and payload of the modulo-128 reading
            ax25pack_conf, eax_marker = eax_mon_view(ax25pack_conf)
            via = [f"{call}{'*' if c_bit else ''}" for call, c_bit in ax25pack_conf.get('via_calls_str_c_bit', [])]
            ns_nr = f"{'' if ax25pack_conf.get('ctl_nr', -1) == -1 else ax25pack_conf.get('ctl_nr', -1)}"
            ns_nr += f"/{'' if ax25pack_conf.get('ctl_ns', -1) == -1 else ax25pack_conf.get('ctl_ns', -1)}"
            cmd_pl = f"{'+' if ax25pack_conf.get('ctl_cmd', False) else '-'}"
            cmd_pl += f"/{'+' if ax25pack_conf.get('ctl_pf', False) else '-'}"
            pay_size = len(ax25pack_conf.get('payload', b''))
            # same encoding and fall back chain as the text monitor (user report 22.12.), fnc/mon_decode.py
            payload, _enc = payload_text(ax25pack_conf.get('payload', b''), mon_encoding_of(getattr(self, '_gui_root', None)))
            payload = tk_filter_bad_chars(payload)
            payload = payload.replace('\n', ' ')
            from_dist = distances.get(str(from_call).upper()) or 0
            to_dist = distances.get(str(to_call).upper()) or 0
            ctl = ax25pack_conf.get('ctl_flag', '') + eax_marker
            pid = ax25pack_conf.get('pid_flag', '')
            # ctl_pack_filter  = self._mon_tree_ctl_packet_filter_var.get()
            # pid_pack_filter  = self._mon_tree_pid_packet_filter_var.get()

            raw_from_call = str(from_call)
            raw_to_call = str(to_call)
            if from_dist > 0:
                from_call += f'({from_dist}km)'

            if to_dist > 0:
                to_call += f'({to_dist}km)'

            tree_data = (
                ax25pack_conf.get('rx_time', datetime.now()).strftime('%H:%M:%S'),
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
                True: 'tx',
                False: 'rx',
            }.get(is_tx, True)

            """
                '', '-dx',
                '', '-term',
                '', '-node',
                '', '-bbs',
                '', '-block',
            """
            icon_k_k = ''
            # Is DX ?
            if not is_tx:
                is_dx = raw_from_call in dx_calls
                if is_dx:
                    icon_k_k = '-dx'

            # Is to own Station ?
            cfg = mirror_of(self._gui_root)
            block_list = cfg.get_block_list().get(port, {})
            if is_tx:
                own_station = cfg.get_stat_CFG_fm_call(raw_from_call.split('-')[0])
                block_state = block_list.get(raw_to_call.split('-')[0], 0)
            else:
                own_station = cfg.get_stat_CFG_fm_call(raw_to_call.split('-')[0])
                block_state = block_list.get(raw_from_call.split('-')[0], 0)

            if own_station:
                if block_state:
                    icon_k_k = '-block'
                else:
                    icon_k_k = dict(
                        USER='-term',
                        NODE='-node',
                        BOX='-bbs',
                    ).get(own_station.get('stat_parm_cli', ''), '')

            # Get Icon
            icon_k += icon_k_k
            image = self._gui_root.guiIcon.rx_tx_icons.get(icon_k)
            tree_data_f = [tk_filter_bad_chars(el) if type(el) == str else el for el in tree_data]
            try:
                self._mon_tree.image_ref = image
                self._mon_tree.insert('', index, values=tree_data_f, image=image)

            except tk.TclError as ex:
                logger.warning("TCL Error in guiMain _monitor_tree_update")
                logger.warning(ex)
                continue

        # Begrenze die Anzahl der Einträge
        tree_items = self._mon_tree.get_children()
        if len(tree_items) > PARAM_MAX_MON_TREE_ITEMS:
            # Entferne die ältesten Einträge (am Ende der Liste)
            for item in tree_items[PARAM_MAX_MON_TREE_ITEMS:]:
                self._mon_tree.delete(item)

        if not is_scrolled_to_top:
            try:
                self._mon_tree.yview_scroll(1, "units")
            except tk.TclError:
                pass
            except Exception as e:
                null = e
                # logger.warning(e)
                pass

    def _monitor_tree_on_filter_chg(self):
        for i in self._mon_tree.get_children():
            self._mon_tree.delete(i)
        batch_len = MON_BATCH_TO_PROCESS * 2
        # the buffer holds frames of all ports: skip ports switched off in the monitor (as the live path does)
        port_on = getattr(self._gui_root, 'mon_port_on_vars', {})
        mon_filter = getattr(self._gui_root, 'mon_filter', None)       # G4
        # PRIO 111: a paused monitor shows the history up to its pause; only the newest rows the table keeps
        freeze = getattr(self._gui_root, 'mon_freeze', None)
        until = freeze.mark if freeze is not None and getattr(freeze, 'frozen', False) else None
        source = self.mon_pack_buff
        held = source.entries(until) if isinstance(source, MonHistory) else list(source)
        plan, _shown, _seen = replay_plan(held, frame_filter(port_on, mon_filter), PARAM_MAX_MON_TREE_ITEMS,
                                          len(held) or 1)
        mon_buff = [f for kind, part in plan if kind == 'frames' for f in part]
        while mon_buff:
            self._gui_root.monitor_tree_update(mon_buff[:batch_len])
            mon_buff = mon_buff[batch_len:]

    def rebuild(self):
        """Redraw the table from the buffer (monitor filter or port on/off changed)."""
        self._monitor_tree_on_filter_chg()

    def _monitor_tree_on_filter_reset(self):
        self._mon_tree_port_filter_var.set('')
        self._mon_tree_fm_call_filter_var.set('')
        self._mon_tree_to_call_filter_var.set('')
        self._monitor_tree_on_filter_chg()
