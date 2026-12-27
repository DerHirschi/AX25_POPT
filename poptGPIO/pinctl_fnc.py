"""
pinctrl helpers of the GPIO settings page (gui/settings/guiGPIO_Settings.read_pin): read a pin's function and level
with the Raspberry Pi tool `pinctrl`. No shell: fixed argument lists, a timeout (KOORDINATION 27.12., R72 Fund 3).

    get_pinctrl_pin_info(pin) -> (level, function, option) | None
        level     True / False (hi / lo)
        function  'in', 'out' (plain GPIO), 'none' (no function), 'alt' (an ALT function such as I2C or SPI:
                  its own state, not an error)
        option    the two letters before '|' (pull: 'pu', 'pd', 'pn') as pinctrl prints them

Example answers of `pinctrl get N`:  "17: op dh pn | hi // GPIO17 = output"  "2: a0 pu | hi // GPIO2 = SDA1"
"""
import logging
import re
import shutil
import subprocess

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

LOGGER_TAG = 'PINCTRL: '
TIMEOUT_S = 2.0
_LINE = re.compile(r'^\s*(\d+):\s*(\S+)(.*?)\|\s*(hi|lo)\b')
_FUNCTIONS = {'ip': 'in', 'op': 'out', 'no': 'none'}


def _run(args, run=None):
    """ -> (return code, stdout) of pinctrl with these arguments; (None, '') without pinctrl or on any error """
    if not shutil.which('pinctrl'):
        return None, ''
    try:
        proc = (run or subprocess.run)(['pinctrl'] + [str(a) for a in args], stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, universal_newlines=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.SubprocessError, ValueError) as ex:
        log_throttled(logger, logging.WARNING, ('pinctrl_run', tuple(args[:1])),
                      LOGGER_TAG + f"pinctrl {' '.join(map(str, args))}: {type(ex).__name__}")
        return None, ''
    return proc.returncode, proc.stdout or ''


def is_pinctrl_device() -> bool:
    """ pinctrl is installed and answers (the Pi's own pin tool) """
    code, _out = _run(['get', '0'])
    return code == 0


def _pin(gpio) -> int:
    pin = int(gpio)
    if not 0 <= pin < 64:
        raise ValueError(f'pin {pin}: 0..63')
    return pin


def parse_pin_info(gpio: int, text: str):
    """ the answer of `pinctrl get gpio` -> (level, function, option) or None (another pin, not readable) """
    m = _LINE.match(text or '')
    if not m or int(m.group(1)) != int(gpio):
        return None
    func = m.group(2)
    if func in _FUNCTIONS:
        func = _FUNCTIONS[func]
    elif re.fullmatch(r'a\d', func):
        func = 'alt'                # I2C, SPI, UART, PWM ...: a state of its own, not an error
    else:
        return None
    opts = m.group(3).split()
    return m.group(4) == 'hi', func, (opts[-1] if opts else '')


def get_pinctrl_pin_info(gpio: int):
    try:
        pin = _pin(gpio)
    except (TypeError, ValueError):
        return None
    code, out = _run(['get', pin])
    if code != 0:
        return None
    info = parse_pin_info(pin, out)
    if info is None:
        log_throttled(logger, logging.WARNING, ('pinctrl_parse', pin),
                      LOGGER_TAG + f"pin {pin}: answer of pinctrl not read")
    return info


def get_pinctrl_val(gpio: int):
    tmp = get_pinctrl_pin_info(gpio)
    return None if tmp is None else bool(tmp[0])


def get_pinctrl_dir(gpio: int):
    tmp = get_pinctrl_pin_info(gpio)
    return None if tmp is None else str(tmp[1])


def set_pinctrl_dir(gpio: int, gpio_dir_in: bool) -> bool:
    """ not used by PoPT (the GPIO part writes through its backend); kept for the module's API, without shell """
    try:
        pin = _pin(gpio)
    except (TypeError, ValueError):
        return False
    return _run(['set', pin, 'ip' if gpio_dir_in is True else 'op'])[0] == 0


def set_pinctrl_val(gpio: int, value: bool) -> bool:
    """ not used by PoPT; only on a plain output (never on an ALT pin), without shell """
    if get_pinctrl_dir(gpio) != 'out':
        return False
    return _run(['set', _pin(gpio), 'dh' if value is True else 'dl'])[0] == 0
