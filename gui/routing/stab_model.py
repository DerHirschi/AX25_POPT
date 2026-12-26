"""
PRIO 96 stage E 9.2 (doc/protokolle/ROUTING_STABILITAET.md): what the routing window shows of the snapshot part
'stability' (core/routing/stability.Stability.snapshot, the running clock hour):

    {'mode', 'nbr': {'CALL|port_id': {tnn64, p3, p4, p5, out_refused, flood, hold_unreach, hold_s, demoted}},
     'held': n, 'demoted': n}                    {} when the mode is off

Tk-free, read only: a frozen snapshot (Mapping, not a dict) is read the same way. The settings mode / trusted are
part of the routing config (routing.stability); changing them is for a local admin only (9.4).
"""
from collections.abc import Mapping

MODES = ('off', 'observe', 'active')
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
    """ mode / trusted: a local admin only (9.4); everybody else sees them read only """
    return getattr(client, 'origin', '') == 'local' and getattr(client, 'role', '') == 'admin'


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
