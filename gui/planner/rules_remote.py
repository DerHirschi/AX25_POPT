"""
The rules tab's way to the core (Fern-GUI S2, R64): the same face as schedule/rule_view.Api (kinds, fields,
describe, list_rules, rejected, get_rule, check, confirm_info, new_template, add, update, delete, switch_on,
switch_off), but over core/ui_port (automation/automation_ui_port.py automation.rules_*) instead of a live
RuleApi on the core's automation. Reads are queries (fast, plain copies); writes are commands with a result:
add/update/... take done(res) and call it with {ok, reason, rule_id} when the core answered (Tk thread).
switch_on/update/delete send the fingerprint of the rule the list showed (expect): a rule changed meanwhile is
refused by the core. Tk-free.
"""
from gui.guiMain.ui_access import core_call_result_try, core_query

NO_ANSWER = {'ok': False, 'reason': 'no connection to the core', 'rule_id': ''}


class RemoteRules:
    def __init__(self, owner, lang=lambda: 'de'):
        self._owner = owner
        self._lang = lang
        self._schema = None
        self._rows = []
        self._rejected = []

    # ------------------------------------------------------------ reads
    def schema(self) -> dict:
        if self._schema is None:
            got = core_query(self._owner, 'automation.rules_schema')
            if not isinstance(got, dict):
                return {'kinds': {}, 'fields': {}, 'templates': {}}       # asked again next time
            self._schema = got
        return self._schema

    def kinds(self) -> dict:
        return dict(self.schema().get('kinds') or {})

    def fields(self, kind: str, part: str) -> list:
        return list(((self.schema().get('fields') or {}).get(part) or {}).get(kind) or [])

    def new_template(self, trigger: str = 'time') -> dict:
        return dict((self.schema().get('templates') or {}).get(trigger) or {})

    def describe(self, rule: dict, lang='de') -> str:
        got = core_query(self._owner, 'automation.rules_describe', rule=dict(rule or {}), lang=str(lang))
        return got if isinstance(got, str) else ''

    def load(self):
        """ the list and the rejected rules in one answer (list_rules / rejected read from it) """
        got = core_query(self._owner, 'automation.rules_list', lang=self._lang())
        got = got if isinstance(got, dict) else {}
        self._rows = list(got.get('rules') or [])
        self._rejected = list(got.get('rejected') or [])
        return self._rows

    def list_rules(self) -> list:
        return self.load()

    def rejected(self) -> list:
        return list(self._rejected)

    def fp(self, rule_id) -> str:
        return next((str(r.get('fp') or '') for r in self._rows if r.get('id') == rule_id), '')

    def get_rule(self, rule_id):
        return core_query(self._owner, 'automation.rules_get', rule_id=str(rule_id)) if rule_id else None

    def check(self, rule) -> dict:
        got = core_query(self._owner, 'automation.rules_check', rule=dict(rule or {}))
        return got if isinstance(got, dict) else {'ok': False, 'errors': [NO_ANSWER['reason']], 'warnings': []}

    def confirm_info(self, rule_id) -> dict:
        got = core_query(self._owner, 'automation.rules_confirm_info', rule_id=str(rule_id))
        return got if isinstance(got, dict) else {}

    # ------------------------------------------------------------ writes (commands, done(res) later)
    def _send(self, name, done, **args):
        def answered(ok, error, result):
            done(result if ok and isinstance(result, dict) else dict(NO_ANSWER, reason=str(error or NO_ANSWER['reason'])))
        job, why = core_call_result_try(self._owner, name, answered, **args)
        if not job:
            done(dict(NO_ANSWER, reason=str(why or NO_ANSWER['reason'])))

    def add(self, rule, who='', done=None):
        self._send('automation.rules_add', done, rule=dict(rule))

    def update(self, rule_id, rule, who='', done=None):
        self._send('automation.rules_update', done, rule_id=str(rule_id), rule=dict(rule), expect=self.fp(rule_id))

    def delete(self, rule_id, who='', done=None):
        self._send('automation.rules_delete', done, rule_id=str(rule_id), expect=self.fp(rule_id))

    def switch_on(self, rule_id, who='', confirmed=False, done=None):
        self._send('automation.rules_switch_on', done, rule_id=str(rule_id), confirmed=bool(confirmed),
                   expect=self.fp(rule_id))

    def switch_off(self, rule_id, who='', done=None):
        self._send('automation.rules_switch_off', done, rule_id=str(rule_id), expect=self.fp(rule_id))
