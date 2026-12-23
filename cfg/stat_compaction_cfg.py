"""
Retention of the statistics history (DEV-Statistik S2b, KOORDINATION-44, KOORDINATION>CONFIG-41). Tk-free.
Config key 'stat_compaction', local only (cfg/schema LOCAL_ONLY_SECTIONS): it is about the disk of this computer.

minute_keep_days  minute rows older than this are compacted to hours; 0 = never
hour_keep_days    hour rows older than this are compacted to days; 0 = never

Allowed: 0 or 2..3650 days (1 is taken as 2: a day of minutes is always kept). Older configs without the
section get the factory values (merge_defaults). DEV-Statistik reads it with POPT_CFG.get_CFG_by_key(CFG_KEY)
and normalizes again.
"""
CFG_KEY = 'stat_compaction'
KEEP_MIN, KEEP_MAX = 2, 3650
KEYS = ('minute_keep_days', 'hour_keep_days')


def getNew_stat_compaction_cfg() -> dict:
    return {'minute_keep_days': 30, 'hour_keep_days': 400}


def normalize_stat_compaction_cfg(raw) -> dict:
    """ A valid copy: per key 0 or KEEP_MIN..KEEP_MAX (1 -> KEEP_MIN, above -> KEEP_MAX), anything else the
    factory value; unknown keys are kept. """
    ret = getNew_stat_compaction_cfg()
    if not isinstance(raw, dict):
        return ret
    for key, value in raw.items():
        if key not in KEYS:
            ret[key] = value
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            continue
        ret[key] = 0 if value == 0 else min(max(value, KEEP_MIN), KEEP_MAX)
    return ret
