"""
Rule API for editors (gap audit R42 B2/A19, DEV-Koordination 22.12.): list, check, add, change, delete and
switch own automation rules, and fire a 'cli' trigger. Tk-free, stdlib only, Python 3.8.

Every return value is plain data (dict, list, str, bool), so the planner tab (DEV-Scheduler), the CLI (DEV-CLI)
and later the web use it unchanged. Texts of reasons are English keys/sentences of the checks; the caller
translates or shows them as they are.

    api = RuleApi(get_manager=core.get_automation)      # cfg and security audit injectable for tests
    kinds(), fields(kind, part), describe(rule, lang)   # forms of the editor without its own rule knowledge
    fingerprint(rule); switch_on/off(..., expect=fp)    # System-Web: never switch a rule changed meanwhile

Storage: the setting 'automation_rules_cfg' (automation/rules_store.py, version 1) through the config object;
saved at once, then the manager loads it in its next tick (reload_rules). Every writing call
  - checks the whole new rule with rules_store.check_rule (schema, validate_rule, ports here) and refuses
    with the reason;
  - never touches a builtin rule (the GPIO alarm outputs; they come from the GPIO settings);
  - writes the security audit (rule id and action types, never texts) with who ('GUI', 'WEB <call>', ...).
An imported rule is switched on only with confirmed=True, after the editor showed confirm_info()
(SECURITY>PLAN-AUTOMATION-1 SOLL-1: trigger, source, mqtt_radio_ok, ports, targets, texts, timing).
fire_cli() runs 'cli' rules only with the sysop right of the caller; radio actions keep the send brake.
"""
import copy
import hashlib
import json
import logging
import re
import threading

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from automation import rules_store as rs
from automation.gpio_actions import BUILTIN_PREFIX
from automation.rules import (ALARMS, CONDITIONS, DX_BY, RADIO_ACTIONS, SYSMSG_HOLD_DEFAULT, is_radio_rule,
                              validate_rule)

LOG_TAG = 'Automation API: '
WHO_LOCAL = 'GUI'                   # who of the rule editor at the PoPT computer (schedule/rule_view.WHO)
_CLI_CMD = re.compile(r'^[A-Za-z][A-Za-z0-9]{0,11}\Z')      # same as the 'cli' trigger (rules._check_part)

# a minimal valid trigger per type for new_template (the editor fills in the rest)
_TEMPLATE_TRIGGERS = {
    'gpio_level': {'type': 'gpio_level', 'pin': 17, 'level': True},
    'gpio_edge': {'type': 'gpio_edge', 'pin': 17, 'edge': 'rising', 'debounce_ms': 50},
    'alarm': {'type': 'alarm', 'alarm': 'sysop'},
    'window': {'type': 'window', 'from': '22:00', 'to': '06:00'},
    'time': {'type': 'time', 'at': '08:00'},
    'sensor': {'type': 'sensor', 'name': 'cpuTemp', 'above': 70, 'hysteresis': 2},
    'cli': {'type': 'cli', 'command': 'GO'},
    'mqtt': {'type': 'mqtt', 'topic': 'popt/rule'},
    'dx_mode': {'type': 'dx_mode', 'on': True},
}


# ---------------------------------------------------------------------------- field description (editor forms)
# Stable field names = the keys of the stored rule (rules_store schema; a test keeps both equal).
# typ: int, float, str, bool, hhmm, days (0..6), choice, ports (list of int), pin, call, text (free text, 80)
def _f(key, typ, required=False, choices=None, default=None, unit=None, label=None):
    out = {'key': key, 'typ': typ, 'required': required, 'choices': list(choices) if choices else None,
           'default': default, 'unit': unit}
    if label:
        out['label'] = list(label)      # per GUI language (DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
    return out


_HOLD_LABEL = ('Gleiche Meldung höchstens alle (0 = aus)', 'Same message at most every (0 = off)',
               'Zelfde melding hoogstens elke (0 = uit)', 'Même message au plus toutes les (0 = désactivé)',
               'Stejná zpráva nejvýše každých (0 = vyp.)', 'Ta sama wiadomość najwyżej co (0 = wył.)',
               'Mesma mensagem no máximo a cada (0 = desligado)', 'Stesso messaggio al massimo ogni (0 = off)',
               'То же сообщение не чаще раза в (0 = выкл.)', 'Те саме повідомлення не частіше разу на (0 = вимк.)',
               'Mismo mensaje como máximo cada (0 = desactivado)')


_TRIGGER_FIELDS = {
    'gpio_level': [_f('pin', 'pin', True, default=17), _f('level', 'bool', default=True)],
    'gpio_edge': [_f('pin', 'pin', True, default=17), _f('edge', 'choice', choices=('rising', 'falling', 'both'),
                                                            default='rising'),
                  _f('debounce_ms', 'int', default=50, unit='ms')],
    'alarm': [_f('alarm', 'choice', True, choices=ALARMS, default='sysop')],
    'window': [_f('from', 'hhmm', True, default='22:00'), _f('to', 'hhmm', True, default='06:00'), _f('days', 'days')],
    'time': [_f('at', 'hhmm', True, default='08:00'), _f('days', 'days')],
    'sensor': [_f('name', 'str', True), _f('above', 'float'), _f('below', 'float'),
               _f('hysteresis', 'float', default=0)],
    'cli': [_f('command', 'str', True, default='GO')],
    'mqtt': [_f('topic', 'str', True)],
    'dx_mode': [_f('on', 'bool', default=True), _f('by', 'choice', choices=DX_BY), _f('port', 'int')],
}
_CONDITION_FIELDS = dict(_TRIGGER_FIELDS, dx_mode=[_f('active', 'bool', default=True), _f('port', 'int')])
_CONDITION_FIELDS = {k: v for k, v in _CONDITION_FIELDS.items() if k in CONDITIONS}
_ACTION_FIELDS = {
    'gpio_set': [_f('pin', 'pin', True), _f('on', 'bool', default=True), _f('off', 'bool')],
    'gpio_pulse': [_f('pin', 'pin', True), _f('seconds', 'float', default=1.0, unit='s')],
    'var': [_f('name', 'str', True), _f('on', 'text', default='1'), _f('off', 'text')],
    # R72 PRIO 107 (gap audit): the planner could not make the action; text retained to <prefix>/rule/<name>
    'mqtt_publish': [_f('name', 'str', True), _f('on', 'text', default='ON'), _f('off', 'text')],
    'sysop_msg': [_f('on', 'text'), _f('off', 'text'),
                  _f('hold_s', 'int', default=SYSMSG_HOLD_DEFAULT, unit='s', label=_HOLD_LABEL)],
    'text_variant': [_f('call', 'call', True), _f('variant', 'str', True)],
    'dx_mode': [_f('on', 'bool', default=True), _f('ports', 'ports'), _f('max_min', 'int', unit='min'),
                _f('follow', 'bool', default=False)],
    'beacon': [_f('beacon_id', 'str', True)],
    'aprs_beacon': [_f('from_call', 'call', True)],
    'automail': [_f('subject', 'str', True)],
}
_PARTS = {'trigger': _TRIGGER_FIELDS, 'condition': _CONDITION_FIELDS, 'action': _ACTION_FIELDS}

_NAMES = {      # describe(): short names, (de, en)
    'gpio_level': ('GPIO-Pegel', 'GPIO level'), 'gpio_edge': ('GPIO-Flanke', 'GPIO edge'),
    'alarm': ('Alarm', 'alarm'), 'window': ('Zeitfenster', 'time window'), 'time': ('Uhrzeit', 'time'),
    'sensor': ('Sensor', 'sensor'), 'cli': ('CLI', 'CLI'), 'mqtt': ('MQTT', 'MQTT'),
    'dx_mode': ('DX-Modus', 'DX mode'), 'gpio_set': ('GPIO setzen', 'set GPIO'),
    'gpio_follow': ('GPIO folgt', 'GPIO follows'), 'gpio_pulse': ('GPIO-Puls', 'GPIO pulse'),
    'var': ('Variable', 'variable'), 'sysop_msg': ('Sysop-Meldung', 'sysop message'),
    'mqtt_publish': ('MQTT-Meldung', 'MQTT publish'),
    'text_variant': ('Textvariante', 'text variant'), 'beacon': ('Bake', 'beacon'),
    'aprs_beacon': ('APRS-Bake', 'APRS beacon'), 'automail': ('AutoMail', 'AutoMail'),
}
_DETAIL = {'gpio_level': 'pin', 'gpio_edge': 'pin', 'alarm': 'alarm', 'time': 'at', 'sensor': 'name',
           'cli': 'command', 'mqtt': 'topic'}


def kinds() -> dict:
    """ the types an editor may offer: {'trigger': (...), 'condition': (...), 'action': (...)}
    (gpio_follow is left out: only the builtin GPIO alarm rules use it) """
    return {part: tuple(table) for part, table in _PARTS.items()}


def fields(kind: str, part: str = 'trigger') -> list:
    """ form fields of one type: [{key, typ, required, choices, default, unit}]; part 'trigger' | 'condition' |
    'action' (window, gpio_level, sensor and dx_mode exist as trigger and condition) """
    return copy.deepcopy(_PARTS.get(part, {}).get(kind, []))


def describe(rule, lang: str = 'de', hide_command: bool = False) -> str:
    """ short text for the list: 'Uhrzeit 08:00 -> Bake, Sysop-Meldung'. hide_command: without the command of a
    CLI rule ('CLI -> Bake'), for readers who may not see the RULE FIRE words (System-Web role viewer, decision
    Koordination 22.12.) """
    col = 0 if str(lang).lower().startswith('de') else 1
    if not isinstance(rule, dict):
        return ''
    trig = rule.get('trigger') if isinstance(rule.get('trigger'), dict) else {}
    kind = str(trig.get('type', ''))
    text = _NAMES.get(kind, (kind, kind))[col]
    if kind == 'window':
        text += f" {trig.get('from', '?')}-{trig.get('to', '?')}"
    elif kind == 'cli' and hide_command:
        pass
    elif kind in _DETAIL and _DETAIL[kind] in trig:
        text += f" {trig[_DETAIL[kind]]}"
    elif kind == 'dx_mode':
        text += ' ' + (('an', 'on') if trig.get('on', True) else ('aus', 'off'))[col]
    acts = rule.get('actions') if isinstance(rule.get('actions'), list) else []
    acts = [str(a.get('type', '')) for a in acts if isinstance(a, dict)]
    return f"{text} -> {', '.join(_NAMES.get(a, (a, a))[col] for a in acts)}"


def fingerprint(rule) -> str:
    """ 16 hex chars over what the rule does and is called, without its on/off state: a page that showed the
    rule sends it back with a switch (expect=), so a rule changed meanwhile (editor, import) is never switched
    blind (System-Web stage B, W2) """
    if not isinstance(rule, dict):
        return ''
    body = {k: v for k, v in rule.items() if k != 'enabled'}
    try:
        text = json.dumps(body, sort_keys=True, separators=(',', ':'), default=str)
    except (TypeError, ValueError) as ex:
        logger.warning(LOG_TAG + f"fingerprint: {ex!r}")
        return ''
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _result(ok: bool, reason: str = '', rule_id: str = '') -> dict:
    return {'ok': bool(ok), 'reason': str(reason or ''), 'rule_id': str(rule_id or '')}


def _copy(rule):
    return copy.deepcopy(rule) if isinstance(rule, dict) else rule


def _popt_cfg():
    from cfg.popt_config import POPT_CFG        # late: tests and tools without a config
    return POPT_CFG


def _security():
    from core.security import get_security
    return get_security()


class RuleApi:
    def __init__(self, get_manager=None, cfg=None, security=None):
        self._get_manager = get_manager if callable(get_manager) else (lambda: None)
        self._get_cfg = (lambda: cfg) if cfg is not None else _popt_cfg
        self._get_security = (lambda: security) if security is not None else _security
        self._lock = threading.Lock()           # one writer at a time (GUI thread, CLI thread, web)

    # ================================================================== reading
    def _stored(self) -> list:
        raw = self._get_cfg().get_automation_rules_cfg() or {}
        return [r for r in raw.get('rules', []) if isinstance(r, dict)]

    def _manager(self):
        try:
            return self._get_manager()
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'rule_api_manager', LOG_TAG + f"no rule core: {ex!r}")
            return None

    def _builtin(self) -> list:
        man = self._manager()
        engine = getattr(man, 'engine', None)
        try:
            rules = engine.rules() if engine is not None else []
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'rule_api_builtin', LOG_TAG + f"builtin rules: {ex!r}")
            return []
        return [r for r in rules if r.get('builtin') or str(r.get('id', '')).startswith(BUILTIN_PREFIX)]

    def _active(self, rule_id) -> bool:
        engine = getattr(self._manager(), 'engine', None)
        try:
            return bool(engine.is_active(rule_id)) if engine is not None else False
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'rule_api_active', LOG_TAG + f"active state: {ex!r}")
            return False

    @staticmethod
    def _summary(rule, builtin=False, active=False, rejected='') -> dict:
        """ rejected: why the rule core does not run this stored rule ('' = it is loaded). 'enabled' is what is
        stored; a rejected rule never runs, whatever 'enabled' says, until it is fixed or deleted """
        return {
            'id': str(rule.get('id', '')),
            'name': str(rule.get('name', '') or ''),
            'enabled': bool(rule.get('enabled', True)) and not rule.get('imported'),
            'imported': bool(rule.get('imported')),
            'builtin': bool(builtin),
            'trigger': str((rule.get('trigger') or {}).get('type', '')),
            'actions': [str(a.get('type', '')) for a in rule.get('actions') or [] if isinstance(a, dict)],
            'radio': is_radio_rule(rule),
            'active': bool(active),
            'fp': fingerprint(rule),
            'rejected': str(rejected or ''),
        }

    def list_rules(self) -> list:
        """ own rules (stored, in order), then the builtin GPIO rules (view only). A stored rule the rule core
        refused (a port that is gone, ...) carries the reason in 'rejected' and is listed once (review of the
        rule editor R42: it showed as 'on' and a second time as rejected) """
        refused = {}
        for item in self.rejected():
            refused.setdefault(item['id'], item['reason'])
        port_ok = self._port_ok()
        out = []
        for rule in self._stored():
            rid = rule.get('id')
            why = refused.get(rid)
            if why is None:                     # not (yet) loaded by the core: the same checks as the core
                why = '; '.join(rs.check_rule(rule, port_ok=port_ok))
            out.append(self._summary(rule, active=self._active(rid), rejected=why))
        out += [self._summary(r, builtin=True, active=self._active(r.get('id'))) for r in self._builtin()]
        return out

    def get_rule(self, rule_id):
        for rule in self._stored() + self._builtin():
            if rule.get('id') == rule_id:
                return _copy(rule)
        return None

    def rejected(self) -> list:
        """ rules the last load refused, with the reason (for a hint in the editor) """
        man = self._manager()
        return [{'id': str(rid), 'reason': str(why)} for rid, why in list(getattr(man, 'rejected_rules', []) or [])]

    @staticmethod
    def new_template(trigger_type: str = 'cli') -> dict:
        """ a new, switched-off rule as a start for the editor (not stored) """
        trig = _TEMPLATE_TRIGGERS.get(trigger_type, _TEMPLATE_TRIGGERS['cli'])
        return {'id': '', 'name': '', 'enabled': False, 'trigger': dict(trig), 'condition': None,
                'actions': [{'type': 'sysop_msg', 'on': 'Regel'}],
                'brake': rs_brake_defaults(), 'source': 'local'}

    def check(self, rule) -> dict:
        """ {ok, errors, warnings}: schema, meaning (validate_rule) and ports of this station """
        if not isinstance(rule, dict):
            return {'ok': False, 'errors': ['rule is not an object'], 'warnings': []}
        errors = rs.check_rule(rule, port_ok=self._port_ok())
        if str(rule.get('id', '')).startswith(BUILTIN_PREFIX) or rule.get('builtin'):
            errors.append('builtin rules come from the GPIO settings')
        warnings = list(validate_rule(rule)[1]) if not rs.schema_errors(rule) else []
        return {'ok': not errors, 'errors': errors, 'warnings': warnings}

    def _port_ok(self):
        conf = self._get_cfg()
        ports = getattr(conf, 'get_port_CFGs', None)
        if not callable(ports):
            return None
        try:
            known = set(ports() or {})
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'rule_api_ports', LOG_TAG + f"port list: {ex!r}")
            return None
        return lambda port_id: port_id in known

    # ================================================================== writing
    def _write(self, rules: list, action: str, who: str, rule, **detail) -> dict:
        """ store, save, audit (with detail), tell the manager; -> {ok, reason, rule_id} """
        conf = self._get_cfg()
        rid = rs._rid(rule)
        before = conf.get_automation_rules_cfg()
        try:
            conf.set_automation_rules_cfg({'version': rs.VERSION, 'rules': rules})
            stored = {r.get('id') for r in (conf.get_automation_rules_cfg() or {}).get('rules', [])}
            if action != 'rule_del' and rid not in stored:
                conf.set_automation_rules_cfg(before)
                return _result(False, 'not stored (refused by the config check)', rid)
            conf.save_MAIN_CFG_to_file()
        except Exception as ex:
            logger.error(LOG_TAG + f"rule {rid!r} not stored: {ex!r}")
            try:
                conf.set_automation_rules_cfg(before)        # memory as on disk again
            except Exception as ex2:
                logger.error(LOG_TAG + f"old rules not restored: {ex2!r}")
            return _result(False, 'not stored, see the log', rid)
        rs.audit(self._get_security(), action, call=str(who or ''), rule=rule, **detail)
        logger.info(LOG_TAG + f"{action} {rid!r} by {str(who or '?')[:40]}")
        man = self._manager()
        reload = getattr(man, 'reload_rules', None)
        if callable(reload):
            reload()
        return _result(True, '', rid)

    def _find(self, rules, rule_id):
        return next((i for i, r in enumerate(rules) if r.get('id') == rule_id), None)

    def _refuse_builtin(self, rule_id):
        if str(rule_id or '').startswith(BUILTIN_PREFIX):
            return _result(False, 'builtin', rule_id)
        return None

    @staticmethod
    def _mqtt_radio(old, new, who, editor=False):
        """ R43 'MQTT may transmit' (decision Koordination 22.12., with DEV-Scheduler): only the rule editor may
        switch it on - at the PoPT computer (who 'GUI') or the remote GUI's editor (editor True: the facade
        automation_ui_port, net_admin let it through only with gui.remote_system, D13.18); web, CLI and others keep
        the stored value. -> (refusal or None, audit detail) """
        was, wants = bool((old or {}).get('mqtt_radio_ok')), new.get('mqtt_radio_ok') is True
        if wants and not was and who != WHO_LOCAL and editor is not True:
            return 'mqtt_radio_ok local only', {}
        if wants != was:
            return None, {'mqtt_radio_ok': 'on' if wants else 'off'}
        return None, {}

    def add(self, rule, who: str = '', editor: bool = False) -> dict:
        if not isinstance(rule, dict):
            return _result(False, 'rule is not an object')
        rule = _copy(rule)
        rule.setdefault('source', 'local')
        rule.pop('imported', None)                  # a rule made here is never 'imported'
        rid = str(rule.get('id', ''))
        refused = self._refuse_builtin(rid)
        if refused:
            return refused
        refused, detail = self._mqtt_radio(None, rule, who, editor)
        if refused:
            return _result(False, refused, rid)
        checked = self.check(rule)
        if not checked['ok']:
            return _result(False, '; '.join(checked['errors']), rid)
        with self._lock:
            rules = self._stored()
            if self._find(rules, rid) is not None:
                return _result(False, 'id exists', rid)
            if len(rules) >= rs.RULES_MAX:
                return _result(False, f'too many rules (at most {rs.RULES_MAX})', rid)
            return self._write(rules + [rule], 'rule_set', who, rule, **detail)

    def update(self, rule_id, rule, who: str = '', expect=None, editor: bool = False) -> dict:
        """ expect: the fingerprint of the rule the caller showed (None = not checked, internal callers); a rule
        changed meanwhile is not overwritten ('changed meanwhile', checked under the lock, SECURITY R64 1) """
        refused = self._refuse_builtin(rule_id)
        if refused:
            return refused
        if not isinstance(rule, dict):
            return _result(False, 'rule is not an object', rule_id)
        rule = _copy(rule)
        if rule.get('id') != rule_id:
            return _result(False, 'the id cannot change (delete and add)', rule_id)
        with self._lock:
            rules = self._stored()
            idx = self._find(rules, rule_id)
            if idx is None:
                return _result(False, 'not found', rule_id)
            old = rules[idx]
            if self._changed(old, expect):
                return _result(False, 'changed meanwhile', rule_id)
            if old.get('imported'):
                # still not checked here: it stays marked and off until switch_on(confirmed=True)
                rule['imported'], rule['enabled'] = True, False
            else:
                rule.pop('imported', None)
                # the on/off state stays as stored: only switch_on / switch_off switch (an update never switches a
                # rule on silently, R64 SOLL 2)
                rule['enabled'] = bool(old.get('enabled', True))
            refused, detail = self._mqtt_radio(old, rule, who, editor)
            if refused:
                return _result(False, refused, rule_id)
            checked = self.check(rule)
            if not checked['ok']:
                return _result(False, '; '.join(checked['errors']), rule_id)
            rules[idx] = rule
            return self._write(rules, 'rule_set', who, rule, **detail)

    def delete(self, rule_id, who: str = '', expect=None) -> dict:
        """ expect: as update - a rule changed meanwhile is not deleted """
        refused = self._refuse_builtin(rule_id)
        if refused:
            return refused
        with self._lock:
            rules = self._stored()
            idx = self._find(rules, rule_id)
            if idx is None:
                return _result(False, 'not found', rule_id)
            if self._changed(rules[idx], expect):
                return _result(False, 'changed meanwhile', rule_id)
            rule = rules.pop(idx)
            return self._write(rules, 'rule_del', who, rule)

    @staticmethod
    def _changed(rule, expect) -> bool:
        """ expect: the fingerprint the caller showed (None = not checked, GUI editor) """
        return expect is not None and fingerprint(rule) != str(expect)

    def switch_on(self, rule_id, who: str = '', confirmed: bool = False, expect=None) -> dict:
        refused = self._refuse_builtin(rule_id)
        if refused:
            return refused
        with self._lock:
            rules = self._stored()
            idx = self._find(rules, rule_id)
            if idx is None:
                return _result(False, 'not found', rule_id)
            if self._changed(rules[idx], expect):
                return _result(False, 'changed meanwhile', rule_id)
            if rules[idx].get('imported') and not confirmed:
                return _result(False, 'confirm needed', rule_id)
            rule = rs.switch_on(rules[idx])
            checked = self.check(rule)
            if not checked['ok']:
                return _result(False, '; '.join(checked['errors']), rule_id)
            rules[idx] = rule
            return self._write(rules, 'rule_on', who, rule)

    def switch_off(self, rule_id, who: str = '', expect=None) -> dict:
        refused = self._refuse_builtin(rule_id)
        if refused:
            return refused
        with self._lock:
            rules = self._stored()
            idx = self._find(rules, rule_id)
            if idx is None:
                return _result(False, 'not found', rule_id)
            if self._changed(rules[idx], expect):
                return _result(False, 'changed meanwhile', rule_id)
            rule = _copy(rules[idx])
            rule['enabled'] = False
            rules[idx] = rule
            return self._write(rules, 'rule_set', who, rule)

    # ================================================================== confirmation (Security SOLL-1)
    def confirm_info(self, rule_id) -> dict:
        """ what the editor shows before an imported rule is switched on: needed False for an own rule """
        rule = next((r for r in self._stored() if r.get('id') == rule_id), None)
        if rule is None:
            return {'needed': False, 'found': False}
        trig = rule.get('trigger') or {}
        acts = [a for a in rule.get('actions') or [] if isinstance(a, dict)]
        targets, texts, ports = [], [], set()
        for act in acts:
            kind = act.get('type')
            for key in ('beacon_id', 'from_call', 'subject', 'call', 'name', 'pin'):
                if key in act:
                    targets.append(f"{kind}: {act[key]}")
            for key in ('on', 'off', 'text', 'variant'):
                if isinstance(act.get(key), str):
                    texts.append(f"{kind}: {act[key]}")
            if kind == 'beacon':
                port = rs.beacon_port(act.get('beacon_id'))
                if port is not None:
                    ports.add(port)
            for port in act.get('ports') or []:
                ports.add(port)
        brake = dict(rs_brake_defaults(), **(rule.get('brake') or {}))
        return {
            'needed': bool(rule.get('imported')), 'found': True,
            'trigger': {k: v for k, v in trig.items()},
            'source': str(rule.get('source', 'local')),
            'mqtt_radio_ok': bool(rule.get('mqtt_radio_ok')),
            'radio': [str(a.get('type')) for a in acts if a.get('type') in RADIO_ACTIONS],
            'ports': sorted(ports), 'targets': targets, 'texts': texts,
            'brake': {'min_interval_s': brake.get('min_interval_s'), 'max_per_hour': brake.get('max_per_hour')},
        }

    # ================================================================== CLI trigger (A19)
    FIRE_CODES = ('no_right', 'bad_command', 'no_core', 'no_rule', 'busy')

    def fire_cli(self, command, sysop_ok) -> dict:
        """ run the 'cli' rules of command; only with the sysop right of the caller (sysop_ok() -> bool, e.g.
        lambda: cli.sysop_right()). -> {ok, reason, rules}: the switched-on rules with this command. The engine
        runs them in its next tick; radio actions keep the send brake. A refusal also has 'code' (FIRE_CODES,
        E13.50: the CLI says it in its language; reason stays English for the log and the API) """
        command = str(command or '').strip()
        try:
            allowed = bool(sysop_ok()) if callable(sysop_ok) else False
        except Exception as ex:             # fail closed (B-0318): no right check, no rule
            logger.error(LOG_TAG + f"sysop right check failed: {ex!r}")
            allowed = False
        if not allowed:
            return {'ok': False, 'reason': 'no sysop right', 'code': 'no_right', 'rules': []}
        if not _CLI_CMD.match(command):
            return {'ok': False, 'reason': 'command must be 1-12 letters/digits', 'code': 'bad_command', 'rules': []}
        man = self._manager()
        engine = getattr(man, 'engine', None)
        if engine is None:
            return {'ok': False, 'reason': 'no rule core', 'code': 'no_core', 'rules': []}
        hits = [r['id'] for r in engine.rules() if r.get('enabled', True) and not r.get('imported')
                and (r.get('trigger') or {}).get('type') == 'cli'
                and str(r['trigger'].get('command', '')).upper() == command.upper()]
        if not hits:
            return {'ok': False, 'reason': 'no switched-on rule with this command', 'code': 'no_rule', 'rules': []}
        if engine.fire('cli', command) is False:
            return {'ok': False, 'reason': 'too many events, try again', 'code': 'busy', 'rules': []}
        logger.info(LOG_TAG + f"cli {command.upper()!r}: {', '.join(hits)}")
        return {'ok': True, 'reason': '', 'rules': hits}


def rs_brake_defaults() -> dict:
    from automation.rules import brake_defaults
    return brake_defaults()

