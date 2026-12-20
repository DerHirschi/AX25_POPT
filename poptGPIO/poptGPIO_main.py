from cfg.popt_config import POPT_CFG
from poptGPIO.gpio_fnc import is_gpio_device, set_gpio_dir, setup_gpio, set_gpio_val, close_gpio, get_gpio_val, \
    get_sysfs_gpio_base
from poptGPIO.pinctl_fnc import is_pinctrl_device, set_pinctrl_dir, set_pinctrl_val, get_pinctrl_val
from cfg.logger_config import logger
from poptGPIO.poptGPIO_fnc import PIN_VALUE_DEFAULT
from poptGPIO.poptGPIO_fnc import GPIO_DXAlarmOUT, GPIO_ConnAlarmOUT, GPIO_PMSAlarmOUT, GPIO_APRS_PMAlarmOUT, \
    GPIO_SYSOP_AlarmOUT


class poptGPIO_main:
    def __init__(self, port_handler):
        self._logTag = 'poptGPIO: '
        logger.info(self._logTag + "Init")
        self._portHandler = port_handler
        self._is_pinctrl = is_pinctrl_device()
        if not any((self._is_pinctrl, is_gpio_device())):
            logger.warning(self._logTag + f"No GPIO Device found !")
            logger.warning(self._logTag + "Init failed !")
            raise IOError('No GPIO Device found !')
        if not self._is_pinctrl:
            self._warn_sysfs_base()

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

        logger.info(self._logTag + "Init done..")

    def _warn_sysfs_base(self):
        """ G4: since kernel 6.6 the sysfs number of a Pi GPIO is BCM + chip base (mostly 512).
        The config holds BCM numbers, so sysfs access would hit the wrong (or no) line. """
        base = get_sysfs_gpio_base()
        if base:
            logger.warning(self._logTag + f"sysfs GPIO chip base is {base}, not 0 (kernel >= 6.6). "
                                          f"Pin numbers are BCM numbers - sysfs access may fail or hit "
                                          f"other lines. Install 'pinctrl' (Raspberry Pi OS) to use it instead.")

    def _init_fm_conf(self):
        logger.info(self._logTag + "Init Pins fm Config..")
        for att_name, value in self._gpio_conf.items():
            if att_name.startswith('pin_'):
                if not self._setup_pin(value):
                    logger.error(self._logTag + "Init Pins fm Config")
                    logger.error(self._logTag + f"pinctrl: {self._is_pinctrl}")
                    logger.error(self._logTag + f"{att_name} > {value}")
                    continue
                # time.sleep(0.05)
                self._pin_cfg[att_name] = value
                logger.info(self._logTag + f"{att_name} init successful!  pinctrl: {self._is_pinctrl}")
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
        ##################################
        self._pin_cfg = {}
        self._init_fm_conf()
        ##################################
        self._gpio_task_q = []
        self._gpio_tasks  = {}
        self._init_tasker_fm_conf()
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
        self._pin_cfg[pin_name] = pin_conf
        if self._is_pinctrl:
            return self._setup_pinctrl_pin(pin_conf)
        return self._setup_gpio_pin(pin_conf)


    def _setup_pin(self, pin_conf: dict):
        pin = pin_conf.get('pin', 0)
        if not pin:
            logger.error(self._logTag + "_setup_pin: No Pin (Pin = 0)")
            return False

        if self._is_pinctrl:
            return self._setup_pinctrl_pin(pin_conf)
        return self._setup_gpio_pin(pin_conf)

    def _setup_pinctrl_pin(self, pin_conf: dict):
        pin = pin_conf.get('pin', 0)
        pin_dir_in = pin_conf.get('pin_dir_in', False)
        value = pin_conf.get('value', PIN_VALUE_DEFAULT)
        res = set_pinctrl_dir(pin, pin_dir_in)
        # time.sleep(0.05)
        if not res:
            logger.error(self._logTag + f"_setup_pinctrl_pin: {res}")
            return False
        if value is not None and not pin_dir_in:
            if not pin_conf.get('polarity_high', 1):
                value = bool(not value)
            return set_pinctrl_val(pin, value=value)
        return True

    def _setup_gpio_pin(self, pin_conf: dict):
        pin = pin_conf.get('pin', 0)
        pin_dir_in = pin_conf.get('pin_dir_in', False)
        value = pin_conf.get('value', PIN_VALUE_DEFAULT)
        res = setup_gpio(pin)
        if not res:
            logger.error(self._logTag + f"_setup_gpio_pin, setup_gpio(): {res}")
            return False
        res = set_gpio_dir(pin, pin_dir_in)
        # time.sleep(0.05)
        if not res:
            logger.error(self._logTag + f"_setup_gpio_pin, set_gpio_dir(): {res}")
            return False

        if value is not None and not pin_dir_in:
            if not pin_conf.get('polarity_high', 1):
                value = bool(not value)
            return set_gpio_val(pin, value=value)
        return True

    #####################################################################
    def get_pin_val(self, pin_id: int):
        pin_name = f"pin_{pin_id}"
        if pin_name not in self._pin_cfg:
            logger.error(self._logTag + f"{pin_name} not in Config")
            raise IOError(f"{pin_name} not in Config")
        pin_conf = self._pin_cfg.get(pin_name, {})
        if self._is_pinctrl:
            ret = get_pinctrl_val(pin_id)
            # time.sleep(0.03)
            if ret is None:
                return None
            if not pin_conf.get('polarity_high', 1):
                return not ret
            return ret
        ret = get_gpio_val(pin_id)
        # time.sleep(0.03)
        if ret is None:
            return None
        if not pin_conf.get('polarity_high', 1):
            return not ret
        return ret

    def set_pin_val(self, pin_id: int, val: bool):
        pin_name = f"pin_{pin_id}"
        if pin_name not in self._pin_cfg:
            logger.error(self._logTag + f"{pin_name} not in Config")
            raise IOError(f"{pin_name} not in Config")
        pin_conf = self._pin_cfg.get(pin_name, {})
        if self._is_pinctrl:
            if not pin_conf.get('polarity_high', 1):
                val = bool(not val)
            return set_pinctrl_val(gpio=pin_id, value=val)
        if not pin_conf.get('polarity_high', 1):
            val = bool(not val)
        ret = set_gpio_val(gpio=pin_id, value=val)
        # time.sleep(0.03)
        return ret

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
        self._reset_outputs()
        if self._is_pinctrl:
            logger.info(self._logTag + f"CLosing GPIO done ! pinctrl: {self._is_pinctrl}")
            return True
        for pin_name, pin_conf in self._gpio_conf.items():
            pin = pin_conf.get('pin', 0)
            if not pin:
                continue
            res = close_gpio(pin)
            if not res:
                logger.error(self._logTag + f"CLosing GPIO - pin:{pin}: {res}")
                continue
            logger.info(self._logTag + f"CLosing GPIO - pin:{pin}: done!")

        logger.info(self._logTag + "CLosing GPIO done !")
        return True
