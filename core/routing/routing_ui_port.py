"""
S2 facade of the routing (core/ui_port/REGISTRIEREN.md, GUI-294 Q10): what the status view of the side frame shows
(RoutingStatusView: engine, circuits, bridge, IP, traffic, links), read only.

The handler runs in the core thread: it only reads the snapshot the routing worker already published (no lock, no
building) and asks for the parts of the next one; the first call after a pause therefore answers None until the
worker published them (at most 1 s, like the local GUI).
"""
from core.ui_port.queries import query

PARTS = ('status', 'peers', 'circuits', 'ip', 'traffic')
_DEPTH = 12


def _plain(value, depth=0):
    """ the published snapshot as plain data: sets/tuples -> lists, other objects -> str """
    if depth > _DEPTH:
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {(k if isinstance(k, (str, int)) and not isinstance(k, bool) else str(k)): _plain(v, depth + 1)
                for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return [_plain(v, depth + 1) for v in sorted(value, key=str)]
    if isinstance(value, (list, tuple)):
        return [_plain(v, depth + 1) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return str(value)


@query('routing.status', role='operator', local_only=True)
def _routing_status(core):
    """ routing status for the side frame: {status, peers, circuits, ip, traffic, parts} of the last published
    snapshot, None without a routing engine or before the worker published these parts """
    engine = core.get_routing_engine()
    if engine is None:
        return None
    engine.want_snapshot(*PARTS)
    snap = engine.latest_snapshot()
    if not snap or not {'status', 'peers'} <= set(snap.get('parts', ())):
        return None
    return _plain({key: snap[key] for key in PARTS + ('parts',) if key in snap})


def _count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@query('routing.health', role='operator', local_only=True)
def _routing_health(core):
    """ state of the router icon (GUI-177): {enabled, level off|ok|warn, links_up, links_total, problem}.
    Reads only the published status part; before it is published (or from an older engine without the fields)
    ok without counts, never a guessed warning """
    engine = core.get_routing_engine()
    out = {'enabled': False, 'level': 'off', 'links_up': None, 'links_total': None, 'problem': None}
    if engine is None or not getattr(engine, 'enabled', False):
        return out
    out.update(enabled=True, level='ok')
    engine.want_snapshot('status')
    snap = engine.latest_snapshot()
    status = snap.get('status') if isinstance(snap, dict) else None
    if not isinstance(status, dict):
        return out
    out['links_up'], out['links_total'] = _count(status.get('links_up')), _count(status.get('links_total'))
    if status.get('problem'):
        out.update(problem=str(status['problem']), level='warn')
    return out
