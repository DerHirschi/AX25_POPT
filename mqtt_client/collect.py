"""
PRIO 107 step 3: the values for Home Assistant (mqtt_client/ha_discovery.py), read in the thread 'popt-mqtt'.

Only reads that are safe from another thread: the frozen UI snapshots 'ports' and 'channels' (core/ui_port/queries,
built by the core tasker), the sensor store (its own lock), plain flags (automation alarms, DX alarm) and the
security state. Every part on its own: a failing part is left out, collect() never raises. No address goes into
the result (port rows carry none; names are cleaned again in ha_discovery).
"""
import logging
import time

from cfg.log_helpers import log_throttled

logger = logging.getLogger(__name__)

SET_ALARMS = ('pms', 'aprs', 'sysop')       # automation/manager.SET_ALARMS


def _snapshot(core, name):
    snaps = getattr(core, 'ui_snapshots', None)
    if snaps is None:
        return None
    return snaps.get(name)[1]


def _ports(core) -> list:
    rows = _snapshot(core, 'ports') or {}
    return [{'id': int(r.get('port_id', pid)), 'name': str(r.get('name') or ''), 'up': bool(r.get('running')),
             'connections': int(r.get('connections') or 0)} for pid, r in sorted(rows.items())]


def _connections(core) -> int:
    return len(_snapshot(core, 'channels') or {})


def _sensors(store) -> list:
    if store is None:
        from automation.sensors import STORE as store
    now = time.time()
    out = []
    for name, rd in sorted(store.snapshot().items()):
        value = rd.get('value')
        max_age = rd.get('max_age')
        if rd.get('status') != 'ok' or (max_age is not None and now - (rd.get('time') or 0) > max_age):
            value = None
        out.append({'name': name, 'kind': rd.get('kind'), 'value': value})
    return out


def _alarms(core, connections) -> dict:
    out = {}
    automation = getattr(core, '_automation', None)
    for name in SET_ALARMS:
        get = getattr(automation, 'get_alarm', None)
        out[name] = bool(get(name)) if callable(get) else False
    api = getattr(core, 'api', None)
    get_dx = getattr(api, 'get_dxAlarm', None)
    out['dx'] = bool(get_dx()) if callable(get_dx) else False
    out['conn'] = connections > 0
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    fwd = getattr(bbs, 'fwd_active', None)
    out['fwd'] = bool(fwd()) if callable(fwd) else False
    return out


def _part(name, fnc, default):
    try:
        return fnc()
    except Exception as exc:       # noqa: BLE001 - one part never stops the others
        log_throttled(logger, logging.WARNING, ('mqtt', 'collect', name, type(exc).__name__),
                      'MQTT: values %s not read (%s)', name, type(exc).__name__)
        return default


def collect(core, security=None, version='', started=None, store=None, clock=time.time) -> dict:
    connections = _part('connections', lambda: _connections(core), 0)
    started = started if started is not None else getattr(core, '_start_wall', None)
    uptime = int(clock() - started) if isinstance(started, (int, float)) and started <= clock() else None
    state = _part('security', lambda: security.state() if security is not None else {}, {}) or {}
    return {
        'version': version,
        'uptime_s': uptime,
        'connections': connections,
        'ports': _part('ports', lambda: _ports(core), []),
        'sensors': _part('sensors', lambda: _sensors(store), []),
        'alarms': _part('alarms', lambda: _alarms(core, connections), {}),
        'notices_open': int(state.get('notices_open') or 0) if isinstance(state, dict) else 0,
    }
