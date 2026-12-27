"""
PoPT security: configuration (POPT_CFG key 'security', user decision 1).

The config holds only settings; bans, history and statistics live in data/security/
(store.py), so the pickled main config does not grow with attacks.

    {
      'version':          1,
      'enabled':          True,      # master switch: False = allow everything, record nothing
      'tx_block':         True,      # decision 5: never send to banned IPs (all IP services)
      'ban_base_min':     10,        # decision 4: 10 min, x2, max 7 days, forget after 30 days
      'ban_factor':       2.0,
      'ban_max_min':      10080,
      'ban_forget_days':  30,
      'ban_permanent_after': 0,      # n-th ban becomes permanent (0 = never)
      'retention_days':   360,       # decision 10: event/statistics archive
      'notice_keep_days': 30,        # acknowledged notices are forgotten after this (Security Center C2)
      'f2b_log':          False,     # decision 8: fail2ban compatible log data/logs/security.log
      'auto_protect':     True,      # decision 3: known partners on the protection list
      'protect_private':  True,      # private/loopback networks on the protection list
      'protect':          [{'net': '192.0.2.0/24', 'note': '...'}],   # manual protection list
      'whitelist':        {'tnc_emu': {'enabled': False, 'nets': [{'net': ..., 'note': ...}]}},
      'trusted_proxies':  {'web_bbs': [{'net': '127.0.0.1', 'note': 'nginx'}]},   # A4: reverse proxies per
                          # service; X-Forwarded-For only from these; always on the protection list
      'rules':            {rule_id: {'mode', 'count', 'window'[, 'pps', 'pps_window'],
                                     'per_service': {service: {same keys, each optional}}}},
      'port_allow':       {'<port_id>': {'on', 'action', 'calls', 'stations', 'digi', 'netrom'}},   # R39:
                          # allow list per port for incoming connects, off by default (port_allow.py)
      'incoming_mode':    'allow',   # R43: all ports, incoming connects: allow | ignore | reject (incoming.py)
      'cli_rights':       0,         # once: SEC merged into the stored right levels (popt_config)
    }
"""
import copy
import ipaddress
from collections.abc import Mapping

from core.security.own_calls import getNew_own_call_guard_cfg, normalize_guard_cfg
from core.security.port_allow import normalize_port_allow, validate_port_allow
from core.security.incoming import MODES as INCOMING_MODES, norm_mode as norm_incoming_mode
from core.security.rules import (RULE_DEFS, MODES, COUNT_RANGE, WINDOW_RANGE, PPS_RANGE, PPS_WINDOW_RANGE,
                                 MAX_RULE_SERVICES, NO_BAN_SERVICES, NO_PROXY_SERVICES, SERVICE_NAME_LEN, default_rules_cfg, rule_keys)

SECURITY_CFG_VERSION = 1
# CLI commands of the security system (cli/cli_cmd_security.py). Defined here, not in cli/cli_const.py:
# cfg/popt_config.py merges them into the right levels while it loads, and importing the cli package
# there would be circular (cli -> cliMain -> rights_manager -> POPT_CFG).
SECURITY_CLI_CMDS = ['SEC']

PRIVATE_NETS = ('127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16',
                '::1/128', 'fc00::/7', 'fe80::/10')

_RANGES = {
    'ban_base_min': (1, 525600),
    'ban_factor': (1.0, 100.0),
    'ban_max_min': (1, 5256000),
    'ban_forget_days': (0, 3650),
    'ban_permanent_after': (0, 1000),
    'retention_days': (1, 3650),
    'notice_keep_days': (1, 3650),
    'cli_rights': (0, 100),
}


def getNew_security_cfg() -> dict:
    return {
        'version': SECURITY_CFG_VERSION,
        'enabled': True,
        'tx_block': True,
        'ban_base_min': 10,
        'ban_factor': 2.0,
        'ban_max_min': 7 * 24 * 60,
        'ban_forget_days': 30,
        'ban_permanent_after': 0,
        'retention_days': 360,
        'notice_keep_days': 30,
        'f2b_log': False,
        'auto_protect': True,
        'protect_private': True,
        'protect': [],
        'whitelist': {},
        'trusted_proxies': {},
        'own_call_guard': getNew_own_call_guard_cfg(),
        'rules': default_rules_cfg(),
        'port_allow': {},       # R39: allow list per port (port_allow.py), nothing set = off everywhere
        'incoming_mode': 'allow',   # R43: incoming connects of all ports: allow | ignore | reject (incoming.py)
        'cli_rights': 0,        # migration step of the CLI right levels (cfg/popt_config.py)
    }


def parse_net(text):
    """ ip_network for '203.0.113.5', '203.0.113.0/24', '2001:db8::/32'; None if invalid. """
    try:
        return ipaddress.ip_network(str(text).strip(), strict=False)
    except (ValueError, TypeError):
        return None


# Trusted reverse proxies (review R18 S2): a proxy is a few hosts, never a whole provider. Wider networks
# would make any address of it a 'proxy' (believed X-Forwarded-For, protection list): refused. Wider than
# PROXY_WARN_PREFIX is allowed but logged.
PROXY_MIN_PREFIX = {4: 16, 6: 48}
PROXY_WARN_PREFIX = {4: 24, 6: 64}


def proxy_net_problem(net) -> str:
    """ '' if the network may be a trusted proxy, else the reason. """
    net = parse_net(net)
    if net is None:
        return 'invalid network'
    if net.prefixlen < PROXY_MIN_PREFIX[net.version]:
        return f'too wide for a proxy (at least /{PROXY_MIN_PREFIX[net.version]})'
    return ''


def proxy_net_wide(net) -> bool:
    net = parse_net(net)
    return net is not None and net.prefixlen < PROXY_WARN_PREFIX[net.version]


def _as_dict(value) -> dict:
    """ a section as stored, or {} when it is no dict (damaged file, fuzzed import: CONFIG>SECURITY-24) """
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    """ a list of entries, or [] when it is none (a string would be taken letter by letter) """
    return value if isinstance(value, (list, tuple)) else []


def _norm_net_list(entries) -> list:
    ret, seen = [], set()
    for ent in _as_list(entries):
        if isinstance(ent, str):
            ent = {'net': ent, 'note': ''}
        if not isinstance(ent, dict):
            continue
        net = parse_net(ent.get('net', ''))
        if net is None or str(net) in seen:
            continue
        seen.add(str(net))
        ret.append({'net': str(net), 'note': str(ent.get('note', ''))[:200]})
    return ret


def _clamp(value, low, high, cast):
    try:
        value = cast(value)
    except (TypeError, ValueError):
        return None
    return min(max(value, low), high)


def normalize_security_cfg(cfg) -> dict:
    """ Complete, clamp and clean a stored config (unknown keys dropped, missing ones added). """
    new = getNew_security_cfg()
    if not isinstance(cfg, dict):
        return new
    for key in ('enabled', 'tx_block', 'f2b_log', 'auto_protect', 'protect_private'):
        if key in cfg:
            new[key] = bool(cfg[key])
    for key, (low, high) in _RANGES.items():
        if key in cfg:
            cast = float if isinstance(new[key], float) else int
            value = _clamp(cfg[key], low, high, cast)
            if value is not None:
                new[key] = value
    new['protect'] = _norm_net_list(cfg.get('protect', []))
    whitelist = {}
    for service, ent in _as_dict(cfg.get('whitelist')).items():
        if not isinstance(ent, dict):
            continue
        whitelist[str(service)] = {'enabled': bool(ent.get('enabled', False)),
                                   'nets': _norm_net_list(ent.get('nets', []))}
    new['whitelist'] = whitelist
    proxies = {}
    for service, nets in _as_dict(cfg.get('trusted_proxies')).items():
        if str(service) in NO_PROXY_SERVICES:
            continue            # fern_gui 2 (Security MUSS 2 to S3.0): never behind a proxy, an entry is dropped
        nets = [ent for ent in _norm_net_list(nets) if not proxy_net_problem(ent['net'])]
        if nets:
            proxies[str(service)] = nets
    new['trusted_proxies'] = proxies
    new['own_call_guard'] = normalize_guard_cfg(cfg.get('own_call_guard'))
    new['port_allow'] = normalize_port_allow(cfg.get('port_allow', {}))
    new['incoming_mode'] = norm_incoming_mode(cfg.get('incoming_mode'))     # broken -> 'ignore', never open
    rules = new['rules']
    for rule_id, ent in _as_dict(cfg.get('rules')).items():
        if rule_id not in RULE_DEFS or not isinstance(ent, dict):
            continue
        if ent.get('mode') in MODES:
            rules[rule_id]['mode'] = ent['mode']
        rules[rule_id].update(_norm_rule_values(rule_id, ent))
        if isinstance(ent.get('per_service'), dict):        # stored: replaces the defaults (may delete one)
            per = {}
            for service, svc_ent in ent['per_service'].items():
                service = str(service)[:SERVICE_NAME_LEN]
                if not service or not isinstance(svc_ent, dict) or len(per) >= MAX_RULE_SERVICES:
                    continue
                values = _norm_rule_values(rule_id, svc_ent)
                if svc_ent.get('mode') in MODES:
                    values['mode'] = svc_ent['mode']
                per[service] = values
            rules[rule_id]['per_service'] = per
    _no_ban(rules)
    return new


def no_ban_rule(rule_id: str) -> bool:
    """ True for a rule that only watches services which never ban (NO_BAN_SERVICES, PRIO 107 MQTT) """
    services = RULE_DEFS[rule_id]['services']
    return bool(services) and all(svc in NO_BAN_SERVICES for svc in services)


def _no_ban(rules: dict):
    """ PRIO 107 (SECURITY>WEB-53 MUSS 1): 'ban' is clamped to 'warn' for the rules of the MQTT client and for an
        own value of such a service in any rule - the broker is the station's own target. The engine holds the same
        line (engine._fire), this keeps the config honest about it. """
    for rule_id, ent in rules.items():
        if ent.get('mode') == 'ban' and no_ban_rule(rule_id):
            ent['mode'] = 'warn'
        for service, svc_ent in (ent.get('per_service') or {}).items():
            if service in NO_BAN_SERVICES and svc_ent.get('mode') == 'ban':
                svc_ent['mode'] = 'warn'


_PARAM_RANGES = {'count': COUNT_RANGE, 'window': WINDOW_RANGE, 'pps': PPS_RANGE, 'pps_window': PPS_WINDOW_RANGE}


def _norm_rule_values(rule_id: str, ent: dict) -> dict:
    """ The numeric values of a rule (or of one service of it), clamped; unknown keys dropped. """
    ret = {}
    for key in rule_keys(rule_id):
        if key in ent:
            value = _clamp(ent[key], *_PARAM_RANGES[key], int)
            if value is not None:
                ret[key] = value
    return ret


def _rule_value_errors(path: str, rule_id: str, ent: dict) -> list:
    errors = []
    if ent.get('mode', 'warn') not in MODES:
        errors.append((f'{path}.mode', f'one of {MODES}'))
    for key, (low, high) in _PARAM_RANGES.items():
        if key not in ent:
            continue
        if key not in rule_keys(rule_id):
            errors.append((f'{path}.{key}', 'not a parameter of this rule'))
            continue
        try:
            value = int(ent[key])
        except (TypeError, ValueError):
            errors.append((f'{path}.{key}', 'not a number'))
            continue
        if not low <= value <= high:
            errors.append((f'{path}.{key}', f'out of range {low}..{high}'))
    return errors


def validate_security_cfg(cfg: dict) -> list:
    """ Errors as (path, message) – values out of range are errors here (normalize would clamp silently). """
    errors = []
    if not isinstance(cfg, dict):
        return [('', 'no dict')]
    for key, (low, high) in _RANGES.items():
        if key not in cfg:
            continue
        try:
            value = float(cfg[key])
        except (TypeError, ValueError):
            errors.append((key, 'not a number'))
            continue
        if not low <= value <= high:
            errors.append((key, f'out of range {low}..{high}'))
    for key, kind in (('protect', list), ('whitelist', dict), ('trusted_proxies', dict), ('rules', dict)):
        if key in cfg and not isinstance(cfg[key], (kind, tuple) if kind is list else kind):
            errors.append((key, f'no {kind.__name__}'))
    for idx, ent in enumerate(_as_list(cfg.get('protect'))):
        net = ent.get('net', '') if isinstance(ent, dict) else ent
        if parse_net(net) is None:
            errors.append((f'protect[{idx}]', f'invalid network {net!r}'))
    for service, ent in _as_dict(cfg.get('whitelist')).items():
        if not isinstance(ent, dict) or not isinstance(ent.get('nets', []), (list, tuple)):
            errors.append((f'whitelist.{service}', 'no dict with a list nets'))
            continue
        for idx, net_ent in enumerate(ent.get('nets', [])):
            net = net_ent.get('net', '') if isinstance(net_ent, dict) else net_ent
            if parse_net(net) is None:
                errors.append((f'whitelist.{service}[{idx}]', f'invalid network {net!r}'))
    for service, nets in _as_dict(cfg.get('trusted_proxies')).items():
        if not isinstance(nets, (list, tuple)):
            errors.append((f'trusted_proxies.{service}', 'no list'))
            continue
        for idx, net_ent in enumerate(nets):
            net = net_ent.get('net', '') if isinstance(net_ent, dict) else net_ent
            problem = proxy_net_problem(net)
            if problem:
                errors.append((f'trusted_proxies.{service}[{idx}]', f'{problem}: {net!r}'))
    if 'port_allow' in cfg:
        errors += validate_port_allow(cfg['port_allow'])
    if 'incoming_mode' in cfg and cfg['incoming_mode'] not in INCOMING_MODES:
        errors.append(('incoming_mode', f'one of {INCOMING_MODES}'))
    for rule_id, ent in _as_dict(cfg.get('rules')).items():
        if rule_id not in RULE_DEFS:
            errors.append((f'rules.{rule_id}', 'unknown rule'))
            continue
        if not isinstance(ent, dict):
            errors.append((f'rules.{rule_id}', 'no dict'))
            continue
        errors += _rule_value_errors(f'rules.{rule_id}', rule_id, ent)
        if ent.get('mode') == 'ban' and no_ban_rule(rule_id):
            errors.append((f'rules.{rule_id}.mode', 'never ban: the MQTT broker is an own target'))
        per = ent.get('per_service', {})
        if not isinstance(per, dict):
            errors.append((f'rules.{rule_id}.per_service', 'no dict'))
            continue
        if len(per) > MAX_RULE_SERVICES:
            errors.append((f'rules.{rule_id}.per_service', f'more than {MAX_RULE_SERVICES} services'))
        for service, svc_ent in per.items():
            path = f'rules.{rule_id}.per_service.{service}'
            if not service or len(str(service)) > SERVICE_NAME_LEN:
                errors.append((path, 'invalid service name'))
            elif not isinstance(svc_ent, dict):
                errors.append((path, 'no dict'))
            else:
                errors += _rule_value_errors(path, rule_id, svc_ent)
                if str(service) in NO_BAN_SERVICES and svc_ent.get('mode') == 'ban':
                    errors.append((f'{path}.mode', 'never ban: the MQTT broker is an own target'))
    return errors


def copy_cfg(cfg: dict) -> dict:
    return copy.deepcopy(cfg)


# R63 C: the rules tab's three-way merge, run in the core (security.cfg_set); gui/security/model re-exports it
def merge_cfg(base: Mapping, edited: Mapping, current: Mapping, path: str = ''):
    """ Three-way merge (GUI_LEITFADEN): only what was edited in the window overwrites `current`
        (changes made meanwhile e.g. by the CLI stay). Returns (merged, overwritten_paths). """
    merged = dict(current)
    overwritten = []
    for key in set(edited) | set(base):
        sub = f'{path}.{key}' if path else str(key)
        e_val, b_val, c_val = edited.get(key), base.get(key), current.get(key)
        if isinstance(e_val, Mapping) and isinstance(b_val, Mapping) and isinstance(c_val, Mapping):
            merged[key], over = merge_cfg(b_val, e_val, c_val, sub)
            overwritten += over
            continue
        if e_val == b_val:
            continue                                    # not edited here: keep current
        if c_val != b_val and c_val != e_val:
            overwritten.append(sub)                     # changed elsewhere too: the window wins
        merged[key] = e_val
    return merged, overwritten
