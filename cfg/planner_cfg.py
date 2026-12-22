"""
Settings of the planner (PRIO 69, schedule/planner.py of DEV-Scheduler, SCHEDULER>CONFIG-1).
Tk-free core module. Config key 'planner_cfg'.

    POPT_CFG.get_planner_cfg() -> normalized copy

history_max          records of the history kept in memory
history_file         F1: keep the history over a restart (S1b)                      local only
history_file_max_kb  rotation limit of the history file                             local only
log_skips            skipped runs into the history (False: counters only)
gate_advances        F10: a closed gate moves the plan on (False = as before)
interval_grid        F5: intervals on a fixed grid (S7)
catchup              F4: 'none' | 'once' (S7)
catchup_max_min      how late a missed run may still be caught up
max_search_years     calendar search limit
burst_spread_s       F6: spread radio entries due at once (S7)
gui_refresh_s        refresh of the planner window
cmd_enabled          F9: connect + command entries                                  local only

The defaults equal schedule/planner.getNew_planner_cfg() (feature/scheduler 864152dc). Local only means: a
remote write and an import never set them (cfg/schema LOCAL_FIELDS). Normalizing: unknown keys are dropped,
a value of the wrong type gives the default, numbers are clamped. The planner normalizes again itself.
"""
CFG_KEY = 'planner_cfg'

LIMITS = {
    'history_max':         (50, 5000),
    'history_file_max_kb': (16, 4096),
    'catchup_max_min':     (1, 1440),
    'max_search_years':    (8, 28),
    'burst_spread_s':      (0, 300),
    'gui_refresh_s':       (1, 10),
}
SWITCHES = ('history_file', 'log_skips', 'gate_advances', 'interval_grid', 'cmd_enabled', 'status_next')
CATCHUP_CHOICES = ('none', 'once')
LOCAL_KEYS = ('history_file', 'history_file_max_kb', 'cmd_enabled')


def getNew_planner_cfg() -> dict:
    return dict(
        history_max=500,
        history_file=False,
        history_file_max_kb=256,
        log_skips=True,
        gate_advances=False,
        interval_grid=False,
        catchup='none',
        catchup_max_min=10,
        max_search_years=28,
        burst_spread_s=0,
        gui_refresh_s=1,
        cmd_enabled=False,
        status_next=False,      # S4e (R42): status bar field 'next: ...', off by default
    )


def normalize_planner_cfg(cfg) -> dict:
    """ -> complete planner_cfg: known keys only, wrong types give the default, numbers clamped """
    result = getNew_planner_cfg()
    if not isinstance(cfg, dict):
        return result
    for key, (low, high) in LIMITS.items():
        value = cfg.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result[key] = max(low, min(high, value))
    for key in SWITCHES:
        if isinstance(cfg.get(key), bool):
            result[key] = cfg[key]
    if cfg.get('catchup') in CATCHUP_CHOICES:
        result['catchup'] = cfg['catchup']
    return result
