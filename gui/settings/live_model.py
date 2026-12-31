"""
R83 (GCV-29, KOORDINATION>PLAN-AUTOMATION-49 2): the settings pages GPIO and 1-Wire follow the core live through the
snapshot gpio.live (poptGPIO/gpio_ui_port.py: levels, alarm pin errors, 1-Wire values of the sensor store). The
snapshot is read again only when its version changed (snapshot_changed, ui_access.snapshot) - locally and in the
remote GUI the same, no extra round trip while nothing changes. Tk-free: what changes on a page.
"""
LIVE_MS = 1000              # the pages look at the kept snapshot this often (a new version costs one read)
W1_PREFIX = '1wire-'


def gpio_merge(state: dict, live) -> dict:
    """ the page's gpio.state with the levels and errors of gpio.live; None when nothing changed or no answer """
    if not hasattr(live, 'get'):
        return None
    levels = {int(p): v for p, v in dict(live.get('levels') or {}).items()}
    errors = {int(p): str(k) for p, k in dict(live.get('errors') or {}).items()}
    state = dict(state or {})
    if {int(p): v for p, v in dict(state.get('levels') or {}).items()} == levels and \
            {int(p): str(k) for p, k in dict(state.get('errors') or {}).items()} == errors:
        return None
    state['levels'] = levels
    state['errors'] = errors
    return state


def w1_merge(sensors: dict, readings: dict, notes: dict, live):
    """ (readings, notes) of the 1-Wire page with the store values of gpio.live (sensor name '1wire-<n>' = text
    variable '$1wire-<n>'); None when nothing changed or no answer. A sensor the store does not know stays. """
    if not hasattr(live, 'get'):
        return None
    w1 = live.get('w1') or {}
    new_r, new_n = dict(readings or {}), dict(notes or {})
    for var, cfg in dict(sensors or {}).items():
        path = (cfg or {}).get('device_path', '')
        entry = w1.get(str(var).lstrip('$'))
        if not path or not entry or len(entry) < 3:
            continue
        value, status, reason = entry[0], str(entry[1]), str(entry[2] or '')
        new_r[path] = None if value is None else str(value)
        if status == 'ok' and value is not None:
            new_n.pop(path, None)
        else:
            new_n[path] = reason or status
    if new_r == dict(readings or {}) and new_n == dict(notes or {}):
        return None
    return new_r, new_n
