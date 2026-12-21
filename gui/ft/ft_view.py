"""
Tk-free view model of the file transfer windows (DEV-FileTransfer S6, SKIZZE_FT_GUI): rows for the FT manager,
the accept bar, the send dialog. The windows only format what these functions return; tests need no display.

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


BAR_FULL, BAR_EMPTY = '▮', '▯'     # narrow marks: a full block glared white in dark themes (GUI KANN-4)


def progress_bar(pct, width: int = BAR_WIDTH) -> str:
    """ '▮▮▮▮▮▮▮▮▯▯  81 %' (text: no colour needed) """
    try:
        pct = max(0.0, min(100.0, float(pct)))
    except (TypeError, ValueError):
        pct = 0.0
    full = int(round(pct / 100 * width))
    return f"{BAR_FULL * full}{BAR_EMPTY * (width - full)} {pct:5.1f} %"


def fmt_size(nbytes, get=None) -> str:
    """ size for the FT windows (GUI>FILETRANSFER-2 SOLL-3): below 1 KiB bytes, below 1 MiB KiB, else MiB;
    get: string table getter (get(key) -> text) for the units, default English """
    get = get or (lambda key: _UNITS_EN[key])
    try:
        n = max(0, int(nbytes or 0))
    except (TypeError, ValueError, OverflowError):
        n = 0
    if n < 1024:
        return f"{n} {get('ft_unit_b')}"
    if n < 1024 * 1024:
        return f"{n / 1024:.2f} {get('ft_unit_kib')}"
    return f"{n / (1024 * 1024):.2f} {get('ft_unit_mib')}"


_UNITS_EN = {'ft_unit_b': 'B', 'ft_unit_kib': 'KiB', 'ft_unit_mib': 'MiB'}

# reasons the core writes (ft_rx_guard.REASON_*, YAPP/DIDADIT engines, DIDADIT check) -> string key
# (GUI>FILETRANSFER-2 SOLL-1). Compared in lower case; anything else came from the peer and stays as it is.
REASON_KEYS = {
    'not accepted': 'ft_rsn_denied',
    'file too large': 'ft_rsn_size',
    'file too large for didadit': 'ft_rsn_size',
    'not enough space': 'ft_rsn_space',
    'not enough space to unpack': 'ft_rsn_space',
    'cannot store file': 'ft_rsn_store',
    'cannot store the file': 'ft_rsn_store',
    'no file': 'ft_rsn_store',
    'write': 'ft_rsn_store',
    'bad header': 'ft_rsn_header',
    'too many files': 'ft_rsn_batch',
    'not ready': 'ft_rsn_not_ready',
    'cancelled': 'ft_rsn_cancelled',
    'timeout': 'ft_rsn_timeout',
    'protocol error': 'ft_rsn_protocol',
    'unexpected block': 'ft_rsn_protocol',
    'bad req': 'ft_rsn_protocol',
    'req rounds': 'ft_rsn_protocol',
    'bad start': 'ft_rsn_protocol',
    'bad data': 'ft_rsn_protocol',
    'gaps': 'ft_rsn_protocol',
    'bad resume': 'ft_rsn_resume',
    'partmd5': 'ft_rsn_resume',
    'checksum error': 'ft_rsn_checksum',
    'md5 of the received file differs': 'ft_rsn_checksum',
    'incomplete file': 'ft_rsn_incomplete',
    'compression': 'ft_rsn_compress',
    'gzip data damaged': 'ft_rsn_compress',
    'unpacked size differs from size': 'ft_rsn_compress',
    'internal error': 'ft_rsn_internal',
}
REASON_PREFIX_KEYS = {
    'cannot read the partial file': 'ft_rsn_store',
}
_WHO_KEYS = {'local': 'ft_rsn_local', 'peer': 'ft_rsn_peer'}     # 'local: Timeout', 'peer: <text of the peer>'


def reason_text(reason, get) -> str:
    """ a reason of the history in the GUI language; get(key) -> text. The raw English text stays in the log """
    text = str(reason or '').strip()
    if not text:
        return ''
    low = text.lower()
    who, sep, rest = text.partition(':')
    if who.strip().lower() in _WHO_KEYS:
        head = get(_WHO_KEYS[who.strip().lower()])
        rest = rest.strip()
        return f"{head}: {reason_text(rest, get)}" if sep and rest else head
    if low in _WHO_KEYS:
        return get(_WHO_KEYS[low])
    key = REASON_KEYS.get(low)
    if key is None:
        key = next((k for prefix, k in REASON_PREFIX_KEYS.items() if low.startswith(prefix)), None)
    return get(key) if key else text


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


def _jobs(conn) -> list:
    """ transfers of a connection: the running one first (not a YAPP RI answer), then the queue """
    jobs = list(getattr(conn, 'ft_queue', None) or ())
    running = getattr(conn, 'ft_obj', None)
    if running is not None and not getattr(running, 'ri_spec', None):
        jobs = [running] + jobs
    return jobs


def find_ft(connections, key):
    """ the FileTransport of an active row (key = id()), None when it ended - looked up for a command only,
    rows carry plain values (R22c NIT-1) """
    for conn in (connections or {}).values():
        for ft in _jobs(conn):
            if id(ft) == key:
                return ft
    return None


def _target(ft) -> str:
    """ RX: name of the file on disk (it may differ from the announced one) """
    if getattr(ft, 'dir', '') != 'RX':
        return ''
    rx_file = getattr(getattr(ft, 'class_protocol', None), 'file', None)
    return str(getattr(rx_file, 'name', '') or '') if rx_file is not None else ''


def active_rows(connections) -> list:
    """
    connections: {ch_index: connection}. One dict per transfer (running first, then queued) of every channel.
    key: id() of the FileTransport (stable while it lives). Only plain values: a command looks the transfer
    up again with find_ft() (R22c NIT-1).
    """
    asks = asks_by_channel()
    rows = []
    for ch in sorted(connections or {}):
        conn = connections[ch]
        running = getattr(conn, 'ft_obj', None)
        call, direct = peer(conn)
        for ft in _jobs(conn):
            ask = asks.get(ch) if ft is running and getattr(ft, 'dir', '') == 'RX' and \
                getattr(ft, 'ask_req', None) is not None else None
            pct, done, total, spent, left, baud = _progress(ft)
            st = state_key(ft, ask)
            rows.append(dict(
                key=id(ft), ch=ch, dir=str(getattr(ft, 'dir', '')), call=call, direct=direct, target=_target(ft),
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
