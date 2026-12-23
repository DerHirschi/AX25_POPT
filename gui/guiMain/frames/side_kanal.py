"""
Side frame, page 'Kanal' (channel, tab 'CH' in the group 'Set'): one view laid out like the branch dev
(a445e84c9, 14.12.), user decision N149 (KOORDINATION>GUI-2-41): no inner tabs, the look of dev, clean code.

    left column      | second column              ‖ right: state and file transfer
    Max Pac  [ 2]    | RTT best                   ‖ connection time
    Pac Len  [128]   | RTT worst                  ‖ TX buffer
    T2  [1700]       | RTT avg                    ‖ TX
    [ ] T2-Auto      | RTT last                   ‖ RX
    [ ] RNR          | (Clear QSO)                ‖ STATUS (PIPE, LINK, ...)
    [ ] Link holder  | (Link holder ...)          ‖ ───────────────
    [ ] Speech       | [ ] ANSI                   ‖ [progress] 100 %
    [ ] Autoscroll   | [ ] time stamps            ‖ size
    [ ] CLI/Remote   | [ ] RX-BEEP                ‖ time
                                                    bps       next TX

Since dev: ANSI, time stamps and RX-BEEP per channel (KOORDINATION>GUI-100, where the page of 2.127.5x had them:
beside speech / autoscroll / CLI), RX echo went to the Global tab (GUI-128), a click on the progress bar opens
the FT manager. Grid instead of x/y places, the widgets keep their attribute names on the side frame (its tasker
and the main window use them). dev needs ~600 x 275 px: wider and higher than the side frame at 1280x720 - the
user chose the look of dev anyway (N149).
"""
import tkinter as tk
from tkinter import ttk

from gui.guiMain.frames.side_global import CHECK_STYLE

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
    """ builds the page into 'page' like dev (see above); sets the widgets as attributes of 'side'
    (SideTabbedFrame); returns the frame of the view """
    tab_str = side._getTabStr
    root = side._root_class
    view = ttk.Frame(page)
    view.pack(anchor='nw', fill='both', expand=True, padx=8, pady=(8, 4))
    side.kanal_view = view
    left = ttk.Frame(view)
    left.grid(row=0, column=0, sticky='nw')
    # the lines reach across the page as in dev: the vertical one down, the one above the file transfer to the right
    ttk.Separator(view, orient='vertical').grid(row=0, column=1, sticky='ns', padx=(16, 10))
    right = ttk.Frame(view)
    right.grid(row=0, column=2, sticky='nwe')
    view.columnconfigure(2, weight=1)
    view.rowconfigure(0, weight=1)
    right.columnconfigure(1, weight=1)
    _build_link(left, side, tab_str, root)
    _build_rtt_and_switches(left, side, tab_str, root)
    _build_state_and_ft(right, side, root)
    return view


def _cell(parent, row, column, widget, **kw):
    widget.grid(row=row, column=column, sticky=kw.pop('sticky', 'w'), pady=kw.pop('pady', 1), **kw)
    return widget


def _build_link(left, side, tab_str, root):
    """ first column: Max Pac, Pac Len, T2, T2-Auto, RNR, link holder, speech, autoscroll, CLI/Remote """
    row = ttk.Frame(left)
    ttk.Label(row, text='Max Pac:', width=9).pack(side='left')
    side._max_frame = ttk.Spinbox(row, from_=1, to=7, increment=1, width=2, textvariable=side._max_frame_var,
                                  command=side._set_max_frame, state='disabled')
    side._max_frame.pack(side='left')
    _cell(left, 0, 0, row, pady=(0, 4))
    row = ttk.Frame(left)
    ttk.Label(row, text='Pac Len:', width=9).pack(side='left')
    vals = ['40'] + [str(min((x * 10), 256)) for x in range(5, 27)]
    side._pac_len = ttk.Combobox(row, width=4, textvariable=side._pac_len_var, values=vals, state='disabled')
    side._pac_len.bind("<<ComboboxSelected>>", side._set_pac_len)
    side._pac_len.pack(side='left')
    _cell(left, 1, 0, row, pady=4)
    row = ttk.Frame(left)
    ttk.Label(row, text='T2:', width=4).pack(side='left')
    t2_vals = [str(x) for x in range(0, 10)] + [str(i * 10) for i in range(1, 500)]       # 10 - 5000
    side._t2 = ttk.Combobox(row, width=4, textvariable=side._t2_var, values=t2_vals, state='disabled')
    side._t2.bind("<<ComboboxSelected>>", side._set_t2)
    side._t2.pack(side='left')
    _cell(left, 2, 0, row, pady=4)
    side._t2_auto = _cell(left, 3, 0, ttk.Checkbutton(left, text='T2-Auto', variable=side._t2_auto_var,
                                                       command=side._chk_t2auto, state='disabled'))
    side._rnr = _cell(left, 4, 0, ttk.Checkbutton(left, text='RNR', variable=side._rnr_var, command=side._chk_rnr,
                                                   state='disabled'))
    side._link_holder = _cell(left, 5, 0, ttk.Checkbutton(left, text=tab_str('linkholder'),
                                                           variable=root.link_holder_var,
                                                           command=side._chk_link_holder, state='disabled'))
    side.t2speech = _cell(left, 6, 0, ttk.Checkbutton(left, text=tab_str('sprech'), variable=side._t2speech_var,
                                                       command=side._chk_t2speech))
    _cell(left, 7, 0, ttk.Checkbutton(left, text='Autoscroll', variable=side._autoscroll_var,
                                      command=side._chk_autoscroll))
    side._cliRemote = _cell(left, 8, 0, ttk.Checkbutton(left, text='CLI/Remote', variable=side._cliRemote_var,
                                                         command=side._chk_cliRemote, state='disabled'))


def _build_rtt_and_switches(left, side, tab_str, root):
    """ second column: the four RTT values, Clear QSO, the link holder settings; ANSI, time stamps and RX-BEEP of
    this channel (not on the monitor channel 0) beside speech / autoscroll / CLI """
    for row, var in enumerate((side._rtt_best_var, side._rtt_worst_var, side._rtt_avg_var, side._rtt_last_var)):
        _cell(left, row, 1, ttk.Label(left, textvariable=var), padx=(40, 0))
    _cell(left, 4, 1, ttk.Button(left, text=tab_str('clean_qso'), command=root.guiChannels.clear_channel_vars),
          padx=(16, 0))
    _cell(left, 5, 1, ttk.Button(left, text=tab_str('linkholder'), command=side._toplevelMng.open_link_holder_sett),
          padx=(16, 0))
    side._ansi_box = _cell(left, 6, 1, ttk.Checkbutton(left, text='ANSI', variable=side._ansi_var,
                                                        command=side._chk_ansi), padx=(16, 0))
    side._ts_box = _cell(left, 7, 1, ttk.Checkbutton(left, text=tab_str('gtab_ts'), variable=side._ts_var,
                                                      command=side._chk_timestamp), padx=(16, 0))
    side._rx_beep_box = _cell(left, 8, 1, ttk.Checkbutton(left, text='RX-BEEP', variable=side._rx_beep_var,
                                                           command=side._chk_rx_beep), padx=(16, 0))


def _build_state_and_ft(right, side, root):
    """ right: connection time, TX buffer, TX, RX, the state text; below the line the file transfer (a click on
    the progress bar opens the FT manager) """
    for row, var in enumerate((side._conn_duration_var, side._tx_buff_var, side._tx_count_var, side._rx_count_var)):
        _cell(right, row, 0, ttk.Label(right, textvariable=var), columnspan=2, pady=2)
    status_label = tk.Label(right, fg='red', bg=side._get_colorMap()[1], textvariable=side._status_label_var)
    font = status_label.cget('font')
    status_label.configure(font=(font[0], 12))         # as before
    _cell(right, 4, 0, status_label, columnspan=2)
    ttk.Separator(right, orient='horizontal').grid(row=5, column=0, columnspan=2, sticky='we', pady=6)
    side.ft_progress = ttk.Progressbar(right, orient='horizontal', length=150, mode='determinate')
    side.ft_progress.bind('<Button-1>', side._toplevelMng.open_ft_manager)
    side.ft_progress['value'] = 0
    _cell(right, 6, 0, side.ft_progress, padx=(10, 0), pady=2)
    _cell(right, 6, 1, ttk.Label(right, textvariable=root.ft_progress_var), padx=(10, 0))
    _cell(right, 7, 0, ttk.Label(right, textvariable=root.ft_size_var), columnspan=2, padx=(10, 0), pady=2)
    _cell(right, 8, 0, ttk.Label(right, textvariable=root.ft_duration_var), columnspan=2, padx=(10, 0), pady=2)
    _cell(right, 9, 0, ttk.Label(right, textvariable=root.ft_bps_var), padx=(10, 0), pady=2)
    _cell(right, 9, 1, ttk.Label(right, textvariable=root.ft_next_tx_var), padx=(10, 0))
