"""
Routing bridge: decides which destinations learned over one protocol class
are announced to peers of another protocol class.

All protocols share one routing database (like TheNetNode), so routing
between them works by redistributing routes; this class is the single place
where that redistribution is allowed or blocked.

Protocol classes:
    local   – own PoPT stations and L / L+ links
    netrom  – N-, N, N+ peers
    inp     – I peers
    flexnet – F peers
"""
from __future__ import annotations
from core.routing.constants import INP, TNN, THENET, NETROM, FLEXNET, LOCAL, LOCAL_M

CLASSES = ('local', 'netrom', 'inp', 'flexnet')


def peer_class(typ: int) -> str:
    if typ in (LOCAL, LOCAL_M):
        return 'local'
    if typ == INP:
        return 'inp'
    if typ == FLEXNET:
        return 'flexnet'
    return 'netrom'


def getNew_bridge_cfg() -> dict:
    """export[src][dst] = True: routes learned via `src` may be announced to `dst` peers."""
    return {src: {dst: True for dst in CLASSES if dst != 'local'} for src in CLASSES}


def normalize_bridge_cfg(cfg) -> dict:
    result = getNew_bridge_cfg()
    if isinstance(cfg, dict):
        for src, targets in cfg.items():
            if src in result and isinstance(targets, dict):
                for dst, value in targets.items():
                    if dst in result[src]:
                        result[src][dst] = bool(value)
    return result


class RoutingBridge:
    def __init__(self, cfg: dict | None = None):
        self.cfg = normalize_bridge_cfg(cfg or {})
        self.stats = {}     # (src, dst) -> number of announced entries

    def allow(self, via_typ: int, to_typ: int) -> bool:
        src, dst = peer_class(via_typ), peer_class(to_typ)
        if src == dst:
            return True
        return bool(self.cfg.get(src, {}).get(dst, True))

    def count(self, via_typ: int, to_typ: int):
        key = (peer_class(via_typ), peer_class(to_typ))
        self.stats[key] = self.stats.get(key, 0) + 1

    def snapshot(self) -> dict:
        return dict(cfg=self.cfg, stats={f'{a}->{b}': n for (a, b), n in self.stats.items()})
