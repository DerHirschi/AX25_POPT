import time
import tkinter as tk
from tkinter import ttk

from cfg.constant import FONT_STAT_BAR, STAT_BAR_TXT_CLR, COLOR_MAP, STATUS_BG
from cfg.popt_config import POPT_CFG
from gui.guiMain.frames.statusbar_compact import STAT_BAR_SIZE, compact, bar_cfg, fit_size
from gui.guiMain.frames.ax25_details import DetailsPane, DETAILS_ENABLED_KEY, station_of
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.ui_access import channel_snap, channel_state
from fnc.str_fnc import get_strTab


class AX25StatusFrame(ttk.Frame):
    def __init__(self, gui_root_cl, parent):
        super().__init__(parent, height=18)
        #self.pack(side='bottom', fill='x', expand=False)
        # ================================
        self._gui_root     = gui_root_cl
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
            self._details.show(self._details_station())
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
        # RX-BEEP, ANSI and time stamps (per channel) are in the side frame's channel tab now: the bar shows values
        # only (user 22.12., KOORDINATION>GUI-100 / GUI-102)

    def _details_station(self):
        """ S2: the details from the snapshots channel_states (incl. the digipeater path) and channels (port) """
        ch = self._gui_root.channel_index
        return station_of(channel_state(self._gui_root, ch), channel_snap(self._gui_root, ch))

    # ===========================================
    def update_status_bar(self):
        ret = False
        if self.details_enabled and self.details_open:
            self._details.show(self._details_station())
        # S2: the state row of the snapshot channel_states (read again only on a new version, every 0.2 s at most)
        station = channel_state(self._gui_root, self._gui_root.channel_index)
        fg, bg = self._get_colorMap()
        if station is not None:
            from_call = str(station['my_call'])
            status = station['state']
            n2 = station['n2']
            unAck = f" nACK: {station['unack']} "
            vs_vr = f"VS/VR: {station['vs']}/{station['vr']}"
            n2_text = f"N2: {n2}"
            t1_text = f"T1: {max(0, int(station['t1_at'] - time.time()))}"
            rtt_text = 'RTT: {:.1f}/{:.1f}'.format(station['rtt_last'], station['rtt_avg'])
            t3_text = f"T3: {max(0, int(station['t3_at'] - time.time()))}"
            if station['t2_auto']:
                t2_text = f"T2: {station['t2_ms']}A"
            else:
                t2_text = f"T2: {station['t2_ms']}"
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
                if station['unack']:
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

