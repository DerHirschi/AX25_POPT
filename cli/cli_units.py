"""
Units in CLI output (user decision 2026-12-19, board B-0031/B-0033): the CLI formats values with
a unit only here; metric/imperial comes from cfg/units.py (DEV-Config, POPT_CFG.get_unit_cfg()).
Internal values stay metric. Core module: no GUI, Python 3.8.
"""
from cfg import units


def fmt_distance(km, cfg=None) -> str:
    """ Distance for CLI output, whole km/mi (short ones in m/ft); '' if unknown (None, 0, -1). """
    try:
        value = float(km)
    except (TypeError, ValueError):
        return ''
    if not value > 0:
        return ''
    return units.fmt_distance(value, cfg, decimals=0)
