"""
Tk-free view model of the file transfer windows (DEV-FileTransfer S6, SKIZZE_FT_GUI): texts and formats for the
FT manager, the accept bar, the send dialog. The windows only format what these functions return; tests need no
display.

Fern-GUI S2 (R58): the windows reach the core only through the facade of the main window (ft.rows, ft.asks,
ft.history, ft.uploads, ft.paths and the ft.* commands of ax25/ax25_ft/ft_ui_port.py, ft_offer / ft.send of
core/ui_port/ft_port.py). What stays here is pure: the
formats of ax25/ax25_ft/ft_fmt.py (imported, the windows keep using ft_view), the rough duration, opening a folder
of this computer.

    history_rows(entries)         rows of the ft_history answer
    reason_text(reason, get)      a reason of the core/peer in the GUI language (unknown peer text unchanged)
    fmt_size(n, get)              '812 B', '12.50 KiB', '8.70 MiB' (one format for all FT windows)
    estimate_seconds(size, baud)  rough duration of a transfer
    det_key(entry)                how the peer's call is known (direct, guest, via a node)
"""
import os

from ax25.ax25_ft.ft_fmt import (  # noqa: F401 - re-exported for the FT windows (F5.3 E3)
    BAR_WIDTH, BAR_FULL, BAR_EMPTY, REASON_KEYS, REASON_PREFIX_KEYS, can_allow, can_show, file_name, fmt_secs,
    fmt_size, history_rows, progress_bar, reason_text)

PROTO_AUTOBIN, PROTO_YAPP, PROTO_DIDADIT = 'AutoBin', 'Yapp', 'DIDADIT'
# R73 R3/R4: the core's refusals of a remote GUI (core/ui_port/net_admin.py, fixed English texts) -> string keys
NET_REFUSALS = (("only from the local user interface", 'ft_net_local'),
                ("only at the core's computer", 'ft_net_core_only'),
                ("needs the switch 'remote system' at the core's computer", 'ft_net_remote_system'))
LINK_EFFICIENCY = 0.6       # AX.25 headers, ACK frames, TXD and waiting: about 60 % of the baud rate carry data

STATE_KIND = {          # for show_state(): colour + symbol of the details line
    'ft_st_run': 'up', 'ft_st_check': 'up', 'ft_st_DONE': 'up',
    'ft_st_wait': 'off', 'ft_st_init': 'off',
    'ft_st_pause': 'wait', 'ft_st_ask': 'wait',
    'ft_st_ABORT': 'down', 'ft_st_ERROR': 'down', 'ft_st_REFUSED': 'down',
}


# ------------------------------------------------------------------ send dialog
def estimate_seconds(size: int, baud: int):
    """ rough duration in s (bits / usable baud), None without baud """
    if not baud or baud <= 0 or size is None or size < 0:
        return None
    return int(round(size * 8 / (baud * LINK_EFFICIENCY)))


# ------------------------------------------------------------------ folders
def net_refusal_text(error, get) -> str:
    """ a refusal of the core for a remote GUI in the GUI language; '' if error is none of them """
    text = str(error or '')
    return next((get(key) for known, key in NET_REFUSALS if known in text), '')


def open_folder(path: str) -> bool:
    """ show a folder (or the folder of a file) in the file manager of the system; never waits, never raises """
    import subprocess
    import sys
    path = str(path or '')
    if os.path.isfile(path):
        path = os.path.dirname(path)
    if not path or not os.path.isdir(path):
        return False
    path = os.path.realpath(path)
    try:
        if sys.platform.startswith('win'):
            os.startfile(path)                  # noqa: only on Windows
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(['xdg-open', path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, AttributeError):
        return False
    return True


def det_key(entry: dict) -> str:
    """ string key for how the peer's call is known: direct (checked), telnet guest (claimed) or via a node """
    if entry.get('guest'):
        return 'ft_det_guest'
    return 'ft_det_direct' if entry.get('direct') else 'ft_det_node'
