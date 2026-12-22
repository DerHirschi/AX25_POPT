import time
import tkinter as tk
from tkinter import ttk

from ax25.ax25_l3.ax25_L3_StateTab import AX25L3_STATE_TAB
from cfg.constant import FONT_STAT_BAR, STAT_BAR_TXT_CLR, COLOR_MAP, STATUS_BG
from cfg.popt_config import POPT_CFG
from gui.guiMain.frames.statusbar_compact import STAT_BAR_SIZE, compact, bar_cfg, fit_size
from gui.guiMain.frames.ax25_details import DetailsPane, DETAILS_ENABLED_KEY
from gui.gui_classes.guiCL_tooltip import Tooltip
from fnc.str_fnc import get_strTab


class AX25StatusFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent, height=18)
        #self.pack(side='bottom', fill='x', expand=False)
        # ================================
        self._gui_root     = gui_root_cl
        self._popt_handler = gui_root_cl.get_PH_mainGUI()
        self._style_name   = gui_root_cl.style_name
        # ================================
        self._get_colorMap = lambda : COLOR_MAP.get(self._style_name, ('#000000',  '#d9d9d9'))
        # ================================
        self._status_text_tab = {}
        for k, col in STATUS_BG.items():
            status_text = get_strTab(k, POPT_CFG.get_guiCFG_language(), warning=False)
            self._status_text_tab[k] = status_text, col
        # ================================
        self._status_name_var   = tk.StringVar(self)
        self._status_status_var = tk.StringVar(self)
        self._status_unack_var  = tk.StringVar(self)
        self._status_vs_var     = tk.StringVar(self)
        self._status_n2_var     = tk.StringVar(self)
        self._status_t1_var     = tk.StringVar(self)
        self._status_t2_var     = tk.StringVar(self)
        self._status_rtt_var    = tk.StringVar(self)
        self._status_t3_var     = tk.StringVar(self)
        self.rx_beep_var        = tk.IntVar(self)
        self.ts_box_var         = tk.IntVar(self)
        self.ansi_var           = tk.IntVar(self)       # G8
        # ================================
        # user 22.12.: protocol details fold out under the bar (closed by default, remembered)
        gui_parm = POPT_CFG.load_guiPARM_main()
        self.details_open = bool(gui_parm.get('gui_parm_ax25_details_open', False))
        # user 22.12.: the extended bar is optional - off = the bar as before (no arrow, no details)
        self.details_enabled = bool(gui_parm.get(DETAILS_ENABLED_KEY, True))
        self._init_ax25status_frame()
        self._init_details()
        compact(self)                   # GUI-79 (a): no vertical padding
        self.apply_size()
        self.bind('<Configure>', self._on_size_room, add='+')

    def apply_size(self, size: int = None, pad: int = None):
        """ font size and padding from the GUI settings (user, 22.12.); a value given wins. Only as large as the
        room allows (KOORDINATION 22.12.): self.size_limit = the largest size that fits now. """
        cfg_size, cfg_pad = bar_cfg('top')
        self._size_want = (cfg_size if size is None else size, cfg_pad if pad is None else pad)
        self.size_now, self.size_limit = fit_size(self, *self._size_want)
        self._size_room = self.winfo_width()

    def _on_size_room(self, _event=None):
        """ the window got wider or narrower: fit the wanted size again (debounced) """
        if getattr(self, '_size_job', None) is not None or self.winfo_width() == getattr(self, '_size_room', 0):
            return

        def refit():
            self._size_job = None
            if self.winfo_width() != self._size_room:
                self.apply_size(*self._size_want)
        self._size_job = self.after(300, refit)

    # ===========================================
    def _tr(self, key):
        return get_strTab(key, POPT_CFG.get_guiCFG_language())

    def _label_fg(self):
        fg, _bg = self._get_colorMap()
        return 'grey65' if fg.lower() in ('#ffffff', 'white') else 'grey35'

    def _init_details(self):
        fg, bg = self._get_colorMap()
        self._details = DetailsPane(self, self._tr, fg, bg, self._label_fg())
        self._details_arrow.bind('<Button-1>', lambda _e: self.toggle_details())
        Tooltip(self._details_arrow, self._tr('gtab_ax25d_tip'))
        self._place_details()

    def _place_details(self):
        self._details_arrow.configure(text='\u25be' if self.details_open else '\u25b8')     # down / right
        if not self.details_enabled:
            self._details_arrow.pack_forget()
            self._details.pack_forget()
            return
        if not self._details_arrow.winfo_manager():
            first = self._details_arrow.master.pack_slaves()
            if first:
                self._details_arrow.pack(side='left', before=first[0])
            else:
                self._details_arrow.pack(side='left')
        if self.details_open:
            self._details.pack(side='top', fill='x', expand=False)
            self._details.show(self._gui_root.get_conn(self._gui_root.channel_index))
        else:
            self._details.pack_forget()

    def set_details_enabled(self, on: bool):
        """ settings / Global tab: offer the extended bar (arrow + details) or show the bar as before """
        self.details_enabled = bool(on)
        self._place_details()

    def toggle_details(self):
        """ the arrow: open or close the protocol details (saved with the window, guiMain._save_GUIvars) """
        self.details_open = not self.details_open
        self._place_details()

    # ===========================================
    def _init_ax25status_frame(self):
        statusBa_frame = ttk.Frame(self, height=18)
        statusBa_frame.pack(expand=False, fill='x')
        fg0, bg0 = self._get_colorMap()
        self._details_arrow = tk.Label(statusBa_frame, text='\u25b8', font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                       bg=bg0, fg=fg0, padx=3, cursor='hand2')
        self._details_arrow.pack(side='left')

        name_f      = ttk.Frame(statusBa_frame, width=60)
        stat_f      = ttk.Frame(statusBa_frame, width=40)
        nack_f      = ttk.Frame(statusBa_frame, width=40)
        vsvr_f      = ttk.Frame(statusBa_frame, width=40)
        n2_f        = ttk.Frame(statusBa_frame, width=20)
        t1_f        = ttk.Frame(statusBa_frame, width=20)
        t2_f        = ttk.Frame(statusBa_frame, width=20)
        rtt_f       = ttk.Frame(statusBa_frame, width=20)
        t3_f        = ttk.Frame(statusBa_frame, width=20)
        rx_beep_f   = ttk.Frame(statusBa_frame, width=50)
        # ts_f        = ttk.Frame(self, width=20)

        name_f.pack(side='left', expand=True)
        stat_f.pack(side='left', expand=False)
        nack_f.pack(side='left', expand=False)
        vsvr_f.pack(side='left', expand=True)
        n2_f.pack(  side='left', expand=True)
        t1_f.pack(  side='left', expand=True)
        t2_f.pack(  side='left', expand=True)
        rtt_f.pack( side='left', expand=True)
        t3_f.pack(  side='left', expand=True)
        rx_beep_f.pack(side='left', expand=False)
        # ts_f.pack(  side='left', expand=False)

        fg, bg = self._get_colorMap()
        tk.Label(name_f,
                 textvariable=self._status_name_var,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 foreground=fg,
                 bg=bg,
                 width=10
                 ).pack(side='left', anchor='w')

        self._status_status = tk.Label(stat_f,
                                       textvariable=self._status_status_var,
                                       font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                       bg=bg,
                                       foreground=STAT_BAR_TXT_CLR,
                                       # width=8
                                       )
        self._status_status.pack()

        self._status_unack = tk.Label(nack_f,
                                      textvariable=self._status_unack_var,
                                      foreground=STAT_BAR_TXT_CLR,
                                      font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                      bg=bg,
                                      # width=8
                                      )
        self._status_unack.pack(side='left', anchor='w', expand=True)

        tk.Label(vsvr_f,
                 textvariable=self._status_vs_var,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 bg=bg,
                 foreground=fg
                 ).pack(side='left', anchor='w')

        self._status_n2 = tk.Label(n2_f,
                                   textvariable=self._status_n2_var,
                                   font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                   bg=bg,
                                   foreground=fg,
                                   width=5
                                   )
        self._status_n2.pack(side='left', anchor='w')

        tk.Label(t1_f,
                 textvariable=self._status_t1_var,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 bg=bg,
                 foreground=fg
                 ).pack(side='left', anchor='w')
        # PARM T2
        tk.Label(t2_f,
                 textvariable=self._status_t2_var,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 bg=bg,
                 foreground=fg
                 ).pack(side='left', anchor='w')
        # RTT
        tk.Label(rtt_f,
                 textvariable=self._status_rtt_var,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 bg=bg,
                 foreground=fg
                 ).pack(side='left', anchor='w')

        tk.Label(t3_f,
                 textvariable=self._status_t3_var,
                 font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                 bg=bg,
                 foreground=fg
                 ).pack(side='left', anchor='w')
        # Checkbox RX-BEEP
        self.rx_beep_box = tk.Checkbutton(rx_beep_f,
                                          text="RX-BEEP",
                                          bg=bg,
                                          font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                          activebackground=bg,
                                          background=bg,
                                          borderwidth=0,
                                          onvalue=1, offvalue=0,
                                          foreground=fg,
                                          variable=self.rx_beep_var,
                                          command=self._chk_rx_beep,

                                          border=False,
                                          relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                                          highlightthickness=0,
                                          )
        self.rx_beep_box.pack(side='left', anchor='w')
        # Checkbox ANSI colours (G8, per channel)
        self.ansi_box = tk.Checkbutton(rx_beep_f,
                                       text="ANSI",
                                       bg=bg,
                                       font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                       activebackground=bg,
                                       background=bg,
                                       borderwidth=0,
                                       onvalue=1, offvalue=0,
                                       foreground=fg,
                                       variable=self.ansi_var,
                                       command=self._chk_ansi,
                                       border=False,
                                       relief="flat",
                                       highlightthickness=0,
                                       )
        self.ansi_box.pack(side='left', anchor='w')
        # Checkbox time stamps in the QSO window (per channel; the dead 'T-S' box of before, sketch 22.12.)
        self.ts_box = tk.Checkbutton(rx_beep_f,
                                     text=get_strTab('gtab_ts', POPT_CFG.get_guiCFG_language()),
                                     bg=bg,
                                     font=(FONT_STAT_BAR, STAT_BAR_SIZE),
                                     activebackground=bg,
                                     background=bg,
                                     borderwidth=0,
                                     onvalue=1, offvalue=0,
                                     foreground=fg,
                                     variable=self.ts_box_var,
                                     command=self._chk_timestamp,
                                     border=False,
                                     relief="flat",
                                     highlightthickness=0,
                                     )
        self.ts_box.pack(side='left', anchor='w')
        # user 22.12.: the tick was missing (indicator in the bar colour on the default white select colour):
        # the indicator box takes the bar colour, the tick the text colour; on = green like RX-BEEP
        for box in self._check_boxes():
            box.configure(selectcolor=bg)

    # ===========================================
    def update_status_bar(self):
        ret = False
        station = self._gui_root.get_conn(self._gui_root.channel_index)
        if self.details_enabled and self.details_open:
            self._details.show(station)
        fg, bg = self._get_colorMap()
        if station is not None:
            from_call = str(station.my_call_str)
            status = AX25L3_STATE_TAB[station.l3_state_id][1]
            # uid = station.ax25_out_frame.addr_uid
            n2 = station.n2
            unAck = f" nACK: {station.get_unACK_buff_len} "
            vs_vr = f"VS/VR: {station.vs}/{station.vr}"
            n2_text = f"N2: {n2}"
            t1_text = f"T1: {max(0, int(station.t1 - time.time()))}"
            rtt_text = 'RTT: {:.1f}/{:.1f}'.format(station.RTT_Timer.rtt_last, station.RTT_Timer.rtt_average)
            t3_text = f"T3: {max(0, int(station.t3 - time.time()))}"
            if station.get_port_cfg.get('parm_T2_auto', True):
                t2_text = f"T2: {int(station.get_param_T2 * 1000)}A"
            else:
                t2_text = f"T2: {int(station.get_param_T2 * 1000)}"
            status_text, status_bg = self._status_text_tab.get(status, ('', bg))
            if status_text:
                status_text = f" {status_text} "
            ##
            if self._status_name_var.get() != from_call:
                self._status_name_var.set(from_call)
                ret = True

            if self._status_status_var.get() != status_text:
                self._status_status_var.set(status_text)
                self._status_status.configure(bg=status_bg)
                ret = True

            if self._status_unack_var.get() != unAck:
                self._status_unack_var.set(unAck)
                if station.get_unACK_buff_len:
                    if self._status_unack.cget('bg') != 'yellow':
                        self._status_unack.configure(bg='yellow')
                else:
                    if self._status_unack.cget('bg') != 'green':
                        self._status_unack.configure(bg='green')
                ret = True

            if self._status_vs_var.get() != vs_vr:
                self._status_vs_var.set(vs_vr)
                ret = True
            if self._status_n2_var.get() != n2_text:
                self._status_n2_var.set(n2_text)
                if n2 > 10:
                    if self._status_n2.cget('bg') != 'orange':
                        self._status_n2.configure(fg='black')
                        self._status_n2.configure(bg='orange')
                elif n2 > 4:
                    if self._status_n2.cget('bg') != 'yellow':
                        self._status_n2.configure(fg='black')
                        self._status_n2.configure(bg='yellow')
                else:
                    if self._status_n2.cget('bg') != bg:
                        self._status_n2.configure(bg=bg)
                        self._status_n2.configure(fg=fg)
                ret = True

            if self._status_t1_var.get() != t1_text:
                self._status_t1_var.set(t1_text)
                ret = True

            if self._status_t2_var.get() != t2_text:
                self._status_t2_var.set(t2_text)
                ret = True

            if self._status_rtt_var.get() != rtt_text:
                self._status_rtt_var.set(rtt_text)
                ret = True

            if self._status_t3_var.get() != t3_text:
                self._status_t3_var.set(t3_text)
                ret = True
        else:

            if self._status_status.cget('bg') != bg:
                # self.status_name.configure(text="", bg=STAT_BAR_CLR)
                self._status_name_var.set('')
                self._status_status.configure(bg=bg)
                self._status_status_var.set('')
                self._status_unack.configure(bg=bg)
                self._status_unack_var.set('')
                self._status_vs_var.set('')
                self._status_n2.configure(bg=bg)
                self._status_n2.configure(fg=fg)
                self._status_n2_var.set('')
                self._status_t1_var.set('')
                self._status_t2_var.set('')
                self._status_t3_var.set('')
                self._status_rtt_var.set('')
                ret = True
        return ret

    # ===========================================
    def _check_boxes(self) -> tuple:
        return self.rx_beep_box, self.ansi_box, self.ts_box

    def _paint_check(self, box, on: bool):
        """ one look for the three channel switches: ticked and green when on, the bar colour when off """
        bg = 'green' if on else self._get_colorMap()[1]
        if box.cget('bg') != bg:
            box.configure(bg=bg, activebackground=bg, background=bg, selectcolor=bg)

    def show_channel_checks(self, rx_beep: bool, ansi: bool, timestamp: bool):
        """ channel change / start: ticks and colours from the channel's options (ChVars) """
        for var, box, on in ((self.rx_beep_var, self.rx_beep_box, rx_beep), (self.ansi_var, self.ansi_box, ansi),
                             (self.ts_box_var, self.ts_box, timestamp)):
            var.set(1 if on else 0)
            self._paint_check(box, bool(on))

    # ===========================================
    def _chk_ansi(self):
        ch_vars = self._gui_root.get_ch_var()
        if not self._gui_root.channel_index:
            self.ansi_var.set(0)
            self._paint_check(self.ansi_box, False)
            return
        ch_vars.ansi_opt = bool(self.ansi_var.get())
        self._paint_check(self.ansi_box, ch_vars.ansi_opt)
        qso_frame = getattr(self._gui_root, 'qso_frame', None)
        if qso_frame is not None and hasattr(qso_frame, 'reset_ansi'):
            qso_frame.reset_ansi(self._gui_root.channel_index)       # no half sequence from before

    # ===========================================
    def _chk_timestamp(self):
        """ time stamps before the QSO lines of this channel (not on the monitor channel 0) """
        ch_vars = self._gui_root.get_ch_var()
        if not self._gui_root.channel_index:
            self.ts_box_var.set(0)
            self._paint_check(self.ts_box, False)
            return
        ch_vars.timestamp_opt = bool(self.ts_box_var.get())
        self._paint_check(self.ts_box, ch_vars.timestamp_opt)
        qso_frame = getattr(self._gui_root, 'qso_frame', None)
        if ch_vars.timestamp_opt and qso_frame is not None and hasattr(qso_frame, 'stamper'):
            qso_frame.stamper.reset(self._gui_root.channel_index)

    # ===========================================
    def _chk_rx_beep(self):
        rx_beep_check = self.rx_beep_var.get()
        self._paint_check(self.rx_beep_box, bool(rx_beep_check))
        self._gui_root.get_ch_var().rx_beep_opt = rx_beep_check
