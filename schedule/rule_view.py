"""
View model of the rule editor in the planner window (gap audit R42 B2 / A19, DEV-Scheduler). Tk-free, Python 3.8.

The rules belong to DEV-Plan-Automation: everything goes through automation/rule_api.py (PLAN-AUTOMATION>
SCHEDULER-15/16): module functions kinds(), fields(kind, part), describe(rule, lang) and an object RuleApi with
list_rules, get_rule, rejected, check, new_template, add, update, delete, switch_on(confirmed), switch_off and
confirm_info; writes answer {ok, reason, rule_id}. This module only turns that into rows and form values, so the
editor holds no rule knowledge of its own. Without rule_api (an older build) api() is None and the tab says so.

Field description (rule_api.fields(kind)): dict(key, typ, required, choices=None, default=None, unit=None) with
typ in FIELD_TYPES. The form shows every field as text (choice: a combobox, bool: a check box); value_of()
turns the text back into the typed value and names the problem otherwise.
"""
from typing import List, Optional, Tuple

FIELD_TYPES = ('int', 'float', 'str', 'bool', 'hhmm', 'days', 'choice', 'ports', 'pin', 'call', 'text')
PARTS = ('trigger', 'condition', 'action')
STATE_ON, STATE_OFF, STATE_IMPORTED, STATE_BUILTIN, STATE_REJECTED = 'on', 'off', 'imported', 'builtin', 'rejected'
WHO = 'GUI'                         # audit name of the editor's writes


class Api:
    """ one face for the editor: the module functions and a RuleApi object of automation/rule_api.py """

    def __init__(self, module, obj):
        self.module, self.obj = module, obj

    def kinds(self) -> dict:
        return dict(self.module.kinds() or {})

    def fields(self, kind: str, part: str) -> list:
        return list(self.module.fields(kind, part) or [])

    def describe(self, rule: dict, lang='de') -> str:
        try:
            return str(self.module.describe(rule, lang=lang))
        except Exception:               # a describe error must not break the list
            return ''

    # the writes in the face of gui/planner/rules_remote.RemoteRules (R64): done(res) with rule_api's answer
    def _write(self, name, done, *args, **kw):
        res = getattr(self.obj, name)(*args, **kw)
        if done is not None:
            done(res)
        return res

    def add(self, rule, who='', done=None):
        return self._write('add', done, rule, who)

    def update(self, rule_id, rule, who='', done=None):
        return self._write('update', done, rule_id, rule, who)

    def delete(self, rule_id, who='', done=None):
        return self._write('delete', done, rule_id, who)

    def switch_on(self, rule_id, who='', confirmed=False, done=None):
        return self._write('switch_on', done, rule_id, who, confirmed=confirmed)

    def switch_off(self, rule_id, who='', done=None):
        return self._write('switch_off', done, rule_id, who)

    def __getattr__(self, name):        # list_rules, get_rule, rejected, check, add, update, ... of RuleApi
        return getattr(self.obj, name)


def api(get_manager=None):
    """ Api over automation.rule_api, or None (not built yet / older build / RuleApi() failed). get_manager: the
    core's get_automation (PLAN-AUTOMATION>SCHEDULER-17) """
    try:
        from automation import rule_api
        obj = rule_api.RuleApi(get_manager=get_manager) if get_manager is not None else rule_api.RuleApi()
        return Api(rule_api, obj)
    except Exception:                   # ImportError or a broken setup: the tab shows 'interface missing'
        return None


def result(res) -> Tuple[bool, str]:
    """ {ok, reason, rule_id} of rule_api -> (ok, reason) """
    if isinstance(res, dict):
        return bool(res.get('ok')), str(res.get('reason') or '')
    return bool(res), ''


# ------------------------------------------------------------------ list
def state_of(rule: dict) -> str:
    if rule.get('builtin'):
        return STATE_BUILTIN            # built-in GPIO alarm rule: look only
    if rule.get('enabled'):
        return STATE_ON
    if rule.get('imported'):
        return STATE_IMPORTED           # came by import and was never switched on (confirm first)
    return STATE_OFF


def rule_rows(rules: List[dict], rejected=None, describe=None, tab=lambda k: k) -> List[dict]:
    """ rows for the rules table: iid = rule id, values (name, state, what), tags (state). describe(rule) gets
    the entry of list_rules() """
    rows = []
    stored = set()
    for rule in rules or []:
        stored.add(str(rule.get('id')))
        if rule.get('rejected'):        # stored, but the core refuses it (port gone, ...): fix or delete it
            state, what = STATE_REJECTED, str(rule.get('rejected'))
        else:
            state = state_of(rule)
            what = describe(rule) if callable(describe) else ''
        rows.append(dict(iid=str(rule.get('id')), tags=(state,),
                         values=(str(rule.get('name') or rule.get('id')), tab(f'rl_state_{state}'), str(what))))
    for rej in rejected or []:
        rid, reason = (rej.get('id'), rej.get('reason')) if isinstance(rej, dict) else tuple(rej)[:2]
        if str(rid) in stored:
            continue                    # already shown as its stored rule
        rows.append(dict(iid=f'rejected:{rid}', tags=(STATE_REJECTED,),
                         values=(str(rid), tab(f'rl_state_{STATE_REJECTED}'), str(reason))))
    return rows


def can_edit(row_state: str, iid: str = '') -> bool:
    """ own rules; a stored rule the core rejects too (the user fixes or deletes it), not a rejected-only row """
    if row_state == STATE_REJECTED:
        return bool(iid) and not str(iid).startswith('rejected:')
    return row_state in (STATE_ON, STATE_OFF, STATE_IMPORTED)


def can_switch_on(row_state: str) -> bool:
    return row_state in (STATE_OFF, STATE_IMPORTED)


def _num(value) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return '–'
    return str(int(f)) if f == int(f) else str(f)


def confirm_lines(info: dict, tab=lambda k: k, describe_trigger=None) -> List[str]:
    """ Security SOLL-1: what an imported rule does, shown before it is switched on (confirm_info). The trigger
    as text (describe_trigger(part) or 'type: key=value'), yes/no for switches, whole numbers for the brake """
    if not info:
        return []
    brake = info.get('brake') or {}
    out = []
    for key in ('trigger', 'source', 'mqtt_radio_ok', 'ports', 'targets', 'texts'):
        value = info.get(key)
        if isinstance(value, dict):
            value = part_text(value, describe_trigger)
        elif isinstance(value, bool):
            value = tab('rl_yes' if value else 'rl_no')
        elif isinstance(value, (list, tuple)):
            value = ', '.join(map(str, value)) or '–'
        out.append(f"{tab('rl_ci_' + key)}: {value if value not in (None, '') else '–'}")
    if brake:
        out.append(f"{tab('rl_ci_brake')}: {_num(brake.get('min_interval_s'))} s, "
                   f"{_num(brake.get('max_per_hour'))}/h")
    return out


def mqtt_trigger(rule: dict) -> bool:
    """ 'MQTT may transmit' (mqtt_radio_ok) is only offered and stored for an MQTT trigger """
    return str(((rule or {}).get('trigger') or {}).get('type') or '') == 'mqtt'


# ------------------------------------------------------------------ send brake
BRAKE_MIN_S, BRAKE_HOUR = 10, (1, 60)       # limits of the form (PLAN-AUTOMATION>SCHEDULER-19); check() warns < 60 s


def brake_texts(rule: dict) -> Tuple[str, str]:
    brake = (rule or {}).get('brake') or {}
    return _num(brake.get('min_interval_s')).replace('–', ''), _num(brake.get('max_per_hour')).replace('–', '')


def brake_from_form(min_text: str, hour_text: str) -> Tuple[Optional[dict], List[str]]:
    """ -> ({min_interval_s, max_per_hour}, []) or (None, ['brake_min'|'brake_hour']) """
    problems = []
    try:
        min_s = int(str(min_text).strip())
        if min_s < BRAKE_MIN_S:
            raise ValueError
    except ValueError:
        problems.append('brake_min')
        min_s = None
    try:
        per_h = int(str(hour_text).strip())
        if not BRAKE_HOUR[0] <= per_h <= BRAKE_HOUR[1]:
            raise ValueError
    except ValueError:
        problems.append('brake_hour')
        per_h = None
    if problems:
        return None, problems
    return dict(min_interval_s=min_s, max_per_hour=per_h), []


# ------------------------------------------------------------------ form values
def text_of(field: dict, value) -> str:
    """ the value of a part as form text """
    typ = field.get('typ')
    if value is None:
        value = field.get('default')
    if value is None:
        return ''
    if typ in ('days', 'ports'):
        return ' '.join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
    if typ == 'bool':
        return '1' if value else ''
    return str(value)


def value_of(field: dict, text) -> Tuple[object, Optional[str]]:
    """ form text -> (typed value, None) or (None, problem); an empty optional field -> (None, None) """
    typ = field.get('typ')
    text = '' if text is None else str(text).strip()
    if typ == 'bool':
        return text not in ('', '0', 'false', 'False'), None
    if text == '':
        return None, ('required' if field.get('required') else None)
    try:
        if typ in ('int', 'pin'):
            value = int(text)
            if typ == 'pin' and value < 0:
                return None, 'pin'
            return value, None
        if typ == 'float':
            return float(text.replace(',', '.')), None
        if typ == 'hhmm':
            hh, mm = text.split(':')
            if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
                return None, 'hhmm'
            return f'{int(hh):02d}:{int(mm):02d}', None
        if typ in ('days', 'ports'):
            values = [int(v) for v in text.replace(',', ' ').split()]
            if typ == 'days' and not all(0 <= v <= 6 for v in values):
                return None, 'days'
            if typ == 'ports' and not all(v >= 0 for v in values):
                return None, 'ports'
            return values, None
    except ValueError:
        return None, typ
    if typ == 'choice':
        choices = [str(c) for c in field.get('choices') or ()]
        return (text, None) if not choices or text in choices else (None, 'choice')
    if typ == 'call':
        return text.upper(), None
    return text, None


def part_from_form(kind: str, fields: List[dict], texts: dict) -> Tuple[dict, List[Tuple[str, str]]]:
    """ {'type': kind, key: value, ...} from the form texts; problems as [(key, code)] """
    part, problems = {'type': kind}, []
    for field in fields or []:
        key = field.get('key')
        value, problem = value_of(field, texts.get(key))
        if problem:
            problems.append((key, problem))
        elif value is not None:
            part[key] = value
    return part, problems


def form_from_part(fields: List[dict], part: Optional[dict]) -> dict:
    """ texts for the form; a new part (None) starts with the fields' defaults """
    if part is None:
        return {f.get('key'): text_of(f, f.get('default')) for f in fields or []}
    return {f.get('key'): text_of(f, part.get(f.get('key'))) for f in fields or []}


def template(api_obj, trigger='time') -> dict:
    """ a new rule: rule_api.new_template (brake, source, defaults) or a bare dict """
    try:
        rule = api_obj.new_template(trigger)
    except Exception:                   # no new_template / unknown trigger: the dialog fills the rest
        rule = None
    return dict(rule) if isinstance(rule, dict) else {}


def part_text(part: Optional[dict], describe_part=None) -> str:
    """ one line for a part in the editor's lists """
    if not part:
        return ''
    if callable(describe_part):
        try:
            return str(describe_part(part))
        except Exception:               # a describe error must not break the list (shown as raw fields)
            pass
    rest = ', '.join(f'{k}={v}' for k, v in part.items() if k != 'type')
    return f"{part.get('type')}: {rest}" if rest else str(part.get('type'))
