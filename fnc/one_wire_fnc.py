import threading

from cfg.constant import ONE_WIRE_PATH
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.file_fnc import get_str_fm_file
from fnc.os_fnc import is_linux, path_exists


# W1: measured values live here (runtime only), not in the config ('device_value' of
# 1wire_cfg is no longer written, so readings do not end up in the autosave).
_VALUES = {}                # {text variable: value str}
_VALUES_LOCK = threading.Lock()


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

def get_1wire_timeout():
    try:
        return int(get_str_fm_file(ONE_WIRE_PATH + '/w1_master_timeout').split('\n')[0])
    except (ValueError, IndexError, AttributeError, TypeError):
        return 0


def get_1wire_temperature(device_path: str):
    if not is_1wire_device():
        return ()
    try:
        tempData = int(get_str_fm_file(f'{ONE_WIRE_PATH}/{device_path}/temperature').split('\n')[0])
    except (ValueError, IndexError, AttributeError, TypeError):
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

