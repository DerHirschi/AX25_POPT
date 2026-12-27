"""
    PoPT - route audit: findings of the live capture (PRIO 73, the anonymised findings report of the coordination,
    planung/ROUTEN_AUDIT/SKIZZE_NETZ_STABILISIERUNG.md §1/§8). Tk-free, pure functions, display only:
    nothing here acts on the network (the release levels of the network stabilisation, N107, are open).
    Thresholds agreed with DEV-Plan-Protokoll (PLAN-PROTOKOLL>STATISTIK-5), data with DEV-NetRom (NETROM>STATISTIK-12).

    dead   a neighbour we call again and again without an answer: link attempts (up to N2) without an up (B1)
    flap   a neighbour whose link goes down and up again: flaps per hour (E8, M5 level 1, B1)
    echo   a neighbour that reports our own routes back (no split horizon, B7). TNN neighbours do that by the
           hundreds, so the count is shown as information only; marked only on a hit of the echo hold-down
           P11 or on ping-pong (best route of a target alternating between two neighbours >= 3 times an hour)
    hops   INP3 hop count 10/11 means 'unknown' (convention DEFAULT_LT, B5) unless PoPT assumed it itself
           (NODES / LEARN routes); hops > l3_max_lt or a transport time >= HORIZON means 'unreachable' (B6)

    The neighbour table comes from the route provider (table NEIGHBOUR_TABLE, rows in NEIGHBOUR_COLUMNS order).
"""
from typing import Sequence

NEIGHBOUR_TABLE = 'suspect_neighbours'
# nbr, port, link attempts / attempts without an up, link ups / downs, flaps (down followed by up), routes the
# neighbour reports back although our best route runs over it (echo), targets with ping-pong between it and
# one other neighbour (counted per hour, summed over the range: target-hours), hits of the echo hold-down P11
# (None until S2), last event (epoch s),
# most flaps within one hour (optional)
# PRIO 96 9.3: the counters of the routing stability (record['stability'], summed; None = no hour with a record)
STAB_COLUMNS = ('tnn64', 'p3', 'p4', 'p5', 'out_refused', 'flood', 'hold_unreach', 'hold_s', 'demoted_h')
NEIGHBOUR_COLUMNS = ('nbr', 'port', 'tries', 'tries_failed', 'ups', 'downs', 'flaps', 'echo', 'pingpong', 'p11',
                     'last', 'peak_h') + STAB_COLUMNS

FINDINGS = ('dead', 'dead_maybe', 'flap', 'echo')
DEAD_MIN_TRIES = 10         # failed link attempts in the range, and not one up
FLAP_PER_HOUR = 5           # flaps within one hour (M5 level 1, sketch §8 LB1)
HOPS_UNKNOWN = (10, 11)     # DEFAULT_LT, and DEFAULT_LT + 1 as passed on
MAX_LT = 30                 # l3_max_lt default; netrom_l3 drops 'hop > max_lt'
COUNTED_KINDS = ('bbs',)    # route kinds whose hops are a plain count (BBS boxes of the R: lines), no NET/ROM field
HORIZON = 60000             # INP3 transport time 'unreachable' (10 ms units)


def _num(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def as_dict(row: Sequence) -> dict:
    """ neighbour row (NEIGHBOUR_COLUMNS order; shorter rows are padded with None) -> {column: value} """
    if isinstance(row, dict):
        return dict(row)
    row = list(row or [])
    row += [None] * (len(NEIGHBOUR_COLUMNS) - len(row))
    return dict(zip(NEIGHBOUR_COLUMNS, row))


def neighbour_findings(row, hours: float = 1.0) -> tuple:
    """ findings of one neighbour row (dict or sequence) in FINDINGS order. hours: length of the range; below
    one hour 'dead' is only 'dead_maybe' (PoPT's own backoff makes at most 12 attempts an hour); the flap rate
    uses it when the provider gives no 'peak_h'. """
    row = as_dict(row)
    hours = float(hours or 0.0)
    out = []
    if _num(row.get('tries_failed')) >= DEAD_MIN_TRIES and not _num(row.get('ups')):
        out.append('dead' if hours >= 1.0 else 'dead_maybe')
    peak = row.get('peak_h')
    if peak is not None:
        flapping = _num(peak) >= FLAP_PER_HOUR
    else:
        flapping = _num(row.get('flaps')) / max(1.0, hours) >= FLAP_PER_HOUR
    if flapping:
        out.append('flap')
    if _num(row.get('p11')) > 0 or _num(row.get('pingpong')) > 0:
        out.append('echo')
    return tuple(out)


def hops_state(hops, tt=None, max_lt: int = MAX_LT, assumed: bool = False, counted: bool = False) -> str:
    """ '' (a real hop count or none known), 'unknown' (10/11 as reported), 'assumed' (PoPT's own default for
    NODES / LEARN routes) or 'unreachable' (hops > max_lt or tt >= HORIZON). counted: a plain count
    (COUNTED_KINDS) - always '' """
    if counted:
        return ''
    if tt is not None and _num(tt) >= HORIZON:
        return 'unreachable'
    if hops is None:
        return ''
    hops = _num(hops)
    if hops > max_lt:
        return 'unreachable'
    if assumed:
        return 'assumed'
    if hops in HOPS_UNKNOWN:
        return 'unknown'
    return ''


def hops_text(hops, tt=None, max_lt: int = MAX_LT, assumed: bool = False, counted: bool = False) -> str:
    """ table cell: '–' not known, '10?' reported 'unknown', '(10)' assumed by PoPT, '∞' unreachable; counted:
    the plain number """
    state = hops_state(hops, tt, max_lt, assumed, counted)
    if state == 'unreachable':
        return '∞'
    if hops is None:
        return '–'
    if state == 'unknown':
        return f'{_num(hops)}?'
    if state == 'assumed':
        return f'({_num(hops)})'
    return str(_num(hops))


def summary(neighbour_rows, hops_states=(), hours: float = 1.0) -> dict:
    """ tile counts: {'dead': n, 'flap': n, 'echo': n, 'hops_unknown': n} over the neighbour rows
    ('dead_maybe' counts as dead) and the hops_state() values of the route table """
    out = {'dead': 0, 'flap': 0, 'echo': 0}
    for row in neighbour_rows or []:
        for key in neighbour_findings(row, hours):
            out['dead' if key == 'dead_maybe' else key] += 1
    out['hops_unknown'] = sum(1 for state in hops_states or () if state == 'unknown')
    return out


def hours_of(start: float, end: float) -> float:
    """ length of the range in hours (not rounded up: below 1 h 'dead' becomes 'dead_maybe') """
    return max(0.0, (float(end) - float(start)) / 3600.0)
