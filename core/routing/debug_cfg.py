"""Config area routing['debug'] of the routing debug log: defaults and normalizing. Without the log itself (that
adds logging handlers at import), so core.routing.config and the routing window load only this (S2 IMPORT_PURE,
R58)."""
from core.routing.debug_const import CATEGORIES, DEBUG_LIMITS, DEBUG_SWITCHES


def getNew_debug_cfg() -> dict:
    cfg = {key: value[0] for key, value in DEBUG_LIMITS.items()}
    cfg.update(DEBUG_SWITCHES)
    cfg.update(categories=[], frame_calls=[])
    return cfg


def normalize_debug_cfg(debug) -> dict:
    debug = debug if isinstance(debug, dict) else {}
    result = getNew_debug_cfg()
    for key, (default, low, high) in DEBUG_LIMITS.items():
        try:
            value = int(debug.get(key, default))
        except (TypeError, ValueError):
            value = default
        result[key] = max(low, min(high, value))
    for key, default in DEBUG_SWITCHES.items():
        result[key] = bool(debug.get(key, default))
    result['categories'] = [c for c in CATEGORIES if c in set(debug.get('categories', []) or [])]
    calls = set()
    for call in list(debug.get('frame_calls', []) or []):
        call = str(call or '').strip().upper()
        if call:
            calls.add(call)
    result['frame_calls'] = sorted(calls)
    return result
