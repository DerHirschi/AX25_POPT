"""
Tk-free view model of the file transfer windows (DEV-FileTransfer S6, SKIZZE_FT_GUI): rows for the FT manager,
the accept bar, the send dialog. The windows only format what these functions return; tests need no display.
The status part (rows, texts, questions) lives in ax25/ax25_ft/ft_status.py since F5.3 E3 (the CLI uses it too);
its names are imported here, so the windows keep using ft_view.

The GUI never changes a FileTransport: it reads attributes and getters (snapshot) and sends commands through
request_* (port thread applies them, F1.6). Accept questions come from ax25.ax25_ft.ft_ask (copies).

    active_rows(connections)      rows of running and queued transfers (+ open questions); plain values only
    find_ft(connections, key)     the FileTransport of a row, looked up when a command is given (request_*)
    history_rows(entries)         rows of ft_history.entries()
    reason_text(reason, get)      a reason of the core/peer in the GUI language (unknown peer text unchanged)
    fmt_size(n, get)              '812 B', '12.50 KiB', '8.70 MiB' (one format for all FT windows)
    pending_ask(ch_index)         open question of a channel or None (DEV-GUI: QsoFrame / channel button)
    asks_by_channel()             {ch_index: question} of all open questions
    auto_protocol(conn)           (protocol, reason key) for 'automatic' in the send dialog
    estimate_seconds(size, baud)  rough duration of a transfer
"""
import os

from ax25.ax25_ft.ft_status import (  # noqa: F401 - re-exported for the FT windows (F5.3 E3)
    BAR_WIDTH, BAR_FULL, BAR_EMPTY, REASON_KEYS, REASON_PREFIX_KEYS, active_rows, answer, asks_by_channel,
    can_allow, can_show, file_name, find_ft, fmt_secs, fmt_size, history_rows, peer, pending_ask, progress_bar,
    reason_text, state_key)

PROTO_AUTOBIN, PROTO_YAPP, PROTO_DIDADIT = 'AutoBin', 'Yapp', 'DIDADIT'
LINK_EFFICIENCY = 0.6       # AX.25 headers, ACK frames, TXD and waiting: about 60 % of the baud rate carry data

STATE_KIND = {          # for show_state(): colour + symbol of the details line
    'ft_st_run': 'up', 'ft_st_check': 'up', 'ft_st_DONE': 'up',
    'ft_st_wait': 'off', 'ft_st_init': 'off',
    'ft_st_pause': 'wait', 'ft_st_ask': 'wait',
    'ft_st_ABORT': 'down', 'ft_st_ERROR': 'down', 'ft_st_REFUSED': 'down',
}


# ------------------------------------------------------------------ send dialog
def auto_protocol(conn):
    """ ('DIDADIT', reason) if the station announced 'D' in its ID, else AutoBIN (understood almost everywhere) """
    sid = getattr(getattr(conn, 'cli', None), 'stat_identifier', None)
    if getattr(sid, 'didadit', False):
        return PROTO_DIDADIT, 'ft_proto_auto_why_d'
    return PROTO_AUTOBIN, 'ft_proto_auto_why_bin'


def port_baud(conn) -> int:
    try:
        from cfg.popt_config import POPT_CFG
        cfg = POPT_CFG.get_port_CFG_fm_id(int(getattr(conn, 'port_id', -1))) or {}
        return int(cfg.get('parm_baud', 0) or 0)
    except Exception:
        return 0


def estimate_seconds(size: int, baud: int):
    """ rough duration in s (bits / usable baud), None without baud """
    if not baud or baud <= 0 or size is None or size < 0:
        return None
    return int(round(size * 8 / (baud * LINK_EFFICIENCY)))


# ------------------------------------------------------------------ folders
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


def download_dir() -> str:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg, rx_root
    try:
        return rx_root(load_ft_cfg())
    except Exception:
        return ''


def ft_log_file() -> str:
    """ today's FT protocol log, '' when the switch is off """
    try:
        from cfg.popt_config import POPT_CFG
        if not POPT_CFG.get_logging_cfg().get('ft_log', False):
            return ''
        from cfg.logger_config import FT_LOG
        for handler in FT_LOG.handlers:
            name = getattr(handler, 'baseFilename', '')
            if name:
                return name
    except Exception:
        pass
    return ''


def det_key(entry: dict) -> str:
    """ string key for how the peer's call is known: direct (checked), telnet guest (claimed) or via a node """
    if entry.get('guest'):
        return 'ft_det_guest'
    return 'ft_det_direct' if entry.get('direct') else 'ft_det_node'
