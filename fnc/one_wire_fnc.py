import errno
import logging
import re
import threading

from cfg.constant import ONE_WIRE_PATH
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.file_fnc import get_str_fm_file
from fnc.os_fnc import is_linux, path_exists


# W1: measured values live here (runtime only), not in the config ('device_value' of
# 1wire_cfg is no longer written, so readings do not end up in the autosave).
_VALUES = {}                # {text variable: value str}
_VALUES_LOCK = threading.Lock()

# A sensor is a directory below ONE_WIRE_PATH named <family>-<serial>, hex digits (e.g. '28-0000075e3b4f').
# device_path comes from the config: anything else ('../', '/', other names) is never read (SECURITY-58 L5).
_DEVICE_ID = re.compile(r'^[0-9a-fA-F]{2}-[0-9a-fA-F]{1,16}\Z')      # \Z: '$' lets a trailing '\n' through
_BAD_IDS_LOGGED = set()


def set_1wire_value(text_var: str, value):
    with _VALUES_LOCK:
        if value is None:
            _VALUES.pop(text_var, None)
        else:
            _VALUES[text_var] = str(value)


def get_1wire_value(text_var: str):
    """ last measured value (str) of a text variable, None before the first reading """
    with _VALUES_LOCK:
        return _VALUES.get(text_var)


def clear_1wire_values():
    with _VALUES_LOCK:
        _VALUES.clear()


def is_1wire_device():
    if not is_linux():
        return False
    return path_exists(ONE_WIRE_PATH)

def get_all_1wire_paths():
    wire_dev = get_str_fm_file(ONE_WIRE_PATH + '/w1_master_slaves').split('\n')[:-1]
    if not wire_dev:
        return []
    return wire_dev

def get_max_1wire():
    try:
        return int(get_str_fm_file(ONE_WIRE_PATH + '/w1_master_max_slave_count').split('\n')[0])
    except (ValueError, IndexError, AttributeError, TypeError):
        return 0


def is_1wire_device_id(device_path) -> bool:
    """ True for a sensor name as the 1-Wire bus lists it: <family>-<serial>, hex digits only """
    return isinstance(device_path, str) and bool(_DEVICE_ID.match(device_path))


# R83 (GCV-24/25): why a sensor has no value. '' = a valid reading.
W1_OK = ''
W1_MISSING = 'missing'      # the device is gone from the bus (no temperature/w1_slave file)
W1_CRC = 'crc'              # w1_slave says 'crc=.. NO'
W1_EIO = 'eio'              # reading failed with EIO - the kernel's answer to a CRC error on 'temperature'
W1_IO = 'io'                # any other OSError (rights, bus gone while reading)
W1_POWER_ON = 'power_on'    # 85.000 °C, the DS18B20 power-on/reset value, not (yet) confirmed
W1_BAD = 'bad'              # the file holds no number
W1_REASONS = (W1_MISSING, W1_CRC, W1_EIO, W1_IO, W1_POWER_ON, W1_BAD)

# 85.000 °C is the scratchpad value after power-on or a reset: a conversion that did not run. It counts only
# when the sensor was already near 85 °C before, or when it comes POWER_ON_REPEAT times in a row (a real 85).
POWER_ON_MILLI = 85000
POWER_ON_REPEAT = 3
POWER_ON_NEAR = 5.0         # °C: a last valid value this close to 85 makes 85.0 plausible
_W1_STATE = {}              # {device id: (last valid °C or None, 85.000 readings in a row)}
_W1_STATE_LOCK = threading.Lock()
_W1_STATE_MAX = 200


def clear_1wire_state():
    with _W1_STATE_LOCK:
        _W1_STATE.clear()


def _power_on_ok(device_id: str, milli: int) -> bool:
    """ False: an 85.000 °C reading to drop. Both readers (SensorManager, onewire.sensors) count here. """
    with _W1_STATE_LOCK:
        if device_id not in _W1_STATE and len(_W1_STATE) >= _W1_STATE_MAX:
            _W1_STATE.clear()
        last, row = _W1_STATE.get(device_id, (None, 0))
        if milli != POWER_ON_MILLI:
            _W1_STATE[device_id] = (milli / 1000.0, 0)
            return True
        row += 1
        ok = row >= POWER_ON_REPEAT or (last is not None and abs(last - 85.0) <= POWER_ON_NEAR)
        _W1_STATE[device_id] = (85.0 if ok else last, row)
        return ok


def _parse_w1_slave(text: str):
    """ (milli °C or None, reason) of a w1_slave file: '.. crc=xx YES' / '.. t=21500' """
    lines = (text or '').split('\n')
    if not lines[0].rstrip().endswith('YES'):
        return None, W1_CRC if 'crc=' in lines[0] else W1_BAD
    try:
        return int(lines[1].rsplit('t=', 1)[1].strip()), W1_OK
    except (IndexError, ValueError):
        return None, W1_BAD


def _w1_log(device_id: str, reason: str, detail=''):
    log_throttled(logger, logging.WARNING, ('1wire', device_id, reason),
                  f"1-Wire: sensor {device_id}: no value ({reason}{': ' + detail if detail else ''})")


def read_1wire(device_id: str, base: str = None):
    """ (°C rounded to 0.1 or None, reason) of one sensor; never raises (R83 GCV-24: one bad sensor must not
    stop the others). base: the bus directory (tests: a tmp tree), default ONE_WIRE_PATH. """
    milli, reason = read_1wire_milli(device_id, base)
    return (None if milli is None else round(milli / 1000.0, 1)), reason


def read_1wire_milli(device_id: str, base: str = None):
    """ (milli °C or None, reason), see read_1wire """
    if not is_1wire_device_id(device_id):
        name = repr(device_id)[:80]                  # any type from the config, also unhashable ones
        if name not in _BAD_IDS_LOGGED and len(_BAD_IDS_LOGGED) < 100:
            _BAD_IDS_LOGGED.add(name)
            logger.warning(f"1-Wire: sensor name {name} is not a 1-Wire device id - not read")
        return None, W1_BAD
    if base is None:
        if not is_1wire_device():
            return None, W1_MISSING
        base = ONE_WIRE_PATH
    try:
        text = get_str_fm_file(f'{base}/{device_id}/temperature')
        if text is None:                             # older kernels: only w1_slave
            slave = get_str_fm_file(f'{base}/{device_id}/w1_slave')
            if slave is None:
                return None, W1_MISSING
            milli, reason = _parse_w1_slave(slave)
        else:
            try:
                milli, reason = int(text.split('\n')[0]), W1_OK
            except (ValueError, IndexError):
                milli, reason = None, W1_BAD
    except OSError as ex:
        reason = W1_EIO if ex.errno == errno.EIO else W1_IO
        _w1_log(device_id, reason, type(ex).__name__)
        return None, reason
    if milli is None:
        _w1_log(device_id, reason)
        return None, reason
    if not _power_on_ok(device_id, milli):
        _w1_log(device_id, W1_POWER_ON)
        return None, W1_POWER_ON
    return milli, W1_OK


def get_1wire_temperature(device_path: str):
    """ (°C, °F) or () - see read_1wire for the reason """
    tempData, _reason = read_1wire_milli(device_path)
    if tempData is None:
        return ()
    """Source: https://st-page.de/2018/01/20/tutorial-raspberry-pi-temperaturmessung-mit-ds18b20/"""
    tempCelsius = round(float(tempData) / 1000, 1)
    # tempKelvin = 273 + float(tempData) / 1000
    tempFahrenheit = round(float(tempData) / 1000 * 9.0 / 5.0 + 32.0, 1)
    return float(tempCelsius), float(tempFahrenheit)

def oneWire_task():
    if not is_1wire_device():
        return
    sensor_cfg = POPT_CFG.get_1wire_sensor_cfg()
    if not sensor_cfg:
        return
    for textVar, sens_cfg in sensor_cfg.items():
        sens_cfg: dict
        sens_id = sens_cfg.get('device_path', '')
        if not sens_id:
            continue
        try:
            set_1wire_value(textVar, get_1wire_temperature(sens_id)[0])
        except IndexError:
            logger.warning(f"oneWire_task: IndexError: {textVar}")
            logger.warning(f"oneWire_task: IndexError: {sens_cfg}")
            continue

