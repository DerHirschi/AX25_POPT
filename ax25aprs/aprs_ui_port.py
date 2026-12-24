"""
S2 facade of APRS (core/ui_port/REGISTRIEREN.md, GUI>KOORDINATION-294 Q7): the APRS state the main window shows -
beacon tracer and auto tracer on/off, their timers, the traces and the alarm history count.
Queries only: the APRS events stay closed for clients until U8d, switching stays in the GUI for now.
All local only until DEV-Security releases names for the network (S3). Tk-free (Python >= 3.8).
"""
import time

from core.ui_port.queries import snapshot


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
