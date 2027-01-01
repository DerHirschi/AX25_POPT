"""
S2 facade of the automation (core/ui_port/REGISTRIEREN.md; CONFIG>KOORDINATION-140 G16, KOORDINATION>CORE G16):
after the config import of the section automation the window has the rules loaded again.

    automation.reload   command, operator: AutomationManager.reload_rules() - the stored rules are loaded in
                        the next automation tick (only a flag here: no slow job needed)

The rules tab of the planner window (gui/planner/rules_tab.py, R64), all local_only; the logic stays in
automation/rule_api.RuleApi (who 'GUI', its audit):
    automation.rules_schema      query, operator: {kinds, fields: {part: {kind: [field, ...]}}, templates} for
                                 the editor (templates: a new, switched-off rule of TEMPLATE_TRIGGERS)
    automation.rules_list(lang)  query, operator: the rule rows (rule_api._summary: types only, no action
                                 parameters) with 'describe' (text <= DESCRIBE_MAX), at most LIST_MAX, + rejected
    automation.rules_get(rule_id)          query, admin: one rule with its parameters (the editor)
    automation.rules_check(rule)           query, admin: {ok, errors, warnings} of a draft, writes nothing
    automation.rules_describe(rule, lang)  query, operator: the list text of a draft (pure, no state)
    automation.rules_confirm_info(rule_id) query, admin: what an imported rule does before it is switched on
    automation.rules_add(rule)             command, admin, result {ok, reason, rule_id}
    automation.rules_update(rule_id, rule, expect), automation.rules_delete(rule_id, expect)  commands, admin:
                                 expect (fingerprint) is required; rule_api checks it under its lock
    automation.rules_switch_on(rule_id, confirmed, expect)  command, admin: expect = the fingerprint the editor
                                 showed (a rule changed meanwhile is not switched on); an imported rule only with
                                 confirmed True; the send brake stays in the engine
    automation.rules_switch_off(rule_id, expect='')         command, admin: switching off always works (expect
                                 optional, SECURITY R64 2)
Built-in GPIO rules stay read only (rule_api refuses them). fire_cli is not offered. Without a core or an
automation the reads answer empty (no traceback).

local_only (S3: DEV-Security). The logic stays in automation/manager.py. Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


@command('automation.reload', role='operator', local_only=True, args={})
def _reload(core):
    """ the automation rules are loaded again from the config (in the next automation tick) """
    get = getattr(core, 'get_automation', None)
    auto = get() if callable(get) else None
    if auto is None or not callable(getattr(auto, 'reload_rules', None)):
        raise JobFailed('no automation')
    auto.reload_rules()


# ------------------------------------------------------------ rules tab of the planner window (R64)
LIST_MAX = 200
DESCRIBE_MAX = 200
RULE_ID_MAX = 64
RULE_MAX_BYTES = 16 * 1024
RULE_MAX_DEPTH = 8
WHO = 'GUI'                 # schedule/rule_view.WHO: the audit name of the editor's writes


def _who() -> str:
    """ D13.17: a remote admin by name in the rule audit ('MD1ABC (admin)', core.ui_port.actor); the local
        editor 'GUI' as before - audit text only, never for rights """
    try:
        from core.ui_port import actor
        who = actor.current()
        return who if who and who != 'local' else WHO
    except Exception:       # noqa: BLE001 - the audit never stops the change
        return WHO
LANGS = ('de', 'en')
TEMPLATE_TRIGGERS = ('time',)    # the tab starts a new rule from the time trigger (schedule/rule_view.template)


def _rule_api(core):
    """ a RuleApi on the core's automation (None: no rule core - the stored rules are still read) """
    from automation import rule_api
    get = getattr(core, 'get_automation', None)
    return rule_api, rule_api.RuleApi(get_manager=get if callable(get) else (lambda: None))


def _check_id(rule_id):
    if not rule_id or len(rule_id) > RULE_ID_MAX:
        raise ValueError(f'rule_id: 1..{RULE_ID_MAX} characters')


def _depth(value, level=0) -> int:
    if isinstance(value, dict):
        return max([level] + [_depth(v, level + 1) for v in value.values()])
    if isinstance(value, list):
        return max([level] + [_depth(v, level + 1) for v in value])
    return level


def _check_rule(rule):
    import json
    try:
        size = len(json.dumps(rule, default=str).encode('utf-8'))
    except (TypeError, ValueError):
        raise ValueError('rule: not plain data') from None
    if size > RULE_MAX_BYTES:
        raise ValueError(f'rule: at most {RULE_MAX_BYTES} bytes')
    if _depth(rule) > RULE_MAX_DEPTH:
        raise ValueError(f'rule: at most {RULE_MAX_DEPTH} levels')


def _lang(lang):
    if lang not in LANGS:
        raise ValueError(f'lang: one of {", ".join(LANGS)}')
    return lang


def _plain(value):
    from core.ui_port.plain import plain
    return plain(value)


@query('automation.rules_schema', role='operator', local_only=True, args={})
def _rules_schema(core):
    """ the rule types and form fields the editor offers {kinds: {part: [kind]}, fields: {part: {kind: [...]}}} """
    from automation import rule_api
    kinds = rule_api.kinds()
    fields = {part: {kind: rule_api.fields(kind, part) for kind in table} for part, table in kinds.items()}
    templates = {kind: rule_api.RuleApi.new_template(kind) for kind in TEMPLATE_TRIGGERS}
    return _plain({'kinds': {part: list(table) for part, table in kinds.items()}, 'fields': fields,
                   'templates': templates})


OPERATOR_ROW = ('id', 'enabled', 'imported', 'builtin', 'trigger', 'actions', 'radio', 'active', 'fp', 'rejected')


def _is_admin(core, client) -> bool:
    from core.ui_port.clients import registry
    from core.ui_port.commands import role_rank
    rec = registry(core).get(client) if client else None
    return rec is not None and role_rank(rec.role) >= role_rank('admin')


@query('automation.rules_list', role='operator', local_only=True, args={'lang': (str, 'de')}, with_client=True)
def _rules_list(core, lang, client=''):
    """ the rules of the list {rules: [row], rejected: [{id, reason}]}: types only, no action parameters. An
    operator gets OPERATOR_ROW and the text without trigger details (SECURITY R64 3); an admin also the name and
    the full text """
    lang = _lang(lang)
    admin = _is_admin(core, client)
    try:
        mod, api = _rule_api(core)
        rows, rejected = api.list_rules()[:LIST_MAX], api.rejected()[:LIST_MAX]   # both bounded (R64 SOLL 1)
        full = {r.get('id'): r for r in api._stored() + api._builtin()}      # describe: types and trigger only
    except Exception as ex:     # noqa: no config / rule core yet - an empty list, the tab says so
        from cfg.logger_config import logger
        logger.warning(f'automation.rules_list: {ex!r}')
        return {'rules': [], 'rejected': []}
    out = []
    for row in rows:
        rule = full.get(row.get('id')) or row
        if not admin:
            row = {k: row.get(k) for k in OPERATOR_ROW}
            row['describe'] = str(mod.describe({'trigger': {'type': (rule.get('trigger') or {}).get('type', '')},
                                                'actions': rule.get('actions') or []}, lang=lang))[:DESCRIBE_MAX]
        else:
            row['describe'] = str(mod.describe(rule, lang=lang))[:DESCRIBE_MAX]
        out.append(row)
    return _plain({'rules': out, 'rejected': rejected})


@query('automation.rules_get', role='admin', local_only=True, args={'rule_id': str})
def _rules_get(core, rule_id):
    """ one rule with its parameters (for the editor), None if there is none """
    _check_id(rule_id)
    return _plain(_rule_api(core)[1].get_rule(rule_id))


@query('automation.rules_check', role='admin', local_only=True, args={'rule': dict})
def _rules_check(core, rule):
    """ {ok, errors, warnings} of a draft (schema, meaning, ports of this station); writes nothing """
    _check_rule(rule)
    return _plain(_rule_api(core)[1].check(rule))


@query('automation.rules_describe', role='operator', local_only=True, args={'rule': dict, 'lang': (str, 'de')})
def _rules_describe(core, rule, lang):
    """ the list text of a draft ('Uhrzeit 08:00 -> Bake'), no state """
    _check_rule(rule)
    from automation import rule_api
    return str(rule_api.describe(rule, lang=_lang(lang)))[:DESCRIBE_MAX]


@query('automation.rules_confirm_info', role='admin', local_only=True, args={'rule_id': str})
def _rules_confirm_info(core, rule_id):
    """ what an imported rule does (trigger, source, ports, targets, texts, brake) before it is switched on """
    _check_id(rule_id)
    return _plain(_rule_api(core)[1].confirm_info(rule_id))


def _answer(res):
    """ rule_api's {ok, reason, rule_id} as the command result """
    res = res if isinstance(res, dict) else {'ok': bool(res), 'reason': '', 'rule_id': ''}
    return {'ok': bool(res.get('ok')), 'reason': str(res.get('reason') or ''), 'rule_id': str(res.get('rule_id') or '')}


@command('automation.rules_add', role='admin', local_only=True, args={'rule': dict}, key='', result=True)
def _rules_add(core, rule):
    """ a new rule (rule_api checks schema, ports and brake as before) -> {ok, reason, rule_id} """
    _check_rule(rule)
    return _answer(_rule_api(core)[1].add(rule, _who(), editor=True))


def _need_expect(expect):
    if not expect:
        raise ValueError('expect: the fingerprint of the rule the editor showed')


@command('automation.rules_update', role='admin', local_only=True,
         args={'rule_id': str, 'rule': dict, 'expect': str}, result=True)
def _rules_update(core, rule_id, rule, expect):
    """ change a rule: only the version the editor showed (expect, checked in rule_api under its lock) ->
    {ok, reason, rule_id} """
    _check_id(rule_id)
    _check_rule(rule)
    _need_expect(expect)
    return _answer(_rule_api(core)[1].update(rule_id, rule, _who(), expect=expect, editor=True))


@command('automation.rules_delete', role='admin', local_only=True, args={'rule_id': str, 'expect': str},
         result=True)
def _rules_delete(core, rule_id, expect):
    """ delete a rule: only the version the editor showed (expect, as update) -> {ok, reason, rule_id} """
    _check_id(rule_id)
    _need_expect(expect)
    return _answer(_rule_api(core)[1].delete(rule_id, _who(), expect=expect))


@command('automation.rules_switch_on', role='admin', local_only=True,
         args={'rule_id': str, 'confirmed': bool, 'expect': str}, result=True)
def _rules_switch_on(core, rule_id, confirmed, expect):
    """ switch a rule on: only the version the editor showed (expect = its fingerprint); an imported rule only
    with confirmed True -> {ok, reason, rule_id} """
    _check_id(rule_id)
    if not expect:
        raise ValueError('expect: the fingerprint of the rule the editor showed')
    return _answer(_rule_api(core)[1].switch_on(rule_id, _who(), confirmed=bool(confirmed), expect=expect))


@command('automation.rules_switch_off', role='admin', local_only=True,
         args={'rule_id': str, 'expect': (str, '')}, result=True)
def _rules_switch_off(core, rule_id, expect):
    """ switch a rule off - always possible, the safe way (SECURITY R64 2): a rule changed since the editor showed
    it (expect) is switched off anyway, with a hint -> {ok, reason, rule_id} """
    _check_id(rule_id)
    mod, api = _rule_api(core)
    before = api.get_rule(rule_id)
    res = _answer(api.switch_off(rule_id, _who()))
    if res['ok'] and expect and before is not None and mod.fingerprint(before) != expect:
        res['reason'] = 'changed meanwhile, switched off anyway'
    if res['ok']:
        try:
            from core.security import get_security
            get_security().audit('automation', 'rule_off', rule=rule_id, by=_who())
        except Exception as ex:     # noqa: a failing audit is logged, the rule stays off
            from cfg.logger_config import logger
            logger.error(f'automation.rules_switch_off: audit: {ex!r}')
    return res
