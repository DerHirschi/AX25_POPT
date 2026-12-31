"""
S2 facade of the Telnet access log (CONFIG-95 F3) for the log tab of a Telnet port (gui/settings/port_settings/
telnet_views.py): the GUI reads no log file and no live log object of the core any more.

    telnet.access_log   query, admin, slow (port_id, match, fail_only, days): the entries of the port, newest last.
                        days 0 = the live list of the running server, 1..FILE_DAYS_MAX = the files of these days.
                        KOORDINATION R83 point 6: the host plain locally; a remote admin gets it '***' unless
                        on TLS / loopback (the answer's redaction: 'ip' is an address key). A filter on an IP
                        works on the real address. Details: only reason, mode,
                        dur, rx, tx. The answer stays below RESULT_MAX_BYTES (the oldest entries are left out).

admin and local_only: the log names who tried to log in from where (DEV-Security, S3).
Tk-free, Python >= 3.8.
"""
import time

from core.ui_port.queries import RESULT_MAX_BYTES, query

FILE_DAYS_MAX = 30
LIVE_ROWS = 1000
FILE_ROWS = 5000
MATCH_MAX = 64
FAIL_KINDS = ('login_fail', 'rejected')
DETAIL_KEYS = ('reason', 'mode', 'dur', 'rx', 'tx')
ANSWER_BUDGET = RESULT_MAX_BYTES - 4096     # room for the frame of the answer


def _port(core, port_id):
    get = getattr(core, 'get_all_ports', None)
    ports = get() if callable(get) else {}
    return (ports or {}).get(port_id)


def _live_log(port):
    return getattr(getattr(port, 'server', None), 'access_log', None)


def _masked(entry: dict) -> dict:
    """ one entry in the answer's form (bounded texts; the host plain - point 6) """
    from cfg.log_helpers import safe_text
    detail = entry.get('d') if isinstance(entry.get('d'), dict) else {}
    out_detail = {}
    for key in DETAIL_KEYS:
        value = detail.get(key)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, (int, float)):
            out_detail[key] = value
        else:
            out_detail[key] = safe_text(value, 40)
    return {'t': float(entry.get('t') or 0), 'k': safe_text(entry.get('k', ''), 16),
            'p': entry.get('p') if isinstance(entry.get('p'), int) else -1,
            'c': safe_text(entry.get('c') or '', 16), 'ip': safe_text(entry.get('ip') or '', 64), 'd': out_detail}


def _fit(entries: list) -> tuple:
    """ (the newest entries whose wire form fits ANSWER_BUDGET, number left out) """
    from core.ui_port.wire import dumps
    kept, size = [], 0
    for entry in reversed(entries):
        size += len(dumps(entry).encode('utf-8')) + 1
        if size > ANSWER_BUDGET:
            break
        kept.append(entry)
    kept.reverse()
    return kept, len(entries) - len(kept)


@query('telnet.access_log', role='admin', slow=True, local_only=True,
       args={'port_id': int, 'match': (str, ''), 'fail_only': (bool, False), 'days': (int, 0)})
def _access_log(core, port_id, match, fail_only, days):
    """ {running, entries: [{t, k, p, c, ip (plain locally, point 6), d}], cut: entries left out for the size} """
    if not 0 <= days <= FILE_DAYS_MAX:
        raise ValueError(f'days: 0..{FILE_DAYS_MAX}')
    match = match.strip()
    if len(match) > MATCH_MAX:
        raise ValueError(f'match: at most {MATCH_MAX} characters')
    kinds = FAIL_KINDS if fail_only else None
    port = _port(core, port_id)
    running = bool(port is not None and getattr(port, 'device_is_running', False))
    log = _live_log(port)
    if days == 0:
        entries = log.recent(LIVE_ROWS, match, kinds, port_id) if log is not None else []
    else:
        if log is None:
            from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
            from cfg.constant import CFG_data_path
            log = TelnetAccessLog(CFG_data_path + 'telnet/')      # read only, its writer never starts
        entries = log.load(time.time() - days * 86400, match=match, kinds=kinds, port_id=port_id,
                           limit=FILE_ROWS * 4)[-FILE_ROWS:]
    kept, cut = _fit([_masked(e) for e in entries if isinstance(e, dict)])
    return {'running': running, 'entries': kept, 'cut': cut}
