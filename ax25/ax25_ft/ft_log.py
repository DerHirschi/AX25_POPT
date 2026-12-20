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

FT_LOG = logging.getLogger('FileTransfer')
HEX_MAX = 64                    # bytes of a frame shown as hex and text (the length is always logged)
_ids = itertools.count(1)


def enabled() -> bool:
    try:
        from cfg.popt_config import POPT_CFG
        return bool(POPT_CFG.get_logging_cfg().get('ft_log', False))
    except Exception:
        return False


def fmt_hex(data: bytes, limit: int = HEX_MAX) -> str:
    """ '23 42 49 4E |#BIN| ...' of the first limit bytes """
    head = bytes(data[:limit])
    hexs = head.hex(' ')
    text = ''.join(chr(b) if 32 <= b < 127 else '.' for b in head)
    more = f" +{len(data) - limit}" if len(data) > limit else ''
    return f"{hexs} |{text}|{more}"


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
        n = getattr(ft, 'rx_count', 0) if getattr(ft, 'dir', '') == 'RX' else getattr(ft, 'raw_data_len', 0)
        FT_LOG.info(f"{_tid(ft)} END {result} bytes={n} time={secs:.1f}s")
    except Exception:
        pass
