"""
PRIO 131 (user via KOORDINATION): a routing table in the form of the live node (~150 NET/ROM nodes, ~10 routes each,
a good 20 links), blown up by a factor (x1, x10, x20, x50 - up to ~7500 nodes and 75 000 routes), in a real
RoutingEngine (no worker): the same tables for the routing window (routing.snapshot), the remote GUI (slim rows)
and net.graph / the route audit (P143).

    eng = make_engine(factor=10)                # SHAPE, seeded: the same table every run
    eng = make_engine(10, shape=load_shape(path))   # calibrated: distributions and field lengths of real data
    publish(eng)                                # the published snapshot of the routing window's parts

SHAPE holds what can be calibrated from the anonymised live forms (from 09:00): counts, the distribution of routes
per node, alias lengths, ports, shares of hidden / IP / dead routes, quality ranges. load_shape(path) reads a JSON
file with the same keys (missing keys: SHAPE). Calls MD<n>xxx only (MD<digit><letters><number>), aliases from
letters and digits. Python >= 3.8, standard library only.
"""
import json
import random
import time

from core.routing.engine import RoutingEngine
from core.routing.routing_db import Peer

SHAPE = {
    'nodes': 150,                   # destinations at x1
    'links': 22,                    # links at x1 ("a good 20")
    'links_scale': 'linear',        # 'linear': links x factor; 'sqrt': links x sqrt(factor)
    'routes_per_node': {1: 4, 2: 5, 4: 8, 6: 10, 8: 14, 10: 18, 12: 16, 14: 12, 16: 8, 20: 5},   # count: weight
    'alias_len': {0: 8, 3: 6, 4: 14, 5: 22, 6: 50},     # length: weight (0 = no alias)
    'link_ports': {0: 40, 1: 30, 2: 20, -1: 10},        # port: weight (-1 = internal)
    'link_types': {2: 70, 3: 20, 4: 10},                # NET/ROM type codes (routing_db constants)
    'hidden_share': 0.05,           # share of hidden destinations ('#' aliases)
    'ip_share': 0.10,               # share of destinations with an IP address (from 10.0.0.0/8)
    'dead_route_share': 0.15,       # share of routes with quality 0
    'route_quality': (20, 6000),    # 10 ms units, uniform in between
    'link_quality': (5, 400),
}
ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def load_shape(path: str) -> dict:
    """ SHAPE with the keys of a JSON file (calibration); dict keys of distributions become ints """
    with open(path, encoding='utf-8') as f:
        got = json.load(f)
    shape = dict(SHAPE)
    for key, value in got.items():
        if key not in SHAPE:
            raise KeyError(f'routing_shape: unknown key {key!r}')
        if isinstance(SHAPE[key], dict):
            value = {int(k): float(v) for k, v in value.items()}
        elif isinstance(SHAPE[key], tuple):
            value = tuple(value)
        shape[key] = value
    return shape


def _pick(rnd, weights: dict):
    keys = list(weights)
    return rnd.choices(keys, weights=[weights[k] for k in keys])[0]


def _call(i: int, kind: str) -> str:
    """ MD<n><3 of A-Z0-9>: an AX.25 call of 6 characters, unique per i and kind (links and nodes apart) """
    digits = ALPHABET + '0123456789'
    k = i // 9 + (0 if kind == 'N' else 30000)
    if k >= 36 ** 3:
        raise ValueError(f'routing_shape: {i} {kind} calls are more than MD<n>xxx holds')
    return f'MD{i % 9 + 1}{digits[k // 1296]}{digits[k // 36 % 36]}{digits[k % 36]}'


def _alias(rnd, n: int) -> str:
    return ''.join(rnd.choice(ALPHABET + '0123456789') for _ in range(n))


def sizes(factor: float, shape: dict = None) -> tuple:
    """ (nodes, links) of a factor """
    shape = shape or SHAPE
    scale = factor if shape['links_scale'] == 'linear' else factor ** 0.5
    return int(round(shape['nodes'] * factor)), max(1, int(round(shape['links'] * scale)))


def make_engine(factor: float = 1, shape: dict = None, seed: int = 131) -> RoutingEngine:
    """ a RoutingEngine (popt_handler None, no worker) holding the blown-up table; its db.max_nodes fits it """
    shape = shape or SHAPE
    rnd = random.Random(seed)
    n_nodes, n_links = sizes(factor, shape)
    eng = RoutingEngine(popt_handler=None)
    eng.db.max_nodes = max(eng.db.max_nodes, n_nodes + n_links + 10)
    links = []
    for i in range(n_links):
        links.append(Peer({'call': _call(i, 'L'), 'alias': _alias(rnd, max(1, _pick(rnd, shape['alias_len']))),
                           'port_id': _pick(rnd, shape['link_ports']), 'typ': _pick(rnd, shape['link_types'])}))
    eng.db.set_peers(links)
    lq = shape['link_quality']
    for p in links:
        p.link_state, p.quality = 'up', rnd.randint(*lq)
    rq = shape['route_quality']
    for n in range(n_nodes):
        call = _call(n, 'N')
        count = min(n_links, max(1, _pick(rnd, shape['routes_per_node'])))
        for p in rnd.sample(links, count):
            quality = 0 if rnd.random() < shape['dead_route_share'] else rnd.randint(*rq)
            node = eng.db.add_route(p, call, max(1, quality))
            if quality == 0 and node is not None:
                p.routes[call].quality = 0
        node = eng.db.find_node(call)
        if node is None:
            continue
        hidden = rnd.random() < shape['hidden_share']
        alias = _alias(rnd, _pick(rnd, shape['alias_len']))
        eng.db.update_alias(node, ('#' + alias[:5]) if hidden else alias)
        if rnd.random() < shape['ip_share']:
            node.ip = f'10.{n // 65536 % 256}.{n // 256 % 256}.{n % 256}'
    return eng


def publish(eng: RoutingEngine, parts=None) -> float:
    """ the worker's publish of these parts (default: the network tab's); its time in s """
    if parts is None:
        from gui.routing.tab_network import NetworkTab
        parts = sorted({'status'} | set(NetworkTab.parts))
    eng.want_snapshot(*parts)
    t0 = time.perf_counter()
    eng._publish_snapshot(time.monotonic())     # as the worker after its round (PRIO 131: it takes the lock)
    return time.perf_counter() - t0


def counts(eng: RoutingEngine) -> tuple:
    """ (links, nodes, routes) in the table """
    return len(eng.db.peers), len(eng.db.nodes), sum(len(p.routes) for p in eng.db.peers)
