"""
Side frame, page 'Kanal' (channel): five inner tabs instead of one page placed by x/y.

User rule 22.12. (the main frame never scrolls, else inner tabs; KOORDINATION, sketch GUI-2>GUI-18 accepted):
the old page went down to y~276, the side frame has ~130 px at 1280x720. Nothing was left out, no switch
changed its meaning; the widgets keep their attribute names on the side frame (its tasker and the main
window use them).

    Link    : Max Pac + Pac Len, T2 + T2-Auto, RNR + Link-Holder + '...' (its settings)
    Switches: speech, autoscroll, ANSI | time stamps, RX-BEEP, RX echo | CLI/Remote
    Status  : duration, TX buffer, TX + RX | the status text, clear QSO
    RTT     : best, worst | avg, last
    File    : file transfer progress (a click opens the FT manager), %, bps | size | time, next TX
At most three rows a tab: with its tab row the notebook stays within ~130 px, also in 'classic' with +10 %.

The inner tab chosen last stays chosen while PoPT runs (the notebook is not rebuilt).
"""
import tkinter as tk
from tkinter import ttk

from gui.guiMain.frames.side_global import CHECK_STYLE
from gui.routing.common import Tooltip

SUB_TABS = ('kanal_sub_link', 'kanal_sub_sw', 'kanal_sub_stat', 'kanal_sub_rtt', 'kanal_sub_ft')
BUTTON_STYLE = 'SideKanal.TButton'


def compact_check_style(widget):
    """ the Global tab's compact checkbutton style (no focus ring / border): 3 rows in the inner tab """
    style = ttk.Style(widget)
    style.configure(CHECK_STYLE, padding=(1, 0), focusthickness=0, highlightthickness=0, borderwidth=0,
                    indicatormargin=(0, 0, 2, 0))
    style.configure(BUTTON_STYLE, padding=(4, 0))


def compact_check(parent, text, var, command=None, state='normal'):
    kw = {'command': command} if command is not None else {}
    return ttk.Checkbutton(parent, text=text, variable=var, state=state, style=CHECK_STYLE, **kw)


def build_kanal(page, side):
    """ builds the inner tabs into 'page'; sets the widgets as attributes of 'side' (SideTabbedFrame) """
    compact_check_style(page)
    tab_str = side._getTabStr
    root = side._root_class
    nb = ttk.Notebook(page)
    nb.pack(anchor='nw', padx=2, pady=0)
    side.kanal_nb = nb
    frames = []
    for key in SUB_TABS:
        f = ttk.Frame(nb)
        nb.add(f, text=tab_str(key))
        frames.append(f)
    link, switches, status, rtt, ft = frames
    #########################
    # Link
    row = ttk.Frame(link)
    row.grid(row=0, column=0, sticky='w')
    ttk.Label(row, text='Max Pac:').pack(side='left')
    side._max_frame = ttk.Spinbox(row, from_=1, to=7, increment=1, width=2, textvariable=side._max_frame_var,
                                  command=side._set_max_frame, state='disabled')
    side._max_frame.pack(side='left', padx=(2, 8))
    ttk.Label(row, text='Pac Len:').pack(side='left')
    vals = ['40'] + [str(min((x * 10), 256)) for x in range(5, 27)]
    side._pac_len = ttk.Combobox(row, width=4, textvariable=side._pac_len_var, values=vals, state='disabled')
    side._pac_len.bind("<<ComboboxSelected>>", side._set_pac_len)
    side._pac_len.pack(side='left', padx=2)

    row = ttk.Frame(link)
    row.grid(row=1, column=0, sticky='w')
    ttk.Label(row, text='T2:').pack(side='left')
    t2_vals = [str(x) for x in range(0, 10)] + [str(i * 10) for i in range(1, 500)]       # 10 - 5000
    side._t2 = ttk.Combobox(row, width=4, textvariable=side._t2_var, values=t2_vals, state='disabled')
    side._t2.bind("<<ComboboxSelected>>", side._set_t2)
    side._t2.pack(side='left', padx=(2, 8))
    side._t2_auto = compact_check(row, 'T2-Auto', side._t2_auto_var, side._chk_t2auto, 'disabled')
    side._t2_auto.pack(side='left')

    row = ttk.Frame(link)
    row.grid(row=2, column=0, sticky='w')
    side._rnr = compact_check(row, 'RNR', side._rnr_var, side._chk_rnr, 'disabled')
    side._rnr.pack(side='left', padx=(0, 8))
    # link holder: the switch and '...' for its settings in one row (the settings button had the same text)
    side._link_holder = compact_check(row, tab_str('linkholder'), root.link_holder_var, side._chk_link_holder,
                                      'disabled')
    side._link_holder.pack(side='left')
    more = ttk.Button(row, text='\u2026', width=2, style=BUTTON_STYLE, command=side._toplevelMng.open_link_holder_sett)
    more.pack(side='left', padx=(2, 0))
    Tooltip(more, tab_str('linkholder'))
    #########################
    # Switches
    side.t2speech = compact_check(switches, 'Sprachausgabe', side._t2speech_var, side._chk_t2speech)
    side.t2speech.grid(row=0, column=0, sticky='w')
    compact_check(switches, 'Autoscroll', side._autoscroll_var, side._chk_autoscroll).grid(row=1, column=0, sticky='w')
    # ANSI colours and time stamps of this channel (user 22.12., KOORDINATION>GUI-100: from the status bar here,
    # the state is the tick); not on the monitor channel 0
    side._ansi_box = compact_check(switches, 'ANSI', side._ansi_var, side._chk_ansi)
    side._ansi_box.grid(row=2, column=0, sticky='w')
    side._ts_box = compact_check(switches, tab_str('gtab_ts'), side._ts_var, side._chk_timestamp)
    side._ts_box.grid(row=0, column=1, sticky='w', padx=(20, 0))
    side._rx_beep_box = compact_check(switches, 'RX-BEEP', side._rx_beep_var, side._chk_rx_beep)
    side._rx_beep_box.grid(row=1, column=1, sticky='w', padx=(20, 0))
    # RX echo (all ports, from the Global tab; user 22.12., KOORDINATION>GUI-103)
    side._rx_echo_box = compact_check(switches, 'RX-Echo', root.setting_rx_echo, side._set_rx_echo)
    side._rx_echo_box.grid(row=2, column=1, sticky='w', padx=(20, 0))
    side._cliRemote = compact_check(switches, 'CLI/Remote', side._cliRemote_var, side._chk_cliRemote, 'disabled')
    side._cliRemote.grid(row=0, column=2, sticky='w', padx=(20, 0))
    #########################
    # Status: duration | status text, TX buffer, TX + RX
    ttk.Label(status, textvariable=side._conn_duration_var).grid(row=0, column=0, sticky='w')
    ttk.Label(status, textvariable=side._tx_buff_var).grid(row=1, column=0, sticky='w')
    row = ttk.Frame(status)
    row.grid(row=2, column=0, columnspan=2, sticky='w')
    ttk.Label(row, textvariable=side._tx_count_var).pack(side='left')
    ttk.Label(row, textvariable=side._rx_count_var).pack(side='left', padx=(12, 0))
    # Status /Pipe/Link/File-RX/File-TX: it is short ('PIPE', 'LINK', ...)
    status_label = tk.Label(status, fg='red', bg=side._get_colorMap()[1], textvariable=side._status_label_var)
    font = status_label.cget('font')
    status_label.configure(font=(font[0], 12))         # as before
    status_label.grid(row=0, column=1, sticky='nw', padx=(16, 0))
    ttk.Button(status, text=tab_str('clean_qso'), style=BUTTON_STYLE, command=root.guiChannels.clear_channel_vars
               ).grid(row=1, column=1, sticky='w', padx=(16, 0))
    #########################
    # RTT: best, worst | avg, last
    for i, var in enumerate((side._rtt_best_var, side._rtt_worst_var, side._rtt_avg_var, side._rtt_last_var)):
        ttk.Label(rtt, textvariable=var).grid(row=i % 2, column=i // 2, sticky='w', padx=(0, 16))
    #########################
    # File transfer: progress (a click opens the FT manager), %, bps | size | time, next TX
    side.ft_progress = ttk.Progressbar(ft, orient='horizontal', length=150, mode='determinate')
    side.ft_progress.grid(row=0, column=0, sticky='w', pady=2)
    side.ft_progress.bind('<Button-1>', side._toplevelMng.open_ft_manager)
    side.ft_progress['value'] = 0
    row = ttk.Frame(ft)
    row.grid(row=0, column=1, sticky='w', padx=(10, 0))
    ttk.Label(row, textvariable=root.ft_progress_var).pack(side='left')
    ttk.Label(row, textvariable=root.ft_bps_var).pack(side='left', padx=(10, 0))
    ttk.Label(ft, textvariable=root.ft_size_var).grid(row=1, column=0, columnspan=2, sticky='w')
    row = ttk.Frame(ft)
    row.grid(row=2, column=0, columnspan=2, sticky='w')
    ttk.Label(row, textvariable=root.ft_duration_var).pack(side='left')
    ttk.Label(row, textvariable=root.ft_next_tx_var).pack(side='left', padx=(10, 0))
    return nb
