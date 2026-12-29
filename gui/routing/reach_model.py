"""
PRP-135 (R82): the dialog 'neighbour check' - routing.reach (P181, doc/protokolle/ROUTING_GEGENRICHTUNG.md) and the
quarantine / sysop PN keys of routing.stability (B15, 7.5 / 7.6), which had no field. Tk-free.

    reach   {mode, auto_mode, lost_min, probe, exempt: [calls], ports: {port_id: False}}

The values go into the routing config of the page and are saved with it (local apply, remote routing.config_apply
with the rights of net_admin). An admin writes them, local or remote; operator and viewer read (as stab_model).
"""
from collections.abc import Mapping

from core.routing.config import REACH_AUTO_MODES, REACH_EXEMPT_MAX, REACH_LIMITS, REACH_MODES, STABILITY_LIMITS, \
    normalize_reach_cfg, normalize_stability_cfg
from gui.routing.stab_model import trusted_list

MODES = REACH_MODES
AUTO_MODES = REACH_AUTO_MODES
# the same order as net_admin.REACH_MODE_RANK: lower protects less
RANK = {'off': 0, 'observe': 1, 'soft': 2, 'strict': 3}
STAB_SWITCHES = ('quarantine', 'sysop_pn')
STAB_VALUES = ('quarantine_hits',)
CALL_MAX = 9                # as normalize_reach_cfg: a longer entry is dropped there, here it is a bad value


def _map(value) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def mode_key(mode: str) -> str:
    """ string key of a mode text: off / observe as the stability modes, soft / strict of their own """
    return f'rt_stab_mode_{mode}' if mode in ('off', 'observe') else f'rt_reach_mode_{mode}'


def reach_of(cfg) -> dict:
    """ the stored routing.reach, normalized (a broken value: the factory value) """
    return normalize_reach_cfg(dict(_map(_map(cfg).get('reach'))))


def stab_of(cfg) -> dict:
    """ the dialog's keys of routing.stability, normalized """
    stab = normalize_stability_cfg(dict(_map(_map(cfg).get('stability'))))
    return {key: stab[key] for key in STAB_SWITCHES + STAB_VALUES + ('quarantine_calls',)}


def calls_text(calls) -> str:
    return ', '.join(str(c) for c in (calls or ()))


def _calls(text: str, key: str, bad: list) -> list:
    calls = trusted_list(text)
    if any(len(c) > CALL_MAX for c in calls) or len(calls) > REACH_EXEMPT_MAX:
        bad.append(key)
    return calls


def _number(text, low: int, high: int):
    try:
        number = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def collect(stored_cfg, form: dict) -> tuple:
    """ the form -> (reach, stability part, bad keys). form: mode, auto_mode, lost_min (text), probe, exempt (text),
    ports {port_id: bool checked}, quarantine, sysop_pn, quarantine_hits (text), quarantine_calls (text).
    A bad value is not clamped (as on the other pages): the key is named, nothing is taken.
    Ports of the stored config that are not in the form (a port gone meanwhile) keep their entry. """
    bad = []
    reach = reach_of(stored_cfg)
    for key, allowed in (('mode', MODES), ('auto_mode', AUTO_MODES)):
        if form.get(key) in allowed:
            reach[key] = form[key]
        else:
            bad.append(f'reach.{key}')
    for key, (_default, low, high) in REACH_LIMITS.items():
        number = _number(form.get(key), low, high)
        if number is None:
            bad.append(f'reach.{key}')
        else:
            reach[key] = number
    reach['probe'] = bool(form.get('probe'))
    reach['exempt'] = _calls(form.get('exempt', ''), 'reach.exempt', bad)
    ports = {pid: False for pid, on in (reach.get('ports') or {}).items() if on is False}
    for port_id, checked in (form.get('ports') or {}).items():
        if checked:
            ports.pop(port_id, None)
        else:
            ports[port_id] = False
    reach['ports'] = ports
    stab = {key: bool(form.get(key)) for key in STAB_SWITCHES}
    for key in STAB_VALUES:
        _default, low, high = STABILITY_LIMITS[key]
        number = _number(form.get(key), low, high)
        if number is None:
            bad.append(f'stability.{key}')
        else:
            stab[key] = number
    stab['quarantine_calls'] = _calls(form.get('quarantine_calls', ''), 'stability.quarantine_calls', bad)
    return reach, stab, bad


def weaker(old_cfg, new_cfg) -> list:
    """ reach keys whose new value protects less (the page asks before saving, local and remote alike) - the same
    directions as net_admin._reach_wider: mode / auto_mode lower, lost_min up, a port off, an exempt call added,
    probe on. The stability keys of the dialog are in stab_model.weaker. """
    a, b = reach_of(old_cfg), reach_of(new_cfg)
    out = [f'reach.{key}' for key in ('mode', 'auto_mode') if RANK.get(b[key], -1) < RANK.get(a[key], -1)]
    if b['lost_min'] > a['lost_min']:
        out.append('reach.lost_min')
    out += [f'reach.ports.{pid}' for pid in sorted(set(b['ports']) - set(a['ports']), key=str)]
    if set(b['exempt']) - set(a['exempt']):
        out.append('reach.exempt')
    if b['probe'] and not a['probe']:
        out.append('reach.probe')
    return out
