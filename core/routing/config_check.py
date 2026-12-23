"""
Validation of a routing configuration draft (GUI phase 6, usable by the CLI).

validate() looks at the *raw* draft (before normalize_routing_cfg(), which would
silently repair or drop invalid values) and returns a list of problems. Every
problem carries a string-table key (cfg/string_tab_routing.py) and format
arguments, so GUI and CLI show it in the user's language.

Only fixed rules, no guesses about the network:
    level 'error'   – the config cannot be applied like this
    level 'warning' – applied, but probably not what was meant
"""
from __future__ import annotations
import copy
import sys
from dataclasses import dataclass, field

from ax25.ax25_netrom.codec import is_valid_call
from core.routing.config import CTEXT_HOLD_MAX
from core.routing.config import LINK_TYPES, LOCAL_LINK_TYPES, CHECK_LIMITS, AUTO_LIMITS, BEACON_LIMITS, \
    norm_alias
from core.routing.constants import PARAM_LIMITS, PARAM_ZERO_OR_MIN
from core.routing.ip.ip_codec import ip2int, netmask
from core.routing.ip.ip_config import LIMITS_RANGE

ERROR = 'error'
WARNING = 'warning'


@dataclass(frozen=True)
class Problem:
    level: str          # ERROR | WARNING
    where: str          # e.g. 'link TEST01/2', 'ip route 10.91.0.0/16', 'node'
    key: str            # string table key
    args: dict = field(default_factory=dict, compare=False, hash=False)

    def text(self, get_str) -> str:
        """get_str: lambda key -> translated text (get_strTab)."""
        try:
            return get_str(self.key).format(**self.args)
        except (KeyError, IndexError, ValueError):
            return f'{self.key} {self.args}'


def _norm_call(value) -> str:
    call = str(value or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _ip(text):
    try:
        return ip2int(text)
    except (ValueError, TypeError):
        return None


def validate(draft: dict, ports=None, node_stations=None, platform: str | None = None,
             node_ports=None, own_locator: str | None = None, virtual_ports=None,
             own_calls=None) -> list[Problem]:
    """draft: routing config as the GUI holds it. ports: existing port ids (None = not checked).
    virtual_ports: ids of ports without radio (Telnet, config.virtual_port_ids(); None = not
    checked): a link there is an error, an autorouting mode there is ignored by the engine.
    node_stations: PoPT stations with CLI NODE (None = not checked).
    node_ports: ports of the node call, own_locator: locator of the station settings
    (autorouting warnings; None = not checked).
    own_calls: all calls of this PoPT (stations and port calls, config.get_own_calls(); None = only the node
    call is checked): a link to one of them is an error (loop; over AXIP our call bound to a foreign address)."""
    problems = []
    add = problems.append
    virtual_ports = set(virtual_ports or ())
    draft = draft if isinstance(draft, dict) else {}
    platform = platform or sys.platform

    # ---- node -----------------------------------------------------------------
    node_call = _norm_call(draft.get('node_call', ''))
    if draft.get('enabled') and not node_call:
        add(Problem(ERROR, 'node', 'rt_val_no_node_call'))
    if node_call and node_stations is not None and node_call not in node_stations:
        add(Problem(ERROR, 'node', 'rt_val_node_not_node_station', dict(call=node_call)))
    alias = str(draft.get('alias', '') or '').strip().upper()
    if alias and norm_alias(alias) != alias.lstrip('#'):
        add(Problem(ERROR, 'node', 'rt_val_alias', dict(alias=alias)))

    # ---- links ----------------------------------------------------------------
    links = [lk for lk in list(draft.get('links', []) or []) if isinstance(lk, dict)]
    link_calls = {_norm_call(lk.get('call')) for lk in links}
    own = {_norm_call(c) for c in (own_calls or ()) if str(c or '').strip()}
    if node_call:
        own.add(node_call)
    own_alias = alias.lstrip('#')
    seen = set()
    for link in links:
        call = _norm_call(link.get('call'))
        port = _int(link.get('port_id', 0))
        where = f'link {call or "?"}/{port}'
        if not call or not is_valid_call(call):
            add(Problem(ERROR, where, 'rt_val_link_call', dict(call=call)))
        if call and call in own:
            add(Problem(ERROR, where, 'rt_val_link_own_call', dict(call=call)))
        elif call and own_alias and call == own_alias:
            add(Problem(ERROR, where, 'rt_val_link_own_alias', dict(call=call)))
        if str(link.get('typ', '')).upper() not in LINK_TYPES:
            add(Problem(ERROR, where, 'rt_val_link_type', dict(typ=link.get('typ', ''))))
        if port is None or port < 0:
            add(Problem(ERROR, where, 'rt_val_port_invalid', dict(port=link.get('port_id'))))
        elif port in virtual_ports:
            add(Problem(ERROR, where, 'rt_val_port_virtual', dict(port=port)))
        elif ports is not None and port not in ports:
            add(Problem(ERROR, where, 'rt_val_port_missing', dict(port=port)))
        if (call, port) in seen:
            add(Problem(ERROR, where, 'rt_val_link_duplicate', dict(call=call, port=port)))
        seen.add((call, port))
        link_alias = str(link.get('alias', '') or '').strip().upper()
        if link_alias and norm_alias(link_alias) != link_alias.lstrip('#'):
            add(Problem(ERROR, where, 'rt_val_alias', dict(alias=link_alias)))
        digis = [d for d in list(link.get('digis', []) or []) if str(d).strip()]
        if len(digis) > 2:
            add(Problem(ERROR, where, 'rt_val_digis', dict(num=len(digis))))
        for digi in digis:
            if not is_valid_call(_norm_call(digi)):
                add(Problem(ERROR, where, 'rt_val_link_call', dict(call=_norm_call(digi))))
        axip_ip = str(link.get('axip_ip', '') or '').strip()
        axip_port = _int(link.get('axip_port', 0))
        if axip_port is None or not 0 <= axip_port <= 65535:
            add(Problem(ERROR, where, 'rt_val_axip_port', dict(port=link.get('axip_port'))))
        elif bool(axip_ip) != bool(axip_port):
            add(Problem(WARNING, where, 'rt_val_axip_half'))
        for other in list(link.get('no_export_via', []) or []):
            other = _norm_call(other)
            if other == call:
                add(Problem(WARNING, where, 'rt_val_export_self'))
            elif other not in link_calls:
                add(Problem(WARNING, where, 'rt_val_export_unknown', dict(call=other)))
        if link.get('export_self_only') and str(link.get('typ', '')).upper() in LOCAL_LINK_TYPES:
            add(Problem(WARNING, where, 'rt_val_export_self_only_local'))
        if link.get('transit_self_only') and str(link.get('typ', '')).upper() in LOCAL_LINK_TYPES:
            add(Problem(WARNING, where, 'rt_val_transit_self_only_local'))
        for other in list(link.get('no_transit_with', []) or []):
            other = _norm_call(other)
            if other == call:
                add(Problem(WARNING, where, 'rt_val_transit_self'))
            elif other not in link_calls:
                add(Problem(WARNING, where, 'rt_val_transit_unknown', dict(call=other)))
    if node_ports is not None:
        # PRIO 9 L3 (3): a port takes connects to the node call / routing alias only where the node station is
        # set up; a link on another port cannot be connected from the neighbour (TNN: every port is the node's)
        link_ports = {_int(lk.get('port_id', 0)) for lk in links if lk.get('enabled', True)}
        for port_id in sorted(p for p in link_ports - set(node_ports) - virtual_ports
                              if p is not None and p >= 0 and (ports is None or p in ports)):
            add(Problem(WARNING, 'node', 'rt_val_link_port_not_node', dict(port=port_id)))

    # ---- parameters --------------------------------------------------------------
    for key, value in dict(draft.get('params', {}) or {}).items():
        if key not in PARAM_LIMITS:
            continue
        low, high = PARAM_LIMITS[key]
        number = _int(value)
        floor = PARAM_ZERO_OR_MIN.get(key, 0)
        if number is None or not low <= number <= high or 0 < number < floor:
            add(Problem(ERROR, f'param {key}', 'rt_val_param_range',
                        dict(name=key, low=f'{low}, {floor}' if floor else low, high=high, value=value)))

    # ---- route check (Phase 7) -------------------------------------------------
    check = draft.get('check', {}) if isinstance(draft.get('check'), dict) else {}
    for key, (_default, low, high) in CHECK_LIMITS.items():
        if key not in check:
            continue
        number = _int(check.get(key))
        if number is None or not low <= number <= high:
            add(Problem(ERROR, f'check {key}', 'rt_val_param_range', dict(name=key, low=low, high=high,
                                                                          value=check.get(key))))
    for call in list(check.get('links', []) or []):
        if _norm_call(call) not in link_calls:
            add(Problem(WARNING, 'check', 'rt_val_check_link_unknown', dict(call=_norm_call(call))))
    for item in list(check.get('blocked', []) or []):
        if isinstance(item, (list, tuple)) and len(item) == 2 and _norm_call(item[1]) not in link_calls:
            add(Problem(WARNING, 'check', 'rt_val_check_link_unknown', dict(call=_norm_call(item[1]))))

    # ---- autorouting (TNN PORT L4AUTO) ----------------------------------------------
    auto = draft.get('auto', {}) if isinstance(draft.get('auto'), dict) else {}
    for key, (_default, low, high) in AUTO_LIMITS.items():
        if key not in auto:
            continue
        number = _int(auto.get(key))
        if number is None or not low <= number <= high:
            add(Problem(ERROR, f'auto {key}', 'rt_val_param_range', dict(name=key, low=low, high=high,
                                                                         value=auto.get(key))))
    holds = auto.get('ctext_hold', {})
    for port_id, secs in (holds.items() if isinstance(holds, dict) else ()):
        number = _int(secs)
        if number is None or not 0 <= number <= CTEXT_HOLD_MAX:
            add(Problem(ERROR, f'auto ctext_hold {port_id}', 'rt_val_param_range',
                        dict(name=f'ctext_hold {port_id}', low=0, high=CTEXT_HOLD_MAX, value=secs)))
    auto_ports = {}
    for port_id, mode in dict(auto.get('ports', {}) or {}).items():
        port_id, mode = _int(port_id), _int(mode)
        if port_id is not None and mode:
            auto_ports[port_id] = mode
    for port_id in sorted(p for p in auto_ports if p in virtual_ports):
        add(Problem(WARNING, 'auto', 'rt_val_auto_port_virtual', dict(port=port_id)))
    if node_ports is not None:
        for port_id in sorted(p for p in auto_ports if p not in set(node_ports)):
            add(Problem(WARNING, 'auto', 'rt_val_auto_port_not_node', dict(port=port_id)))
    max_km = _int(auto.get('max_km', 0))
    if own_locator is not None and auto_ports and max_km and not str(own_locator).strip():
        add(Problem(WARNING, 'auto', 'rt_val_auto_km_no_locator', dict(km=max_km)))

    # ---- status beacon (like TNN Statusbake) -----------------------------------------
    beacon = draft.get('beacon', {}) if isinstance(draft.get('beacon'), dict) else {}
    for key, (_default, low, high) in BEACON_LIMITS.items():
        if key not in beacon:
            continue
        number = _int(beacon.get(key))
        if number is None or not low <= number <= high:
            add(Problem(ERROR, f'beacon {key}', 'rt_val_param_range', dict(name=key, low=low, high=high,
                                                                           value=beacon.get(key))))
    beacon_ports = sorted({_int(p) for key in ('status_ports', 'metric_ports')
                           for p in list(beacon.get(key, []) or []) if _int(p) is not None})
    for port_id in [p for p in beacon_ports if p in virtual_ports]:
        add(Problem(WARNING, 'beacon', 'rt_val_beacon_port_virtual', dict(port=port_id)))

    # ---- IP -------------------------------------------------------------------
    ip_cfg = draft.get('ip', {}) if isinstance(draft.get('ip'), dict) else {}
    my_ip_text = str(ip_cfg.get('my_ip', '') or '').strip()
    my_ip = _ip(my_ip_text) if my_ip_text else None
    if my_ip_text and my_ip is None:
        add(Problem(ERROR, 'ip', 'rt_val_ip_invalid', dict(ip=my_ip_text)))
    if my_ip_text:
        bits = _int(ip_cfg.get('my_bits', 32))
        if bits is None or not 1 <= bits <= 32:
            add(Problem(ERROR, 'ip', 'rt_val_ip_bits', dict(bits=ip_cfg.get('my_bits'))))
    netrom_users = False
    for route in list(ip_cfg.get('routes', []) or []):
        if not isinstance(route, dict):
            continue
        dest_text = str(route.get('dest', '') or '').strip()
        bits = _int(route.get('bits', 32))
        where = f'ip route {dest_text}/{route.get("bits")}'
        dest = _ip(dest_text)
        if dest is None:
            add(Problem(ERROR, where, 'rt_val_ip_invalid', dict(ip=dest_text)))
            continue
        if bits is None or not 0 <= bits <= 32:
            add(Problem(ERROR, where, 'rt_val_ip_bits', dict(bits=route.get('bits'))))
            continue
        if dest & ~netmask(bits) & 0xFFFFFFFF:
            add(Problem(ERROR, where, 'rt_val_route_unmasked', dict(dest=dest_text, bits=bits)))
        gateway = str(route.get('gateway', '') or '').strip()
        if gateway and _ip(gateway) is None:
            add(Problem(ERROR, where, 'rt_val_ip_invalid', dict(ip=gateway)))
        if str(route.get('iface', 'NETROM')).upper() == 'NETROM':
            netrom_users = True
    for entry in list(ip_cfg.get('arp', []) or []):
        if not isinstance(entry, dict):
            continue
        address = str(entry.get('ip', '') or '').strip()
        where = f'ip arp {address}'
        if _ip(address) is None:
            add(Problem(ERROR, where, 'rt_val_ip_invalid', dict(ip=address)))
        call = _norm_call(entry.get('call', ''))
        if not call or not is_valid_call(call):
            add(Problem(ERROR, where, 'rt_val_link_call', dict(call=call)))
        mode = _int(entry.get('mode', 0))
        if mode is None or not 0 <= mode <= 2:
            add(Problem(ERROR, where, 'rt_val_arp_mode', dict(mode=entry.get('mode'))))
        if str(entry.get('iface', 'NETROM')).upper() == 'NETROM':
            netrom_users = True
    if netrom_users and not my_ip_text:
        add(Problem(WARNING, 'ip', 'rt_val_ip_no_own_ip'))
    kernel = ip_cfg.get('kernel', {}) if isinstance(ip_cfg.get('kernel'), dict) else {}
    kernel_ip_text = str(kernel.get('ip', '') or '').strip()
    if kernel_ip_text:
        kernel_ip = _ip(kernel_ip_text)
        if kernel_ip is None:
            add(Problem(ERROR, 'ip kernel', 'rt_val_ip_invalid', dict(ip=kernel_ip_text)))
        elif my_ip is not None and kernel_ip == my_ip:
            add(Problem(ERROR, 'ip kernel', 'rt_val_kernel_same_ip', dict(ip=kernel_ip_text)))
    if kernel.get('enabled'):
        if not platform.startswith('linux'):
            add(Problem(WARNING, 'ip kernel', 'rt_val_kernel_os'))
        if not kernel_ip_text:
            add(Problem(WARNING, 'ip kernel', 'rt_val_kernel_no_ip'))
    limits = ip_cfg.get('limits', {}) if isinstance(ip_cfg.get('limits'), dict) else {}
    for key, (low, high) in LIMITS_RANGE.items():
        if key not in limits:
            continue
        number = _int(limits[key])
        if number is None or not low <= number <= high:
            add(Problem(ERROR, f'ip limit {key}', 'rt_val_param_range', dict(name=key, low=low, high=high,
                                                                              value=limits[key])))
    for call in list(ip_cfg.get('no_ip_links', []) or []):
        if _norm_call(call) not in link_calls:
            add(Problem(WARNING, 'ip', 'rt_val_export_unknown', dict(call=_norm_call(call))))
    port_modes = ip_cfg.get('ports', {}) if isinstance(ip_cfg.get('ports'), dict) else {}
    if ports is not None:
        for port_id in port_modes:
            if _int(port_id) not in ports:
                add(Problem(WARNING, f'ip port {port_id}', 'rt_val_port_missing', dict(port=port_id)))
    return problems


def has_errors(problems: list[Problem]) -> bool:
    return any(p.level == ERROR for p in problems)


def diff_configs(old: dict, new: dict, prefix: str = '') -> list[str]:
    """Paths whose values differ (dicts recursively; lists of links/routes/arp by identity key)."""
    result = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new), key=str):
            if key in ('cli_rights', 'version', 'params_rev'):
                continue
            result += diff_configs(old.get(key), new.get(key), f'{prefix}.{key}' if prefix else str(key))
        return result
    if isinstance(old, list) and isinstance(new, list) and prefix.split('.')[-1] in _LIST_KEYS:
        ident = _LIST_KEYS[prefix.split('.')[-1]]
        old_map = {ident(item): item for item in old if isinstance(item, dict)}
        new_map = {ident(item): item for item in new if isinstance(item, dict)}
        for key in sorted(set(old_map) | set(new_map), key=str):
            label = f'{prefix}[{key}]'
            if key not in old_map or key not in new_map:
                result.append(label)
            else:
                result += diff_configs(old_map[key], new_map[key], label)
        return result
    if old != new:
        result.append(prefix)
    return result


def merge_configs(base, draft, stored):
    """Three-way merge for the GUI save: what the draft did not change against `base` (the
    config the editor started from) is taken from `stored`, so settings saved meanwhile by
    other tabs (route check, debug) or the CLI survive. Dicts are merged per key, lists and
    values are taken whole from the draft where it changed them."""
    if draft == base:
        return copy.deepcopy(stored)
    if isinstance(base, dict) and isinstance(draft, dict) and isinstance(stored, dict):
        result = {}
        for key in list(stored) + [k for k in draft if k not in stored]:
            if key not in draft:
                if key in base:             # removed by the draft
                    continue
                result[key] = copy.deepcopy(stored[key])
            elif key not in stored:
                if key in base and draft[key] == base[key]:
                    continue                # removed meanwhile, untouched in the draft
                result[key] = copy.deepcopy(draft[key])
            else:
                result[key] = merge_configs(base.get(key), draft[key], stored[key])
        return result
    return copy.deepcopy(draft)


_LIST_KEYS = {
    'links': lambda item: f"{item.get('call')}/{item.get('port_id')}",
    'local': lambda item: str(item.get('call')),
    'routes': lambda item: f"{item.get('dest')}/{item.get('bits')}",
    'arp': lambda item: f"{item.get('ip')}@{item.get('iface')}",
}
