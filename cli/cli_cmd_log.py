"""
Command log of the CLI (DEV-CLI B5a, user decision 2026-12-19): one event per command that goes
through DefaultCLI._find_cmd(), for debugging and for the security system.

    add_listener(fn) / remove_listener(fn)   fn(event: dict), called synchronously in the CLI thread
    file line: data/logs/cmd<yymmdd>.log (handler and retention: cfg/logger_config.py, DEV-Logs),
               switch log_cfg['cmd_log'] (default on); listeners always get the event

Event (dict): time, port (int, -1 unknown), ch, own, peer (call with SSID), cli_type, cmd,
args (already masked, see CliCmd.log_args), res ('ok' | 'unknown' | 'ambiguous' | 'denied'),
sysop (bool), ip (core.security.conn_ip(): only for a direct AXIP/TCP connection, else '').

Never logged: input outside the command resolution (Baycom SYS answers, BBS message text, APRS
chat text, game moves, page stop keys) - those never reach _find_cmd(). Unknown commands keep only
the first 20 characters of the command word, never the arguments.
Core module: no GUI, Python 3.8.
"""
import logging
import threading
import time

LOGGER_NAME = 'CmdLog'
LOG_FULL = ''
LOG_MASK = 'mask'
LOG_NONE = 'none'
UNKNOWN_MAX = 20
ARGS_MAX = 80
LISTENER_ERROR_INTERVAL = 60.0      # s: a broken listener is logged at most once per interval

RES_OK = 'ok'
RES_UNKNOWN = 'unknown'
RES_AMBIGUOUS = 'ambiguous'
RES_DENIED = 'denied'

_logger = logging.getLogger(LOGGER_NAME)
_main_logger = logging.getLogger('PoPT')
_lock = threading.Lock()
_listeners = []
_last_listener_error = 0.0


def add_listener(fn):
    """ Idempotent: the same function is registered only once. """
    with _lock:
        if fn not in _listeners:
            _listeners.append(fn)


def remove_listener(fn):
    with _lock:
        if fn in _listeners:
            _listeners.remove(fn)


def is_enabled() -> bool:
    """ Switch log_cfg['cmd_log'] (DEV-Logs), default on. """
    try:
        from cfg.popt_config import POPT_CFG
        return bool(POPT_CFG.get_logging_cfg().get('cmd_log', True))
    except Exception:
        return True


def _helpers():
    """ cfg.log_helpers (DEV-Logs) or None while it is not in this branch: then no file line. """
    try:
        from cfg import log_helpers
    except ImportError:
        return None
    return log_helpers


def _looks_like_host(word: str) -> bool:
    return ('.' in word or ':' in word) and any(ch.isalnum() for ch in word)


def mask_args(words: list, mode: str) -> str:
    """ Arguments for the log/event as one string, by CliCmd.log_args. """
    if not words:
        return ''
    text = ' '.join(words)
    if mode == LOG_NONE:
        return f'<{len(text)} chars>'
    if mode == LOG_MASK:
        helpers = _helpers()
        if helpers is None:
            return f'<{len(text)} chars>'
        text = ' '.join(helpers.mask_host(w) if _looks_like_host(w) else w for w in words)
    return text


def make_event(conn, cli_type: str, cmd: str, words: list, res: str, sysop: bool, log_args: str = '') -> dict:
    if res in (RES_UNKNOWN, RES_AMBIGUOUS):
        cmd, args = str(cmd)[:UNKNOWN_MAX], ''
    else:
        args = mask_args(list(words or []), log_args)
    try:
        from core.security import conn_ip
        ip = conn_ip(conn)
    except Exception:
        ip = ''
    try:
        port = int(getattr(conn, 'port_id', -1))
    except (TypeError, ValueError):
        port = -1
    return dict(
        time=time.time(),
        port=port,
        ch=getattr(conn, 'ch_index', None),
        own=str(getattr(conn, 'my_call_str', '') or ''),
        peer=str(getattr(conn, 'to_call_str', '') or ''),
        cli_type=str(cli_type or ''),
        cmd=str(cmd),
        args=args,
        res=res,
        sysop=bool(sysop),
        ip=ip,
    )


def _file_line(event: dict) -> str:
    helpers = _helpers()
    ctx = helpers.log_ctx(port_id=event['port'] if event['port'] >= 0 else None, port_name='',
                          ch=event['ch'], own=event['own'], peer=event['peer'])
    args = helpers.safe_text(event['args'], max_len=ARGS_MAX) if event['args'] else ''
    line = f"{ctx} {event['cli_type']} cmd={helpers.safe_text(event['cmd'], max_len=UNKNOWN_MAX + 10)}"
    if args:
        line += f' args="{args}"'
    line += f" res={event['res']} sysop={int(event['sysop'])}"
    return line + (f" via={event['via']}" if event.get('via') else '')


def emit(event: dict):
    """ File line (if enabled and DEV-Logs' handler is attached) and listeners. Never raises. """
    global _last_listener_error
    if _logger.handlers and _helpers() is not None and is_enabled():
        try:
            _logger.info(_file_line(event))
        except Exception as ex:
            _main_logger.debug(f'CmdLog: line failed: {ex!r}')
    with _lock:
        listeners = list(_listeners)
    for fn in listeners:
        try:
            fn(dict(event))
        except Exception as ex:
            now = time.monotonic()
            if now - _last_listener_error >= LISTENER_ERROR_INTERVAL:
                _last_listener_error = now
                _main_logger.warning(f'CmdLog: listener {getattr(fn, "__name__", fn)} failed: {ex!r}')
