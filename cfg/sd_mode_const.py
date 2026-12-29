"""
SD card protection mode (PRIO 164): the pure part - config key, modes, factory values, limits, today's values and
normalize. No lock, no runtime state: loaded by pure modules (cfg.cfg_schema, cfg.schema.sd_mode, the PRP field
tables, the GUI model; KOORDINATION>CORE-248, test_import_allowed_pure). The detection and the runtime state stay in
cfg/sd_mode.py, which takes these names from here. Meaning of the keys: cfg/sd_mode.py.
"""

CFG_KEY = 'sd_mode_cfg'
MODES = ('auto', 'on', 'off')

DEFAULTS = {
    'mode': 'auto',
    'checkpoint_idle_s': 600,
    'stat_flush_s': 600,
    'autosave_min': 240,
    'notify_beat_s': 1800,
    'fwd_paths_days': 3650,
}
LIMITS = {
    'checkpoint_idle_s': (30, 3600),
    'stat_flush_s': (60, 3600),
    'autosave_min': (10, 1440),
    'notify_beat_s': (600, 7200),
    'fwd_paths_days': (30, 3650),
}
# today's behaviour without the mode (autosave_min None: the GUI's param_autosave stays the value)
NORMAL = {
    'checkpoint_idle_s': 30,
    'stat_flush_s': 60,
    'autosave_min': None,
    'notify_beat_s': 600,
}
ALWAYS = ('fwd_paths_days',)        # applies with and without the mode


def getNew_sd_mode_cfg() -> dict:
    return dict(DEFAULTS)


def normalize_sd_mode_cfg(raw) -> dict:
    """ config value -> a new dict: mode one of MODES, numbers clamped (wrong type: default), unknown keys dropped """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_sd_mode_cfg()
    if raw.get('mode') in MODES:
        result['mode'] = raw['mode']
    for key, (low, high) in LIMITS.items():
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result[key] = min(high, max(low, value))
    return result
