from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger
from poptGPIO.gpio_backend import select_backend
from poptGPIO.gpio_worker import GpioWorker
from poptGPIO.pin_check import pin_warnings
from poptGPIO.edge_service import dcd_users, yield_pins     # P99 B: one helper for the lines of DCD and automation
from poptGPIO.poptGPIO_fnc import PIN_VALUE_DEFAULT


def _level(pin_conf: dict, value: bool) -> bool:
    """ logical value -> physical level (polarity) """
    value = bool(value)
    if not pin_conf.get('polarity_high', 1):
        return not value
    return value


class GpioNotConfigured(IOError):
    """ No GPIO device and no pin configured: GPIO is simply off (most computers). A subclass of
    IOError, so callers that catch IOError keep working; the core logs it only as DEBUG. """


def has_configured_pins(gpio_cfg) -> bool:
    """ True if the GPIO settings have at least one pin entry with a pin number """
    for name, pin_conf in dict(gpio_cfg or {}).items():
        if str(name).startswith('pin_') and isinstance(pin_conf, dict) and pin_conf.get('pin'):
            return True
    return False


class poptGPIO_main:
    def __init__(self, port_handler):
        self._logTag = 'poptGPIO: '
        logger.info(self._logTag + "Init")
        self._portHandler = port_handler
        # S1/A2: the access method is chosen once at start (pinctrl, sysfs with chip base);
        # all hardware access runs in the hardware thread of the worker (G1).
        self._backend, backend_text = select_backend()
        if self._backend is None:
            # LOGS>PLAN-AUTOMATION-1: without pins one INFO line; with pins one WARNING
            if not has_configured_pins(POPT_CFG.get_gpio_cfg()):
                logger.info(self._logTag + "no GPIO device, GPIO off")
                raise GpioNotConfigured('no GPIO device, GPIO off')
            logger.warning(self._logTag + f"No GPIO Device found ! {backend_text}")
            raise IOError('No GPIO Device found !')
        logger.info(self._logTag + backend_text)
        self._is_pinctrl = self._backend.name == 'pinctrl'
        self._worker = GpioWorker(self._backend)
        self._reinit_cfg = None         # new pin config, applied by the next gpio_tasker() (S4)
        # DEV-Automation S4c: the alarm outputs ('task_name') are rules of the rule core
        # (automation/manager.py). It rebuilds them when cfg_generation changes.
        self.cfg_generation = 1
        self._closed = False

        # S4d2: the alarm flags (PMS, APRS, sysop bell) live in the rule core (set_alarm via core_api)
        ##################################
        self._gpio_conf = POPT_CFG.get_gpio_cfg()
        ##################################
        self._pin_cfg = {}
        self._init_fm_conf()
        ##################################
        self._worker.start()

        logger.info(self._logTag + "Init done..")

    def _init_fm_conf(self):
        logger.info(self._logTag + "Init Pins fm Config..")
        for att_name, value in self._gpio_conf.items():
            if att_name.startswith('pin_'):
                if not self._setup_pin(value):
                    logger.error(self._logTag + "Init Pins fm Config")
                    logger.error(self._logTag + f"{att_name} > {value}")
                    continue
                # time.sleep(0.05)
                self._pin_cfg[att_name] = value
                logger.info(self._logTag + f"{att_name} init successful! ({self._backend.info()})")
        logger.info(self._logTag + "Init Pins fm Config.. Done !")

    def reinit_gpio(self):
        """ New pin configuration (GPIO settings "Save"/"OK"). Only asks for it: the next
        gpio_tasker() in the core loop swaps the tasks and hands the hardware part to the
        hardware thread, without waiting (review R18 S4). """
        logger.info(self._logTag + "ReInit requested")
        self._reinit_cfg = POPT_CFG.get_gpio_cfg()
        return True

    def _apply_reinit(self):
        """ core loop: swap the configuration; the hardware thread sets rest values of the old
        outputs, frees old pins and sets up the new ones in one queued step """
        new_cfg, self._reinit_cfg = self._reinit_cfg, None
        logger.info(self._logTag + "ReInit..")
        rest = self._rest_levels()
        self._gpio_conf = new_cfg
        self._pin_cfg = {}
        pins = {}
        for att_name, pin_conf in dict(new_cfg or {}).items():
            if not att_name.startswith('pin_'):
                continue
            pin = pin_conf.get('pin', 0)
            if not pin:
                logger.error(self._logTag + f"ReInit: {att_name} without pin number")
                continue
            dir_in = bool(pin_conf.get('pin_dir_in', False))
            value = pin_conf.get('value', PIN_VALUE_DEFAULT)
            level = _level(pin_conf, value) if (value is not None and not dir_in) else None
            pins[pin] = (dir_in, level)
            self._pin_cfg[att_name] = pin_conf
        yield_pins(pins)            # P99 B: a GPIO DCD input on one of them gives the line up (its port: dw_lines)
        self._worker.apply(rest, pins)
        self.cfg_generation += 1
        logger.info(self._logTag + f"ReInit done.. ({len(pins)} pins to the hardware thread)")

    #####################################################################
    def gpio_tasker(self):
        """ Called fm the core tasker every 0.5 sec: applies a new pin configuration. The alarm
        outputs run as rules in the rule core (automation/manager.py, DEV-Automation S4c). """
        if self._reinit_cfg is not None and not self._closed:
            self._apply_reinit()
        self._worker.expire_due()       # R72: end times when the hardware thread does not run (it ends them itself)

    #####################################################################
    def init_pin(self, pin_conf:dict):
        pin = pin_conf.get('pin', 0)
        pin_name = f"pin_{pin}"
        if not pin:
            logger.error(self._logTag + "_setup_pin: No Pin (Pin = 0)")
            return False
        if pin_name in self._pin_cfg:
            logger.warning(self._logTag + f"{pin_name} already in Config")
            return False
        try:
            dcd = dcd_users(pin, POPT_CFG.get_port_CFGs())
        except Exception as ex:     # port configs not readable: the automation keeps its priority (DCD yields)
            logger.warning(self._logTag + f"{pin_name}: DCD inputs not checked: {ex!r}")
            dcd = []
        if dcd:                     # P99 B: the GPIO DCD input of a port; the pin setup refuses it (no take over)
            logger.warning(self._logTag + f"{pin_name}: refused, DCD input of {', '.join(dcd)}")
            return False
        if not self._setup_pin(pin_conf):
            return False
        self._pin_cfg[pin_name] = pin_conf
        return True

    def _setup_pin(self, pin_conf: dict):
        pin = pin_conf.get('pin', 0)
        if not pin:
            logger.error(self._logTag + "_setup_pin: No Pin (Pin = 0)")
            return False
        pin_dir_in = bool(pin_conf.get('pin_dir_in', False))
        value = pin_conf.get('value', PIN_VALUE_DEFAULT)
        level = None
        if value is not None and not pin_dir_in:
            level = _level(pin_conf, value)
        if not self._worker.setup_pin(pin, pin_dir_in, level):
            logger.error(self._logTag + f"_setup_pin: pin {pin} ({self._backend.info()})")
            return False
        return True

    #####################################################################
    def get_pin_val(self, pin_id: int):
        """ logical value from the snapshot of the hardware thread (no hardware access) """
        pin_name = f"pin_{pin_id}"
        if pin_name not in self._pin_cfg:
            logger.error(self._logTag + f"{pin_name} not in Config")
            raise IOError(f"{pin_name} not in Config")
        ret = self._worker.read(pin_id)
        if ret is None:
            return None
        return _level(self._pin_cfg.get(pin_name, {}), ret)

    def set_pin_val(self, pin_id: int, val: bool):
        """ queues the write for the hardware thread and returns at once """
        pin_name = f"pin_{pin_id}"
        if self._closed:
            raise IOError("GPIO closed")
        if pin_name not in self._pin_cfg:
            logger.error(self._logTag + f"{pin_name} not in Config")
            raise IOError(f"{pin_name} not in Config")
        return self._worker.write(pin_id, _level(self._pin_cfg.get(pin_name, {}), val))

    def timed_write(self, pin_id: int, val: bool, dur_s=None, pulse: bool = False):
        """ R72 remote GPIO (poptGPIO/remote_gpio.py): logical val now, back to the rest value (the pin's start
        value 'value') after dur_s in the hardware thread itself (GpioWorker.write_until); pulse: back to the
        level before it. -> (written, logical level read back or None); TimeoutError: no answer in 2 s """
        pin_name = f"pin_{pin_id}"
        if self._closed:
            raise IOError("GPIO closed")
        pin_conf = self._pin_cfg.get(pin_name)
        if pin_conf is None:
            raise IOError(f"{pin_name} not in Config")
        rest = pin_conf.get('value', PIN_VALUE_DEFAULT)
        if rest is None:
            raise IOError(f"{pin_name}: no start value (no rest value)")
        ok, back = self._worker.write_until(pin_id, _level(pin_conf, val), dur_s, _level(pin_conf, rest), pulse)
        return ok, (None if back is None else _level(pin_conf, back))

    def times_left(self) -> dict:
        """ {pin: seconds left} of the running remote times and pulses (hardware thread) """
        return self._worker.times_left()

    def clear_times(self, pins=None) -> list:
        return self._worker.clear_times(pins)

    def get_pin_level(self, pin_id: int):
        """ physical level from the snapshot, None if unknown (GPIO settings tab) """
        return self._worker.read(pin_id)

    def get_snapshot(self):
        """ {pin: {'level', 'dir_in', 'time'}} physical levels of all set up pins """
        return self._worker.snapshot()

    def check_pin(self, pin_id: int) -> list:
        """ [(kind, detail)] why taking this pin may break a bus or a device ('bus', 'alt',
        'busy'); [] if nothing is known against it. Pin setup window: ask before init_pin.
        The live part (ALT function, holder) is read in the hardware thread. """
        state = self._worker.call(self._backend.pin_state, int(pin_id)) or {}
        out = pin_warnings(int(pin_id), state)
        try:            # P99 B: the GPIO DCD input of a port (it gives the pin up and falls back to dw_lines)
            out += [('dcd', who) for who in dcd_users(int(pin_id), POPT_CFG.get_port_CFGs())]
        except Exception as ex:
            logger.warning(self._logTag + f"check_pin {pin_id}: DCD inputs not checked: {ex!r}")
        return out

    def pin_live(self, pin_id: int):
        """ R72 remote GPIO: what the kernel shows for the pin now - 'gpio' (plain in/out), its ALT function
            ('a0 PWM0'), None = not known (no pinctrl, error, no answer: the caller locks fail closed). Read only,
            in the CALLER's thread (up to 2 s per way): pinctrl / raspi-gpio / debugfs never touch a GPIO line, and
            in the hardware thread they would hold up the emergency brake of the remote times (write_until) """
        live = getattr(self._backend, 'pin_live', None)
        try:
            res = live(int(pin_id)) if callable(live) else None     # one read of all ways
        except Exception as ex:     # not readable: the caller locks fail closed
            logger.warning(self._logTag + f"pin {pin_id}: live state not read ({type(ex).__name__})")
            res = None
        if not isinstance(res, tuple) or len(res) != 2 or res[0] is not True:
            return None
        return str(res[1]) if res[1] else 'gpio'

    def get_backend_info(self):
        return self._backend.info()

    #####################################################################
    def is_pinctrl(self):
        return bool(self._is_pinctrl)

    def get_gpioPH(self):
        return self._portHandler

    def get_gpio_conf(self):
        return self._gpio_conf

    def get_pin_conf(self):
        return self._pin_cfg

    #####################################################################
    def _rest_levels(self) -> dict:
        """ G5: {pin: physical rest level} of every output that was set up (config 'value', the
        state it got at init), so an alarm LED/relay does not stay on.
        Pin option 'reset_on_close': False keeps the last state. """
        out = {}
        for pin_name, pin_conf in dict(self._pin_cfg).items():
            if pin_conf.get('pin_dir_in', False):
                continue
            if not pin_conf.get('reset_on_close', True):
                continue
            rest = pin_conf.get('value', PIN_VALUE_DEFAULT)
            pin = pin_conf.get('pin', 0)
            if rest is None or not pin:
                continue
            out[pin] = _level(pin_conf, rest)
        return out

    def close_gpio_pins(self):
        """ End of GPIO (PoPT ends): stop the tasks, rest values for sure (review R18 S3), free the
        pins. Blocks until the rest values are set (only at the end, not in the core loop). """
        logger.info(self._logTag + "CLosing GPIO")
        self._closed      = True            # no more writes (rules, CLI) after the rest values
        self._reinit_cfg  = None
        if not self._worker.shutdown(self._rest_levels()):
            logger.warning(self._logTag + "CLosing GPIO - not all rest values set")
        for pin_name, pin_conf in dict(self._pin_cfg).items():
            pin = pin_conf.get('pin', 0)
            if pin and not self._worker.release_pin(pin):
                logger.error(self._logTag + f"CLosing GPIO - pin:{pin}: release failed")
        logger.info(self._logTag + f"CLosing GPIO done ! ({self._backend.info()})")
        return True
