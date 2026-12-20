"""
DEV-Automation S4c: the rule core in PoPT. One AutomationManager per core, ticked every 0.5 s
by the core tasker (core thread). It owns the rule engine, gives it the facts (GPIO snapshot,
alarms, sensor store) and the local action executors.

Rules: the predefined alarm outputs of the GPIO settings (automation/gpio_actions.py, rebuilt
when the GPIO configuration changes) plus own rules (set_user_rules; storage and editor follow).

Executors of this step: gpio_follow, gpio_set, gpio_pulse, var, sysop_msg. Radio actions
(beacon, aprs_beacon, automail, connect_cmd) have no executor yet: the engine logs them.
Nothing here blocks: GPIO writes are queued for the GPIO thread, values go to the sensor store.
"""
import logging
import re
import time
from datetime import datetime

from automation.gpio_actions import GpioFollowExecutor, rules_from_gpio_cfg
from automation.rules import Facts, RuleEngine
from automation.sensors import STORE, TEXT
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger

LOG_TAG = 'Automation: '
VAR_SOURCE = 'rules'
VAR_MAX_LEN = 40
PULSE_MIN_S = 0.1
PULSE_MAX_S = 3600.0
_CTRL = re.compile(r'[\x00-\x1f\x7f]')


def var_text(value) -> str:
    """ text of a rule variable: one line, no control characters, at most VAR_MAX_LEN """
    return _CTRL.sub(' ', str(value if value is not None else ''))[:VAR_MAX_LEN].strip()


class _NoGpio(IOError):
    pass


class AutomationManager:
    def __init__(self, get_gpio=lambda: None, get_port_handler=lambda: None, store=STORE,
                 clock=time.time, now=datetime.now):
        self._get_gpio = get_gpio
        self._get_ph = get_port_handler
        self._store = store
        self._clock = clock
        self._throttle = Throttle()
        self._gpio_gen = None
        self._user_rules = []
        self._dirty = True
        self._stopped = False
        self._pulses = {}               # (rule id, pin): time to switch off
        self._follow = GpioFollowExecutor(self._pin_get, self._pin_set, clock=clock)
        facts = Facts(gpio=self._fact_gpio, alarms=self._fact_alarm, sensor=self._store.value, now=now)
        self.engine = RuleEngine([], facts=facts, clock=clock, executors={
            'gpio_follow': self._follow,
            'gpio_set': self._exec_gpio_set,
            'gpio_pulse': self._exec_gpio_pulse,
            'var': self._exec_var,
            'sysop_msg': self._exec_sysop_msg,
        })

    # ------------------------------------------------------------ rules
    def set_user_rules(self, rules):
        self._user_rules = [dict(r) for r in rules or [] if isinstance(r, dict)]
        self._dirty = True

    def _reload(self, gpio):
        builtin = rules_from_gpio_cfg(gpio.get_gpio_conf()) if gpio is not None else []
        ids = {r['id'] for r in builtin}
        own = [r for r in self._user_rules if r.get('id') not in ids and not r.get('builtin')]
        self.engine.set_rules(builtin + own)       # changed/removed rules get 'off' first
        self._follow.prepare(builtin)              # init values, as the old alarm tasks did
        self._pulses = {}
        logger.info(LOG_TAG + f"{len(builtin)} GPIO alarm rule(s), {len(own)} own rule(s)")

    def tick(self):
        """ core loop, 0.5 s """
        if self._stopped:
            return
        gpio = self._get_gpio()
        gen = getattr(gpio, 'cfg_generation', None) if gpio is not None else None
        if self._dirty or gen != self._gpio_gen:
            self._gpio_gen, self._dirty = gen, False
            self._reload(gpio)
        self.engine.tick()
        self._pulse_tick()

    def stop(self):
        """ PoPT ends: no more actions (before GPIO close, which sets the rest values) """
        self._stopped = True

    # ------------------------------------------------------------ facts
    def _gpio(self):
        gpio = self._get_gpio()
        if gpio is None:
            raise _NoGpio('no GPIO')
        return gpio

    def _fact_gpio(self, pin):
        try:
            return self._gpio().get_pin_val(pin)
        except IOError:
            return None

    def _fact_alarm(self, name):
        ph = self._get_ph()
        gpio = self._get_gpio()
        if name == 'dx':
            api = getattr(ph, 'api', None)
            return bool(api.get_dxAlarm()) if api is not None else False
        if name == 'conn':
            return bool(ph.get_all_connections()) if hasattr(ph, 'get_all_connections') else False
        if name == 'fwd':
            bbs = ph.get_bbs() if hasattr(ph, 'get_bbs') else None
            return bool(bbs.fwd_active()) if hasattr(bbs, 'fwd_active') else False
        getter = getattr(gpio, f'get_{name}_alarm', None)       # pms, aprs, sysop
        return bool(getter()) if getter is not None else False

    # ------------------------------------------------------------ executors
    def _pin_get(self, pin):
        return self._gpio().get_pin_val(pin)

    def _pin_set(self, pin, value):
        return self._gpio().set_pin_val(pin, bool(value))

    def _exec_gpio_set(self, act, event, rule):
        if event == 'on':
            self._pin_set(act['pin'], act.get('on', True))
        elif event == 'off' and 'off' in act:
            self._pin_set(act['pin'], act['off'])

    def _exec_gpio_pulse(self, act, event, rule):
        if event != 'on':
            return
        try:
            seconds = float(act.get('seconds', 1.0))
        except (TypeError, ValueError):
            seconds = 1.0
        seconds = min(max(seconds, PULSE_MIN_S), PULSE_MAX_S)
        self._pin_set(act['pin'], True)
        self._pulses[(rule['id'], act['pin'])] = self._clock() + seconds

    def _pulse_tick(self):
        now = self._clock()
        for key, until in list(self._pulses.items()):
            if now < until:
                continue
            del self._pulses[key]
            try:
                self._pin_set(key[1], False)
            except IOError as ex:
                log_throttled(logger, logging.ERROR, ('pulse', key), LOG_TAG + f"pulse pin {key[1]}: {ex}",
                              throttle=self._throttle)

    def _exec_var(self, act, event, rule):
        name = act['name']
        if event == 'off' and 'off' not in act:
            return
        old = self._store.get(name)
        if old is not None and old.source != VAR_SOURCE:
            log_throttled(logger, logging.WARNING, ('var_taken', name),
                          LOG_TAG + f"rule {rule['id']!r}: ${name} is a sensor, not set", throttle=self._throttle)
            return
        self._store.set(name, var_text(act.get(event, '1' if event == 'on' else '0')), TEXT, VAR_SOURCE)

    def _exec_sysop_msg(self, act, event, rule):
        if event == 'off' and 'off' not in act:
            return
        text = var_text(act.get(event, rule.get('name', rule['id'])))
        logger.info(LOG_TAG + f"rule {rule['id']!r}: {text}")
        api = getattr(self._get_ph(), 'api', None)
        if hasattr(api, 'sysmsg_to_gui'):
            api.sysmsg_to_gui(f"Automation: {text}")
