"""
Converse settings (DEV-Converse, released KOORDINATION>CONFIG-21). Tk-free core module.

    POPT_CFG.get_converse_cfg() -> {'rate_lines': 20, 'rate_window': 10}

rate_lines   flood protection: lines per window and user, 0 = off (0..200)
rate_window  length of the window in seconds (1..120)

Unknown keys are kept (settings of a newer PoPT). Later extensions (host links, IRC) only
after their own release; their defaults go into getNew_converse_cfg().
"""
LIMITS = {
    'rate_lines': (0, 200),
    'rate_window': (1, 120),
}


def getNew_converse_cfg() -> dict:
    return dict(
        rate_lines=20,
        rate_window=10,
    )


def _int_in(value, low: int, high: int, default: int) -> int:
    """ int within low..high; out of range is clamped, no number (or bool) gives the default """
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high)


def normalize_converse_cfg(raw) -> dict:
    """ Config value -> a new, valid dict (defaults for missing or invalid values). """
    result = dict(raw) if isinstance(raw, dict) else {}
    for key, default in getNew_converse_cfg().items():
        low, high = LIMITS[key]
        result[key] = _int_in(result.get(key, default), low, high, default)
    return result
