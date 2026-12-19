"""
Units in CLI output (user decision 2026-12-19, board B-0031): all values with a unit are
formatted here, so they can switch to metric/imperial with cfg/units.py (DEV-Config) in one place.
Internal values stay metric. Core module: no GUI, Python 3.8.
"""


def fmt_distance(km) -> str:
    """ Distance for CLI output, '' if unknown/0. """
    try:
        value = float(km)
    except (TypeError, ValueError):
        return ''
    if not value:
        return ''
    return f'{round(value)} km'
