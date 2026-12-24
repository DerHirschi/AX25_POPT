"""
S2 (Fern-GUI), station monitor (KOORDINATION>CORE-78 n, GUI-2>CORE-5 n1-n3; gui/station_monitor):

    query   station.snapshot(call='')   core.diag.station_dump.snapshot_all for the links of one call (with or
                                        without SSID; '' = all) plus 'debug_left_s': seconds the station debug
                                        of that call still runs (0 = off). Cheap (no lock, a few attributes per
                                        port and link), so a query; the window reads it every 1-2 s
    command station.dump(call)          the same snapshot as a file on the PoPT computer (data/logs/
                                        popt_dump_<CALL>_<yymmdd-HHMMSS>.json, 0600, atomic); the path comes with
                                        the event station_dump_done(call, path, error) - a local only kind, the
                                        path never leaves this computer. A failed write: JobFailed and the event
                                        with error
    command station.debug(call, on, minutes=30)   STATION_DEBUG.on/off: the debug log of that station's links

snapshot operator, dump and debug admin; all local only (S3: Security). Tk-free (Python >= 3.8).
"""
import json
import os
import time

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

CALL_MAX = 12


def _call(call: str, empty_ok: bool) -> str:
    from core.diag.station_debug import clean_call
    if len(call) > CALL_MAX + 4:
        raise ValueError(f'call: at most {CALL_MAX} characters')
    clean = clean_call(call)
    if not clean and not empty_ok:
        raise ValueError('call: a station call')
    return clean


def _debug():
    from core.diag.station_debug import STATION_DEBUG
    return STATION_DEBUG


def dump_file_name(call: str, now: float = None, directory: str = '') -> str:
    """ data/logs/popt_dump_<CALL>_<yymmdd-HHMMSS>.json (the name the station monitor always used) """
    if not directory:
        from cfg.constant import CFG_logging_path
        directory = CFG_logging_path
    stamp = time.strftime('%y%m%d-%H%M%S', time.localtime(time.time() if now is None else now))
    return os.path.join(directory, f'popt_dump_{call or "ALL"}_{stamp}.json')


@query('station.snapshot', role='operator', local_only=True, args={'call': (str, '')})
def _snapshot(core, call):
    """ ports, links of the call, queues, process; debug_left_s of the station debug """
    from core.diag.station_dump import snapshot_all
    call = _call(call, empty_ok=True)
    snap = snapshot_all(core, call=call)
    snap['debug_left_s'] = int(_debug().active().get(call, 0)) if call else 0
    return snap


@command('station.dump', role='admin', slow=True, local_only=True, args={'call': str})
def _dump(core, call):
    """ the snapshot of the call's links as a file; the path in the event station_dump_done """
    from core.console_files import write_private
    from core.diag.station_dump import snapshot_all
    call = _call(call, empty_ok=False)
    path, error = dump_file_name(call), ''
    try:
        write_private(path, json.dumps(snapshot_all(core, call=call), indent=1, sort_keys=True, ensure_ascii=False))
    except Exception as ex:     # noqa: shown in the window (as before), the job fails with it
        error, path = f'{type(ex).__name__}: {ex}', ''
    core.ui_events.publish('station_dump_done', call=call, path=path, error=error)
    if error:
        raise JobFailed(error)


@command('station.debug', role='admin', local_only=True, args={'call': str, 'on': bool, 'minutes': (int, 30)})
def _debug_switch(core, call, on, minutes):
    """ the station debug of a call on (for minutes, 1..30) or off """
    call = _call(call, empty_ok=False)
    debug = _debug()
    if on:
        ok, text = debug.on(call, core, minutes=max(1, minutes))
        if not ok:
            raise JobFailed(str(text))
    elif not debug.off(call, core):
        raise JobFailed(f'{call}: station debug was not on')
