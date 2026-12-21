"""PRIO 49: view model of the detail schemas (sketch DEV-GUI/berichte/SKIZZE_PRIO49_DETAILSCHEMATA.md) - Tk-free.

A detail schema is a small picture behind one box of the overall system (D1 routing circuits, D3 converse host
network, D2 multicast server). The models in gui/schema/detail_*.py turn their data into a DetailView; the window
(gui/schema/detail_win.py) only draws it. Positions are in the unit square (0..1), so the window can zoom and move.
"""
from typing import Dict, List, Tuple

# states as in the overall system (gui/schema/model.py), marks readable without colour
OK, ACTIVE, WARN, ERROR, OFF = 'ok', 'active', 'warn', 'error', 'off'


class DetailNode:
    __slots__ = ('id', 'lines', 'state', 'x', 'y', 'kind')

    def __init__(self, node_id: str, lines: List[str], state: str = OK, x: float = 0.5, y: float = 0.5,
                 kind: str = 'box'):
        self.id, self.lines, self.state, self.x, self.y, self.kind = node_id, list(lines), state, x, y, kind

    def __repr__(self):
        return f'DetailNode({self.id}, {self.state}, {self.x:.2f}/{self.y:.2f})'


class DetailEdge:
    __slots__ = ('a', 'b', 'label', 'state', 'width', 'dash', 'arrow')

    def __init__(self, a: str, b: str, label: str = '', state: str = OK, width: int = 1, dash: bool = False,
                 arrow: str = ''):
        self.a, self.b, self.label, self.state = a, b, label, state
        self.width, self.dash, self.arrow = width, dash, arrow      # arrow: '' | 'a' (towards a) | 'b'


class DetailView:
    def __init__(self, title: str = ''):
        self.title = title
        self.nodes: Dict[str, DetailNode] = {}
        self.edges: List[DetailEdge] = []
        self.details: Dict[str, str] = {}       # node id -> text of the detail panel
        self.summary = ''                       # one line above the picture
        self.empty = ''                         # text instead of a picture (no data / nothing running)
        self.goto: Dict[str, Tuple] = {}        # node id -> where a double-click leads (window, args)

    def add(self, node: DetailNode, detail: str = '') -> DetailNode:
        self.nodes[node.id] = node
        if detail:
            self.details[node.id] = detail
        return node

    def signature(self) -> tuple:
        """Changes only when the picture changes (the window redraws only then)."""
        return (self.summary, self.empty,
                tuple(sorted((n.id, tuple(n.lines), n.state, round(n.x, 4), round(n.y, 4))
                             for n in self.nodes.values())),
                tuple(sorted((e.a, e.b, e.label, e.state, e.width, e.dash, e.arrow) for e in self.edges)))


def spread(count: int, top: float = 0.08, bottom: float = 0.92) -> List[float]:
    """count y positions evenly between top and bottom (one: the middle)."""
    if count <= 0:
        return []
    if count == 1:
        return [(top + bottom) / 2]
    step = (bottom - top) / (count - 1)
    return [top + i * step for i in range(count)]
