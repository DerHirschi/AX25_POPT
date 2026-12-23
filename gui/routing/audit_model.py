"""
Routing > Configuration > Route audit (KOORDINATION>NETROM-92, gap audit R42 B): the thresholds of the route audit
suggestions (config key 'route_audit_cfg', cfg/route_audit_cfg.py). Tk-free model.

Limits and help texts come from the schema cfg/schema/route_audit.py (one source), labels from STR_TABLE_ROUTING
(eleven languages). The thresholds only change which suggestions the route audit window shows: nothing is sent,
no restart. 'hidden' (suggestions the sysop hid) is runtime state of the audit engine and is always kept.
"""
from cfg.route_audit_cfg import CFG_KEY, LIMITS, normalize_route_audit_cfg
from cfg.schema.route_audit import ENTRIES

# (group string key, threshold keys) in the order of the tab
GROUPS = (
    ('rt_audit_grp_conn', ('window_days', 'a1_direct_days', 'a2_min_tries', 'a2_bad_pct', 'a2_good_pct',
                           'a2_good_min', 'a3_dead_days')),
    ('rt_audit_grp_nr', ('n1_changes', 'n3_dead_h', 'n4_changes', 'n4_dests', 'n5_changes', 'n5_diff_pct')),
    ('rt_audit_grp_aprs', ('p1_max_hops', 'p2_share_pct', 'p2_silent_min')),
)
KEYS = tuple(key for _group, keys in GROUPS for key in keys)
_SCHEMA = {item['path'].split('.', 1)[1]: item for item in ENTRIES}


def label_key(key: str) -> str:
    return f'rt_audit_{key}'


def unit(key: str) -> str:
    return str(_SCHEMA.get(key, {}).get('unit') or '')


def help_text(key: str, lang: int) -> str:
    """ schema help: DE for language 0, else EN (the schema has DE/EN) """
    pair = _SCHEMA.get(key, {}).get('help') or ('', '')
    return pair[0] if lang == 0 else pair[1]


def load(popt_cfg) -> dict:
    """ stored value, normalized (thresholds clamped, hidden a dict) """
    return normalize_route_audit_cfg(popt_cfg.get_CFG_by_key(CFG_KEY))


def form(cfg: dict) -> dict:
    """ config -> {key: text} for the spinboxes """
    cfg = normalize_route_audit_cfg(cfg)
    return {key: str(cfg[key]) for key in KEYS}


def collect(values: dict, stored: dict) -> tuple:
    """ form values -> (new config, keys with a bad value). A bad value (no whole number or outside the limits)
    is not clamped: the sysop sees it and nothing is stored. 'hidden' and other keys of the stored value stay. """
    result = normalize_route_audit_cfg(stored)
    bad = []
    for key in KEYS:
        text = str(values.get(key, '')).strip()
        low, high = LIMITS[key]
        try:
            number = int(text)
        except ValueError:
            bad.append(key)
            continue
        if not low <= number <= high:
            bad.append(key)
            continue
        result[key] = number
    return result, bad


def changed(new: dict, stored: dict) -> bool:
    stored = normalize_route_audit_cfg(stored)
    return any(new.get(key) != stored.get(key) for key in KEYS)


def store(popt_cfg, cfg: dict):
    """ write the thresholds, keeping the hidden suggestions as they are now (the engine writes them too) """
    current = popt_cfg.get_CFG_by_key(CFG_KEY)
    current = dict(current) if isinstance(current, dict) else {}
    value = normalize_route_audit_cfg(dict(current, **{key: cfg[key] for key in KEYS}))
    popt_cfg.set_CFG_by_key(CFG_KEY, value)
    return value


def apply_to_engine(popt, cfg: dict) -> bool:
    """ hand the thresholds to a running audit engine (statistics hub of the core), so they count at once.
    Without a hub or engine (route audit never opened) the engine reads them from the config when it starts. """
    getter = getattr(popt, 'get_statistics', None)
    try:
        hub = getter() if callable(getter) else None
    except Exception:       # a core without statistics must not break saving the routing config
        return False
    engine = getattr(hub, 'route_audit', None)
    configure = getattr(engine, 'configure', None)
    if not callable(configure):
        return False
    configure(dict(cfg))
    return True

