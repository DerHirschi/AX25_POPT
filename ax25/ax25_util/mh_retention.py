"""
    PoPT - MH retention limits (ROADMAP_CLEANUP 13g, user decision 2026-12-18).

    The pure part of ax25/ax25_util/ax25MHList.py: default limits, the mh_cfg ranges (MH_LIMITS, cfg/schema/mh.py)
    and mh_limits(). The MH limits dialog (gui/guiMH/mh_limits_dlg.py) imports it from here (S2 ratchet, R58):
    standard library only, no core state, no side effect at import. Python >= 3.8.
"""
MH_MAX_ENTRIES = 500            # entries (call per port) over all ports; the longest unheard go first
MH_MAX_ROUTES_PER_CALL = 20     # all_routes per entry, the oldest go first
MH_MAX_TO_CALLS_PER_CALL = 50   # to_calls per entry, the destination seen longest ago goes first
# mh_cfg key: (default, lowest, highest); values outside are clamped, unreadable ones give the default
MH_LIMITS = (
    ('parm_mh_max_entries',   MH_MAX_ENTRIES,           100, 100000),
    ('parm_mh_max_routes',    MH_MAX_ROUTES_PER_CALL,   5,   1000),
    ('parm_mh_max_to_calls',  MH_MAX_TO_CALLS_PER_CALL, 5,   1000),
)


def mh_limits(mh_cfg) -> tuple:
    """ (max entries, max routes per entry, max destinations per entry) from mh_cfg, within MH_LIMITS """
    ret = []
    for key, default, lowest, highest in MH_LIMITS:
        try:
            value = int((mh_cfg or {}).get(key, default))
        except (TypeError, ValueError, AttributeError):
            value = default
        ret.append(min(max(value, lowest), highest))
    return tuple(ret)
