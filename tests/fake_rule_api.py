"""A stand-in of automation/rule_api.py (DEV-Plan-Automation, PLAN-AUTOMATION>SCHEDULER-15/16) for the rule editor
tests, already in the editor's face (schedule.rule_view.Api): kinds/fields(kind, part)/describe plus the RuleApi
methods. Rules in memory. Calls are free inventions (MD<n>xxx)."""
import copy

KINDS = {'trigger': ('time', 'window', 'cli', 'mqtt'), 'condition': ('window',), 'action': ('beacon', 'sysop_msg')}
FIELDS = {
    'time': [dict(key='at', typ='hhmm', required=True), dict(key='days', typ='days', required=False)],
    'window': [dict(key='from', typ='hhmm', required=True), dict(key='to', typ='hhmm', required=True)],
    'cli': [dict(key='command', typ='str', required=True)],
    'mqtt': [dict(key='topic', typ='str', required=True)],
    'beacon': [dict(key='beacon_id', typ='str', required=True)],
    'sysop_msg': [dict(key='text', typ='text', required=True), dict(key='urgent', typ='bool', required=False)],
}


def _ok(rid):
    return dict(ok=True, reason='', rule_id=rid)


class FakeRuleApi:
    def __init__(self):
        self.rules = {
            'morning': dict(id='morning', name='Morgenbake', enabled=True, trigger={'type': 'time', 'at': '07:00'},
                            condition=None, actions=[{'type': 'beacon', 'beacon_id': '1:MD1XXX>BEACON'}]),
            'imp1': dict(id='imp1', name='Import', enabled=False, imported=True,
                         trigger={'type': 'cli', 'command': 'GO'}, condition=None,
                         actions=[{'type': 'sysop_msg', 'text': 'hallo'}]),
            'gpio_alarm': dict(id='gpio_alarm', name='GPIO-Alarm', enabled=True, builtin=True,
                               trigger={'type': 'window', 'from': '00:00', 'to': '23:59'}, condition=None,
                               actions=[{'type': 'sysop_msg', 'text': 'x'}]),
        }
        self.calls = []

    # module functions
    def kinds(self):
        return KINDS

    def fields(self, kind, part):
        return copy.deepcopy(FIELDS.get(kind, []))

    def describe(self, rule, lang='de'):
        return f"{rule['trigger'].get('type')} -> {', '.join(a['type'] for a in rule.get('actions') or [])}"

    # RuleApi
    def list_rules(self):
        return [dict(id=r['id'], name=r['name'], enabled=r.get('enabled', False), imported=r.get('imported', False),
                     builtin=r.get('builtin', False), rejected=r.get('rejected', ''), trigger=r['trigger']['type'],
                     actions=[a['type'] for a in r['actions']]) for r in self.rules.values()]

    def get_rule(self, rid):
        return copy.deepcopy(self.rules.get(rid))

    def rejected(self):
        return [dict(id='bad1', reason='unknown trigger type')]

    def check(self, rule):
        errors = [] if rule.get('actions') else ['no action']
        warnings = ['radio action: send brake applies'] if any(
            a.get('type') == 'beacon' for a in rule.get('actions') or []) else []
        return dict(ok=not errors, errors=errors, warnings=warnings)

    def add(self, rule, who, done=None):     # done: the remote face (R64, rules_remote)
        res = self._add(rule, who)
        if done is not None:
            done(res)
        return res

    def _add(self, rule, who):
        self.calls.append(('add', rule['id'], who))
        self.rules[rule['id']] = dict(rule, enabled=False)
        return _ok(rule['id'])

    def update(self, rid, rule, who, done=None):     # done: the remote face (R64, rules_remote)
        res = self._update(rid, rule, who)
        if done is not None:
            done(res)
        return res

    def _update(self, rid, rule, who):
        self.calls.append(('update', rid, who))
        self.rules[rid] = dict(rule)
        return _ok(rid)

    def delete(self, rid, who, done=None):     # done: the remote face (R64, rules_remote)
        res = self._delete(rid, who)
        if done is not None:
            done(res)
        return res

    def _delete(self, rid, who):
        self.calls.append(('delete', rid, who))
        del self.rules[rid]
        return _ok(rid)

    def confirm_info(self, rid):
        if not self.rules[rid].get('imported'):
            return dict(needed=False)
        return dict(needed=True, trigger='cli GO', source='import', mqtt_radio_ok=False, ports=[1],
                    targets=['MD1XXX'], texts=['hallo'], brake=dict(min_interval_s=60, max_per_hour=10))

    def switch_on(self, rid, who, confirmed=False, done=None):     # done: the remote face (R64, rules_remote)
        res = self._switch_on(rid, who, confirmed=confirmed)
        if done is not None:
            done(res)
        return res

    def _switch_on(self, rid, who, confirmed=False):
        self.calls.append(('on', rid, who, confirmed))
        if self.rules[rid].get('imported') and not confirmed:
            return dict(ok=False, reason='confirm needed', rule_id=rid)
        self.rules[rid]['enabled'] = True
        return _ok(rid)

    def switch_off(self, rid, who, done=None):     # done: the remote face (R64, rules_remote)
        res = self._switch_off(rid, who)
        if done is not None:
            done(res)
        return res

    def _switch_off(self, rid, who):
        self.calls.append(('off', rid, who))
        self.rules[rid]['enabled'] = False
        return _ok(rid)
