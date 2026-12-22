"""
Schema of the own automation rules (config key 'automation_rules_cfg', automation/rules_store.py; owner
DEV-Plan-Automation). Local only (LOCAL_ONLY_SECTIONS): rules start radio and GPIO actions. Every rule is
checked by rules_store (version, schema, send brake); an editor follows.
"""
from cfg.schema import P

GROUPS = {
    'automation': ('Automation', 'Automation'),
}

_OWNER = 'DEV-Plan-Automation'

ENTRIES = [
    P('automation_rules_cfg.rules', 'automation', ('Eigene Regeln', 'Own rules'),
      ('Regeln mit Auslöser, Bedingung und Aktionen. Jede Regel wird beim Laden geprüft; eine fehlerhafte wird '
       'mit Grund abgelehnt. Aus einem Import kommen Regeln ausgeschaltet an.',
       'Rules with trigger, condition and actions. Every rule is checked on loading; a faulty one is refused '
       'with its reason. Rules from an import come in switched off.'),
      'list', owner=_OWNER),
]
