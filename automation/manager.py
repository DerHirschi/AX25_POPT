"""
DEV-Automation S4c: the rule core in PoPT. One AutomationManager per core, ticked every 0.5 s
by the core tasker (core thread). It owns the rule engine, gives it the facts (GPIO snapshot,
alarms, sensor store) and the local action executors.

Rules: the predefined alarm outputs of the GPIO settings (automation/gpio_actions.py, rebuilt
when the GPIO configuration changes) plus own rules (set_user_rules; storage and editor follow).

Executors: gpio_follow, gpio_set, gpio_pulse, var, sysop_msg, mqtt_publish, text_variant, dx_mode (local) and beacon,
aprs_beacon, automail (radio, S4d; only after the send brake of the engine). connect_cmd has no executor yet
(scheduler type CMD): the engine logs it. Radio actions use the existing configurations and the
same gates as the scheduler (global beacon switch, enabled, own call set).
Nothing here blocks: GPIO writes are queued for the GPIO thread, values go to the sensor store,
UI frames and mails go to the port handler / BBS queues.

Alarm flags (S4d2): PMS mail, APRS mail and sysop bell are set by core_api through set_alarm and
live here, not in the GPIO object, so rules see them without a GPIO device. set_alarm only stores
the flag; rules read it in the next tick. The constructor only builds plain objects ("manager
always there", DEV-Core): loading rules and configuration happens in tick() under try/except.
"""
import copy
import json
import logging
import os
import re
import tempfile
import time
from collections import deque
from datetime import datetime

from automation.gpio_actions import GpioFollowExecutor, rules_from_gpio_cfg
from automation.plan_provider import RuleProvider
from automation.rules import SYSMSG_HOLD_DEFAULT, SYSMSG_HOLD_MAX, Facts, RuleEngine
from automation.rules_store import load_rules_cfg
from automation.sensor_history import subfolder_ready
from automation.sensors import STORE, TEXT
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from schedule.plan_ids import beacon_key      # one key for rules and planner (CLEANUP R39 S1)

LOG_TAG = 'Automation: '
VAR_SOURCE = 'rules'
VAR_MAX_LEN = 40
PULSE_MIN_S = 0.1
DX_QUEUE_MAX = 32               # DX mode events between two ticks (a switch is rare)
PULSE_MAX_S = 3600.0
_CTRL = re.compile(r'[\x00-\x1f\x7f]')
# alarms set from outside through set_alarm (core_api); dx, conn and fwd are read from the core
SET_ALARMS = ('pms', 'aprs', 'sysop')
# day of the last 'time' event per rule: a restart inside the 2 min of catch-up does not run it twice
TIME_STATE_FILE = os.path.join('automation', 'time_done.json')
PORT_DOWN_MSG_EVERY = 900.0     # s: 'not sent, port down' at most this often per rule
SYSMSG_HOLD_KEYS_MAX = 512      # (rule, text) entries of the sysop message hold; more: the oldest go
BRAKE_STATE_FILE = os.path.join('automation', 'send_brake.json')     # sends of the last hour(s)
# R43 H3 (decision Koordination 22.12.): rule id -> time its DX mode was ended by the maximum time. The rule
# starts the mode again only after its condition was false once, also over a restart
DX_LATCH_FILE = os.path.join('automation', 'dx_maxtime.json')
DX_LATCH_MAX = 256


def _popt_cfg():
    from cfg.popt_config import POPT_CFG        # late: tests and tools without a config
    return POPT_CFG


def var_text(value) -> str:
    """ text of a rule variable: one line, no control characters, at most VAR_MAX_LEN """
    return _CTRL.sub(' ', str(value if value is not None else ''))[:VAR_MAX_LEN].strip()


class _NoGpio(IOError):
    pass


class AutomationManager:
    def __init__(self, get_gpio=lambda: None, get_port_handler=lambda: None, store=STORE,
                 clock=time.time, now=datetime.now, cfg=None, data_dir=None, get_mqtt=lambda: None):
        self._get_cfg = (lambda: cfg) if cfg is not None else _popt_cfg
        self._get_gpio = get_gpio
        self._get_ph = get_port_handler
        self._get_mqtt = get_mqtt       # the core's MqttService or None (PRIO 107, rule action mqtt_publish)
        self._mqtt_last = {}            # (rule id, name): the text last published (the same again is not sent)
        self._store = store
        self._clock = clock
        self._throttle = Throttle()
        self._gpio_gen = None
        self._user_rules = []
        self._stored_loaded = False     # own rules from the setting automation_rules_cfg (first tick)
        self.rejected_rules = []        # [(id, reason)] of the last load, for GUI and CLI
        self._dirty = True
        self._stopped = False
        self._data_dir = data_dir       # None: CFG_data_path (late, like core/dx_mode.py)
        self._time_loaded = False
        self._dx_queue = deque(maxlen=DX_QUEUE_MAX)      # DX mode events from any thread (X-G3)
        self._dx_source = None          # the DxMode the listener is on
        self._pulses = {}               # (rule id, pin): time to switch off
        self._port_down_said = {}       # rule id: time of the last 'not sent, port down' message
        self.port_down_msgs = 0         # how many were given (tests, statistics)
        self._msg_hold = {}             # (rule id, text): [time of the last message shown, suppressed since]
        self._dx_ports = {}             # rule id: ports of the DX mode this rule started (and added since)
        self._dx_owner = ''             # rule id whose DX mode runs now ('' none or not a rule)
        self._dx_latch = {}             # DX_LATCH_FILE: rule id -> time the maximum time ended its mode
        self._alarms = dict.fromkeys(SET_ALARMS, False)     # set_alarm: plain assignment, no lock
        self._follow = GpioFollowExecutor(self._pin_get, self._pin_set, clock=clock)
        self._follow.on_error = self._gpio_error     # L11: once per pin and error, to the user
        facts = Facts(gpio=self._fact_gpio, alarms=self._fact_alarm, sensor=self._store.value, now=now,
                      dx_mode=self._fact_dx_mode)
        self.engine = RuleEngine([], facts=facts, clock=clock, executors={
            'gpio_follow': self._follow,
            'gpio_set': self._exec_gpio_set,
            'gpio_pulse': self._exec_gpio_pulse,
            'var': self._exec_var,
            'sysop_msg': self._exec_sysop_msg,
            'mqtt_publish': self._exec_mqtt_publish,
            'text_variant': self._exec_text_variant,
            'dx_mode': self._exec_dx_mode,
            'beacon': self._exec_beacon,
            'aprs_beacon': self._exec_aprs_beacon,
            'automail': self._exec_automail,
        })
        # PRIO 69 S3: rules with a time trigger as observe entries in the planner (display only)
        self.plan_provider = RuleProvider(self.engine.rules, clock)
        self.engine.on_result = self.plan_provider.on_result
        self.engine.on_time_done = self._write_time_done
        self.engine.brake.on_send = self._write_brake

    # ------------------------------------------------------------ rules
    def set_user_rules(self, rules):
        """ own rules given directly (editor, tests): they stay until reload_rules() asks for the setting """
        self._stored_loaded = True
        self._user_rules = [dict(r) for r in rules or [] if isinstance(r, dict)]
        self._dirty = True

    @staticmethod
    def _port_ok(conf):
        """ port_id -> bool from the port settings (a beacon of a rule must use a port of this station) """
        ports = getattr(conf, 'get_port_CFGs', None)
        if not callable(ports):
            return None
        known = set(ports() or {})
        return lambda port_id: port_id in known

    def reload_rules(self):
        """ the setting automation_rules_cfg changed (settings saved, import): load it in the next tick """
        self._stored_loaded = False

    def _load_stored(self):
        """ own rules from the setting (rules_store: version and schema checked, a rule whole or not at
        all). A config without the getter (DEV-Config) or without rules: nothing changes. """
        self._stored_loaded = True
        conf = self._get_cfg()
        getter = getattr(conf, 'get_automation_rules_cfg', None)
        if not callable(getter):
            return
        rules, rejected = load_rules_cfg(getter(), port_ok=self._port_ok(conf))
        self.rejected_rules = list(rejected)
        for rid, reason in rejected:
            logger.warning(LOG_TAG + f"stored rule {repr(rid)[:80]} not loaded: {str(reason)[:80]}")
        self.set_user_rules(rules)

    def _reload(self, gpio):
        builtin = rules_from_gpio_cfg(gpio.get_gpio_conf()) if gpio is not None else []
        ids = {r['id'] for r in builtin}
        own = [r for r in self._user_rules if r.get('id') not in ids and not r.get('builtin')]
        self.engine.set_rules(builtin + own)       # changed/removed rules get 'off' first
        self._follow.prepare(builtin)              # init values, as the old alarm tasks did
        self._pulses = {}
        ids = {r.get('id') for r in builtin + own}
        self._msg_hold = {k: v for k, v in self._msg_hold.items() if k[0] in ids}
        logger.info(LOG_TAG + f"{len(builtin)} GPIO alarm rule(s), {len(own)} own rule(s)")

    def tick(self):
        """ core loop, 0.5 s """
        if self._stopped:
            return
        if not self._time_loaded:
            self._time_loaded = True
            self.engine.load_time_done(self._read_time_done())
            self.engine.brake.load_state(self._read_json(BRAKE_STATE_FILE, 'send brake state'))
            self._dx_latch = {str(k): float(v) for k, v in self._read_json(DX_LATCH_FILE, 'DX latch').items()
                              if isinstance(v, (int, float)) and not isinstance(v, bool)}
        if not self._stored_loaded:
            try:
                self._load_stored()
            except Exception as ex:             # a broken setting must not stop the core loop
                log_throttled(logger, logging.ERROR, 'automation_load', LOG_TAG + f"stored rules: {ex!r}")
        gpio = self._get_gpio()
        gen = getattr(gpio, 'cfg_generation', None) if gpio is not None else None
        if self._dirty or gen != self._gpio_gen:
            self._gpio_gen, self._dirty = gen, False
            try:
                self._reload(gpio)
            except Exception as ex:             # a broken config must not stop the core loop
                log_throttled(logger, logging.ERROR, 'automation_reload', LOG_TAG + f"reload: {ex}")
            self._plan_sync()
        elif self.plan_provider.planner is None:
            self._plan_sync()
        self._dx_listen()
        while self._dx_queue:
            event = self._dx_queue.popleft()
            self._dx_latch_on_event(event)
            self.engine.fire_dx(event)
        self.engine.tick()
        self._dx_latch_release()
        self._pulse_tick()

    # ------------------------------------------------------------ 'time' events over a restart
    def _state_path(self, name):
        base = self._data_dir
        if base is None:
            try:
                from cfg.constant import CFG_data_path
                base = CFG_data_path
            except ImportError:
                return None
        return os.path.join(base, name)

    def _read_json(self, name, what) -> dict:
        path = self._state_path(name)
        if path is None or not os.path.exists(path):
            return {}
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError) as ex:
            logger.warning(LOG_TAG + f"{what} not read: {ex!r}")
            return {}

    def _data_ok(self) -> bool:
        """ the core's check that the data folder is still the one PoPT started with (PoPTCore.data_dir_ok,
        CORE>PLAN-AUTOMATION-17); True without that check (tests, older core); an error counts as 'gone' """
        check = getattr(self._get_ph(), 'data_dir_ok', None)
        if not callable(check):
            return True
        try:
            return check() is True
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'automation_data_ok', LOG_TAG + f"data folder check: {ex!r}",
                          throttle=self._throttle)
            return False

    def _read_time_done(self) -> dict:
        return self._read_json(TIME_STATE_FILE, 'time state')

    def _write_json(self, name, data: dict, what):
        """ whole file or nothing (mkstemp + os.replace) """
        path = self._state_path(name)
        if path is None:
            return
        if not self._data_ok():
            log_throttled(logger, logging.WARNING, 'automation_data_gone',
                          LOG_TAG + f"data folder gone or replaced - {what} not written", throttle=self._throttle)
            return
        tmp = None
        try:
            if not subfolder_ready(os.path.dirname(path)):     # never makes the data folder itself
                raise FileNotFoundError(f"{os.path.dirname(os.path.dirname(path))} is gone")
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.state_')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp, path)
            tmp = None
        except OSError as ex:
            log_throttled(logger, logging.WARNING, f'automation_state_{name}',
                          LOG_TAG + f"{what} not written: {ex!r}", throttle=self._throttle)
        finally:
            if tmp is not None:
                try:
                    os.remove(tmp)
                except OSError as ex:
                    logger.debug(LOG_TAG + f"{what} temp file: {ex!r}")

    def _write_time_done(self, data: dict):
        """ engine.on_time_done: at most once per day and time rule """
        self._write_json(TIME_STATE_FILE, data, 'time state')

    def _write_brake(self, data: dict):
        """ brake.on_send: after each radio send (at most BRAKE_GLOBAL_PER_HOUR per hour) """
        self._write_json(BRAKE_STATE_FILE, data, 'send brake state')

    def _plan_sync(self):
        """ register at the planner of the scheduler tasker (once it exists), then keep it up to date """
        try:
            prov = self.plan_provider
            if prov.planner is None:
                tasker = getattr(self._get_ph(), 'get_scheduled_tasker', lambda: None)()
                planner = getattr(tasker, 'get_planner', lambda: None)() if tasker is not None else None
                if planner is None or not prov.attach(planner):
                    return
            prov.sync()
        except Exception as ex:                 # the planner is display only: never stop the rules
            log_throttled(logger, logging.ERROR, 'automation_planner', LOG_TAG + f"planner: {ex!r}",
                          throttle=self._throttle)

    # ------------------------------------------------------------ alarms
    def set_alarm(self, name, value=True):
        """ PMS/APRS mail, sysop bell (core_api; port threads and GUI). Only stores the flag,
        never runs a rule and never raises. Unknown names are ignored. """
        try:
            if name in self._alarms:
                self._alarms[name] = bool(value)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'automation_set_alarm', LOG_TAG + f"set_alarm {name!r}: {ex}")

    def get_alarm(self, name) -> bool:
        return bool(self._alarms.get(name, False))

    def stop(self):
        """ PoPT ends: no more actions (before GPIO close, which sets the rest values) """
        self._stopped = True
        dx, self._dx_source = self._dx_source, None
        if dx is not None:
            dx.remove_dx_mode_listener(self._on_dx_event)

    # ------------------------------------------------------------ DX mode events (PRIO 53 X-G3)
    def _on_dx_event(self, event):
        """ listener of core/dx_mode.py: runs in the switching thread (tasker, GUI, CLI), only queues """
        self._dx_queue.append(event)

    def _dx_listen(self):
        if self._dx_source is not None:
            return
        try:
            dx = self._dx()
            if dx is not None:
                dx.add_dx_mode_listener(self._on_dx_event)
                self._dx_source = dx
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'automation_dx_listen', LOG_TAG + f"DX mode events: {ex!r}",
                          throttle=self._throttle)

    # ------------------------------------------------------------ GPIO pin errors (L11)
    def gpio_errors(self) -> dict:
        """ {pin: 'read' | 'write'}: alarm pins whose function stopped after an error (GPIO table) """
        try:
            return self._follow.errors()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'automation_gpio_errors', LOG_TAG + f"GPIO errors: {ex!r}",
                          throttle=self._throttle)
            return {}

    @staticmethod
    def gpio_error_text(kind) -> str:
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        lang = POPT_CFG.get_guiCFG_language()
        return get_strTab('gpio_err_read' if kind == 'read' else 'gpio_err_write', lang)

    def _gpio_error(self, pin, kind):
        """ GpioFollow stopped a pin: system message in the monitor (once per pin until the next setup) """
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        text = get_strTab('gpio_err_msg', POPT_CFG.get_guiCFG_language()).format(
            pin=pin, err=self.gpio_error_text(kind))
        api = getattr(self._get_ph(), 'api', None)
        if hasattr(api, 'sysmsg_to_gui'):
            api.sysmsg_to_gui(text)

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
        if name == 'dx':
            api = getattr(ph, 'api', None)
            return bool(api.get_dxAlarm()) if api is not None else False
        if name == 'conn':
            return bool(ph.get_all_connections()) if hasattr(ph, 'get_all_connections') else False
        if name == 'fwd':
            bbs = ph.get_bbs() if hasattr(ph, 'get_bbs') else None
            return bool(bbs.fwd_active()) if hasattr(bbs, 'fwd_active') else False
        return self.get_alarm(name)                             # pms, aprs, sysop (set_alarm)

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
        if not text.strip():
            return      # an empty text ('off': '') means no message (soak run R42: empty monitor lines)
        more = self._hold_msg(rule['id'], text, act.get('hold_s', SYSMSG_HOLD_DEFAULT))
        if more is None:
            return
        if more:
            text = f"{text} (+{more})"
        logger.info(LOG_TAG + f"rule {rule['id']!r}: {text}")
        api = getattr(self._get_ph(), 'api', None)
        if hasattr(api, 'sysmsg_to_gui'):
            api.sysmsg_to_gui(f"Automation: {text}")

    def _exec_mqtt_publish(self, act, event, rule):
        """ PRIO 107 (sketch Q4): the rule's text for 'on' / 'off' (default ON / OFF), retained, to
        <prefix>/rule/<name>. Limits as for var: one line, at most VAR_MAX_LEN characters; a local action without
        the send brake (the engine passes at most two events a second, the MQTT queue is bounded). The same text
        again is not sent (a retained state); while MQTT is not running nothing is sent and the next change
        tries again. """
        if event not in ('on', 'off') or (event == 'off' and 'off' not in act):
            return
        name = act['name']
        text = var_text(act.get(event, 'ON' if event == 'on' else 'OFF'))
        key = (rule['id'], name)
        if self._mqtt_last.get(key) == text:
            return
        service = self._get_mqtt()
        ok = False
        if service is not None:
            try:
                ok = bool(service.publish_rule(name, text))
            except Exception as ex:          # the MQTT service must never stop the rule tick
                log_throttled(logger, logging.WARNING, ('mqtt_publish_err', rule['id']),
                              LOG_TAG + f"rule {rule['id']!r}: MQTT publish failed ({type(ex).__name__})",
                              throttle=self._throttle)
                return
        if not ok:
            log_throttled(logger, logging.INFO, ('mqtt_publish_off', rule['id']),
                          LOG_TAG + f"rule {rule['id']!r}: MQTT not running, rule/{name} not published",
                          throttle=self._throttle)
            return
        if key not in self._mqtt_last and len(self._mqtt_last) >= SYSMSG_HOLD_KEYS_MAX:
            self._mqtt_last.clear()
        self._mqtt_last[key] = text

    def _hold_msg(self, rid, text, hold):
        """ the same message of a rule at most every hold seconds (decision Koordination 22.12.; soak run R42: a
        flapping trigger, e.g. connections on a busy node, filled monitor and log). None: hold it back (counted);
        else the number held back since the last one shown, for '(+n)'. hold 0 = every message. """
        try:
            hold = float(hold)
        except (TypeError, ValueError):
            hold = SYSMSG_HOLD_DEFAULT
        if not 0 <= hold <= SYSMSG_HOLD_MAX:        # nan, negative, too big (a rule from before the check)
            hold = SYSMSG_HOLD_DEFAULT
        if hold == 0:
            return 0
        key, now = (rid, text), self._clock()
        entry = self._msg_hold.get(key)
        if entry is not None and 0 <= now - entry[0] < hold:      # a clock set back counts as time over
            entry[1] += 1
            return None
        if entry is None and len(self._msg_hold) >= SYSMSG_HOLD_KEYS_MAX:
            for old in sorted(self._msg_hold, key=lambda k: self._msg_hold[k][0])[:SYSMSG_HOLD_KEYS_MAX // 2]:
                del self._msg_hold[old]
        more = entry[1] if entry is not None else 0
        self._msg_hold[key] = [now, 0]
        return more

    def _exec_text_variant(self, act, event, rule):
        """ P52-3: station text variant of an own station (DX mode, GPIO, sensor). 'on' sets it, 'off' ends it,
        but only while it is still this rule's variant (a later TEXT VAR or another rule wins). Runtime only. """
        from cli import station_texts
        call, variant = str(act.get('call', '')).strip().upper(), act.get('variant')
        if event == 'on':
            if not station_texts.set_active_variant(call, variant):
                self._skip(rule, f"text variant {variant!r} for {call!r} not valid")
                return
            logger.info(LOG_TAG + f"rule {rule['id']!r}: {call} texts '{variant}'")
        elif station_texts.get_active_variant(call) == variant:
            station_texts.set_active_variant(call, '')
            logger.info(LOG_TAG + f"rule {rule['id']!r}: {call} texts normal again")

    # ------------------------------------------------------------ DX mode (PRIO 53 X-G2)
    def _dx(self):
        getter = getattr(self._get_ph(), 'get_dx_mode', None)
        return getter() if callable(getter) else None

    def _fact_dx_mode(self, port):
        """ condition dx_mode: on for this port (None: on any port); None = no DX mode here """
        dx = self._dx()
        if dx is None:
            return None
        return bool(dx.active_ports()) if port is None else bool(dx.is_active(port))

    def _exec_dx_mode(self, act, event, rule):
        """ on=True starts the DX mode (by 'rule:<id>'), on 'off' of the rule it ends again only with follow and
        only while this rule started it. on=False ends a mode a rule started, never one started by hand, CLI
        or the DX alarm (sysop decision wins). """
        dx = self._dx()
        if dx is None:
            return self._skip(rule, 'no DX mode here')
        by = f"rule:{rule['id']}"
        start = act.get('on', True)
        if event == 'on' and start and rule['id'] in self._dx_latch:
            log_throttled(logger, logging.INFO, ('dx_latch', rule['id']),
                          LOG_TAG + f"rule {rule['id']!r}: DX mode not started again, the maximum time ended it "
                                    f"(again after the condition was false once)", throttle=self._throttle)
            return
        if event == 'on' and start:
            running = bool(dx.active_ports())
            if not dx.start(act.get('ports') or None, by=by, max_min=act.get('max_min')):
                self._skip(rule, 'DX mode not started (no radio port)')
            elif str(dx.status().get('by') or '') == by:
                self._dx_owner = rule['id']
                # remember what this rule switched (a new mode starts the list new); ports someone else adds
                # later are not the rule's to end
                before = self._dx_ports.get(rule['id'], frozenset()) if running else frozenset()
                self._dx_ports[rule['id']] = before | frozenset(dx.active_ports())
            return
        if event == 'off' and not (start and act.get('follow')):
            return
        if event not in ('on', 'off'):
            return
        owner = str(dx.status().get('by') or '')
        mine = owner == by if event == 'off' else owner.startswith('rule:')
        if not mine:
            if owner:
                log_throttled(logger, logging.INFO, ('dx_keep', rule['id'], owner),
                              LOG_TAG + f"rule {rule['id']!r}: DX mode left on (started by {owner})",
                              throttle=self._throttle)
            return
        started = self._dx_ports.get(owner[len('rule:'):])
        added = set(dx.active_ports()) - set(started or ())
        if started is not None and added:
            # the sysop (hand, CLI, DX alarm) or another rule added ports to the mode of this rule: DxMode has no
            # stop per port, so it stays on; the sysop decision wins (DX hunt R42, H1)
            log_throttled(logger, logging.INFO, ('dx_keep_added', rule['id']),
                          LOG_TAG + f"rule {rule['id']!r}: DX mode left on (port(s) "
                                    f"{', '.join(map(str, sorted(added)))} added by someone else)",
                          throttle=self._throttle)
            return
        if dx.stop(by=by, reason='rule'):
            self._dx_ports.pop(owner[len('rule:'):], None)

    def _dx_latch_on_event(self, event):
        """ a DX mode a rule started ended by the maximum time: latch the rule (H3) """
        if not isinstance(event, dict) or event.get('on') is not False:
            return
        owner, self._dx_owner = self._dx_owner, ''
        if owner and event.get('by') == 'max_time':
            self._dx_latch[owner] = float(self._clock())
            while len(self._dx_latch) > DX_LATCH_MAX:
                self._dx_latch.pop(min(self._dx_latch, key=self._dx_latch.get))
            self._write_json(DX_LATCH_FILE, dict(self._dx_latch), 'DX latch')

    def _dx_latch_release(self):
        """ after the rules were evaluated: a latched rule whose condition is false (or that is gone) is free """
        if not self._dx_latch:
            return
        free = [rid for rid in self._dx_latch if not self.engine.is_active(rid)]
        if free:
            for rid in free:
                self._dx_latch.pop(rid, None)
            self._write_json(DX_LATCH_FILE, dict(self._dx_latch), 'DX latch')

    # ------------------------------------------------------------ radio (after the send brake)
    def _skip(self, rule, text) -> bool:
        """ a radio action sends nothing: logged; False tells the engine (the brake does not count it) """
        log_throttled(logger, logging.WARNING, ('radio_skip', rule['id'], text),
                      LOG_TAG + f"rule {rule['id']!r}: {text}", throttle=self._throttle)
        return False

    def _port_down_msg(self, rule, ports):
        """ a radio action of the rule sent nothing because its port is down: tell the sysop (monitor and
        notify), at most once per PORT_DOWN_MSG_EVERY per rule. No sending later (decision Koordination 22.12.):
        the rule sends again at its next trigger. """
        rid = rule.get('id', '?')
        now = self._clock()
        last = self._port_down_said.get(rid)
        if last is not None and now - last < PORT_DOWN_MSG_EVERY:
            return
        self._port_down_said[rid] = now
        try:
            from cfg.popt_config import POPT_CFG
            from fnc.str_fnc import get_strTab
            text = get_strTab('auto_port_down_msg', POPT_CFG.get_guiCFG_language()).format(
                rule=str(rule.get('name') or rid)[:40], ports=', '.join(map(str, sorted(ports))))
        except Exception as ex:
            logger.error(LOG_TAG + f"port down text: {ex!r}")
            text = f"Rule {rid}: not sent, port {', '.join(map(str, sorted(ports)))} down."
        self.port_down_msgs += 1
        api = getattr(self._get_ph(), 'api', None)
        if hasattr(api, 'sysmsg_to_gui'):
            try:
                api.sysmsg_to_gui(text)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, 'automation_sysmsg', LOG_TAG + f"monitor message: {ex!r}",
                              throttle=self._throttle)
        from core import notify
        notify.publish('port_down', text, key=f'rule:{rid}')

    def _ports_down(self, port_ids) -> set:
        """ ports whose device is not running (being restarted, cable out): a UI frame there is dropped
        (core_api send_UI_status 'device_down'). A port handler without the port list: nothing is down. """
        try:
            ports = self._get_ph().port_manager.get_all_ports() or {}
        except AttributeError:
            return set()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'automation_ports', LOG_TAG + f"port list: {ex!r}",
                          throttle=self._throttle)
            return set()
        return {p for p in port_ids if p in ports and getattr(ports[p], 'device_is_running', True) is False}

    def _dx_quiet(self, port_ids) -> set:
        """ ports on which the DX mode holds beacons back (dx.beacons_quiet, like the scheduler). A broken
        DX mode must not stop the rules: then nothing is held back (logged). """
        try:
            dx = self._dx()
            quiet = getattr(dx, 'beacons_quiet', None) if dx is not None else None
            return {p for p in port_ids if quiet(p) is True} if callable(quiet) else set()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'automation_dx_quiet', LOG_TAG + f"DX mode query: {ex!r}",
                          throttle=self._throttle)
            return set()

    def _exec_beacon(self, act, event, rule):
        if event != 'on':
            return
        cfg = self._get_cfg()
        if not cfg.get_guiPARM_main_param_by_key('gui_cfg_beacon'):
            return self._skip(rule, 'beacons are switched off')
        want = str(act.get('beacon_id', '')).upper()
        conf = next((b for b in cfg.get_Beacon_tasks() if beacon_key(b) == want), None)
        if conf is None:
            return self._skip(rule, f"beacon {want} not found")
        if not conf.get('is_enabled', False) or conf.get('own_call', 'NOCALL') == 'NOCALL' \
                or not conf.get('dest_call', ''):
            return self._skip(rule, f"beacon {want} is disabled or incomplete")
        if self._dx_quiet([conf.get('port_id', 0)]):
            return self._skip(rule, f"beacon {want}: DX mode on port {conf.get('port_id', 0)}")
        if self._ports_down([conf.get('port_id', 0)]):
            self._port_down_msg(rule, [conf.get('port_id', 0)])
            return self._skip(rule, f"beacon {want}: port {conf.get('port_id', 0)} is down")
        from schedule.tasks.BeaconTask import BeaconTask
        if BeaconTask(self._get_ph(), copy.deepcopy(conf)).send_it() is False:
            # the port refused the frame (send_UI_status not_queued / no_port, empty text): nothing went out,
            # so the send brake does not count it and the planner says 'not sent' (bug hunt R42, soak run)
            return self._skip(rule, f"beacon {want}: not queued on port {conf.get('port_id', 0)}")
        logger.info(LOG_TAG + f"rule {rule['id']!r}: beacon {want} sent")

    def _exec_aprs_beacon(self, act, event, rule):
        if event != 'on':
            return
        cfg = self._get_cfg()
        if not cfg.get_guiPARM_main_param_by_key('gui_cfg_beacon'):
            return self._skip(rule, 'beacons are switched off')      # one switch for all own beacons (GUI-103)
        call = str(act.get('from_call', '')).upper()
        conf = dict(cfg.get_APRS_beacon_cfg() or {}).get(call)
        if conf is None:
            return self._skip(rule, f"APRS beacon {call} not found")
        if not conf.get('be_enabled', False) or conf.get('be_from', 'NOCALL') == 'NOCALL' \
                or not conf.get('be_ports', []):
            return self._skip(rule, f"APRS beacon {call} is disabled or incomplete")
        conf = copy.deepcopy(conf)
        quiet = self._dx_quiet(conf['be_ports'])
        if quiet:
            conf['be_ports'] = [p for p in conf['be_ports'] if p not in quiet]
            if not conf['be_ports']:
                return self._skip(rule, f"APRS beacon {call}: DX mode on port(s) {', '.join(map(str, sorted(quiet)))}")
        down = self._ports_down(conf['be_ports'])
        if down:
            conf['be_ports'] = [p for p in conf['be_ports'] if p not in down]
            if not conf['be_ports']:
                self._port_down_msg(rule, down)
                return self._skip(rule, f"APRS beacon {call}: port(s) {', '.join(map(str, sorted(down)))} down")
        from schedule.tasks.APRSbeaconTask import APRSbeaconTask
        APRSbeaconTask(self._get_ph(), conf).send_it()
        logger.info(LOG_TAG + f"rule {rule['id']!r}: APRS beacon {call} sent")

    def _exec_automail(self, act, event, rule):
        if event != 'on':
            return
        subject = str(act.get('subject', ''))
        task = next((t for t in self._get_cfg().get_BBS_AutoMail_cfg()
                     if (t.get('msg_conf') or {}).get('subject', '') == subject), None)
        if task is None:
            return self._skip(rule, f"AutoMail {subject!r} not found")
        ph = self._get_ph()
        bbs = ph.get_bbs() if hasattr(ph, 'get_bbs') else None
        if not hasattr(bbs, 'send_scheduled_mail'):
            return self._skip(rule, 'no BBS')
        bbs.send_scheduled_mail(conf=copy.deepcopy(task))
        logger.info(LOG_TAG + f"rule {rule['id']!r}: AutoMail {subject!r} queued")
