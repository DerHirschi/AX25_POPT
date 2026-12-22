"""
FT protocol log (decision D14, agreed with DEV-Logs LOGS>FILETRANSFER-2): a detail trace of every transfer
for interop analysis (e.g. OpenBCM/LinKT neighbours): start, every frame in and out (length, hex and
printable text of its start), end with result. Own file data/logs/ft<yymmdd>.log (logger 'FileTransfer',
cfg/logger_config.py), off by default: switch log_cfg['ft_log'] (local setting).

Errors and aborts stay single WARNING lines of the logger 'PoPT' in the main log; this log is only the trace.
When the switch is off nothing is formatted (enabled() first).

    trace_frame(ft, 'RX', data)      a frame of the transfer ft (FileTransport)
    trace_note(ft, 'text')           a line of its own (header, decision)
    trace_end(ft, 'done' / 'aborted: reason')
"""
import itertools
import logging
import time

from cfg.log_helpers import fmt_hex as _log_hex

FT_LOG = logging.getLogger('FileTransfer')
HEX_MAX = 64                    # bytes of a frame shown as hex and text (the length is always logged)
SWITCH_CACHE_S = 1.0            # the switch is read at most once a second (many frames on AXIP, LOGS NIT 3)
_ids = itertools.count(1)
_switch = [0.0, False]          # [time read (monotonic), value]


def enabled() -> bool:
    now = time.monotonic()
    if now - _switch[0] < SWITCH_CACHE_S:
        return _switch[1]
    try:
        from cfg.popt_config import POPT_CFG
        value = bool(POPT_CFG.get_logging_cfg().get('ft_log', False))
    except Exception:
        value = False
    _switch[0], _switch[1] = now, value
    return value


def reset_switch_cache():
    """ tests / settings window: read the switch again at the next frame """
    _switch[0] = 0.0


def fmt_hex(data: bytes, limit: int = HEX_MAX) -> str:
    """ '23 42 49 4e |#BIN|' of the first limit bytes; hex as in all logs (log_helpers, '…(+n)' for the rest) """
    data = bytes(data)
    text = ''.join(chr(b) if 32 <= b < 127 else '.' for b in data[:limit])
    return f"{_log_hex(data, limit)} |{text}|"


def _tid(ft) -> str:
    """ trace id of a transfer; the first call writes its START line """
    tid = getattr(ft, '_trace_id', None)
    if tid is None:
        tid = f"T{next(_ids)}"
        ft._trace_id = tid
        ft._trace_t0 = time.time()
        FT_LOG.info(f"{tid} START {_ctx(ft)} file={_name(ft)} size={getattr(ft, 'raw_data_len', '?')}")
    return tid


def _ctx(ft) -> str:
    try:
        return ft.log_prefix().rstrip(':')
    except Exception:
        return f"{getattr(ft, 'param_protocol', '?')} {getattr(ft, 'dir', '?')}"


def _name(ft) -> str:
    name = str(getattr(ft, 'param_filename', '') or '').replace('\\', '/').split('/')[-1]
    return repr(name[:80])


def trace_frame(ft, direction: str, data) -> None:
    if not enabled():
        return
    try:
        data = bytes(data)
        FT_LOG.info(f"{_tid(ft)} {direction} {len(data):5d} B  {fmt_hex(data)}")
    except Exception:
        pass            # never disturb the transfer


def trace_note(ft, text: str) -> None:
    if not enabled():
        return
    try:
        FT_LOG.info(f"{_tid(ft)} -- {text}")
    except Exception:
        pass


def trace_end(ft, result: str) -> None:
    if not enabled() and getattr(ft, '_trace_id', None) is None:
        return
    try:
        secs = time.time() - getattr(ft, '_trace_t0', time.time())
        if getattr(ft, 'dir', '') == 'RX':
            n = getattr(ft, 'rx_count', 0)
        elif result.startswith('DONE') or not hasattr(ft, 'tx_done_bytes'):
            n = getattr(ft, 'raw_data_len', 0)
        else:
            n = ft.tx_done_bytes()          # abort/error: what went on the link, not the file size
        FT_LOG.info(f"{_tid(ft)} END {result} bytes={n} time={secs:.1f}s")
    except Exception:
        pass
