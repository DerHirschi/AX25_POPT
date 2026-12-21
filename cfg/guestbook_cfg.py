"""
Guestbook of the node CLI (DEV-CLI, released by DEV-Koordination R35, CLI>CONFIG-5).
Tk-free core module.

    POPT_CFG.get_guestbook_cfg() -> {'on': False, 'flood_interval_min': 10, 'flood_per_day': 5, 'keep': 50}

on                  master switch (default off: the command is not offered)
flood_interval_min  at most one entry per call in this many minutes, 0 = no limit (0..1440)
flood_per_day       at most this many entries per call in 24 h, 0 = no limit (0..1000)
keep                this many entries are kept, older ones are deleted (1..1000)

Numbers out of range are clamped, no number gives the default. Unknown keys are kept
(settings of a newer PoPT). Old configs without the key get the defaults (off) at load.
"""
LIMITS = {
    'flood_interval_min': (0, 1440),
    'flood_per_day':      (0, 1000),
    'keep':               (1, 1000),
}


def getNew_guestbook_cfg() -> dict:
    return dict(
        on=False,
        flood_interval_min=10,
        flood_per_day=5,
        keep=50,
    )


def _int_in(value, low: int, high: int, default: int) -> int:
    """ int within low..high; out of range is clamped, no number (or bool) gives the default """
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(max(number, low), high)


def normalize_guestbook_cfg(raw) -> dict:
    """ Config value -> a new, valid dict (defaults for missing or invalid values). """
    result = dict(raw) if isinstance(raw, dict) else {}
    defaults = getNew_guestbook_cfg()
    for key, (low, high) in LIMITS.items():
        result[key] = _int_in(result.get(key, defaults[key]), low, high, defaults[key])
    result['on'] = result.get('on') is True
    return result
