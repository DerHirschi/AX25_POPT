"""
Rule core of the automation (DEV-Automation S4a): trigger -> (one condition) -> actions.
Tk-free, stdlib only, no PoPT state: the engine gets the facts and the action executors from
outside, so it is testable without hardware (plan PLAN_AUTOMATION.md §3.3).

A rule is a JSON-ready dict:

    {'id': 'door', 'name': 'Door', 'enabled': True,
     'trigger':   {'type': 'gpio_edge', 'pin': 23, 'edge': 'rising', 'debounce_ms': 50},
     'condition': {'type': 'window', 'from': '22:00', 'to': '06:00'},        # optional
     'actions':   [{'type': 'var', 'name': 'door', 'on': 'open', 'off': 'closed'},
                   {'type': 'beacon', 'beacon_id': 'b1'}],
     'brake':     {'min_interval_s': 600, 'max_per_hour': 6},                # radio actions
     'source':    'local'}                                                   # 'local' | 'remote'

Triggers. A state trigger is active while it holds; an event trigger is active for one tick:
    gpio_level  {pin, level}                      state
    gpio_edge   {pin, edge rising|falling|both, debounce_ms}   event
    alarm       {alarm dx|conn|pms|aprs|sysop|fwd}            state
    window      {from 'HH:MM', to 'HH:MM', days [0..6]}       state (over midnight if from > to)
    time        {at 'HH:MM', days [0..6]}                     event, once per day
    sensor      {name, above|below, hysteresis}              state with hysteresis
    cli / mqtt  {command} / {topic}                           event, from engine.fire()
    dx_mode     {on true|false, by hand|dx_alarm|rule|cli, port}   event, DX mode switched (engine.fire_dx)
Condition (optional, one): window, gpio_level or sensor (same fields), or
    dx_mode     {active true|false, port}         DX mode (core/dx_mode.py) on/off, on one port or any
Actions get 'on' when the rule becomes active, 'off' when it ends, and 'tick' every tick while
there is a rule (only the types in TICK_ACTIONS, e.g. gpio_follow for blinking).

Send brake (decided N51/F8, not switchable off). Every radio action (RADIO_ACTIONS) counts as one
send (review R20c): each radio action of a rule keeps a minimum interval (600 s), a rule sends at
most 6 times per hour, all rules together at most 20 times per hour. The GUI may set it lower,
under 60 s only with a warning, but never below the hard limits (10 s, 60 per hour per rule);
a rule from remote never below 60 s. Values out of range or not finite are clamped, so no
configuration can switch the brake off.
"""
import logging
import math
import re
import threading
import time
from collections import deque
from datetime import datetime

from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import logger
from cfg.station_text_cfg import valid_variant

LOG_TAG = 'Automation: '

STATE_TRIGGERS = ('gpio_level', 'alarm', 'window', 'sensor')
EVENT_TRIGGERS = ('gpio_edge', 'time', 'cli', 'mqtt', 'dx_mode')
TRIGGERS = STATE_TRIGGERS + EVENT_TRIGGERS
CONDITIONS = ('window', 'gpio_level', 'sensor', 'dx_mode')
ALARMS = ('dx', 'conn', 'pms', 'aprs', 'sysop', 'fwd')
SYSMSG_HOLD_DEFAULT = 60       # s: the same sysop message of a rule at most this often (decision Koordination 22.12.)
SYSMSG_HOLD_MAX = 86400        # s: one day; 0 = every message
RADIO_ACTIONS = ('beacon', 'aprs_beacon', 'automail', 'connect_cmd')
# dx_mode only lessens radio traffic (beacons, forward, NODES): local, no send brake (PRIO 53 X-G2)
LOCAL_ACTIONS = ('gpio_set', 'gpio_follow', 'gpio_pulse', 'var', 'sysop_msg', 'mqtt_publish', 'text_variant',
                 'dx_mode')
ACTIONS = LOCAL_ACTIONS + RADIO_ACTIONS
TICK_ACTIONS = ('gpio_follow', 'gpio_pulse')

# send brake (N51/F8)
BRAKE_MIN_INTERVAL = 600.0
BRAKE_PER_HOUR = 6
BRAKE_GLOBAL_PER_HOUR = 20
BRAKE_WARN_BELOW = 60.0         # GUI: lower only after a warning
BRAKE_REMOTE_MIN = 60.0         # from remote: hard lower limit
BRAKE_HARD_MIN = 10.0           # local: hard lower limit of the interval (review R20c)
BRAKE_HARD_MAX_PER_HOUR = 60    # per rule: hard upper limit of sends per hour
BRAKE_MAX_INTERVAL = 7 * 86400.0    # upper limit of min_interval_s (brake_limits)

EVENTS_MAX = 64                 # events per tick (0.5 s), per kind; more are dropped (a flood from CLI/MQTT)
TEXT_EVENT_MAX = 128            # length of the key of an event

DX_MAX_MIN = (5, 480)            # same range as dx_mode_cfg max_min
DX_BY = ('hand', 'dx_alarm', 'rule', 'cli')       # who switched the DX mode (core/dx_mode.py start/stop by)
_HHMM = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)\Z')
_VAR_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,15}\Z')


# ---------------------------------------------------------------------------- helpers
def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def parse_hhmm(text):
    m = _HHMM.match(str(text or '').strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def in_window(now: datetime, start: str, end: str, days=None) -> bool:
    """ [start, end) in local time; start > end runs over midnight (the part after midnight
    belongs to the day the window started) """
    a, b = parse_hhmm(start), parse_hhmm(end)
    if a is None or b is None:
        return False
    minute = now.hour * 60 + now.minute
    weekday = now.weekday()
    if a == b:
        inside, start_day = True, weekday
    elif a < b:
        inside, start_day = a <= minute < b, weekday
    else:
        inside = minute >= a or minute < b
        start_day = weekday if minute >= a else (weekday - 1) % 7
    if not inside:
        return False
    return not days or start_day in days


def local_time_exists(day, minute) -> bool:
    """ False for a wall-clock time that the change to summer time skips (e.g. 02:30 on the last Sunday of
    March in central Europe): local -> UTC -> local does not give the same time back """
    try:
        h, m = divmod(int(minute), 60)
        back = time.localtime(time.mktime((day.year, day.month, day.day, h, m, 0, 0, 0, -1)))
    except (OverflowError, ValueError, TypeError):
        return True
    return (back.tm_hour, back.tm_min) == (h, m)


def brake_defaults() -> dict:
    return {'min_interval_s': BRAKE_MIN_INTERVAL, 'max_per_hour': BRAKE_PER_HOUR}


def new_rule(rule_id: str, trigger: dict, actions: list, condition=None, name='') -> dict:
    return {'id': str(rule_id), 'name': name or str(rule_id), 'enabled': True, 'trigger': dict(trigger),
            'condition': dict(condition) if condition else None, 'actions': [dict(a) for a in actions],
            'brake': brake_defaults(), 'source': 'local'}


def is_radio_rule(rule: dict) -> bool:
    return any(a.get('type') in RADIO_ACTIONS for a in rule.get('actions') or [])


# ---------------------------------------------------------------------------- validation
def _check_part(part: dict, kinds, what: str) -> list:
    errors = []
    kind = part.get('type')
    if kind not in kinds:
        return [f"{what}: unknown type {kind!r}"]
    if kind in ('gpio_level', 'gpio_edge'):
        if not isinstance(part.get('pin'), int) or part.get('pin') < 0:
            errors.append(f"{what}: pin missing")
        if kind == 'gpio_edge' and part.get('edge', 'rising') not in ('rising', 'falling', 'both'):
            errors.append(f"{what}: edge must be rising/falling/both")
    if kind == 'window':
        if parse_hhmm(part.get('from')) is None or parse_hhmm(part.get('to')) is None:
            errors.append(f"{what}: from/to must be HH:MM")
    if kind == 'time' and parse_hhmm(part.get('at')) is None:
        errors.append(f"{what}: at must be HH:MM")
    if kind in ('window', 'time'):
        days = part.get('days')
        if days and not (isinstance(days, list) and all(isinstance(d, int) and not isinstance(d, bool)
                                                        and 0 <= d <= 6 for d in days)):
            errors.append(f"{what}: days must be 0..6 (Monday = 0)")
    if kind == 'alarm' and part.get('alarm') not in ALARMS:
        errors.append(f"{what}: alarm must be one of {', '.join(ALARMS)}")
    if kind == 'sensor':
        if not part.get('name'):
            errors.append(f"{what}: sensor name missing")
        if ('above' in part) == ('below' in part):
            errors.append(f"{what}: exactly one of above/below")
    if kind == 'dx_mode' and 'by' in part and part['by'] not in DX_BY:
        errors.append(f"{what}: by must be one of {', '.join(DX_BY)}")
    if kind == 'dx_mode' and 'on' in part and not isinstance(part['on'], bool):
        errors.append(f"{what}: on must be true/false")
    if kind == 'dx_mode':
        if 'active' in part and not isinstance(part['active'], bool):
            errors.append(f"{what}: active must be true/false")
        if 'port' in part and (not isinstance(part['port'], int) or isinstance(part['port'], bool)
                               or part['port'] < 0):
            errors.append(f"{what}: port must be a port number")
    if kind == 'cli' and not re.match(r'^[A-Za-z][A-Za-z0-9]{0,11}\Z', str(part.get('command', ''))):
        errors.append(f"{what}: command must be 1-12 letters/digits")
    return errors


def _dx_action_errors(act) -> list:
    errors = []
    if not isinstance(act.get('on', True), bool):
        errors.append('on must be true (start) or false (stop)')
    ports = act.get('ports', [])
    if not isinstance(ports, list) or not all(isinstance(p, int) and not isinstance(p, bool) and p >= 0
                                              for p in ports):
        errors.append('ports must be a list of port numbers')
    if 'max_min' in act:
        val = act['max_min']
        if isinstance(val, bool) or not _finite(val) or not DX_MAX_MIN[0] <= float(val) <= DX_MAX_MIN[1]:
            errors.append(f'max_min must be {DX_MAX_MIN[0]}..{DX_MAX_MIN[1]} minutes')
    if not isinstance(act.get('follow', False), bool):
        errors.append('follow must be true/false')
    return errors


def dx_ports(rule) -> list:
    """ ports a rule names for the DX mode (actions and condition), for the port check of rules_store """
    ports = []
    for act in rule.get('actions') or []:
        if act.get('type') == 'dx_mode' and isinstance(act.get('ports'), list):
            ports += act['ports']
    for part in (rule.get('condition') or {}, rule.get('trigger') or {}):
        if part.get('type') == 'dx_mode' and 'port' in part:
            ports.append(part['port'])
    return ports


def _shape_errors(rule: dict) -> list:
    """ the parts every check below relies on: objects with a text 'type' (a hostile or broken file must give
    a reason, never an exception: one exception lost the whole rule list, GPIO alarm rules included) """
    errors = []
    rid = rule.get('id', '')
    if not isinstance(rid, str) or not rid.strip():
        errors.append('id missing (a text)')
    trig = rule.get('trigger')
    if not isinstance(trig, dict) or not isinstance(trig.get('type'), str):
        errors.append('trigger must be an object with a type')
    cond = rule.get('condition')
    if cond and (not isinstance(cond, dict) or not isinstance(cond.get('type'), str)):
        errors.append('condition must be an object with a type')
    actions = rule.get('actions')
    if actions is not None and not isinstance(actions, list):
        errors.append('actions must be a list')
    elif any(not isinstance(a, dict) or not isinstance(a.get('type'), str) for a in actions or []):
        errors.append('every action must be an object with a type')
    if rule.get('brake') is not None and not isinstance(rule.get('brake'), dict):
        errors.append('brake must be an object')
    return errors


def validate_rule(rule: dict) -> tuple:
    """ (errors, warnings), both lists of text. errors -> do not save. """
    errors, warnings = [], []
    if not isinstance(rule, dict):
        return ['rule is not a dict'], []
    shape = _shape_errors(rule)
    if shape:
        return shape, []
    errors += _check_part(rule.get('trigger') or {}, TRIGGERS, 'trigger')
    if rule.get('condition'):
        errors += _check_part(rule['condition'], CONDITIONS, 'condition')
    actions = rule.get('actions') or []
    if not actions:
        errors.append('no action')
    for idx, act in enumerate(actions):
        kind = act.get('type')
        if kind not in ACTIONS:
            errors.append(f"action {idx + 1}: unknown type {kind!r}")
        elif kind.startswith('gpio_') and not isinstance(act.get('pin'), int):
            errors.append(f"action {idx + 1}: pin missing")
        elif kind == 'beacon' and not act.get('beacon_id'):
            errors.append(f"action {idx + 1}: beacon_id missing")
        elif kind == 'aprs_beacon' and not act.get('from_call'):
            errors.append(f"action {idx + 1}: from_call missing")
        elif kind == 'automail' and not act.get('subject'):
            errors.append(f"action {idx + 1}: subject missing")
        elif kind == 'var' and not _VAR_NAME.match(str(act.get('name', ''))):
            errors.append(f"action {idx + 1}: variable name must be 1-16 letters/digits/_ (no $)")
        elif kind == 'mqtt_publish' and not _VAR_NAME.match(str(act.get('name', ''))):
            # PRIO 107 sketch Q4: published only under <prefix>/rule/<name> (mqtt_client/service.publish_rule)
            errors.append(f"action {idx + 1}: MQTT name must be 1-16 letters/digits/_ (topic <prefix>/rule/<name>)")
        elif kind == 'sysop_msg' and not (_finite(act.get('hold_s', 0))
                                          and 0 <= float(act.get('hold_s', 0)) <= SYSMSG_HOLD_MAX):
            errors.append(f"action {idx + 1}: hold_s must be 0 to {SYSMSG_HOLD_MAX} s (0 = every message)")
        elif kind == 'gpio_pulse' and not _finite(act.get('seconds', 1.0)):
            errors.append(f"action {idx + 1}: seconds must be a number")
        elif kind == 'text_variant' and not str(act.get('call', '') or '').strip():
            errors.append(f"action {idx + 1}: call missing (own station)")
        elif kind == 'text_variant' and not valid_variant(act.get('variant')):
            errors.append(f"action {idx + 1}: variant must be 1-16 of a-z 0-9 _ -")
        elif kind == 'dx_mode':
            errors += [f"action {idx + 1}: {err}" for err in _dx_action_errors(act)]
    trig = (rule.get('trigger') or {}).get('type')
    if trig == 'dx_mode' and any(a.get('type') == 'dx_mode' for a in actions):
        errors.append('a rule triggered by the DX mode may not switch the DX mode (no loops)')
    if trig in EVENT_TRIGGERS and any(a.get('type') == 'dx_mode' and a.get('on', True) is True
                                      and a.get('follow') is True for a in actions):
        # an event trigger is active for one tick: 'follow' would end the DX mode right after the start
        errors.append('DX mode follow needs a state trigger (gpio_level, alarm, window, sensor)')
    if trig == 'mqtt' and is_radio_rule(rule) and not rule.get('mqtt_radio_ok') and not rule.get('imported'):
        # an imported rule never runs and comes without the flag (rules_store.for_import); switching it on
        # checks again, so the sysop has to tick 'MQTT may transmit' in the local editor first
        errors.append('MQTT may trigger radio actions only with mqtt_radio_ok (F13)')
    brake = dict(brake_defaults(), **(rule.get('brake') or {}))
    try:
        interval = float(brake['min_interval_s'])
        per_hour = float(brake['max_per_hour'])
    except (TypeError, ValueError):
        return errors + ['brake values must be numbers'], warnings
    if not (math.isfinite(interval) and math.isfinite(per_hour)):
        return errors + ['brake values must be finite numbers'], warnings
    if not per_hour.is_integer():
        errors.append('brake: sends per hour must be a whole number')
    if not is_radio_rule(rule):
        # review R21b: the brake only acts on radio actions; a local rule (GPIO, $Var, message)
        # is never refused because of its brake values
        return errors, warnings
    if interval < BRAKE_HARD_MIN or not 1 <= per_hour <= BRAKE_HARD_MAX_PER_HOUR:
        errors.append(f'brake cannot be switched off (interval at least {int(BRAKE_HARD_MIN)} s, '
                      f'1 to {BRAKE_HARD_MAX_PER_HOUR} per hour)')
    if rule.get('source') == 'remote' and interval < BRAKE_REMOTE_MIN:
        errors.append(f'from remote the brake interval is at least {int(BRAKE_REMOTE_MIN)} s')
    elif interval < BRAKE_WARN_BELOW:
        warnings.append(f'brake interval under {int(BRAKE_WARN_BELOW)} s: risk of flooding the channel')
    return errors, warnings


# ---------------------------------------------------------------------------- send brake
def _num(value, default, low, high):
    """ float in [low, high]; not a number or not finite -> default """
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return min(max(value, low), high)


_NAME_ONLY = ('name', 'description')       # texts for people: changing them changes nothing a rule does


def _same_work(new, old) -> bool:
    """ True when two versions of a rule do the same (they differ in name/description at most) """
    if new is None or old is None:
        return False
    return {k: v for k, v in new.items() if k not in _NAME_ONLY} == \
        {k: v for k, v in old.items() if k not in _NAME_ONLY}


def brake_limits(rule: dict) -> tuple:
    """ (interval s, sends per hour) of a rule, clamped to the hard limits """
    brake = rule.get('brake') or {}
    floor = BRAKE_REMOTE_MIN if rule.get('source') == 'remote' else BRAKE_HARD_MIN
    interval = _num(brake.get('min_interval_s', BRAKE_MIN_INTERVAL), BRAKE_MIN_INTERVAL, floor, BRAKE_MAX_INTERVAL)
    per_hour = int(_num(brake.get('max_per_hour', BRAKE_PER_HOUR), BRAKE_PER_HOUR, 1, BRAKE_HARD_MAX_PER_HOUR))
    return interval, per_hour


class SendBrake:
    """ every radio action is one send. Per (rule, action): minimum interval; per rule: sends per
    hour; global: sends per hour (all rules). """

    def __init__(self, global_per_hour=BRAKE_GLOBAL_PER_HOUR, clock=time.time):
        self.global_per_hour = int(_num(global_per_hour, BRAKE_GLOBAL_PER_HOUR, 1, BRAKE_GLOBAL_PER_HOUR))
        self._clock = clock
        self._last = {}             # (rule id, action index): time of the last send
        self._hist = {}             # rule id: deque of send times (last hour)
        self._global = deque()
        self.denied = 0
        self._undo = None           # (key, previous last time, time) of the last allow(), for refund()
        # fnc(state dict) after each allowed send, e.g. to keep it in a file, so a restart does not open the
        # brake again (decision Koordination 22.12. b, all triggers); None = memory only
        self.on_send = None

    @staticmethod
    def _trim(dq, now):
        while dq and dq[0] <= now - 3600.0:
            dq.popleft()

    def allow(self, rule: dict, action_idx: int = 0) -> tuple:
        """ one send of action action_idx of the rule: (True, '') and counts it, or (False, reason) """
        now = self._clock()
        rid = rule.get('id')
        interval, per_hour = brake_limits(rule)
        hist = self._hist.setdefault(rid, deque())
        self._trim(hist, now)
        self._trim(self._global, now)
        last = self._last.get((rid, action_idx))
        reason = ''
        if last is not None and now - last < interval:
            reason = f"interval {int(interval)} s"
        elif len(hist) >= per_hour:
            reason = f"{per_hour}/h for this rule"
        elif len(self._global) >= self.global_per_hour:
            reason = f"{self.global_per_hour}/h for all rules"
        if reason:
            self.denied += 1
            return False, reason
        self._undo = ((rid, action_idx), self._last.get((rid, action_idx)), now)
        self._last[(rid, action_idx)] = now
        hist.append(now)
        self._global.append(now)
        if self.on_send is not None:
            try:
                self.on_send(self.state())
            except Exception as ex:         # the send itself is allowed; only the copy on disk is missing
                logger.error(LOG_TAG + f"send brake listener: {ex!r}")
        return True, ''

    def refund(self, rule: dict, action_idx: int = 0) -> bool:
        """ the last allow() of this action sent nothing (port down, beacon switched off, ...): it does not
        count, so the action can send as soon as it can again (bug hunt R42). Only the very last allow(). """
        undo = self._undo
        if undo is None or undo[0] != (rule.get('id'), action_idx):
            return False
        self._undo = None
        key, prev, when = undo
        if prev is None:
            self._last.pop(key, None)
        else:
            self._last[key] = prev
        for dq in (self._hist.get(key[0]), self._global):
            if dq and dq[-1] == when:
                dq.pop()
        if self.on_send is not None:
            try:
                self.on_send(self.state())
            except Exception as ex:
                logger.error(LOG_TAG + f"send brake listener: {ex!r}")
        return True

    def state(self) -> dict:
        """ the sends of the brake as JSON-ready data: {'last': [[rule id, action, time]], 'hist': {rule id:
        [time]}, 'global': [time]} (wall clock, so it is still right after a restart) """
        now = self._clock()
        self._trim(self._global, now)
        return {
            'last': [[rid, idx, t] for (rid, idx), t in self._last.items() if now - t < BRAKE_MAX_INTERVAL],
            'hist': {rid: list(dq) for rid, dq in self._hist.items() if dq and dq[-1] > now - 3600.0},
            'global': list(self._global),
        }

    def load_state(self, data):
        """ sends of the last run (state()); wrong entries are left out. A time in the future (clock set back)
        counts as now: the brake stays closed rather than open. """
        now = self._clock()
        bad = 0

        def when(val):
            if isinstance(val, bool) or not isinstance(val, (int, float)) or val != val:
                return None
            return min(float(val), now)

        last, hist, glob = {}, {}, deque()
        data = data if isinstance(data, dict) else {}
        for item in data.get('last') or []:
            ok = isinstance(item, (list, tuple)) and len(item) == 3 and isinstance(item[0], str) \
                and isinstance(item[1], int) and not isinstance(item[1], bool) and when(item[2]) is not None
            if not ok:
                bad += 1
                continue
            last[(item[0], item[1])] = when(item[2])
        for rid, times in (data.get('hist') or {}).items() if isinstance(data.get('hist'), dict) else ():
            got = sorted(t for t in map(when, times if isinstance(times, list) else []) if t is not None)
            if isinstance(rid, str) and got:
                hist[rid] = deque(t for t in got if t > now - 3600.0)
            else:
                bad += 1
        glob.extend(sorted(t for t in map(when, data.get('global') or []) if t is not None and t > now - 3600.0))
        if bad:
            logger.warning(LOG_TAG + f"send brake state: {bad} wrong entr(y/ies) left out")
        self._last, self._hist, self._global = last, hist, glob


# ---------------------------------------------------------------------------- facts
class Facts:
    """ what the engine may read, given from outside (S4c: GPIO snapshot, core alarms, sensor
    store). Everything optional; a missing value reads as None. """

    def __init__(self, gpio=None, alarms=None, sensor=None, now=None, dx_mode=None):
        self.gpio = gpio or (lambda pin: None)            # pin -> logical level or None
        self.dx_mode = dx_mode or (lambda port: None)     # port or None (any) -> DX mode on, None = unknown
        self.alarms = alarms or (lambda name: False)      # alarm name -> bool
        self.sensor = sensor or (lambda name: None)       # sensor name -> value or None
        self.now = now or datetime.now                    # -> local datetime


# ---------------------------------------------------------------------------- engine
class _RuleState:
    __slots__ = ('active', 'trig', 'level', 'cand', 'cand_since', 'sensor_on', 'cond_sensor_on')

    def __init__(self):
        self.active = False         # rule result (trigger and condition) of the last tick
        self.trig = False
        self.level = None           # gpio_edge: debounced level
        self.cand = None            # gpio_edge: level waiting for the debounce time
        self.cand_since = 0.0
        self.sensor_on = False      # hysteresis state of a sensor trigger
        self.cond_sensor_on = False


class RuleEngine:
    """ tick() evaluates all rules (core loop, e.g. every 0.5 s); fire() queues cli/mqtt events.
    executors: {action type: fnc(action, event, rule)} with event 'on' | 'off' | 'tick'.
    A missing executor or an exception is logged (throttled) and does not stop the other rules. """

    def __init__(self, rules=None, facts: Facts = None, executors=None, clock=time.time, brake: SendBrake = None):
        self._clock = clock
        self.facts = facts or Facts()
        self.executors = dict(executors or {})
        self.brake = brake or SendBrake(clock=clock)
        self._throttle = Throttle()
        # fire()/fire_dx() come from other threads (CLI, MQTT, DX mode listener, GUI), tick() from the core: the
        # lock makes 'take the list' and 'append' atomic, so an event never lands in a list a tick already
        # works on (bug hunt R42: it was seen by some rules only, then dropped). At most EVENTS_MAX per tick.
        self._ev_lock = threading.Lock()
        self._events = []
        self._dx_events = []
        self._rules = []
        self._state = {}
        # 'time' trigger: {rule id: ['YYYY-MM-DD', minute of 'at']} of the last event. Kept apart from the rule
        # state, so a changed rule (or, through on_time_done and load_time_done, a restart) does not run the
        # event of the day a second time inside the 2 minutes of catch-up (bug hunt R42)
        self._time_done = {}
        self.on_time_done = None    # fnc(dict) after a change, e.g. to keep it in a file; None = memory only
        self.time_exists = local_time_exists    # (date, minute) -> bool; tests replace it
        # result of an 'on' (PRIO 69 S3, planner): on_result(rule, result, reason) with result
        # 'ok' | 'skipped' | 'error'; None = nobody listens (the engine behaves the same either way)
        self.on_result = None
        self.set_rules(rules or [])

    # ---------------------------------------------------------------- rules
    def set_rules(self, rules):
        """ new rule list; rules that are no longer there (or changed) get their 'off' first """
        keep = {}
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            errors, _warn = validate_rule(rule)
            if errors:
                logger.error(LOG_TAG + f"rule {rule.get('id')!r} not loaded: {'; '.join(errors)}")
                continue
            if rule['id'] in keep:
                logger.error(LOG_TAG + f"rule {rule['id']!r} not loaded: id twice")
                continue
            keep[rule['id']] = dict(rule)
        old = {r['id']: r for r in self._rules}
        for rid, rule in old.items():
            st = self._state.get(rid)
            if st is not None and st.active and not _same_work(keep.get(rid), rule):
                self._run(rule, 'off')
        # unchanged rules keep their state (edge level, hysteresis, active), changed ones start new; a new name
        # alone is no change (decision Koordination 22.12. c: no 'off' and no second 'on')
        self._state = {rid: st for rid, st in self._state.items()
                       if rid in keep and _same_work(keep[rid], old.get(rid))}
        self._rules = list(keep.values())

    def rules(self) -> list:
        return [dict(r) for r in self._rules]

    def is_active(self, rule_id: str) -> bool:
        st = self._state.get(rule_id)
        return bool(st and st.active)

    def time_done(self) -> dict:
        """ {rule id: ['YYYY-MM-DD', minute]} of the last 'time' event (a copy, JSON-ready) """
        return {rid: list(val) for rid, val in self._time_done.items()}

    def load_time_done(self, data):
        """ days of the last 'time' events, e.g. from the file of the last run; wrong entries are left out """
        out = {}
        for rid, val in (data.items() if isinstance(data, dict) else ()):
            if isinstance(rid, str) and isinstance(val, (list, tuple)) and len(val) == 2 \
                    and isinstance(val[0], str) and isinstance(val[1], int) and not isinstance(val[1], bool):
                out[rid] = (val[0], val[1])
        self._time_done = out

    def _due_minute(self, day, at) -> int:
        """ 'at', or when summer time skips it that day, the first valid minute after the gap (02:30 -> 03:00):
        it runs then, once (decision Koordination 22.12., like cron) """
        due = at
        try:
            while due < 24 * 60 and not self.time_exists(day, due):
                due += 1
        except Exception as ex:             # a broken clock check must not stop the rules: plain 'at'
            log_throttled(logger, logging.ERROR, 'rule_time_exists', LOG_TAG + f"local time check: {ex!r}",
                          throttle=self._throttle)
            return at
        return due

    def _time_event(self, rid, now_dt, at) -> bool:
        """ 'time' trigger: True once per day, in the minute 'at' or up to 2 min later (summer time: see
        _due_minute) """
        minute = now_dt.hour * 60 + now_dt.minute
        if minute < at:
            return False
        today = now_dt.date().isoformat()
        if self._time_done.get(rid) == (today, at):
            return False
        # Prune days of rules that are gone; the rule list is short (at most 64 own rules)
        ids = {r['id'] for r in self._rules}
        self._time_done = {k: v for k, v in self._time_done.items() if k in ids}
        self._time_done[rid] = (today, at)
        if self.on_time_done is not None:
            try:
                self.on_time_done(self.time_done())
            except Exception as ex:
                log_throttled(logger, logging.ERROR, 'rule_time_done',
                              LOG_TAG + f"time state listener: {ex!r}", throttle=self._throttle)
        return minute < self._due_minute(now_dt.date(), at) + 2     # missed by more than 2 min (PoPT was off): skip

    def fire(self, kind: str, key: str) -> bool:
        """ event from outside: ('cli', 'TUER') or ('mqtt', 'popt/x/door'); any thread. False: too many
        events since the last tick, this one is dropped (logged) """
        return self._queue(False, (str(kind), str(key)[:TEXT_EVENT_MAX]))

    def fire_dx(self, event: dict) -> bool:
        """ DX mode switched (core/dx_mode.py listener): {'on': bool, 'by': str, 'ports': [int]}; any thread """
        return self._queue(True, dict(event))

    def _queue(self, dx: bool, item) -> bool:
        with self._ev_lock:
            target = self._dx_events if dx else self._events
            if len(target) >= EVENTS_MAX:
                full = True
            else:
                target.append(item)
                full = False
        if full:
            log_throttled(logger, logging.WARNING, 'rule_events_full',
                          LOG_TAG + f"more than {EVENTS_MAX} events in one tick: event dropped",
                          throttle=self._throttle)
        return not full

    # ---------------------------------------------------------------- evaluation
    def _gpio(self, pin):
        val = self.facts.gpio(pin)
        return None if val is None else bool(val)

    def _sensor_state(self, part, value, on):
        if value is None:
            return False
        try:
            value = float(value)
            hyst = abs(float(part.get('hysteresis', 0) or 0))
            if 'above' in part:         # on above the limit, off again only below limit - hysteresis
                limit = float(part['above'])
                return value > (limit - hyst if on else limit)
            limit = float(part['below'])  # on below the limit, off again only above limit + hysteresis
            return value < (limit + hyst if on else limit)
        except (TypeError, ValueError):
            return False

    def _trigger(self, rule, st, now_dt, now, events, dx_events=()) -> bool:
        trig = rule['trigger']
        kind = trig['type']
        if kind == 'gpio_level':
            return self._gpio(trig['pin']) == bool(trig.get('level', True))
        if kind == 'alarm':
            return bool(self.facts.alarms(trig['alarm']))
        if kind == 'window':
            return in_window(now_dt, trig['from'], trig['to'], trig.get('days'))
        if kind == 'sensor':
            st.sensor_on = self._sensor_state(trig, self.facts.sensor(trig['name']), st.sensor_on)
            return st.sensor_on
        if kind == 'gpio_edge':
            return self._edge(trig, st, now)
        if kind == 'time':
            days = trig.get('days')
            if days and now_dt.weekday() not in days:
                return False
            return self._time_event(rule['id'], now_dt, parse_hhmm(trig['at']))
        if kind == 'cli':
            return ('cli', str(trig['command']).upper()) in {(k, v.upper()) for k, v in events}
        if kind == 'mqtt':
            return ('mqtt', str(trig['topic'])) in events
        if kind == 'dx_mode':
            return any(self._dx_match(trig, rule['id'], ev) for ev in dx_events)
        return False

    @staticmethod
    def _dx_match(trig, rid, ev) -> bool:
        by = str(ev.get('by') or '')
        if by == f'rule:{rid}':
            return False                            # never its own switching
        if bool(ev.get('on')) != trig.get('on', True):
            return False
        if not ev.get('ports'):
            return False                            # start on ports already on: nothing switched
        if 'by' in trig and by.split(':', 1)[0] != trig['by']:
            return False
        return 'port' not in trig or trig['port'] in (ev.get('ports') or ())

    def _edge(self, trig, st, now) -> bool:
        level = self._gpio(trig['pin'])
        if level is None:
            return False
        if st.level is None:                     # first reading: no edge
            st.level = level
            return False
        if level == st.level:
            st.cand = None
            return False
        if st.cand != level:
            st.cand, st.cand_since = level, now
        if now - st.cand_since < float(trig.get('debounce_ms', 0) or 0) / 1000.0:
            return False
        st.level, st.cand = level, None
        edge = trig.get('edge', 'rising')
        return edge == 'both' or (edge == 'rising') == level

    def _condition(self, rule, st, now_dt) -> bool:
        cond = rule.get('condition')
        if not cond:
            return True
        kind = cond['type']
        if kind == 'window':
            return in_window(now_dt, cond['from'], cond['to'], cond.get('days'))
        if kind == 'gpio_level':
            return self._gpio(cond['pin']) == bool(cond.get('level', True))
        if kind == 'sensor':
            st.cond_sensor_on = self._sensor_state(cond, self.facts.sensor(cond['name']), st.cond_sensor_on)
            return st.cond_sensor_on
        if kind == 'dx_mode':
            on = self.facts.dx_mode(cond.get('port'))
            return on is not None and on == cond.get('active', True)     # unknown: never met
        return False

    def tick(self):
        now = self._clock()
        now_dt = self.facts.now()
        with self._ev_lock:
            events, self._events = tuple(self._events), []
            dx_events, self._dx_events = tuple(self._dx_events), []
        for rule in self._rules:
            if not rule.get('enabled', True) or rule.get('imported'):
                # an imported rule never runs, whatever 'enabled' says, until the sysop switches it on here
                # (rules_store.switch_on removes the mark); SECURITY>CLI-28 SOLL 1: also not by RULE FIRE
                continue
            st = self._state.setdefault(rule['id'], _RuleState())
            try:
                trig = self._trigger(rule, st, now_dt, now, events, dx_events)
                active = bool(trig) and self._condition(rule, st, now_dt)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('rule_eval', rule['id']),
                              LOG_TAG + f"rule {rule['id']!r}: {ex}", throttle=self._throttle)
                continue
            if active and not st.active:
                self._run(rule, 'on')
            elif st.active and not active:
                self._run(rule, 'off')
            st.active = active
            self._run(rule, 'tick')

    # ---------------------------------------------------------------- actions
    def _run(self, rule, event):
        braked, not_sent, failed = False, False, ''
        for idx, act in enumerate(rule.get('actions') or []):
            kind = act.get('type')
            if event == 'tick' and kind not in TICK_ACTIONS:
                continue
            if kind in RADIO_ACTIONS:
                if event != 'on':
                    continue                        # radio actions only on 'on'
                radio_ok, reason = self.brake.allow(rule, idx)     # every radio action is one send
                if not radio_ok:
                    braked = True
                    log_throttled(logger, logging.WARNING, ('rule_brake', rule['id'], idx),
                                  LOG_TAG + f"rule {rule['id']!r} action {idx + 1} ({kind}): send brake ({reason})",
                                  throttle=self._throttle)
                    continue
            fnc = self.executors.get(kind)
            if fnc is None:
                log_throttled(logger, logging.WARNING, ('rule_noexec', kind),
                              LOG_TAG + f"no executor for action {kind!r}", throttle=self._throttle)
                continue
            try:
                done = fnc(act, event, rule)
                if done is False and kind in RADIO_ACTIONS:
                    # nothing went out: the send does not count for the brake, the result says skipped
                    self.brake.refund(rule, idx)
                    not_sent = True
            except Exception as ex:
                if kind in RADIO_ACTIONS and event == 'on':
                    self.brake.refund(rule, idx)
                failed = failed or f"{kind}: {type(ex).__name__}"
                log_throttled(logger, logging.ERROR, ('rule_exec', rule['id'], kind),
                              LOG_TAG + f"rule {rule['id']!r} action {kind}: {ex}", throttle=self._throttle)
        if event == 'on' and self.on_result is not None:
            skipped = 'send_brake' if braked else 'not_sent' if not_sent else ''
            self._tell_result(rule, 'error' if failed else 'skipped' if skipped else 'ok', failed or skipped)

    def _tell_result(self, rule, result, reason):
        try:
            self.on_result(rule, result, reason)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('rule_result', rule.get('id')),
                          LOG_TAG + f"result listener: {ex!r}", throttle=self._throttle)
