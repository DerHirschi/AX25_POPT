"""
R58 (KOORDINATION>CONFIG-87, plan C 1): facade area onewire - the 1-Wire bus of the core's computer for the
1-Wire settings page and the settings window (before, the GUI read the bus of its own computer: wrong for a
remote GUI).

    onewire.available   query, fast: bool, the core's computer has a 1-Wire bus (the settings window shows the
                        1-Wire tab only then)
    onewire.sensors     query, slow (reading a DS18B20 takes ~1 s each): {'readings': {device path: °C as str or
                        None}, 'max': max sensors of the bus master, 'error': '' or the reason the read failed
                        (no rights on the bus, module missing - AP-10 B9)}

operator; read only, no argument from the client (the device paths come from the bus, never from the caller).
Local only for now: opening them to network clients (Fern-GUI) is a decision with DEV-Security (NET_QUERIES of
tests/test_ui_port_s2_security.py). At most MAX_SENSORS readings. Owner: DEV-Config.
Tk-free (Python >= 3.8).
"""
from cfg.logger_config import logger
from core.ui_port.queries import query

MAX_SENSORS = 64


def read_bus():
    """ ({device path: °C as str or None}, max sensors) of this computer's bus """
    from fnc.one_wire_fnc import is_1wire_device, get_all_1wire_paths, get_1wire_temperature, get_max_1wire
    if not is_1wire_device():
        return {}, 0
    readings = {}
    for path in get_all_1wire_paths()[:MAX_SENSORS]:
        try:
            readings[str(path)] = str(get_1wire_temperature(path)[0])
        except (IndexError, TypeError):
            readings[str(path)] = None
    return readings, int(get_max_1wire())


def read_result(read=None) -> dict:
    """ the answer of onewire.sensors: a failing read gives its reason - logged once per read - instead of looking
    like "no sensor" (AP-10 B9) """
    try:
        readings, max_sensors = (read or read_bus)()
    except Exception as ex:
        error = f'{type(ex).__name__}: {ex}'
        logger.warning(f'1-Wire settings: reading the bus failed: {error}')
        return {'readings': {}, 'max': 0, 'error': error}
    return {'readings': dict(list(dict(readings).items())[:MAX_SENSORS]), 'max': int(max_sensors or 0), 'error': ''}


def bus_available() -> bool:
    from fnc.one_wire_fnc import is_1wire_device
    try:
        return bool(is_1wire_device())
    except OSError:
        return False


@query('onewire.available', role='operator', local_only=True, args={})
def _available(core):
    """ bool: the core's computer has a 1-Wire bus """
    return bus_available()


@query('onewire.sensors', role='operator', local_only=True, slow=True, args={})
def _sensors(core):
    """ {'readings': {device path: °C or None}, 'max': int, 'error': str} of the core's bus """
    return read_result()
