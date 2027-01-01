"""
Tk-free model of the settings tab "1-Wire" (K7, gui/settings/gui1WireSettings.py).

1wire_cfg = {'sensor_cfg': {'$1wire-<n>': {'device_path', 'device_value', 'StringVar'}},
             'loop_timer': seconds}
The text variables $1wire-<n> are used in texts (cli/StringVARS.py); the measured values are
kept in memory by fnc/one_wire_fnc (W1, DEV-Plan-Automation), not in the config. device_value
stays in the config only for old files. This tab only changes which sensor belongs to which
variable and the read interval; the readings are shown, not stored.

    readings = {device path: value str or None}     # read in a worker thread, no Tk
    sensors = merge_sensors(sensor_cfg, readings, max_sensors)
    rows(sensors, readings)                          # (var, path, value, found)

Before: a sensor that did not answer when the tab was opened was dropped from the config on
"Save". Now it stays and is marked; "remove missing" drops such sensors on purpose.
"""
import copy

from cfg.default_config import getNew_1wire_device_cfg

VAR_PREFIX = '$1wire-'
LOOP_TIMER_CHOICES = tuple(x * 30 for x in range(1, 13))       # 30 .. 360 s
LOOP_TIMER_LIMITS = (30, 3600)


def mapping(sensor_cfg: dict) -> dict:
    """ {var: device path} – what the tab can change (device_value is runtime data). """
    return {var: str((cfg or {}).get('device_path', '')) for var, cfg in dict(sensor_cfg or {}).items()}


def _var_number(var: str) -> int:
    try:
        return int(var[len(VAR_PREFIX):])
    except ValueError:
        return 0


def merge_sensors(sensor_cfg: dict, readings: dict, max_sensors: int = 0) -> dict:
    """ Keep all configured sensors, add sensors found in readings under the next free variable
    (at most max_sensors variables, 0 = unknown = no limit). Returns a new dict (deep copies). """
    sensors = copy.deepcopy(dict(sensor_cfg or {}))
    known = {cfg.get('device_path', '') for cfg in sensors.values()}
    for path in readings:
        if path in known:
            continue
        n = 1
        while VAR_PREFIX + str(n) in sensors:
            n += 1
        if max_sensors and n > max_sensors:
            break
        var = VAR_PREFIX + str(n)
        cfg = getNew_1wire_device_cfg(path)
        cfg['StringVar'] = var
        sensors[var] = cfg
        known.add(path)
    return dict(sorted(sensors.items(), key=lambda item: (_var_number(item[0]), item[0])))


def remove_missing(sensors: dict, readings: dict) -> dict:
    return {var: cfg for var, cfg in sensors.items() if cfg.get('device_path') in readings}


def rows(sensors: dict, readings: dict) -> list:
    """ [(var, path, value or None, found)] """
    out = []
    for var, cfg in sensors.items():
        path = cfg.get('device_path', '')
        found = path in readings
        value = readings.get(path) if found else None
        out.append((var, path, value, found))
    return out


# R83 (GCV-24/25): the reason of onewire.sensors -> text key of the state column; an unknown reason is an error
NOTE_KEYS = {'crc': 'cfg_ow_err_crc', 'eio': 'cfg_ow_err_io', 'io': 'cfg_ow_err_io', 'bad': 'cfg_ow_err_bad',
             'power_on': 'cfg_ow_power_on', 'missing': 'cfg_ow_missing'}


def state_key(found: bool, note=None) -> str:
    """ text key of the state column: not on the bus, a reason why it has no value, or found """
    if not found:
        return 'cfg_ow_missing'
    if note:
        return NOTE_KEYS.get(str(note), 'cfg_ow_err_io')
    return 'cfg_ow_found_yes'


def check_timer(text) -> tuple:
    """ -> (seconds or None, errors) """
    low, high = LOOP_TIMER_LIMITS
    try:
        value = int(str(text).strip())
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        return None, [('loop_timer', 'cfg_err_number', ('cfg_ow_timer', low, high))]
    return value, []
