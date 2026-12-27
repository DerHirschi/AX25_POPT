"""
Own automation rules as a stored setting (PRIO 69 follow-up, R40; DEV-Config key 'automation_rules_cfg').
Tk-free, stdlib only, Python 3.8. Imports nothing from cfg.popt_config (cfg may import this module).

Stored form, versioned:

    {'version': 1, 'rules': [rule, ...]}

Loading checks every rule twice:
  1. schema (this module): known keys only, right types, bounded texts and numbers, per trigger,
     condition and action type. An unknown key or type rejects the whole rule.
  2. meaning: automation.rules.validate_rule (times, pins, send brake that cannot be switched off).
A rule is loaded whole or not at all; every rejected rule comes back with its reason
(load_rules_cfg -> (rules, rejected)).

Not storable: rules marked 'builtin' (they come from the GPIO settings), actions without an executor
(connect_cmd: no commands from a file), more than RULES_MAX rules. mqtt_publish is storable since R72 PRIO 107
(its executor publishes only a short text, one line, retained under the own <prefix>/rule/<name>; no command,
no free topic - automation/manager._exec_mqtt_publish, mqtt_client/service.publish_rule).

Import (config file of another station or an old backup, SECURITY>PLAN-AUTOMATION-1): for_import() takes
the rules through the same checks and
  - never takes a rule with a GPIO action (pins differ per computer, a wrong pin switches real hardware);
  - switches every rule off that is not identical to a rule that is switched on here, and marks it
    'imported' (from import, not checked). A marked rule never runs, even if 'enabled' says so, until the
    sysop switches it on here: switch_on() (the GUI asks first and shows what the rule sends).
A beacon action whose port does not exist here rejects the rule (port_ok); it is never moved to another port.
audit() writes import, switching on, changing and deleting a rule to the security audit (no texts).
"""
import json
import logging
import math
import re

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from automation.gpio_actions import BUILTIN_PREFIX        # ids of the GPIO rules
from automation.rules import CONDITIONS, TRIGGERS, dx_ports, validate_rule

CFG_KEY = 'automation_rules_cfg'
VERSION = 1
RULES_MAX = 64
ACTIONS_MAX = 8
TEXT_MAX = 80
NAME_MAX = 40
PORTS_MAX = 16
_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}\Z')
_CTRL = re.compile(r'[\x00-\x1f\x7f]')

# ---------------------------------------------------------------- schema
# field kinds: 'int' (not bool), 'num' (finite int/float), 'bool', 'text' (TEXT_MAX), 'hhmm', 'days',
# 'value' (bool or text, for gpio/var on/off values)
_PART_FIELDS = {
    'gpio_level': {'pin': 'int', 'level': 'bool'},
    'gpio_edge':  {'pin': 'int', 'edge': 'text', 'debounce_ms': 'num'},
    'alarm':      {'alarm': 'text'},
    'window':     {'from': 'hhmm', 'to': 'hhmm', 'days': 'days'},
    'time':       {'at': 'hhmm', 'days': 'days'},
    'sensor':     {'name': 'text', 'above': 'num', 'below': 'num', 'hysteresis': 'num'},
    'cli':        {'command': 'text'},
    'mqtt':       {'topic': 'text'},
    'dx_mode':    {'on': 'bool', 'by': 'text', 'port': 'int'},          # trigger (X-G3)
}
_COND_FIELDS = dict(_PART_FIELDS, dx_mode={'active': 'bool', 'port': 'int'})    # condition (X-G2)
_ACTION_FIELDS = {
    'gpio_set':     {'pin': 'int', 'on': 'value', 'off': 'value'},
    'gpio_pulse':   {'pin': 'int', 'seconds': 'num'},
    'gpio_follow':  {'pin': 'int', 'blink': 'num', 'hold': 'num', 'task_timer': 'num', 'value': 'value'},
    'var':          {'name': 'text', 'on': 'value', 'off': 'value'},
    'sysop_msg':    {'on': 'text', 'off': 'text', 'hold_s': 'num'},
    'mqtt_publish': {'name': 'text', 'on': 'text', 'off': 'text'},      # R72 PRIO 107 (gap audit: was not storable)
    'text_variant': {'call': 'text', 'variant': 'text'},
    'beacon':       {'beacon_id': 'text'},
    'aprs_beacon':  {'from_call': 'text'},
    'automail':     {'subject': 'text'},
    'dx_mode':      {'on': 'bool', 'ports': 'ports', 'max_min': 'num', 'follow': 'bool'},
}
_RULE_FIELDS = {'id', 'name', 'enabled', 'trigger', 'condition', 'actions', 'brake', 'source', 'mqtt_radio_ok',
                'imported'}
_BRAKE_FIELDS = {'min_interval_s': 'num', 'max_per_hour': 'num'}
_SOURCES = ('local', 'remote')


def getNew_automation_rules_cfg() -> dict:
    return {'version': VERSION, 'rules': []}


def _field_ok(kind: str, value) -> bool:
    if kind == 'int':
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 9999
    if kind == 'num':
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) \
            and abs(value) <= 1e9
    if kind == 'bool':
        return isinstance(value, bool)
    if kind in ('text', 'hhmm'):
        return isinstance(value, str) and len(value) <= TEXT_MAX and not _CTRL.search(value)
    if kind == 'days':
        return isinstance(value, list) and len(value) <= 7 and \
            all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in value)
    if kind == 'ports':
        return isinstance(value, list) and len(value) <= PORTS_MAX and all(_field_ok('int', p) for p in value)
    if kind == 'value':
        return isinstance(value, bool) or _field_ok('text', value)
    return False


def _check_fields(part, fields: dict, what: str) -> list:
    if not isinstance(part, dict):
        return [f"{what}: not an object"]
    errors = []
    for key, value in part.items():
        if key == 'type':
            continue
        kind = fields.get(key)
        if kind is None:
            errors.append(f"{what}: unknown field {key!r}")
        elif not _field_ok(kind, value):
            errors.append(f"{what}: field {key!r} has a wrong type or is too long")
    return errors


def schema_errors(rule) -> list:
    """ structure of one stored rule; [] = fine (the meaning is checked by validate_rule) """
    if not isinstance(rule, dict):
        return ['rule is not an object']
    errors = [f"unknown field {k!r}" for k in rule if k not in _RULE_FIELDS]
    rid = rule.get('id')
    if not isinstance(rid, str) or not _ID.match(rid):
        errors.append('id must be 1-32 of A-Z a-z 0-9 _ . - (starting with a letter or digit)')
    elif rid.startswith(BUILTIN_PREFIX):
        errors.append(f"id {rid!r}: the prefix {BUILTIN_PREFIX!r} belongs to the GPIO rules")
    if 'name' in rule and not (isinstance(rule['name'], str) and len(rule['name']) <= NAME_MAX
                               and not _CTRL.search(rule['name'])):
        errors.append(f'name must be a text of at most {NAME_MAX} characters')
    for key in ('enabled', 'mqtt_radio_ok', 'imported'):
        if key in rule and not isinstance(rule[key], bool):
            errors.append(f"{key} must be true/false")
    if 'source' in rule and rule['source'] not in _SOURCES:
        errors.append(f"source must be one of {', '.join(_SOURCES)}")
    trig = rule.get('trigger')
    kind = trig.get('type') if isinstance(trig, dict) else None
    if not isinstance(kind, str) or kind not in TRIGGERS or kind not in _PART_FIELDS:
        errors.append(f"trigger: unknown type {kind!r}")
    else:
        errors += _check_fields(trig, _PART_FIELDS[kind], 'trigger')
    cond = rule.get('condition')
    if cond is not None:
        ckind = cond.get('type') if isinstance(cond, dict) else None
        if not isinstance(ckind, str) or ckind not in CONDITIONS:
            errors.append(f"condition: unknown type {ckind!r}")
        else:
            errors += _check_fields(cond, _COND_FIELDS[ckind], 'condition')
    actions = rule.get('actions')
    if not isinstance(actions, list) or not 1 <= len(actions) <= ACTIONS_MAX:
        errors.append(f"actions: 1 to {ACTIONS_MAX} needed")
    else:
        for idx, act in enumerate(actions):
            akind = act.get('type') if isinstance(act, dict) else None
            if not isinstance(akind, str) or akind not in _ACTION_FIELDS:
                errors.append(f"action {idx + 1}: type {akind!r} cannot be stored")
            else:
                errors += _check_fields(act, _ACTION_FIELDS[akind], f"action {idx + 1}")
    if 'brake' in rule:
        errors += _check_fields(rule['brake'], _BRAKE_FIELDS, 'brake')
    return errors


def beacon_port(beacon_id):
    """ port of a beacon action ('port:OWN>DEST', automation.manager.beacon_key) or None """
    head = str(beacon_id or '').split(':', 1)[0]
    return int(head) if head.isdigit() and ':' in str(beacon_id) else None


def check_rule(rule, port_ok=None) -> list:
    """ all reasons against storing/loading one rule; [] = it can be loaded. port_ok(port_id) -> bool:
    the port of a beacon action must exist here (None = not checked, e.g. tools without a config) """
    errors = schema_errors(rule)
    if errors:
        return errors
    errors = list(validate_rule(rule)[0])
    if port_ok is not None:
        for idx, act in enumerate(rule['actions']):
            if act['type'] != 'beacon':
                continue
            port = beacon_port(act.get('beacon_id'))
            if port is None or not port_ok(port):
                errors.append(f"action {idx + 1}: port {port if port is not None else '?'} does not exist here")
        for port in sorted(set(dx_ports(rule))):
            if not port_ok(port):
                errors.append(f"DX mode: port {port} does not exist here")
    return errors


def _rid(rule) -> str:
    rid = rule.get('id') if isinstance(rule, dict) else None
    return rid if isinstance(rid, str) and rid else '?'


def load_rules_cfg(raw, port_ok=None) -> tuple:
    """ stored setting -> (rules, rejected). rules: copies of every rule that passed all checks, in order;
    rejected: [(id, reason)]. A wrong version or form rejects everything (nothing half loaded).
    A rule marked 'imported' is loaded switched off (it runs only after switch_on). """
    if raw is None or raw == {}:
        return [], []
    if not isinstance(raw, dict):
        return [], [('*', 'setting is not an object')]
    if raw.get('version') != VERSION:
        return [], [('*', f"unknown version {raw.get('version')!r} (this PoPT reads version {VERSION})")]
    unknown = [k for k in raw if k not in ('version', 'rules')]
    if unknown:
        return [], [('*', f"unknown field(s) {', '.join(map(repr, unknown))}")]
    rules = raw.get('rules', [])
    if not isinstance(rules, list):
        return [], [('*', 'rules is not a list')]
    if len(rules) > RULES_MAX:
        return [], [('*', f"{len(rules)} rules, at most {RULES_MAX}")]
    ok, rejected, seen = [], [], set()
    for rule in rules:
        errors = check_rule(rule, port_ok)
        if not errors and rule['id'] in seen:
            errors = ['id twice']
        if errors:
            rejected.append((_rid(rule), '; '.join(errors)))
            continue
        seen.add(rule['id'])
        rule = json.loads(json.dumps(rule))             # a plain copy: no shared lists with the caller
        if rule.get('imported'):
            rule['enabled'] = False                     # from import, not checked here: never runs
        ok.append(rule)
    return ok, rejected


def normalize_automation_rules_cfg(raw) -> dict:
    """ for POPT_CFG get/set: the loadable rules only, in the current version """
    rules, _rejected = load_rules_cfg(raw)
    return {'version': VERSION, 'rules': rules}


def _canon(rule: dict) -> str:
    return json.dumps(rule, sort_keys=True)


def has_gpio_action(rule: dict) -> bool:
    return any(str(a.get('type', '')).startswith('gpio_') for a in rule.get('actions') or [])


def for_import(raw, local, port_ok=None, merge=False) -> tuple:
    """ setting from a config file -> (FULL setting to store, rejected). Same checks as loading; a rule with
    a GPIO action is rejected. A rule stays switched on only if the very same rule is switched on here
    already; all others come in switched off and marked 'imported'.
    merge=False: only the rules of the file. merge=True: local rules whose id is not in the file stay as
    they are, the file wins per id (in the local order, new ids at the end). More than RULES_MAX rules
    after merging: nothing changes, the local setting is returned as it is. """
    rules, rejected = load_rules_cfg(raw, port_ok)
    here, _ = load_rules_cfg(local)
    on_here = {_canon(r) for r in here if r.get('enabled', True)}
    new = []
    for rule in rules:
        if has_gpio_action(rule):
            rejected.append((rule['id'], 'GPIO actions are never imported (pins differ per computer)'))
            continue
        if not (rule.get('enabled', True) and _canon(rule) in on_here):
            rule['enabled'] = False
            rule['imported'] = True
            # 'MQTT may transmit' is set only in the editor at this computer (Security MUSS on 26f1d251):
            # switch_on of the imported rule must not bring it along
            rule.pop('mqtt_radio_ok', None)
        new.append(rule)
    if merge:
        by_id = {r['id']: r for r in new}
        out = [by_id.pop(r['id'], r) for r in here] + [r for r in new if r['id'] in by_id]
    else:
        out = new
        new_ids = {r['id'] for r in new}
        gone = sum(1 for r in here if has_gpio_action(r) and r['id'] not in new_ids)
        if gone:
            rejected.append(('*', f'{gone} local rule(s) with GPIO actions removed (replace)'))
    for rid, why in rejected:
        log_throttled(logger, logging.WARNING, ('automation_import', rid),
                      f"Automation: imported rule {repr(rid)[:80]} not taken: {str(why)[:80]}")
    if len(out) > RULES_MAX:
        rejected.append(('*', f"{len(out)} rules after the import, at most {RULES_MAX}: nothing imported"))
        return {'version': VERSION, 'rules': here}, rejected
    return {'version': VERSION, 'rules': out}, rejected


def switch_on(rule: dict) -> dict:
    """ the local sysop switches a rule on (for an imported one: after the GUI showed what it sends);
    the mark 'imported' goes away. Returns a new dict. """
    rule = json.loads(json.dumps(rule))
    rule['enabled'] = True
    rule.pop('imported', None)
    return rule


AUDIT_ACTIONS = ('rule_import', 'rule_on', 'rule_set', 'rule_del')


def audit(security, action: str, call: str = '', rule=None, **detail) -> bool:
    """ security audit of a rule change (SECURITY>PLAN-AUTOMATION-1 point 4): rule id and action types,
    never texts; detail: further short fields (e.g. mqtt_radio_ok='on'). A failing audit never stops the change;
    it is logged (throttled). """
    if action not in AUDIT_ACTIONS:
        raise ValueError(f'unknown audit action {action!r}')
    rule = rule if isinstance(rule, dict) else {}
    types = ','.join(str(a.get('type', '?')) for a in rule.get('actions') or [] if isinstance(a, dict))
    try:
        security.audit('automation', action, call=str(call or ''), rule=_rid(rule), actions=types, **detail)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('automation_audit', action),
                      f"Automation: audit {action}: {ex!r}")
        return False
    return True
