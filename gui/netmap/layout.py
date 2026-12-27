"""
PRIO 101 (SKIZZE_PRIO101.md 1.2): where the schema draws a station - Tk-free.

    ring_layout(view, width, height) -> {call: (x, y)}

The own station(s) in the middle, ring n = n hops away (View.rings), stations not reached from the own one on the
outer ring. Ring 1 is spread evenly; a station further out sits in the sector of its parent (the neighbour one ring
nearer, the first by call), so a branch stays together and lines cross less. Deterministic (sorted).
"""
import math

MARGIN = 28.0           # px kept free at the edge for labels
WIDEN = 1.8             # the rings of a wide picture: at most this much wider than high (ellipse)


def _parents(view) -> dict:
    adj = {}
    for e in view.edges:
        adj.setdefault(e.a, set()).add(e.b)
        adj.setdefault(e.b, set()).add(e.a)
    out = {}
    for call, ring in view.rings.items():
        if ring:
            near = sorted(n for n in adj.get(call, ()) if view.rings.get(n) == ring - 1)
            if near:
                out[call] = near[0]
    return out


def ring_layout(view, width: float, height: float) -> dict:
    cx, cy = width / 2.0, height / 2.0
    calls = list(view.stations)
    if not calls:
        return {}
    rings = {c: view.rings.get(c) for c in calls}
    reached = [r for r in rings.values() if r is not None]
    outer = (max(reached) if reached else 0) + (1 if any(r is None for r in rings.values()) else 0)
    step = (min(width, height) / 2.0 - MARGIN) / max(1, outer)
    # R71 user find (route audit, FWD schema small in the middle, labels on each other): the rings use the width of
    # a wide picture too - an ellipse, at most WIDEN times wider than high (the labels stand side by side)
    step_x = max(step, min(step * WIDEN, (width / 2.0 - MARGIN) / max(1, outer)))
    pos = {}
    centre = sorted(c for c, r in rings.items() if r == 0) or ([view.center] if view.center in rings else [])
    for i, call in enumerate(centre):
        if len(centre) == 1:
            pos[call] = (cx, cy)
        else:                       # several own calls: a small circle in the middle
            a = 2 * math.pi * i / len(centre)
            pos[call] = (cx + step_x * 0.3 * math.cos(a), cy + step * 0.3 * math.sin(a))
    parents = _parents(view)
    sector = {}                     # call -> (start, width) in radians
    for call in centre:
        sector[call] = (-math.pi / 2, 2 * math.pi)
    for ring in range(1, outer + 1):
        members = sorted(c for c, r in rings.items() if r == ring or (r is None and ring == outer)
                         and c not in pos)
        groups = {}
        for call in members:
            groups.setdefault(parents.get(call, ''), []).append(call)
        free = groups.pop('', [])
        # the children of one parent share the parent's sector; stations without a parent share what is left
        for parent in sorted(groups, key=lambda p: sector.get(p, (0, 0))[0]):
            start, span = sector.get(parent, (-math.pi / 2, 2 * math.pi))
            kids = groups[parent]
            for i, call in enumerate(kids):
                sector[call] = (start + span * i / len(kids), span / len(kids))
        if free:
            used = sorted(sector[c] for c in members if c in sector)
            start = -math.pi / 2
            for i, call in enumerate(free):
                sector[call] = (start + 2 * math.pi * i / len(free), 2 * math.pi / len(free)) if not used \
                    else (start + 2 * math.pi * (i + 0.5) / len(free), 0.0)
        for call in members:
            start, span = sector.get(call, (0.0, 0.0))
            a = start + span / 2.0
            pos[call] = (cx + step_x * ring * math.cos(a), cy + step * ring * math.sin(a))
    for call in calls:              # anything left (no ring at all, e.g. a lone centre): the outer ring
        pos.setdefault(call, (cx, cy - step * outer))
    return pos
