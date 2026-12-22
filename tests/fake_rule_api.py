"""A stand-in of automation/rule_api.py (DEV-Plan-Automation, announced in PLAN-AUTOMATION>SCHEDULER-14) for the
rule editor tests: the same names, rules in memory. Calls are free inventions (MD<n>xxx)."""
import copy

KINDS = {'trigger': ('time', 'window', 'cli'), 'condition': ('window',), 'action': ('beacon', 'sysop_msg')}
FIELDS = {
    'time': [dict(key='at', typ='hhmm', required=True), dict(key='days', typ='days', required=False)],
    'window': [dict(key='from', typ='hhmm', required=True), dict(key='to', typ='hhmm', required=True)],
    'cli': [dict(key='command', typ='str', required=True)],
    'beacon': [dict(key='beacon_id', typ='str', required=True)],
    'sysop_msg': [dict(key='text', typ='text', required=True), dict(key='urgent', typ='bool', required=False)],
}


class FakeRuleApi:
    def __init__(self):
        self.rules = {
            'morning': dict(id='morning', name='Morgenbake', enabled=True, source='local',
                            trigger={'type': 'time', 'at': '07:00'}, condition=None,
                            actions=[{'type': 'beacon', 'beacon_id': '1'}]),
            'imp1': dict(id='imp1', name='Import', enabled=False, source='import',
                         trigger={'type': 'cli', 'command': 'GO'}, condition=None,
                         actions=[{'type': 'sysop_msg', 'text': 'hallo'}]),
        }
        self.calls = []

    def kinds(self):
        return KINDS

    def fields(self, kind):
        return copy.deepcopy(FIELDS.get(kind, []))

    def list(self):
        return [copy.deepcopy(r) for r in self.rules.values()]

    def get(self, rid):
        return copy.deepcopy(self.rules.get(rid))

    def check(self, rule):
        errors = [] if rule.get('actions') else ['no action']
        return errors, (['radio action: send brake applies'] if any(
            a.get('type') == 'beacon' for a in rule.get('actions') or []) else [])

    def describe(self, rule):
        return f"{rule['trigger'].get('type')} → {', '.join(a['type'] for a in rule.get('actions') or [])}"

    def new(self, rule):
        self.calls.append(('new', rule['id']))
        self.rules[rule['id']] = dict(rule, enabled=False, source='local')
        return True, ''

    def update(self, rid, rule):
        self.calls.append(('update', rid))
        self.rules[rid] = dict(rule)
        return True, ''

    def delete(self, rid):
        self.calls.append(('delete', rid))
        del self.rules[rid]
        return True, ''

    def switch_on(self, rid):
        self.calls.append(('on', rid))
        self.rules[rid]['enabled'] = True
        return True, ''

    def switch_off(self, rid):
        self.calls.append(('off', rid))
        self.rules[rid]['enabled'] = False
        return True, ''

    def rejected(self):
        return [('bad1', 'unknown trigger type')]

    def confirm_text(self, rid):
        return f'Regel {rid}: Auslöser cli GO, Quelle import'
