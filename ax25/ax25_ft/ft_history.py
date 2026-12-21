"""
History of file transfers (DEV-FileTransfer S6, SKIZZE_FT_GUI section 1 'Verlauf'): the last transfers with
their result, kept in data/ft_history.json (local data, never exported). At most ft_cfg history_max entries
(default 200) and none older than history_days (default 30).

    record(ft)      core thread, FileTransport.ft_end: one entry per transfer (never raises)
    entries()       any thread: list of dict copies, newest first (GUI reads this)
    clear()         operator: empty the history

Entry: time, start, dir 'RX'/'TX', call, direct (call checked: L2), name, proto, size, bytes, result
('DONE', 'REFUSED', 'ABORT', 'ERROR'), reason, port_id, ch, path (RX: the stored file, '' if none).
"""
import json
import os
import threading
import time

from cfg.constant import CFG_data_path
from cfg.logger_config import logger
from cfg.log_helpers import safe_text

HISTORY_FILE = os.path.join(CFG_data_path, 'ft_history.json')
MAX_FIELD = 200             # characters of a text field (names, reasons of a peer)

_lock = threading.Lock()
_entries = None             # list, newest last; loaded on first use
_path = HISTORY_FILE


def _cfg() -> dict:
    from ax25.ax25_ft.ft_rx_guard import load_ft_cfg
    try:
        return load_ft_cfg()
    except Exception:
        return {}


def _text(value) -> str:
    return safe_text(str(value or ''))[:MAX_FIELD]


def _load() -> list:
    try:
        with open(_path, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as ex:
        logger.warning(f"FT: history {_path!r} not readable, starting empty: {ex!r}")
        return []
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def _save(entries: list):
    tmp = _path + '.tmp'
    try:
        os.makedirs(os.path.dirname(_path) or '.', exist_ok=True)
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(entries, fh, ensure_ascii=False)
        os.replace(tmp, _path)
    except OSError as ex:
        logger.warning(f"FT: history not saved: {ex!r}")


def _prune(entries: list, cfg: dict) -> list:
    max_n = int(cfg.get('history_max', 200) or 200)
    days = int(cfg.get('history_days', 30) or 30)
    oldest = time.time() - days * 86400
    entries = [e for e in entries if float(e.get('time', 0) or 0) >= oldest]
    return entries[-max_n:]


def _all() -> list:
    global _entries
    if _entries is None:
        _entries = _load()
    return _entries


def result_of(ft) -> tuple:
    """ (result, reason) of an ended FileTransport """
    mode = ft.class_protocol
    reason = getattr(mode, 'reject_reason', '') or ''
    if reason:
        return 'REFUSED', reason
    if ft.abort or getattr(mode, 'abort', False):
        return 'ABORT', ''
    if ft.e or getattr(mode, 'e', False):
        return 'ERROR', ''
    return 'DONE', ''


def _entry(ft) -> dict:
    from ax25.ax25_ft.ft_rx_guard import peer_calls
    conn = ft.connection
    trusted, _calls = peer_calls(conn)
    result, reason = result_of(ft)
    mode = ft.class_protocol
    engine = getattr(mode, 'engine', None) or getattr(mode, 'yapp', None)
    if result == 'DONE' and engine is not None and not getattr(engine, 'ok', True):
        result = 'ABORT' if getattr(engine, 'cancelled', '') else 'ERROR'
        reason = getattr(engine, 'cancelled', '') or getattr(engine, 'error', '') or getattr(engine, 'refused', '')
    if ft.dir == 'TX':
        done = ft.raw_data_len if result == 'DONE' else max(0, ft.raw_data_len - len(ft.ft_tx_buf or b''))
        path = ''
    else:
        done = int(ft.rx_count or 0)
        path = getattr(mode, 'final_path', '') or ''
    return dict(time=time.time(), start=float(ft.time_start or 0), dir=ft.dir,
                call=_text(getattr(conn, 'to_call_str', '')), direct=bool(trusted),
                name=_text(ft.param_filename), proto=_text(ft.param_protocol), size=int(ft.raw_data_len or 0),
                bytes=int(done), result=result, reason=_text(reason),
                port_id=int(getattr(conn, 'port_id', -1) if getattr(conn, 'port_id', None) is not None else -1),
                ch=int(getattr(conn, 'ch_index', 0) or 0), path=_text(path))


def record(ft):
    try:
        entry = _entry(ft)
        cfg = _cfg()
        with _lock:
            entries = _prune(_all() + [entry], cfg)
            _all()[:] = entries
            _save(entries)
    except Exception as ex:
        logger.warning(f"FT: history entry failed: {ex!r}", exc_info=True)


def entries() -> list:
    with _lock:
        data = _prune(list(_all()), _cfg())
    return [dict(e) for e in reversed(data)]


def clear():
    with _lock:
        _all()[:] = []
        _save([])


def use_file(path: str):
    """ tests: another history file (and forget the loaded entries) """
    global _path, _entries
    with _lock:
        _path = path
        _entries = None
