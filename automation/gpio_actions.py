"""
DEV-Automation S4b: the five alarm outputs of the GPIO settings ('task_name' of a pin) as
predefined rules of the rule core (automation/rules.py), and the action executor 'gpio_follow'
that keeps their behaviour: follow the alarm, blink, or pulse for a hold time.

The logic of GpioFollow is the one of poptGPIO_fnc.GPIO_DefaultFNC_OUT, step by step (table test
tests/test_automation_rules_s4b.py runs both side by side). Not wired in yet (S4c).

Old behaviour, per tasker call while the pin has no error:
  task_timer   the task runs at most every task_timer seconds (0 = every call)
  alarm on,  blink > 0 and hold == 0:  toggle every 'blink' seconds
  alarm on,  hold == 0 (no blink):     switch on once and stay on
  alarm on,  hold > 0:                 switch on, after 'hold' seconds off, stay off while the alarm lasts
  alarm off:                           output off (hold state reset unless blinking)
  read or write error:                 the pin task stops until the rules are set up again (GPIO
                                       re-init or restart); logged, and shown to the user (L11):
                                       GpioFollowExecutor.errors() for the GPIO table, on_error once
                                       per pin for a system message
"""
import logging
import time

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

LOG_TAG = 'Automation GPIO: '

# task_name of the GPIO settings -> alarm name of the rule core
ALARM_TASKS = {
    'dx_alarm': 'dx',
    'conn_alarm': 'conn',
    'pms_alarm': 'pms',
    'aprs_alarm': 'aprs',
    'sysop_alarm': 'sysop',
}
BUILTIN_PREFIX = 'gpio_alarm_'


def rules_from_gpio_cfg(gpio_cfg: dict) -> list:
    """ one predefined rule per output pin with an alarm task. Inputs and unknown task names are
    skipped (they had no function before either). The rule ids are fixed, so a later rule editor
    can tell them from own rules ('builtin'). """
    out = []
    for key in sorted(dict(gpio_cfg or {}), key=str):
        pin_cfg = gpio_cfg[key]
        if not str(key).startswith('pin_') or not isinstance(pin_cfg, dict):
            continue
        alarm = ALARM_TASKS.get(pin_cfg.get('task_name', ''))
        pin = pin_cfg.get('pin', 0)
        if alarm is None or not isinstance(pin, int) or not pin or pin_cfg.get('pin_dir_in', False):
            continue
        rid = f"{BUILTIN_PREFIX}{pin_cfg['task_name']}_{pin}"
        out.append({
            'id': rid, 'name': f"{pin_cfg['task_name']} -> GPIO {pin}", 'enabled': True, 'builtin': True,
            'trigger': {'type': 'alarm', 'alarm': alarm},
            'condition': None,
            'actions': [{'type': 'gpio_follow', 'pin': pin,
                         'blink': pin_cfg.get('blink', 0) or 0,
                         'hold': pin_cfg.get('hold_timer', 0),
                         'task_timer': pin_cfg.get('task_timer', 0) or 0,
                         'value': pin_cfg.get('value', False)}],
            'brake': {'min_interval_s': 600, 'max_per_hour': 6},
            'source': 'local',
        })
    return out


class GpioFollow:
    """ state of one gpio_follow action. get_val(pin) -> logical value or None, raises IOError;
    set_val(pin, value) -> truthy on success, raises IOError """

    def __init__(self, action: dict, get_val, set_val, clock=time.time, on_error=None):
        self._on_error = on_error       # fnc(pin, kind 'read'|'write') once, at the first error
        self._get = get_val
        self._set = set_val
        self._clock = clock
        self.pin = action['pin']
        self._task_every = action.get('task_timer', 0) or 0
        self._blink = action.get('blink', 0) or 0
        self._hold = action.get('hold', 0)
        self._is_blink = bool(self._blink) and not bool(self._hold)
        self._task_timer = clock()
        self._hold_timer = clock()
        self._hold_trigger = False, False
        self.error = False
        self.error_kind = ''            # 'read' | 'write' after an error
        self.active = False
        self._write(action.get('value', False))     # init value, as GPIO_DefaultFNC_OUT._setup_gpio

    # ------------------------------------------------------------ hardware
    def _failed(self, kind, text):
        logger.error(LOG_TAG + f"pin {self.pin}: {text}")
        first = not self.error
        self.error, self.error_kind = True, self.error_kind or kind
        if first and self._on_error is not None:
            try:
                self._on_error(self.pin, kind)
            except Exception as ex:     # the message is extra: never break the rule tick
                logger.error(LOG_TAG + f"pin {self.pin}: error message failed: {ex!r}")

    def _read(self):
        try:
            ret = self._get(self.pin)
        except IOError as ex:
            self._failed('read', str(ex))
            return None
        if ret is None:
            self._failed('read', 'no value')
        return ret

    def _write(self, value):
        try:
            ok = self._set(self.pin, value)
        except IOError as ex:
            self._failed('write', str(ex))
            return
        if not ok:
            self._failed('write', 'write failed')

    # ------------------------------------------------------------ logic
    def tick(self):
        if self.error:
            return
        if self._task_every:
            now = self._clock()
            if now <= self._task_timer:
                return
            self._task()
            self._task_timer = self._clock() + self._task_every
            return
        self._task()

    def _task(self):
        state = self.active
        val = self._read()
        if val is None or self.error:
            return
        if self._is_blink and state:
            if self._hold_timer > self._clock():
                return
            self._write(not val)
            self._hold_timer = self._clock() + self._blink
            return
        if not self._is_blink and self._hold is not None and state:
            self._hold_alarm(val)
            return
        if not self._is_blink and self._hold is not None and not state:
            self._hold_trigger = False, False
        if state and not val:
            self._write(True)
            return
        if not state and val:
            self._write(False)

    def _hold_alarm(self, val):
        if self._hold_trigger == (True, True):
            return
        if not self._hold and self._hold_trigger[0]:
            return
        if self._hold_timer > self._clock():
            return
        self._write(not val)
        if self._hold_trigger == (False, False):
            self._hold_trigger = True, False
            self._hold_timer = self._clock() + self._hold
            return
        self._hold_trigger = True, True


class GpioFollowExecutor:
    """ executor for the action types 'gpio_follow' of the rule engine: one GpioFollow per
    (rule id, pin), created on first use. on/off set the alarm state, tick runs the logic. """

    def __init__(self, get_val, set_val, clock=time.time):
        self._get = get_val
        self._set = set_val
        self._clock = clock
        self._states = {}
        self._throttle = Throttle()
        self.on_error = None            # fnc(pin, kind) once per pin and error (manager: system message)

    def _new(self, action):
        return GpioFollow(action, self._get, self._set, clock=self._clock, on_error=self._tell_error)

    def _tell_error(self, pin, kind):
        if self.on_error is not None:
            self.on_error(pin, kind)

    def errors(self) -> dict:
        """ {pin: 'read' | 'write'} of the pins whose function stopped after an error (L11) """
        return {st.pin: st.error_kind for st in list(self._states.values()) if st.error}

    def state(self, rule_id, pin):
        return self._states.get((rule_id, pin))

    def __call__(self, action: dict, event: str, rule: dict):
        key = (rule.get('id'), action.get('pin'))
        st = self._states.get(key)
        if st is None:
            st = self._states[key] = self._new(action)
        if st.error:
            log_throttled(logger, logging.WARNING, ('gpio_follow_dead', key),
                          LOG_TAG + f"rule {key[0]!r} pin {key[1]}: stopped after an error", throttle=self._throttle)
            return
        if event == 'on':
            st.active = True
        elif event == 'off':
            st.active = False
        elif event == 'tick':
            st.tick()

    def prepare(self, rules):
        """ new rules (start, reinit): forget old states and set up every gpio_follow pin now,
        with its init value, as the old GPIO tasks did when they were created """
        self._states = {}
        for rule in rules or []:
            for action in rule.get('actions') or []:
                if action.get('type') == 'gpio_follow' and rule.get('enabled', True):
                    key = (rule.get('id'), action.get('pin'))
                    self._states[key] = self._new(action)
