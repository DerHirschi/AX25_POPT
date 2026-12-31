"""
Side frame, page 'Monitor': two inner tabs (user R50, KOORDINATION>GUI-2-46/49: fewer tabs, more room; before three
tabs TX (UI) / Display / Filter, sketch GUI-2>GUI-18). Nothing was left out.

    Display + Filter: frame 'Display' above frame 'Filter' (the user moves the side frame divider for room; it fits
                      the lower notebook at its factory divider position at 1280x720 and 1536x810)
        Display: scrolling, APRS + symbols, NetRom, distance | HEX, decoding, PRP decoding
        Filter : filter on, [edit], short info (full text as tooltip) | the ports, 3 a column
    TX (UI): to + CMD/RPT | PID + Poll | port, call
Room as on Set > CH (N149): PAGE_PAD inside the tab, GROUP_GAP between the frames, ROW_PADY per row.
"""
import tkinter as tk
from tkinter import ttk

from cfg.constant import ENCODINGS
from cfg.logger_config import logger
from gui.guiMain.frames.side_global import ALERT_STYLE, CHECK_STYLE
from gui.guiMain.frames.side_kanal import BUTTON_STYLE, compact_check_style, compact_check
from gui.prp.prp_mon_option import build_prp_mon_option
from gui.routing.common import Tooltip

PORTS_A_COLUMN = 3
PAGE_PAD = 8                    # inside an inner tab
GROUP_GAP = 16                  # between the frames 'Display' and 'Filter'
GROUP_PAD = (8, 2, 8, 4)        # inside a frame
ROW_PADY = 2                    # every row


def build_mon_tx(nb, side, pid_vals, port_vals):
    """ inner tab 'TX (UI)': unproto frames from the monitor """
    compact_check_style(nb)
    tab_str = side._getTabStr
    root = side._root_class
    tx = ttk.Frame(nb, padding=PAGE_PAD)
    nb.add(tx, text='TX (UI)')
    ttk.Label(tx, text=f"{tab_str('to')}:").grid(row=0, column=0, sticky='w')
    ttk.Entry(tx, textvariable=root.mon_to_add_var, width=18).grid(row=0, column=1, columnspan=3, sticky='w')
    ttk.Label(tx, text='PID:').grid(row=1, column=0, sticky='w')
    ttk.Combobox(tx, width=20, values=pid_vals, textvariable=root.mon_pid_var
                 ).grid(row=1, column=1, columnspan=3, sticky='w')
    if pid_vals:
        root.mon_pid_var.set(pid_vals[0])
    ttk.Label(tx, text=f"{tab_str('port')}:").grid(row=2, column=0, sticky='w')
    port = ttk.Combobox(tx, width=4, textvariable=root.mon_port_var, values=port_vals)
    port.grid(row=2, column=1, sticky='w')
    port.bind("<<ComboboxSelected>>", side._chk_mon_port)
    side._mon_call_ent = ttk.Combobox(tx, width=9, textvariable=root.mon_call_var, values=[])
    side._mon_call_ent.grid(row=2, column=2, columnspan=2, sticky='w', padx=(6, 0))
    compact_check(tx, 'CMD/RPT', root.mon_cmd_var).grid(row=0, column=4, sticky='w', padx=(12, 0))
    compact_check(tx, 'Poll', root.mon_poll_var).grid(row=1, column=4, sticky='w', padx=(12, 0))
    _row_pady(tx)
    return tx


def build_mon_options(nb, side, port_ids):
    """ adds the inner tabs 'Display' and 'Filter' to the monitor notebook 'nb'; widgets/vars on 'side' """
    compact_check_style(nb)
    tab_str = side._getTabStr
    root = side._root_class
    page = ttk.Frame(nb, padding=PAGE_PAD)
    # the first inner tab (before 'TX (UI)'): what one looks at most
    nb.insert(0, page, text=f"{tab_str('mon_sub_display')} + {tab_str('mon_sub_filter')}")
    nb.select(page)
    display = ttk.LabelFrame(page, text=tab_str('mon_sub_display'), padding=GROUP_PAD)
    display.grid(row=0, column=0, sticky='nwe')
    filt = ttk.LabelFrame(page, text=tab_str('mon_sub_filter'), padding=GROUP_PAD)
    filt.grid(row=1, column=0, sticky='nwe', pady=(GROUP_GAP, 0))
    #########################
    # Display
    compact_check(display, tab_str('scrolling'), root.mon_scroll_var).grid(row=0, column=0, sticky='w')
    row = ttk.Frame(display)
    row.grid(row=1, column=0, sticky='w')
    compact_check(row, 'APRS', root.mon_dec_aprs_var).pack(side='left')
    # GUI-103: APRS symbols in front of APRS frames (same images as MH / map), default on
    sym = compact_check(row, tab_str('mon_aprs_sym'), root.mon_aprs_sym_var)
    sym.pack(side='left', padx=(6, 0))
    Tooltip(sym, tab_str('mon_aprs_sym_tip'))
    compact_check(display, 'NetRom', root.mon_dec_nr_var).grid(row=2, column=0, sticky='w')
    compact_check(display, tab_str('distance'), root.mon_dec_dist_var).grid(row=3, column=0, sticky='w')
    row = ttk.Frame(display)
    row.grid(row=0, column=1, sticky='w', padx=(12, 0))
    compact_check(row, 'HEX', root.mon_dec_hex_var).pack(side='left')
    # monitor pause (user 23.12., KOORDINATION>GUI-129: from Set > GL to here; same variable and behaviour)
    side.mon_pause_box = compact_check(row, tab_str('gtab_glb_monp'), root.setting_mon_freeze,
                                       lambda: on_mon_pause(root))
    side.mon_pause_box.pack(side='left', padx=(8, 0))
    Tooltip(side.mon_pause_box, lambda: mon_pause_tip(root, tab_str))
    row = ttk.Frame(display)
    row.grid(row=1, column=1, sticky='w', padx=(12, 0))
    ttk.Label(row, text='Decoding:').pack(side='left')
    ttk.Combobox(row, width=9, textvariable=root.setting_mon_encoding, values=['Auto'] + list(ENCODINGS)
                 ).pack(side='left', padx=(2, 0))
    # DEV-PRP's option is laid out with place(): a frame of its size
    prp = ttk.Frame(display, width=160, height=46)
    prp.grid(row=2, column=1, rowspan=2, sticky='nw', padx=(12, 0))
    build_prp_mon_option(prp, root.mon_prp_dec_var, x=0, y=0)
    # placed widgets do not size their frame: at least what they ask for (classic with DejaVu: the choice needs
    # 165 px of the 160 and was cut, Testwache stress run 23.12.)
    fit_place_frame(prp)
    prp.after_idle(lambda: fit_place_frame(prp))
    prp.bind('<<ThemeChanged>>', lambda _e: prp.after_idle(lambda: fit_place_frame(prp)), add='+')
    #########################
    # Filter (G4: calls / frame type / PID - rules in gui/guiMain/mon_filter_model.py)
    side._mon_filter_on_var = tk.BooleanVar(filt, value=False)
    compact_check(filt, tab_str('monf_enabled'), side._mon_filter_on_var, side._on_mon_filter_toggle
                  ).grid(row=0, column=0, sticky="w")
    ttk.Button(filt, text=tab_str('monf_edit'), style=BUTTON_STYLE,
               command=lambda: root.toplevel_manager.open_window('mon_filter')).grid(row=1, column=0, sticky='w')
    side._mon_filter_info_var = tk.StringVar(filt, value='')
    info = ttk.Label(filt, textvariable=side._mon_filter_info_var)
    info.grid(row=2, column=0, sticky='w')
    side._mon_filter_tip = Tooltip(info, '')          # full text; the label shows one short line
    # RX filter by port
    side._mon_port_box = filt
    draw_mon_ports(side, port_ids)
    _row_pady(display)
    return display, filt


def draw_mon_ports(side, port_ids):
    """ the port check boxes of the monitor filter, drawn again when the ports change. GCV-21 (Testwache, remote
    GUI): built once from the port mirror of the build time - before the core's ports came that was none, and the
    boxes stayed missing. A box shows the port's variable, so a port keeps its on/off """
    filt, root = getattr(side, '_mon_port_box', None), side._root_class
    if filt is None or not filt.winfo_exists():
        return
    for box in getattr(side, '_mon_port_checks', ()):
        box.destroy()
    side._mon_port_checks = []
    make = getattr(root, 'mon_port_on_var', None)
    for i, port_id in enumerate(port_ids):
        var = make(port_id) if callable(make) else root.mon_port_on_vars[port_id]
        box = compact_check(filt, f"Port {port_id}", var)
        box.grid(row=i % PORTS_A_COLUMN, column=1 + i // PORTS_A_COLUMN, sticky='w', padx=(12, 0))
        side._mon_port_checks.append(box)
    _row_pady(filt)


def _row_pady(frame):
    """ ROW_PADY above and below every gridded row of frame (one place instead of each grid() call) """
    for child in frame.grid_slaves():
        if not child.grid_info().get('pady') or str(child.grid_info().get('pady')) in ('0', '0 0'):
            child.grid_configure(pady=ROW_PADY)


def fit_place_frame(frame, min_w=160, min_h=46):
    """ a frame whose children are laid out with place(): as large as they reach (never below min_w x min_h) """
    try:
        frame.update_idletasks()
        need_w, need_h = min_w, min_h
        for child in frame.winfo_children():
            info = child.place_info()
            if not info:
                continue
            need_w = max(need_w, int(float(info.get('x') or 0)) + child.winfo_reqwidth())
            need_h = max(need_h, int(float(info.get('y') or 0)) + child.winfo_reqheight())
        frame.configure(width=need_w, height=need_h)
    except tk.TclError:
        pass                    # frame gone (window closing)


# ===================================================================== monitor pause (moved from the Global tab)
def on_mon_pause(root):
    try:
        root.set_mon_frozen(root.setting_mon_freeze.get())
    except Exception as ex:
        logger.warning(f"Monitor tab: monitor pause: {ex!r}")


def mon_pause_tip(root, tab_str) -> str:
    freeze = getattr(root, 'mon_freeze', None)
    held = freeze.held if freeze is not None and freeze.frozen else 0
    tip = tab_str('gtab_glb_monp_tip')
    return f"{tip}\n{tab_str('gtab_glb_monp_held').format(held)}" if held else tip


def sync_mon_pause(side):
    """ the pause switch is red while the monitor is paused (also when paused from the menu or a key) """
    box = getattr(side, 'mon_pause_box', None)
    if box is None:
        return False
    mon = getattr(side._root_class, 'mon_freeze', None)
    box.configure(style=ALERT_STYLE if mon is not None and mon.frozen else CHECK_STYLE)
    return False
