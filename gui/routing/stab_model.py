"""
PRIO 96 stage E 9.2 (doc/protokolle/ROUTING_STABILITAET.md): what the routing window shows of the snapshot part
'stability' (core/routing/stability.Stability.snapshot, the running clock hour):

    {'mode', 'nbr': {'CALL|port_id': {tnn64, p3, p4, p5, out_refused, flood, hold_unreach, hold_s, demoted}},
     'held': n, 'demoted': n}                    {} when the mode is off

Tk-free, read only: a frozen snapshot (Mapping, not a dict) is read the same way. The settings mode / trusted are
part of the routing config (routing.stability); changing them is for an admin, local or remote (9.4, R80).
"""
from collections.abc import Mapping

from core.routing.config import STABILITY_LIMITS, normalize_stability_cfg

MODES = ('off', 'observe', 'active')
VALUES = tuple(STABILITY_LIMITS)    # R78 audit A8: the number keys, on the page 'route audit' (a local admin only)
# B15 fit (6 themes): quarantine_hits not on 'route audit' - an 11th number was a sixth row there (17-33 px
# too high in awdark/awlight at 1280x720); it goes with the quarantine switch (dialog 'neighbour check', PRP-135)
BOX_VALUES = ('quarantine_hits',)
AUDIT_VALUES = tuple(key for key in VALUES if key not in BOX_VALUES)
SUSPECT = ('tnn64', 'p3', 'p4', 'p5')
TIP_KEYS = SUSPECT + ('out_refused', 'flood', 'hold_unreach', 'hold_s')
DOWN = '↓'


def _map(value) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def mode_of(stab) -> str:
    mode = _map(stab).get('mode')
    return mode if mode in MODES else 'off'


def neighbours(stab) -> Mapping:
    return _map(_map(stab).get('nbr'))


def row_of(stab, call: str, port_id) -> Mapping:
    return _map(neighbours(stab).get(f'{call}|{port_id}'))


def suspect_sum(row) -> int:
    row = _map(row)
    return sum(_int(row.get(k)) for k in SUSPECT)


def cell(stab, call: str, port_id) -> str:
    """ the column 'Stab': empty when all counts are 0, else the suspect sum, '↓' while demoted """
    row = row_of(stab, call, port_id)
    if not row:
        return ''
    total = suspect_sum(row)
    down = bool(row.get('demoted'))
    if not total and not down:
        return ''
    return f'{total}{DOWN}' if down else str(total)


def tip_lines(stab, call: str, port_id, tr) -> list:
    """ the tooltip of a 'Stab' cell: the single counters of the hour; [] without a row """
    row = row_of(stab, call, port_id)
    if not row:
        return []
    lines = [f"{tr('rt_stab_tip_' + key)}: {_int(row.get(key))}" for key in TIP_KEYS]
    if row.get('demoted'):
        lines.append(tr('rt_stab_tip_demoted'))
    return lines


def refused(stab) -> int:
    return sum(_int(_map(row).get('out_refused')) for row in neighbours(stab).values())


def status_line(stab, tr) -> str:
    """ 'Stability: observe · demoted 1 · held 3 · refused this hour 7' """
    mode = mode_of(stab)
    return tr('rt_stab_line').format(mode=tr('rt_stab_mode_' + mode), demoted=_int(_map(stab).get('demoted')),
                                     held=_int(_map(stab).get('held')), refused=refused(stab))


def suspects(stab) -> frozenset:
    """ the neighbour calls with a suspect count or a demotion (graph filter 'suspect only') """
    out = set()
    for key, row in neighbours(stab).items():
        if suspect_sum(row) or _map(row).get('demoted'):
            out.add(str(key).rpartition('|')[0])
    return frozenset(out)


def can_edit(client) -> bool:
    """ mode / trusted / values: an admin, local or remote (9.4, R80, SECURITY>PRP-102); operator and viewer read """
    return getattr(client, 'role', '') == 'admin'


# 9.4 (R80): the direction in which a value protects less - asked before saving, local and remote alike; the core
# asks the step-up of a remote admin by its own rule (net_admin.routing_widened), this is only the dialog.
# Why (spec): min_hop_tt lower - fewer INP3 times count as suspect (3.3); hyst_pct / hyst_min lower - a smaller lead
# wins (6.1); echo_hold_s / report_min_s lower - shorter hold-down and smoothing (6.2/6.3); demote_factor lower - a
# demoted neighbour's ways count less worse, 1 is off (7.1); release_quiet lower - released sooner (7.2);
# new_dest_max / jump_factor / demote_hits higher - more new destinations, bigger jumps, more suspects before a demotion
LOWER_WEAKER = ('min_hop_tt', 'hyst_pct', 'hyst_min', 'echo_hold_s', 'report_min_s', 'demote_factor', 'release_quiet')
HIGHER_WEAKER = ('new_dest_max', 'jump_factor', 'demote_hits', 'quarantine_hits')     # quarantine_hits: B15


def weaker(old, new) -> list:
    """ the keys of routing.stability that new protects less than old: the mode lower, a trusted call added, a
    value in its weaker direction; both normalized first (a key left out is its default) """
    a, b = normalize_stability_cfg(_map(old)), normalize_stability_cfg(_map(new))
    out = []
    if MODES.index(b['mode']) < MODES.index(a['mode']):
        out.append('mode')
    if set(b['trusted']) - set(a['trusted']):
        out.append('trusted')
    # audit B15 (7.5): the quarantine switched off, a call taken out of it by hand
    if a['quarantine'] and not b['quarantine']:
        out.append('quarantine')
    if set(a['quarantine_calls']) - set(b['quarantine_calls']):
        out.append('quarantine_calls')
    if a['sysop_pn'] and not b['sysop_pn']:
        out.append('sysop_pn')
    for key in VALUES:
        if (key in LOWER_WEAKER and b[key] < a[key]) or (key in HIGHER_WEAKER and b[key] > a[key]):
            out.append(key)
    return out


def trusted_text(cfg) -> str:
    """ the trusted list of routing.stability as 'MD1AAA, MD2BBB' """
    return ', '.join(str(c) for c in (_map(_map(cfg).get('stability')).get('trusted') or ()))


def trusted_list(text: str) -> list:
    """ calls from the field: comma or blank separated, upper case, each once, in their order """
    out = []
    for part in str(text or '').replace(',', ' ').split():
        call = part.strip().upper()
        if call and call not in out:
            out.append(call)
    return out


def doc_key(key: str) -> str:
    """ param_doc key of a number setting (label, tooltip) """
    return f'stability.{key}'


def limits(key: str) -> tuple:
    """ (low, high) of a number setting """
    return tuple(STABILITY_LIMITS[key][1:])


def value_texts(cfg) -> dict:
    """ widget texts of the number settings of routing.stability (stored values, normalized) """
    stab = normalize_stability_cfg(dict(_map(_map(cfg).get('stability'))))
    return {key: str(stab[key]) for key in VALUES}


def collect_values(values: dict) -> tuple:
    """ form texts -> ({key: number} of the good ones, keys with a bad value). A bad value (no whole number or
        outside the limits) is not clamped, as on the route audit thresholds: the admin sees it, nothing is saved.
        A key without a field (BOX_VALUES on 'route audit') is left out: its stored value stays """
    good, bad = {}, []
    for key in VALUES:
        if key not in (values or {}):
            continue
        low, high = limits(key)
        try:
            number = int(str((values or {}).get(key, '')).strip())
        except ValueError:
            bad.append(key)
            continue
        if low <= number <= high:
            good[key] = number
        else:
            bad.append(key)
    return good, bad
