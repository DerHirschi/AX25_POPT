"""
    PoPT - statistics: settings of the audit file export (PRIO 71 / U8, POPT_CFG 'stat_audit_export').

    The pure part of core/statistics/audit_export.py: file name, factory values, limits and the normalization.
    The settings dialog of the statistics window imports it from here (S2 ratchet, R58): no core state, no side
    effect at import. Python >= 3.8.
"""
from core.statistics.audit import AUDIT_SEVERITIES

FILE_NAME = 'audit_export.log'
DEFAULTS = {
    'enabled': False,           # file export on/off
    'max_kb': 1024,             # size of the file before it rotates
    'backups': 3,               # rotated files kept (.1 .. .n)
    'period_s': 60,             # write every n seconds
    'severities': ['alarm', 'warn'],    # events written ('info' only on request: many lines)
    'log': True,                # also write the log ring (WARNING and worse)
}
LIMITS = {'max_kb': (16, 65536), 'backups': (1, 9), 'period_s': (10, 3600)}


def export_cfg(raw) -> dict:
    """ settings from the config value (None or a dict), unknown keys ignored, numbers clamped """
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key in DEFAULTS:
            if key in raw:
                cfg[key] = raw[key]
    for key, (low, high) in LIMITS.items():
        try:
            cfg[key] = min(high, max(low, int(cfg[key])))
        except (TypeError, ValueError):
            cfg[key] = DEFAULTS[key]
    sev = cfg['severities'] if isinstance(cfg['severities'], (list, tuple)) else DEFAULTS['severities']
    cfg['severities'] = [s for s in AUDIT_SEVERITIES if s in sev] or list(DEFAULTS['severities'])
    cfg['enabled'] = bool(cfg['enabled'])
    cfg['log'] = bool(cfg['log'])
    return cfg
