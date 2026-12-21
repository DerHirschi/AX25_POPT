"""
Tk-free view model of the file transfer windows (DEV-FileTransfer S6, SKIZZE_FT_GUI): rows for the FT manager,
the accept bar, the send dialog. The windows only format what these functions return; tests need no display.

The GUI never changes a FileTransport: it reads attributes and getters (snapshot) and sends commands through
request_* (port thread applies them, F1.6). Accept questions come from ax25.ax25_ft.ft_ask (copies).

    active_rows(connections)      rows of running and queued transfers (+ open questions)
    history_rows(entries)         rows of ft_history.entries()
    pending_ask(ch_index)         open question of a channel or None (DEV-GUI: QsoFrame / channel button)
    asks_by_channel()             {ch_index: question} of all open questions
    auto_protocol(conn)           (protocol, reason key) for 'automatic' in the send dialog
    estimate_seconds(size, baud)  rough duration of a transfer
"""
import os
import time

from ax25.ax25_ft import ft_ask
from ax25.ax25_ft.ft_history import result_of
from ax25.ax25_ft.ft_rx_guard import peer_calls

PROTO_AUTOBIN, PROTO_YAPP, PROTO_DIDADIT = 'AutoBin', 'Yapp', 'DIDADIT'
BAR_WIDTH = 10
LINK_EFFICIENCY = 0.6       # AX.25 headers, ACK frames, TXD and waiting: about 60 % of the baud rate carry data


def fmt_secs(seconds) -> str:
    """ 'm:ss' or 'h:mm:ss'; '--:--' unknown """
    try:
        seconds = int(round(float(seconds)))
    except (TypeError, ValueError, OverflowError):
        return '--:--'
    if seconds < 0:
        return '--:--'
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def progress_bar(pct, width: int = BAR_WIDTH) -> str:
    """ '████████░░  81 %' (text: no colour needed) """
    try:
        pct = max(0.0, min(100.0, float(pct)))
    except (TypeError, ValueError):
        pct = 0.0
    full = int(round(pct / 100 * width))
    return f"{'█' * full}{'░' * (width - full)} {pct:5.1f} %"


def file_name(path) -> str:
    return str(path or '').replace('\\', '/').split('/')[-1]


def peer(conn):
    """ (call as shown, checked) of the station behind a connection """
    trusted, _calls = peer_calls(conn)
    return str(getattr(conn, 'to_call_str', '') or trusted or '?'), bool(trusted)


def _engine_state(ft) -> str:
    mode = getattr(ft, 'class_protocol', None)
    engine = getattr(mode, 'engine', None) or getattr(mode, 'yapp', None)
    return str(getattr(engine, 'state', '') or '')


def state_key(ft, ask=None) -> str:
    """ string key of the state word (ft_st_*) """
    if ask is not None:
        return 'ft_st_ask'
    if getattr(ft, 'done', False):
        return 'ft_st_' + result_of(ft)[0]
    if getattr(ft, 'pause', False):
        return 'ft_st_pause'
    if _engine_state(ft) == 'CHECK':
        return 'ft_st_check'
    if getattr(ft, '_init_pending', False) or not getattr(ft, 'time_start', 0):
        return 'ft_st_wait'
    return 'ft_st_run'


STATE_KIND = {          # for show_state(): colour + symbol of the details line
    'ft_st_run': 'up', 'ft_st_check': 'up', 'ft_st_DONE': 'up',
    'ft_st_wait': 'off', 'ft_st_init': 'off',
    'ft_st_pause': 'wait', 'ft_st_ask': 'wait',
    'ft_st_ABORT': 'down', 'ft_st_ERROR': 'down', 'ft_st_REFUSED': 'down',
}


def _progress(ft):
    """ (percent, bytes done, total, seconds spent, seconds left, effective baud) - zeros if unknown """
    total = int(getattr(ft, 'raw_data_len', 0) or 0)
    if not getattr(ft, 'time_start', 0):
        return 0.0, 0, total, 0, None, 0
    try:
        pct, total, done, spent, left, baud = ft.get_ft_infos()
        return float(pct or 0), int(done or 0), int(total or 0), spent.total_seconds(), \
            (left.total_seconds() if hasattr(left, 'total_seconds') else None), float(baud or 0)
    except Exception:
        return 0.0, 0, total, 0, None, 0


def active_rows(connections) -> list:
    """
    connections: {ch_index: connection}. One dict per transfer (running first, then queued) of every channel.
    key: id() of the FileTransport (stable while it lives), ft: the object (for request_* only).
    """
    asks = asks_by_channel()
    rows = []
    for ch in sorted(connections or {}):
        conn = connections[ch]
        jobs = list(getattr(conn, 'ft_queue', None) or ())
        running = getattr(conn, 'ft_obj', None)
        if running is not None and not getattr(running, 'ri_spec', None):
            jobs = [running] + jobs
        call, direct = peer(conn)
        for ft in jobs:
            ask = asks.get(ch) if ft is running and getattr(ft, 'dir', '') == 'RX' and \
                getattr(ft, 'ask_req', None) is not None else None
            pct, done, total, spent, left, baud = _progress(ft)
            st = state_key(ft, ask)
            rows.append(dict(
                key=id(ft), ft=ft, ch=ch, dir=str(getattr(ft, 'dir', '')), call=call, direct=direct,
                name=file_name(getattr(ft, 'param_filename', '')), proto=str(getattr(ft, 'param_protocol', '')),
                pct=pct, done=done, size=total, spent=spent, left=left, baud=baud,
                bar=progress_bar(pct) if st in ('ft_st_run', 'ft_st_pause', 'ft_st_check') else '',
                rest=fmt_secs(left) if st == 'ft_st_run' and left is not None else '',
                state=st, ask=ask, wait=int(getattr(ft, 'param_wait', 0) or 0),
                port_id=getattr(conn, 'port_id', ''), port_name=str(getattr(conn, 'port_name', '') or ''),
                can_pause=_can(ft, 'get_ft_can_pause'), can_abort=_can(ft, 'get_ft_active_status'),
            ))
    return rows


def _can(ft, getter) -> bool:
    try:
        return bool(getattr(ft, getter)())
    except Exception:
        return False


def history_rows(entries) -> list:
    rows = []
    for e in entries or ():
        try:
            when = time.strftime('%d.%m. %H:%M', time.localtime(float(e.get('time', 0) or 0)))
        except (OverflowError, OSError, ValueError):
            when = '--.--. --:--'
        rows.append(dict(entry=e, time=when, dir=str(e.get('dir', '')), call=str(e.get('call', '')),
                         direct=bool(e.get('direct')), name=str(e.get('name', '')),
                         proto=str(e.get('proto', '')), size=int(e.get('size', 0) or 0),
                         result='ft_st_' + str(e.get('result', 'ERROR')), reason=str(e.get('reason', '')),
                         path=str(e.get('path', '') or '')))
    return rows


def can_show(row) -> bool:
    """ history: 'show file' only for a stored file that still exists """
    path = row.get('path') if row else ''
    return bool(path) and os.path.isfile(path)


def can_allow(row) -> bool:
    """ history: 'allow this call' for a refused RX from a checked call """
    return bool(row) and row['dir'] == 'RX' and row['result'] == 'ft_st_REFUSED' and row['direct']


# ------------------------------------------------------------------ accept questions
def asks_by_channel() -> dict:
    ret = {}
    for ask in ft_ask.pending():
        ret.setdefault(ask['ch_index'], ask)    # oldest question of a channel first
    return ret


def pending_ask(ch_index):
    """ the open accept question of a channel (dict copy) or None - for the QsoFrame bar (DEV-GUI) """
    return asks_by_channel().get(ch_index)


def answer(ask_id: int, choice: str) -> bool:
    """ choice: 'accept', 'always', 'deny', 'never' """
    accept = choice in ('accept', 'always')
    remember = {'always': 'allow', 'never': 'deny'}.get(choice)
    return ft_ask.answer(ask_id, accept, remember)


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
