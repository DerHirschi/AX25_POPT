"""
Settings of the route audit (PRIO 73 R6, core/route_audit of DEV-Statistik, doc/specs/route_audit_spec.txt §6).
Tk-free core module. Config key 'route_audit_cfg'; read by core/route_audit/engine.py with get_CFG_by_key.

Thresholds (int) of the suggestion rules, only for the display (no restart, nothing sent):
    window_days, a1_direct_days, a2_min_tries, a2_bad_pct, a2_good_pct, a2_good_min, a3_dead_days, n1_changes,
    n3_dead_h, n4_changes, n4_dests, n5_changes, n5_diff_pct, p1_max_hops, p2_share_pct, p2_silent_min,
    b1_path_days, b1_partner_days, b2_max_hops, b2_gain, b4_err_h, b4_bad_pct, b4_min_tries, b5_queue_h,
    b5_tries, b5_queue_n (BBS forward routes, PRIO 87), b9_slow_h, b9_min_n, b10_wait_h (BBS forward network,
    R71 PRIO 101 c)
hidden  {suggestion_id: [until_epoch, signature]}: suggestions the sysop hid - runtime state (cfg/schema
        RUNTIME_SUBKEYS: not exported, kept on import, not remote, no schema entry).
report_auto  (bool, off) and report_days (int, 30): automatic reports to the sysops of other BBS (PRIO 89,
        core/route_audit/sysop_report.py); not thresholds, so not in DEFAULTS/LIMITS of the rules.

DEFAULTS and LIMITS equal core/route_audit/rules.DEFAULTS / LIMITS; written out here because cfg must not import
core. tests/test_cfg_route_audit.py checks they stay equal. The core clamps again when it reads them.
"""
CFG_KEY = 'route_audit_cfg'

DEFAULTS = {
    'window_days': 30,
    'a1_direct_days': 7,
    'a2_min_tries': 5,
    'a2_bad_pct': 30,
    'a2_good_pct': 70,
    'a2_good_min': 3,
    'a3_dead_days': 30,
    'n1_changes': 6,
    'n3_dead_h': 24,
    'n4_changes': 12,
    'n4_dests': 3,
    'n5_changes': 6,
    'n5_diff_pct': 20,
    'p1_max_hops': 2,
    'p2_share_pct': 50,
    'p2_silent_min': 30,
    'b1_path_days': 30,
    'b1_partner_days': 7,
    'b2_max_hops': 6,
    'b2_gain': 2,
    'b4_err_h': 24,
    'b4_bad_pct': 50,
    'b4_min_tries': 5,
    'b5_queue_h': 24,
    'b5_tries': 5,
    'b5_queue_n': 20,
    'b9_slow_h': 6,
    'b9_min_n': 5,
    'b10_wait_h': 24,
}
LIMITS = {'window_days': (1, 365), 'a1_direct_days': (1, 90), 'a2_min_tries': (2, 1000), 'a2_bad_pct': (0, 100),
          'a2_good_pct': (0, 100), 'a2_good_min': (1, 1000), 'a3_dead_days': (1, 3650), 'n1_changes': (2, 1000),
          'n3_dead_h': (1, 8760), 'n4_changes': (2, 10000), 'n4_dests': (1, 1000), 'n5_changes': (2, 1000),
          'n5_diff_pct': (1, 100), 'p1_max_hops': (1, 7), 'p2_share_pct': (1, 100),
          'p2_silent_min': (1, 10080), 'b1_path_days': (1, 3650), 'b1_partner_days': (1, 365),
          'b2_max_hops': (1, 30), 'b2_gain': (1, 30), 'b4_err_h': (1, 8760), 'b4_bad_pct': (0, 100),
          'b4_min_tries': (1, 1000), 'b5_queue_h': (1, 8760), 'b5_tries': (1, 100), 'b5_queue_n': (1, 100000),
          'b9_slow_h': (1, 168), 'b9_min_n': (1, 10000), 'b10_wait_h': (1, 720)}

REPORT_DEFAULTS = {'report_auto': False, 'report_days': 30}
REPORT_LIMITS = {'report_days': (1, 365)}


def getNew_route_audit_cfg() -> dict:
    cfg = dict(DEFAULTS)
    cfg.update(REPORT_DEFAULTS)
    cfg['hidden'] = {}
    cfg['resolved'] = {}        # KOORDINATION>BBS-296: suggestions marked resolved (engine), runtime state
    return cfg


def normalize_route_audit_cfg(raw) -> dict:
    """ config value -> a new dict: thresholds clamped (wrong type: default), hidden a dict, unknown keys dropped """
    raw = raw if isinstance(raw, dict) else {}
    result = getNew_route_audit_cfg()
    for key, (low, high) in LIMITS.items():
        value = raw.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result[key] = min(high, max(low, value))
    if isinstance(raw.get('report_auto'), bool):
        result['report_auto'] = raw['report_auto']
    days = raw.get('report_days')
    if isinstance(days, int) and not isinstance(days, bool):
        low, high = REPORT_LIMITS['report_days']
        result['report_days'] = min(high, max(low, days))
    if isinstance(raw.get('hidden'), dict):
        result['hidden'] = dict(raw['hidden'])
    if isinstance(raw.get('resolved'), dict):
        result['resolved'] = dict(raw['resolved'])
    return result
