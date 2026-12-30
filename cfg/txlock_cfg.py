"""
Config of the TX lock between Dire Wolf ports (P182 layer A, R83 N2; DEV-Direwolf), main config key 'txlock_cfg':

    {'rules': [{'ports': [a, b, ...], 'events': 'tx'|'rx'|'both', 'direction': 'mutual'|'one_way',
                'hold_ms': 300, 'max_ms': 60000, 'on': True}, ...]}

The limits live here (pure, standard library only: the settings dialog's model reads them without the core);
core/ext_process/tx_lock takes them from here and checks the rules (check_rules). Factory: no rule - the lock is
off, the ports ask nothing (B-0141). normalize_txlock_cfg() fixes types and drops garbage only;
a set check_rules refuses is not taken by tx_lock.install (the lock stays as it was, the log says why).
Read at the start (core/ext_process/core_setup) and set by the command ext.txlock_set (admin, audited).
Python >= 3.8, no Tk.
"""
import copy

CFG_KEY = 'txlock_cfg'
RULE_KEYS = ('ports', 'events', 'direction', 'hold_ms', 'max_ms', 'on')
EVENTS = ('tx', 'rx', 'both')
DIRECTIONS = ('mutual', 'one_way')
HOLD_MS = 300
MAX_MS = 60000
HOLD_MS_MAX = 10000
MAX_MS_RANGE = (1000, 600000)
RULES_MAX = 16
PORTS_PER_RULE_MAX = 8


def new_rule(**kw) -> dict:
    rule = dict(ports=[], events='tx', direction='mutual', hold_ms=HOLD_MS, max_ms=MAX_MS, on=True)
    rule.update(kw)
    return rule


def getNew_txlock_cfg() -> dict:
    return {'rules': []}


def _int(value, default):
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_rule(rule) -> dict:
    """ one rule with every key of new_rule and the right types (values are checked by tx_lock.check_rules) """
    out = new_rule()
    if not isinstance(rule, dict):
        return out
    ports = rule.get('ports')
    if isinstance(ports, (list, tuple)):
        out['ports'] = [p for p in (_int(p, None) for p in ports) if p is not None][:PORTS_PER_RULE_MAX * 2]
    for key in ('events', 'direction'):
        if isinstance(rule.get(key), str):
            out[key] = rule[key]
    for key in ('hold_ms', 'max_ms'):
        if key in rule:
            out[key] = _int(rule[key], out[key])
    if isinstance(rule.get('on'), bool):
        out['on'] = rule['on']
    return out


def normalize_txlock_cfg(cfg) -> dict:
    """ {'rules': [...]} with at most RULES_MAX rules, each normalized; anything else gives the factory value """
    if not isinstance(cfg, dict) or not isinstance(cfg.get('rules'), (list, tuple)):
        return getNew_txlock_cfg()
    return {'rules': [normalize_rule(r) for r in list(cfg['rules'])[:RULES_MAX] if isinstance(r, dict)]}


def rules_of(cfg) -> list:
    """ the rules of a stored config, a copy """
    return copy.deepcopy(normalize_txlock_cfg(cfg)['rules'])
