"""
Tk-free status of the file transfers (DEV-FileTransfer): rows and texts for every front end - the FT windows
(gui/ft/ft_view.py re-exports these names), the CLI command FT (F5.3, SKIZZE_FT_CLI) and later the headless
interfaces. Moved here from gui/ft/ft_view.py without changes (SKIZZE_FT_CLI E3): the CLI must not depend on gui/.

Nothing here changes a FileTransport: it reads attributes and getters (snapshot); commands go through
request_* (the port thread applies them, F1.6). Accept questions come from ax25.ax25_ft.ft_ask (copies).

    active_rows(connections)      rows of running and queued transfers (+ open questions); plain values only
    find_ft(connections, key)     the FileTransport of a row, looked up when a command is given (request_*)
    history_rows(entries)         rows of ft_history.entries()
    reason_text(reason, get)      a reason of the core/peer in the user's language (unknown peer text unchanged)
    fmt_size(n, get)              '812 B', '12.50 KiB', '8.70 MiB' (one format for all FT front ends)
    fmt_secs(s), progress_bar(p)  'm:ss' / 'h:mm:ss', text bar
    pending_ask(ch_index)         open question of a channel or None (DEV-GUI: QsoFrame / channel button)
    asks_by_channel()             {ch_index: question} of all open questions
    answer(ask_id, choice)        'accept', 'always', 'deny', 'never'
"""
import logging

from ax25.ax25_ft import ft_ask
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from ax25.ax25_ft.ft_history import result_of
from ax25.ax25_ft.ft_rx_guard import is_guest, peer_calls

from ax25.ax25_ft.ft_fmt import (  # noqa: F401 - pure part, names kept here for the CLI and the core
    BAR_WIDTH, BAR_FULL, BAR_EMPTY, REASON_KEYS, REASON_PREFIX_KEYS, can_allow, can_show, file_name, fmt_secs,
    fmt_size, history_rows, progress_bar, reason_text)


def peer(conn):
    """ (call as shown, checked) of the station behind a connection (a telnet guest is never checked) """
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


def _progress(ft):
    """ (percent, bytes done, total, seconds spent, seconds left, effective baud) - zeros if unknown """
    total = int(getattr(ft, 'raw_data_len', 0) or 0)
    if not getattr(ft, 'time_start', 0):
        return 0.0, 0, total, 0, None, 0
    try:
        pct, total, done, spent, left, baud = ft.get_ft_infos()
        return float(pct or 0), int(done or 0), int(total or 0), spent.total_seconds(), \
            (left.total_seconds() if hasattr(left, 'total_seconds') else None), float(baud or 0)
    except Exception as ex:      # display only: a broken value shows 0 %, logged once a minute (DEBUG)
        log_throttled(logger, logging.DEBUG, ('ft_status_progress', type(ex).__name__),
                      f"FT status: no progress values ({ex!r})")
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
                key=id(ft), ch=ch, dir=str(getattr(ft, 'dir', '')), call=call, direct=direct,
                guest=is_guest(conn), target=_target(ft),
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
    except Exception:       # display only: a button that can not be asked stays off (neutral, no log per refresh)
        return False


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
