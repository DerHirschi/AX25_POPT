"""
S2 facade of APRS (core/ui_port/REGISTRIEREN.md, GUI>KOORDINATION-294 Q7): the APRS state the main window shows -
beacon tracer and auto tracer on/off, their timers, the traces and the alarm history count.
Queries only: the APRS events stay closed for clients until U8d, switching stays in the GUI for now.
All local only until DEV-Security releases names for the network (S3). Tk-free (Python >= 3.8).
"""
import time

from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot


def _ais(core):
    getter = getattr(core, 'get_aprs_ais', None)
    return getter() if callable(getter) else None


def _epoch(value) -> float:
    """ datetime or number -> epoch seconds (float); 0.0 when there is none """
    if hasattr(value, 'timestamp'):
        try:
            return float(value.timestamp())
        except (OverflowError, OSError, ValueError):
            return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return 0.0


def _count(fnc) -> int:
    try:
        return len(fnc())
    except Exception:       # noqa: BLE001 - APRS stopping: nothing to count
        return 0


@snapshot('aprs.state', role='viewer', local_only=True, refresh_s=2.0)
def _state(core):
    """ APRS state of the main window: available, tracer (beacon tracer on), auto_tracer, auto_tracer_until
    (epoch, 0 = not running), auto_tracer_duration (minutes), tracer_last_send (epoch, 0 = never), traces and
    alarms (counts), wx_version (goes up with new weather data) """
    ais = _ais(core)
    if ais is None:
        return {'available': False, 'tracer': False, 'auto_tracer': False, 'auto_tracer_until': 0.0,
                'auto_tracer_duration': 0, 'tracer_last_send': 0.0, 'traces': 0, 'alarms': 0, 'wx_version': 0}
    tracer = bool(ais.tracer_tracer_get_active())
    auto = bool(ais.tracer_auto_tracer_get_active())
    until = _epoch(ais.tracer_auto_tracer_get_active_timer()) if auto else 0.0
    duration = int(ais.tracer_auto_tracer_get_duration())
    last_send = 0.0
    if tracer:
        try:
            # tracer_get_last_send() is 'seconds ago'; whole seconds keep the value (and its version) still
            last_send = float(round(time.time() - float(ais.tracer_get_last_send())))
        except (TypeError, ValueError):
            last_send = 0.0
    get_wx = getattr(ais, 'get_update_count', None)
    return {'available': True, 'tracer': tracer, 'auto_tracer': auto, 'auto_tracer_until': until,
            'auto_tracer_duration': duration, 'tracer_last_send': last_send,
            'traces': _count(ais.tracer_traces_get), 'alarms': _count(ais.get_be_tracer_alarm_hist),
            'wx_version': int(get_wx()) if callable(get_wx) else 0}


@snapshot('aprs.traces', role='operator', local_only=True, refresh_s=2.0)
def _traces(core):
    """ the beacon tracer's newest trace per station: [{call, port_id, distance, path, rx_time (epoch)}],
    newest first (side frame 'Tracer') """
    ais = _ais(core)
    if ais is None:
        return []
    rows = []
    for key, packs in dict(ais.tracer_traces_get()).items():
        if not packs:
            continue
        pack = packs[-1]
        try:
            distance = float(pack.get('distance', 0) or 0)
        except (TypeError, ValueError):
            distance = 0.0
        rows.append({'call': str(pack.get('call', '') or key), 'port_id': str(pack.get('port_id', '')),
                     'distance': distance, 'path': [str(p) for p in pack.get('path', []) or []],
                     'rx_time': _epoch(pack.get('rx_time'))})
    rows.sort(key=lambda row: row['rx_time'], reverse=True)
    return rows



# ------------------------------------------------------------------ beacon tracer window (Fern-GUI S2 order 5)
def _ais_or_fail(core):
    ais = _ais(core)
    if ais is None:
        raise JobFailed('APRS is not running')
    return ais


def _float(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


@query('aprs.tracer_rows', role='operator', local_only=True)
def _tracer_rows(core):
    """ the beacon tracer table (MH window, tab 'Tracer'): the newest trace per station, last traced first:
    [{rx_time (epoch, 0 = none), call, port_id, path [str], rtt, locator, distance, alarm}]. Reading takes the
    alarm marks: alarm is True once, as the window showed them before """
    ais = _ais(core)
    if ais is None:
        return []
    traces = dict(ais.tracer_traces_get())
    rows = []
    for key in reversed(list(traces.keys())):
        packs = traces[key]
        if not packs:
            continue
        pack = packs[-1]
        call = pack.get('call', '')
        if not call:
            continue
        alarm = bool(pack.get('tr_alarm', False))
        pack['tr_alarm'] = False            # the packet of the tracer itself (shallow copies): seen
        port_id = pack.get('port_id', -1)
        distance = pack.get('distance', 0)
        rows.append({'rx_time': _epoch(pack.get('rx_time')), 'call': str(call),
                     'port_id': port_id if isinstance(port_id, int) else str(port_id),
                     'path': [str(p) for p in pack.get('path', []) or []], 'rtt': _float(pack.get('rtt', 0)),
                     'locator': str(pack.get('locator', '') or ''),
                     'distance': distance if isinstance(distance, (int, float)) else _float(distance),
                     'alarm': alarm})
    return rows


@command('aprs.tracer_send', role='operator', local_only=True)
def _tracer_send(core):
    """ sends the tracer beacon now (button SEND; the tracer's own checks apply as before) """
    _ais_or_fail(core).tracer_sendit()


@command('aprs.tracer_active', role='operator', args={'on': bool}, local_only=True)
def _tracer_active(core, on):
    """ beacon tracer on or off (the periodic tracer beacon; interval from the config) """
    _ais_or_fail(core).set_be_tracer_active(bool(on))


@command('aprs.tracer_traces_delete', role='operator', local_only=True)
def _tracer_traces_delete(core):
    """ deletes the traces of the beacon tracer """
    _ais_or_fail(core).tracer_traces_delete()
