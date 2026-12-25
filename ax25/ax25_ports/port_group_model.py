"""
Port group config: defaults, normalizing and the core check of the groups (moved verbatim from
port_group, R61). Pure: constants and functions on the given dicts, nothing at import, no lock; the
group window imports them from here, port_group keeps every name.
"""
from ax25.ax25_ports.port_group_const import (
    PORTGROUP_RADIO_TYPES, PORTGROUP_TX_MODES, DISTANCE_FALLBACK_MODES, DEDUP_MS_DEFAULT, ECHO_MS_DEFAULT,
    GROUP_LIMITS,
)

TX_GUARD_S = 0.15       # after the estimated end of a TX before another member may key (default)


def default_group_cfg() -> dict:
    return dict(
        name='',
        primary=-1,
        members=[],
        rx_only=[],
        tx_mode='primary',
        tx_fixed=-1,
        station_tx={},
        hold_idle_s=10,
        tx_guard_ms=int(TX_GUARD_S * 1000),
        dedup_ms=DEDUP_MS_DEFAULT,
        echo_ms=ECHO_MS_DEFAULT,
        best_window_min=15,
        # tx_mode 'distance' (PLAN_PROTOKOLL P5): {port_id: [min_km, max_km]}, max_km <= 0 = no limit.
        # A station min_km <= d < max_km away goes to that member (first in member order).
        dist_km={},
        distance_fallback='last_rx',    # unknown locator / no band fits (user decision P-10)
    )


def _dist_bands(val) -> dict:
    """ {port_id: (min_km, max_km)} from the config; max_km <= 0 or None = no upper limit """
    out = {}
    for port_id, band in dict(val or {}).items():
        port_id = _int(port_id, -1)
        try:
            lo, hi = band
            lo = max(float(lo or 0), 0.0)
            hi = float(hi) if hi not in (None, '') else 0.0
        except (TypeError, ValueError):
            continue
        if port_id >= 0:
            out[port_id] = (lo, hi if hi > 0 else 0.0)
    return out


def _int(val, default):
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def normalize_group_cfg(cfg: dict) -> dict:
    """ Defaults for missing keys, types fixed, dedup_ms clamped to 0.2-5 s (N35 F3) """
    new = default_group_cfg()
    new.update(dict(cfg or {}))
    new['primary'] = _int(new['primary'], -1)
    members = []
    for port_id in [new['primary']] + list(new.get('members') or []):
        port_id = _int(port_id, -1)
        if port_id >= 0 and port_id not in members:
            members.append(port_id)
    new['members'] = members
    new['rx_only'] = [p for p in (_int(p, -1) for p in (new.get('rx_only') or [])) if p in members]
    if new['tx_mode'] not in PORTGROUP_TX_MODES:
        new['tx_mode'] = 'primary'
    new['tx_fixed'] = _int(new['tx_fixed'], -1)
    new['station_tx'] = {str(k): _int(v, -1) for k, v in dict(new.get('station_tx') or {}).items()}
    dflt = default_group_cfg()
    for key, (low, high) in GROUP_LIMITS.items():
        new[key] = min(max(_int(new[key], dflt[key]), low), high)
    new['echo_ms'] = max(new['echo_ms'], new['dedup_ms'])
    new['dist_km'] = {p: [lo, hi] for p, (lo, hi) in _dist_bands(new.get('dist_km')).items() if p in members}
    if new['distance_fallback'] not in DISTANCE_FALLBACK_MODES:
        new['distance_fallback'] = 'last_rx'
    return new


def validate_groups(groups: dict, port_types: dict, warnings: list = None):
    """
    Core check (§2.2). groups: {prim: cfg}; port_types: {port_id: 'KISSTCP', ...} of the ports there
    are (the core: the RUNNING ports). Returns ({configured primary: normalized cfg} of the valid
    groups, [error texts]). Invalid groups are left out: their ports work alone. Order of groups
    decides when a port is in two of them.
    A member that is not there is left out (warning) and the others stay one group with the TX lock
    (review R16 M2); if that is the primary, the first remaining member able to send stands in for it
    (cfg['primary'], cfg['cfg_primary'] keeps the configured one). warnings: list for those texts.
    """
    valid, errors, used = {}, [], set()
    warnings = [] if warnings is None else warnings
    for key in sorted(dict(groups or {}), key=lambda k: _int(k, -1)):
        cfg = normalize_group_cfg(groups[key])
        prim, members = cfg['primary'], cfg['members']
        tag = f"Port group {prim}"
        if prim < 0:
            errors.append(f"Port group {key}: no primary port")
            continue
        if prim in cfg['rx_only']:
            errors.append(f"{tag}: primary port must not be rx only")
            continue
        bad = [p for p in members
               if p in port_types and str(port_types.get(p, '')).upper() not in PORTGROUP_RADIO_TYPES]
        if bad:
            errors.append(f"{tag}: no radio port: {', '.join(str(p) for p in bad)}")
            continue
        missing = [p for p in members if p not in port_types]
        if missing:
            warnings.append(f"{tag}: port {', '.join(str(p) for p in missing)} not running, left out")
            members = [p for p in members if p not in missing]
        senders = [p for p in members if p not in cfg['rx_only']]
        if len(members) < 2 or not senders:
            errors.append(f"{tag}: less than 2 ports")
            continue
        cfg['cfg_primary'] = prim
        if prim not in members:
            warnings.append(f"{tag}: primary port not running, port {senders[0]} stands in")
            prim = senders[0]
        cfg['primary'], cfg['members'] = prim, [prim] + [p for p in members if p != prim]
        cfg['rx_only'] = [p for p in cfg['rx_only'] if p in members]
        twice = [p for p in members if p in used]
        if twice:
            errors.append(f"{tag}: port already in another group: {', '.join(str(p) for p in twice)}")
            continue
        if cfg['tx_mode'] == 'fixed' and (cfg['tx_fixed'] not in members or cfg['tx_fixed'] in cfg['rx_only']):
            cfg['tx_mode'] = 'primary'
        used.update(members)
        valid[cfg['cfg_primary']] = cfg
    return valid, errors
