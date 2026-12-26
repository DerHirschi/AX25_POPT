"""
The side frame tab Pacman (gui/plots/guiLiveConnPath.py) as a view of the core's live edges (PRIO 101 a,
doc/protokolle/NETZ_LAGEBILD.md §4): the core learns every live path itself (D4) and keeps the current path of
each channel (D1); the tab only chooses what to draw.

Until R69 the paths were the GUI's own (area gui_pacman, filled from the live path events, sent on to mh.netplan_add);
the core took them over once (§4.5), the area stays as it is for the way back and is no longer written.

What a channel shows (view()):
* the running path of the channel (snapshot channels, field path) in red, from the own call of the connection
  to its last hop - always, also after "delete";
* around it the newest edges of the channel's port (net.live_edges), node by node from the path outwards,
  the edges seen last first, at most MAX_NODES nodes (KOORDINATION 26.12.: 40); without a connection the
  surroundings of the own calls on all ports;
* an edge the core has not proven (onward connect read from a node's text, taken over from old data) dashed;
* "delete" hides the edges seen before it in this tab (the core's list stays; there is no GUI that unlearns).

Per channel the store keeps only the layout seed, the time of "delete" and the last positions (the start of the
next layout). Tk-free, Python >= 3.8.
"""
import random
from collections import namedtuple
from collections.abc import Mapping

MAX_NODES = 40
SEED_MAX = 10000
RED, SURE, UNSURE = 'red', 'sure', 'unsure'

View = namedtuple('View', 'nodes edges last_hop total')    # edges: [(a, b, style)]; total: nodes around, shown or not


def _seed() -> int:
    return random.randint(1, SEED_MAX)


class PacmanStore:
    def __init__(self):
        self._seeds = {}
        self._cleared = {}
        self._layout = {}       # ch_id -> (seed, {node: position})

    def seed(self, ch_id: int) -> int:
        """ the layout seed of a channel, drawn once (the layout must not jump between two drawings) """
        ch_id = int(ch_id)
        if ch_id not in self._seeds:
            self._seeds[ch_id] = _seed()
        return self._seeds[ch_id]

    def new_seed(self, ch_id: int):
        self._seeds[int(ch_id)] = _seed()

    def clear(self, ch_id: int, now: float):
        """ button 'delete': edges seen until now are not drawn any more for this channel; a new layout """
        self._cleared[int(ch_id)] = float(now)
        self.new_seed(ch_id)

    def cleared(self, ch_id: int) -> float:
        return self._cleared.get(int(ch_id), 0.0)

    def start_positions(self, ch_id: int, nodes) -> dict:
        """ the last positions of the nodes still there, if the seed is the same (review P9: a new node moved every
        other one); {} otherwise """
        seed, pos = self._layout.get(int(ch_id), (None, {}))
        if seed != self.seed(ch_id):
            return {}
        return {node: pos[node] for node in nodes if node in pos}

    def keep_positions(self, ch_id: int, pos: dict):
        self._layout[int(ch_id)] = (self.seed(ch_id), dict(pos))


def channel_path(row) -> tuple:
    """ (own call, [hop calls]) of a row of the snapshot channels; ('', []) without connection or path """
    if not isinstance(row, Mapping):
        return '', []
    hops = []
    for hop in row.get('path') or ():
        call = str(hop.get('call') or '') if isinstance(hop, Mapping) else ''
        if call and (not hops or hops[-1] != call):
            hops.append(call)
    return str(row.get('my_call') or ''), hops


def _port(row):
    if not isinstance(row, Mapping):
        return None
    try:
        return int(row.get('port_id'))
    except (TypeError, ValueError):
        return None


def view(edges, row=None, own_calls=(), since: float = 0.0, max_nodes: int = MAX_NODES) -> View:
    """ what a channel draws: edges as net.live_edges gives them ([a, b, port, kind, first, last, n, proven]),
        row the channel's row of the snapshot channels (None: no connection), own_calls the roots without a
        connection, since the time of 'delete' """
    my_call, hops = channel_path(row)
    port = _port(row) if my_call else None
    red = ([my_call] if my_call else []) + [h for h in hops if h != my_call]
    red = red[:max_nodes]
    near = {}                       # node -> {other: (last, sure)}
    for edge in edges or ():
        try:
            a, b, e_port, _kind, _first, last, _n, proven = edge[:8]
            a, b, last = str(a), str(b), float(last)
        except (TypeError, ValueError):
            continue                # not an edge row: skipped
        if not a or not b or a == b or last < since or (port is not None and e_port != port):
            continue
        for x, y in ((a, b), (b, a)):
            old = near.setdefault(x, {}).get(y)
            if old is None or last > old[0]:
                near[x][y] = (last, bool(proven) or bool(old and old[1]))
            elif proven:
                near[x][y] = (old[0], True)
    roots = list(red) or sorted(c for c in own_calls if c in near) or _newest(near)
    chosen, total = _around(roots, near, max_nodes)
    shown = set(chosen)
    steps = {frozenset(p): p for p in zip(red, red[1:]) if p[0] != p[1]}     # in the direction of the path
    out, done = [], set()
    for a in chosen:
        for b, (_last, sure) in near.get(a, {}).items():
            key = frozenset((a, b))
            if b in shown and key not in done:
                done.add(key)
                out.append(steps[key] + (RED,) if key in steps else (a, b, SURE if sure else UNSURE))
    # the running path, also where its edges are hidden ('delete') or not learnt
    out += [pair + (RED,) for key, pair in steps.items() if key not in done]
    return View(chosen, out, red[-1] if red else '', total)


def _newest(near) -> list:
    best = max(((last, a) for a, others in near.items() for last, _s in others.values()), default=None)
    return [best[1]] if best else []


def _around(roots, near, max_nodes) -> tuple:
    """ breadth first from the roots, the newest edge first: (the first max_nodes nodes, the number reachable) """
    chosen, seen, queue = [], set(), []
    for root in roots:
        if root not in seen:
            seen.add(root)
            queue.append(root)
    i = 0
    while i < len(queue):
        node = queue[i]
        i += 1
        for other, _v in sorted(near.get(node, {}).items(), key=lambda kv: (-kv[1][0], kv[0])):
            if other not in seen:
                seen.add(other)
                queue.append(other)
    chosen = queue[:max_nodes]
    return chosen, len(queue)
