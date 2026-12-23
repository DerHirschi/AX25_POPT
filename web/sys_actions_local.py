"""
System-Web stage C: actions that act only on this station (KOORDINATION R47: the lowest ones of the risk list,
nothing on air). Each runs through the ActionGate of web/sys_actions.py, with audit, off by default through
web.sys.sys_actions.

C1 POST /api/act/rule_off  {"target": "<rule id>", "fp": "<fp>"}  -> {"ok": true, "off": true|false, "why": ""}
- Switches one own automation rule off (plan A7). Switching on stays at the planner of the PoPT computer.
- fp: the rule_api fingerprint of the rule (automation/rule_api.fingerprint), sent with each row of GET
  /api/sys/rules. Only an own rule that is on has one: a builtin rule, a rule already off or one changed
  meanwhile gives 409. rule_api checks the fp once more under its own lock (expect=).
- operator, no sudo: switching off only lessens what the station does.
- run: SysFacade.rule_off -> RuleApi.switch_off(id, who='WEB <call>', expect=fp); rule_api stores, audits rule_set
  and reloads the manager. A rule changed between the gate and its lock gives off: false, why 'changed'.
"""
from web.sys_actions import Action

NAME_RULE_OFF = 'rule_off'
RULE_ID_MAX = 40            # like the rows of the rules section (SysFacade._rules)
_WHY = {'changed meanwhile': 'changed', 'not found': 'gone', 'builtin': 'builtin'}


def _clean_rule_id(raw):
    if not isinstance(raw, str) or not 0 < len(raw) <= RULE_ID_MAX or not raw.isprintable():
        return None
    return raw


def rule_off_action(facade) -> Action:
    def fp(target):
        fps = facade.rule_fps()
        return None if fps is None else fps.get(target)

    def run(target, ctx):
        res = facade.rule_off(target, ctx['fp'], ctx['user'])
        if res['ok']:
            return {'off': True, 'why': ''}
        why = _WHY.get(res['reason'])
        if why is None:
            raise RuntimeError('rule_off: not stored')      # gate: 500, audit 'failed' - never reported as done
        return {'off': False, 'why': why}

    return Action(NAME_RULE_OFF, 'operator', run, _clean_rule_id, fp, show=lambda target: 'rule ' + target)


def register(registry, facade):
    registry.register(rule_off_action(facade))          # C1 (R47, plan A7)
