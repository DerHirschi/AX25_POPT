"""
System-Web stage C: actions that act only on this station (KOORDINATION R47: the lowest ones of the risk list,
nothing on air). Each runs through the ActionGate of web/sys_actions.py, with audit, off by default through
web.sys.sys_actions.

C1 POST /api/act/rule_off  {"target": "<rule id>", "fp": "<fp>"}  -> {"ok": true, "off": true|false, "why": ""}
- Switches one own automation rule off (plan A7). Switching on stays at the planner of the PoPT computer.
- fp: the rule_api fingerprint of the rule (automation/rule_api.fingerprint), sent with each row of GET
  /api/sys/rules. Only an own rule that is on has one: a builtin rule, a rule already off or one changed
  meanwhile gives 409. rule_api checks the fp once more under its own lock (expect=).
- operator, no sudo, for a rule that only lessens what the station does (radio actions, var, text_variant,
  dx_mode). A rule that is alarm or protection (sysop_msg, mqtt_publish, gpio_*, or an action not known: fail
  closed) goes through rule_off_guarded: admin with sudo (SECURITY>WEB-41 MUSS 1). Each action has an fp only for
  its own kind of rule; the other kind gives 409.
C1 POST /api/act/rule_off_guarded  the same body and answer.
- run: SysFacade.rule_off -> RuleApi.switch_off(id, who='WEB <call>', expect=fp); rule_api stores, audits rule_set
  and reloads the manager. A rule changed between the gate and its lock gives off: false, why 'changed'.

C2 POST /api/act/web_account_down  {"target": {"call": "MD1ABC", "state": "limited"|"off"}, "fp": "<fp>"}
     -> {"ok": true, "done": true|false, "why": ""|"not_running"|"refused"}
- A BBS web account one or two steps down (plan A5, downwards only): full -> limited/off, limited -> off,
  pending -> off. Never up: approving ('full') stays in the GUI and WEBUSER. Anything else is 403 'target'.
- fp: SysFacade.account_fp of the row of GET /api/sys/accounts (call, state, password date, blocked); a row changed
  meanwhile gives 409.
- Only plain BBS web accounts (SECURITY>WEB-42 MUSS 1): an account with a System-Web role (gui_role; not
  readable counts as set) has no fp and gives 409; the own account gives 403.
- operator, no sudo: it only takes rights away. 'off' ends the account's web sessions at once (Registrations).
- run: SysFacade.account_down -> Registrations.sysop_set_state(call, state, by='WEB <call>') of the running BBS
  web -> audit web_sysop_state. No PN, nothing on air. BBS web not running: done false, why 'not_running',
  nothing changed (the GUI tab stays the way then).

C3 POST /api/act/login_unlock  {"target": {"service": "telnet", "call": "MD1ABC"}, "fp": "<fp>"}
     -> {"ok": true, "unlocked": true|false}
- Lifts the login wait of one call (LoginGuard, or a lock provider such as the BBS call lock): the call may try
  again at once. Only through security.admin.login_unlock (no change in core/security, KOORDINATION R47).
- fp: SysFacade.login_wait_row of GET /api/sys/security (service, call, failures); a further failure meanwhile, or
  a wait that ran out, gives 409. Only a call gets an fp.
- admin with sudo, like B4: it lets somebody try again sooner.
- run: SysFacade.login_unlock -> admin.login_unlock(service, call, source='WEB <call>'), audit login_unlock.
"""
import re

from web.sys_actions import Action

NAME_RULE_OFF = 'rule_off'
NAME_RULE_OFF_GUARDED = 'rule_off_guarded'
RULE_ID_MAX = 40            # like the rows of the rules section (SysFacade._rules)
_WHY = {'changed meanwhile': 'changed', 'not found': 'gone', 'builtin': 'builtin'}

NAME_ACCOUNT_DOWN = 'web_account_down'
ACCOUNT_RANK = {'full': 3, 'limited': 2, 'pending': 1, 'off': 0}
DOWN_STATES = ('limited', 'off')
_CALL_RE = re.compile(r'(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{3,6}\Z')      # a base call, like web.auth


def _clean_rule_id(raw):
    if not isinstance(raw, str) or not 0 < len(raw) <= RULE_ID_MAX or not raw.isprintable():
        return None
    return raw


def rule_off_action(facade, guarded: bool = False) -> Action:
    def fp(target):
        fps = facade.rule_fps()
        found = None if fps is None else fps.get(target)
        return found[0] if found is not None and found[1] is guarded else None

    def run(target, ctx):
        res = facade.rule_off(target, ctx['fp'], ctx['user'])
        if res['ok']:
            return {'off': True, 'why': ''}
        why = _WHY.get(res['reason'])
        if why is None:
            raise RuntimeError('rule_off: not stored')      # gate: 500, audit 'failed' - never reported as done
        return {'off': False, 'why': why}

    if guarded:
        return Action(NAME_RULE_OFF_GUARDED, 'admin', run, _clean_rule_id, fp, sudo=True,
                      show=lambda target: 'rule ' + target)
    return Action(NAME_RULE_OFF, 'operator', run, _clean_rule_id, fp, show=lambda target: 'rule ' + target)


def _clean_account(raw):
    if not isinstance(raw, dict) or set(raw) != {'call', 'state'}:
        return None
    call, state = raw.get('call'), raw.get('state')
    if not isinstance(call, str) or not _CALL_RE.match(call) or state not in DOWN_STATES:
        return None
    return call, state


def account_down_action(facade) -> Action:
    def row(target):
        rows = facade.account_fps()
        return None if rows is None else rows.get(target[0])

    def fp(target):
        found = row(target)
        return None if found is None else found[0]

    def check(target, ctx):
        if target[0] == str(ctx['user']).split('-')[0]:
            return 'own'                                    # never the own account (WEB-42): log off instead
        found = row(target)
        now = ACCOUNT_RANK.get(found[1]) if found is not None else None
        if now is None or ACCOUNT_RANK[target[1]] >= now:
            return 'not_down'                               # never up, never the same: fail closed
        return ''

    def run(target, ctx):
        why = facade.account_down(target[0], target[1], ctx['user'])
        return {'done': not why, 'why': why}

    return Action(NAME_ACCOUNT_DOWN, 'operator', run, _clean_account, fp, check=check,
                  show=lambda target: 'account %s -> %s' % target)


NAME_LOGIN_UNLOCK = 'login_unlock'


def _clean_wait(raw):
    if not isinstance(raw, dict) or set(raw) != {'service', 'call'}:
        return None
    from web.sys_facade import WAIT_CALL_RE, WAIT_SERVICE_RE
    service, call = raw.get('service'), raw.get('call')
    if not isinstance(service, str) or not isinstance(call, str):
        return None
    if not WAIT_SERVICE_RE.match(service) or not WAIT_CALL_RE.match(call):
        return None
    return service, call


def login_unlock_action(facade) -> Action:
    def fp(target):
        fps = facade.login_wait_fps()
        return None if fps is None else fps.get(target)

    def run(target, ctx):
        return {'unlocked': facade.login_unlock(target[0], target[1], ctx['user'])}

    return Action(NAME_LOGIN_UNLOCK, 'admin', run, _clean_wait, fp, sudo=True,
                  show=lambda target: 'login %s %s' % target)


def register(registry, facade):
    registry.register(rule_off_action(facade))          # C1 (R47, plan A7)
    registry.register(rule_off_action(facade, True))    # C1 alarm/protection rules (SECURITY>WEB-41)
    registry.register(account_down_action(facade))      # C2 (R47, plan A5 downwards)
    registry.register(login_unlock_action(facade))      # C3 (R47)
