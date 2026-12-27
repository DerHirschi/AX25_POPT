"""
PRP_GPIO.md section 9: the interface to the GPIO side. DEV-Direwolf builds it as poptGPIO/remote_gpio.py; until
then get_backend() gives None and the service answers NO_DEVICE. Tk-free.

A backend is any object with these functions (called from the hub thread or the CLI; fast, or waiting at most
2 s on the GPIO hardware thread; an exception counts as BUSY, never as switched):

    layout() -> proto.Layout        released pins: READ_MASK, OUT_MASK, SET_MASK (the sysop's releases, before the
                                    rights of a caller), PinLimit per switchable pin (REST = start value of
                                    gpio_cfg), released sensors, names (printable, <= 8 B)
    state() -> (level, valid, age_s, [(pin, left_s)])      masks of the snapshot, running deadlines
    set_pins(entries, call, way) -> [(pin, result, level)] entries [(pin, value, dur_s)] the service has checked
                                    against SET_MASK and MAX_ON_S; the GPIO side checks the collisions
                                    (edge_service.remote_conflicts -> CONFLICT) and writes; level 0/1/None
    pulse(pin, ms, call, way) -> (result, level)          ms checked against MAX_PULSE_MS; MIN_PULSE_MS there
    sensors() -> (age_s, [(idx, value or None, stale)])   last values of the released sensors, no read on demand

The audit is written by the caller (service or CLI) from what these functions give back.
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

_FUNCTIONS = ('layout', 'state', 'set_pins', 'pulse', 'sensors')


def usable(obj) -> bool:
    return obj is not None and all(callable(getattr(obj, name, None)) for name in _FUNCTIONS)


def get_backend(core=None):
    """ the GPIO side of this station, or None (not built yet, no GPIO device, import error) """
    try:
        from poptGPIO import remote_gpio
    except ImportError:
        return None
    try:
        get = getattr(remote_gpio, 'get_remote_gpio', None)
        obj = get(core) if callable(get) else remote_gpio
    except Exception as ex:      # fail closed: no backend means NO_DEVICE, nothing is switched
        log_throttled(logger, logging.WARNING, ('prp_gpio_backend', type(ex).__name__),
                      f"PRP GPIO: GPIO side not ready ({type(ex).__name__})")
        return None
    return obj if usable(obj) else None
