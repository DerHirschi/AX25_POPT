"""
    PoPT - statistics: settings of the retention of the port statistic (S2b, POPT_CFG 'stat_compaction').

    The pure part of core/statistics/compaction.py: config key, factory values, allowed range and the
    normalization. The retention dialog of the statistics window imports it from here (S2 ratchet, R58):
    standard library only, no core state, no side effect at import. Python >= 3.8.
"""
CFG_KEY = 'stat_compaction'             # POPT_CFG section (DEV-Config), local only
DEFAULTS = {'minute_keep_days': 30, 'hour_keep_days': 400}
KEEP_RANGE = (2, 3650)                  # 0 = never; else days in this range


def compaction_cfg(raw) -> dict:
    """ settings over the factory values; unreadable -> factory value, 1 -> 2, above 3650 -> 3650 """
    cfg = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key in DEFAULTS:
            try:
                val = int(raw.get(key, cfg[key]))
            except (TypeError, ValueError):
                continue
            # like cfg/stat_compaction_cfg.normalize (DEV-Config e916ff42): 0 = never, else clamped
            cfg[key] = 0 if val <= 0 else min(KEEP_RANGE[1], max(KEEP_RANGE[0], val))
    return cfg
