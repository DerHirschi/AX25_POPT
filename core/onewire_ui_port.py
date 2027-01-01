"""
R58 (KOORDINATION>CONFIG-87, plan C 1): facade area onewire - the 1-Wire bus of the core's computer for the
1-Wire settings page and the settings window (before, the GUI read the bus of its own computer: wrong for a
remote GUI).

    onewire.available   query, fast: bool, the core's computer has a 1-Wire bus (the settings window shows the
                        1-Wire tab only then)
    onewire.sensors     query, slow (reading a DS18B20 takes ~1 s each): {'readings': {device path: °C as str or
                        None}, 'max': max sensors of the bus master, 'error': '' or the reason the read failed
                        (no rights on the bus, module missing - AP-10 B9), 'notes': {device path: why it has
                        no value: 'crc', 'eio', 'io', 'power_on', 'missing', 'bad' (R83 GCV-24/25)}}

operator; read only, no argument from the client (the device paths come from the bus, never from the caller).
Network clients (Fern-GUI) may ask too (SECURITY>CONFIG-36): a failed read is logged throttled (one line per
reason and minute), and onewire.sensors reads the bus at most once per CACHE_S and never twice at a time - a
caller while a read runs does not wait: it gets the last answer (or 'busy'), so no client fills the slow pool
(SECURITY>CONFIG-37). At most MAX_SENSORS
readings. Owner: DEV-Config.
Tk-free (Python >= 3.8).
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.queries import query

MAX_SENSORS = 64
CACHE_S = 10.0
_read_lock = threading.Lock()
_last = {}                  # 'at': monotonic time, 'answer': the last answer of onewire.sensors
BUSY = {'readings': {}, 'max': 0, 'error': 'busy: the bus is being read, try again', 'notes': {}}


def read_bus():
    """ ({device path: °C as str or None}, max sensors, {device path: reason}) of this computer's bus; one bad
    sensor gives its reason and the others are read (R83 GCV-24) """
    from fnc.one_wire_fnc import is_1wire_device, get_all_1wire_paths, read_1wire, get_max_1wire
    if not is_1wire_device():
        return {}, 0, {}
    readings, notes = {}, {}
    for path in get_all_1wire_paths()[:MAX_SENSORS]:
        try:
            value, reason = read_1wire(path)
        except Exception as ex:                      # noqa: BLE001 - one sensor never empties the page
            value, reason = None, type(ex).__name__
        readings[str(path)] = None if value is None else str(value)
        if reason:
            notes[str(path)] = str(reason)[:40]
    return readings, int(get_max_1wire()), notes


def read_result(read=None) -> dict:
    """ the answer of onewire.sensors: a failing read gives its reason - logged once per read - instead of looking
    like "no sensor" (AP-10 B9) """
    try:
        readings, max_sensors, *more = (read or read_bus)()
        notes = dict(more[0]) if more and isinstance(more[0], dict) else {}
    except Exception as ex:
        error = f'{type(ex).__name__}: {ex}'
        log_throttled(logger, logging.WARNING, ('onewire_read', type(ex).__name__),
                      f'1-Wire settings: reading the bus failed: {error}')
        return {'readings': {}, 'max': 0, 'error': error, 'notes': {}}
    readings = dict(list(dict(readings).items())[:MAX_SENSORS])
    return {'readings': readings, 'max': int(max_sensors or 0), 'error': '',
            'notes': {p: n for p, n in notes.items() if p in readings}}


def cached_read(read=None, clock=time.monotonic) -> dict:
    """ read_result at most once per CACHE_S; a caller while a read runs gets the last answer at once (or BUSY) """
    if not _read_lock.acquire(blocking=False):
        last = _last.get('answer')
        return _copy(last) if last else dict(BUSY, readings={})
    try:
        now = clock()
        if _last and now - _last['at'] < CACHE_S:
            return _copy(_last['answer'])
        answer = read_result(read)
        _last.update(at=clock(), answer=answer)
        return _copy(answer)
    finally:
        _read_lock.release()


def _copy(answer: dict) -> dict:
    return dict(answer, readings=dict(answer.get('readings') or {}), notes=dict(answer.get('notes') or {}))


def bus_available() -> bool:
    from fnc.one_wire_fnc import is_1wire_device
    try:
        return bool(is_1wire_device())
    except OSError:
        return False


@query('onewire.available', role='operator', local_only=False, args={})
def _available(core):
    """ bool: the core's computer has a 1-Wire bus """
    return bus_available()


@query('onewire.sensors', role='operator', local_only=False, slow=True, args={})
def _sensors(core):
    """ {'readings': {device path: °C or None}, 'max': int, 'error': str} of the core's bus """
    return cached_read()
