from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger
from poptGPIO.gpio_backend import select_backend
from poptGPIO.gpio_worker import GpioWorker
from poptGPIO.poptGPIO_fnc import PIN_VALUE_DEFAULT
from poptGPIO.poptGPIO_fnc import GPIO_DXAlarmOUT, GPIO_ConnAlarmOUT, GPIO_PMSAlarmOUT, GPIO_APRS_PMAlarmOUT, \
    GPIO_SYSOP_AlarmOUT


def _level(pin_conf: dict, value: bool) -> bool:
    """ logical value -> physical level (polarity) """
    value = bool(value)
    if not pin_conf.get('polarity_high', 1):
        return not value
    return value


class poptGPIO_main:
    def __init__(self, port_handler):
        self._logTag = 'poptGPIO: '
        logger.info(self._logTag + "Init")
        self._portHandler = port_handler
        # S1/A2: the access method is chosen once at start (pinctrl, sysfs with chip base);
        # all hardware access runs in the hardware thread of the worker (G1).
        self._backend, backend_text = select_backend()
        if self._backend is None:
            logger.warning(self._logTag + f"No GPIO Device found ! {backend_text}")
            logger.warning(self._logTag + "Init failed !")
            raise IOError('No GPIO Device found !')
        logger.info(self._logTag + backend_text)
        self._is_pinctrl = self._backend.name == 'pinctrl'
        self._worker = GpioWorker(self._backend)

        ##################################
        self._is_pms_alarm      = False
        self._is_aprs_alarm     = False
        self._is_sysop_alarm    = False
        #self._is_custom_cli_cmd = {}
        ##################################
        self._gpio_conf = POPT_CFG.get_gpio_cfg()
        ##################################
        self._pin_cfg = {}
        self._init_fm_conf()
        ##################################
        self._FNC_TAB = dict(
            dx_alarm        =GPIO_DXAlarmOUT,
            conn_alarm      =GPIO_ConnAlarmOUT,
            pms_alarm       =GPIO_PMSAlarmOUT,
            aprs_alarm      =GPIO_APRS_PMAlarmOUT,
            sysop_alarm     =GPIO_SYSOP_AlarmOUT,
            #custom_cli_cmd  =GPIO_CUSTOM_CLI_CMD,
        )
        self._gpio_task_q = []          # [(pin_name, task)] - at most one entry per pin (G2)
        self._gpio_tasks  = {}
        self._init_tasker_fm_conf()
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

    def _init_tasker_fm_conf(self):
        logger.info(self._logTag + "Init Tasker fm Config..")
        for pin_name, pin_cfg in self._pin_cfg.items():
            # pin_fnc_cfg: dict = pin_cfg.get('function_cfg', {})
            pin_fnc_name = pin_cfg.get('task_name', '')
            pin_fnc = self._FNC_TAB.get(pin_fnc_name, None)
            if pin_fnc is not None:
                try:
                    self._gpio_tasks[pin_name] = pin_fnc(gpio=self, pin_cfg=pin_cfg)
                except AttributeError as e:
                    logger.error(self._logTag + f"{e}")
                    continue
        logger.info(self._logTag + "Init Tasker fm Config..Done !")

    def reinit_gpio(self):
        logger.info(self._logTag + "ReInit..")
        self.close_gpio_pins()

        self._gpio_conf = POPT_CFG.get_gpio_cfg()
        self._worker = GpioWorker(self._backend)       # a thread cannot be started twice
        ##################################
        self._pin_cfg = {}
        self._init_fm_conf()
        ##################################
        self._gpio_task_q = []
        self._gpio_tasks  = {}
        self._init_tasker_fm_conf()
        self._worker.start()
        logger.info(self._logTag + "ReInit done..")

    #####################################################################
    def gpio_tasker_q(self):
        if not self._gpio_task_q:
            return False
        _pin_name, task = self._gpio_task_q.pop(0)
        task()
        return True

    def gpio_tasker(self):
        """ Called fm PortHandler 0.5 sec """
        for pin_name, pin_fnc in dict(self._gpio_tasks).items():
            if hasattr(pin_fnc, 'gpioFNC_get_e_state'):
                if pin_fnc.gpioFNC_get_e_state():
                    del self._gpio_tasks[pin_name]
                    continue
            else:
                del self._gpio_tasks[pin_name]
                continue
            if hasattr(pin_fnc, 'gpioFNC_tasker'):
                # G2: one pending task per pin. The queue is drained one task per core loop
                # (0.1 s with GUI, 0.25 s without); appending every 0.5 s per pin let it grow
                # without bound from 3 pins on (6 with GUI).
                if not any(name == pin_name for name, _task in self._gpio_task_q):
                    self._gpio_task_q.append((pin_name, pin_fnc.gpioFNC_tasker))
            else:
                del self._gpio_tasks[pin_name]
                continue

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
        if pin_name not in self._pin_cfg:
            logger.error(self._logTag + f"{pin_name} not in Config")
            raise IOError(f"{pin_name} not in Config")
        return self._worker.write(pin_id, _level(self._pin_cfg.get(pin_name, {}), val))

    def get_pin_level(self, pin_id: int):
        """ physical level from the snapshot, None if unknown (GPIO settings tab) """
        return self._worker.read(pin_id)

    def get_snapshot(self):
        """ {pin: {'level', 'dir_in', 'time'}} physical levels of all set up pins """
        return self._worker.snapshot()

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
    # get Alarms
    def get_pms_alarm(self):
        return bool(self._is_pms_alarm)

    def get_aprs_alarm(self):
        return bool(self._is_aprs_alarm)

    def get_sysop_alarm(self):
        return bool(self._is_sysop_alarm)

    #####################################################################
    # set Alarms
    def set_pms_alarm(self, alarm: bool):
        self._is_pms_alarm = bool(alarm)

    def set_aprs_alarm(self, alarm: bool):
        self._is_aprs_alarm = bool(alarm)

    def set_sysop_alarm(self, alarm: bool):
        self._is_sysop_alarm = bool(alarm)

    #####################################################################
    def _reset_outputs(self):
        """ G5: set every output pin that was set up back to its rest value (config 'value', the
        state it got at init) before PoPT ends, so an alarm LED/relay does not stay on.
        Pin option 'reset_on_close': False keeps the last state. """
        for pin_name, pin_conf in dict(self._pin_cfg).items():
            if pin_conf.get('pin_dir_in', False):
                continue
            if not pin_conf.get('reset_on_close', True):
                continue
            rest = pin_conf.get('value', PIN_VALUE_DEFAULT)
            if rest is None:
                continue
            try:
                ok = self.set_pin_val(pin_conf.get('pin', 0), bool(rest))
            except IOError as e:
                ok = False
                logger.error(f"{self._logTag}reset {pin_name}: {e}")
            if not ok:
                logger.warning(self._logTag + f"CLosing GPIO - {pin_name}: rest value not set")

    def close_gpio_pins(self):
        logger.info(self._logTag + "CLosing GPIO")
        self._gpio_task_q = []
        self._gpio_tasks  = {}
        # queued writes are done first; then the rest values are set directly (G5)
        self._worker.stop()
        self._reset_outputs()
        for pin_name, pin_conf in dict(self._pin_cfg).items():
            pin = pin_conf.get('pin', 0)
            if pin and not self._worker.release_pin(pin):
                logger.error(self._logTag + f"CLosing GPIO - pin:{pin}: release failed")
        logger.info(self._logTag + f"CLosing GPIO done ! ({self._backend.info()})")
        return True
