"""
B3 (audit N8/10, decided: beacon at least every 10 min, path at most WIDE2-2, enforced for new beacons): the
settings window let every interval and WIDE 0..7 through, only the wizard kept the limits. Here the rule, no Tk:
- a NEW beacon (not stored when the window opened) is brought into the limits on save: interval up to 10 min,
  WIDE down until the whole path asks for at most 2 hops; a path whose VIA alone asks for more stays as typed,
  but the beacon is saved switched off (never sent with a wide path);
- a beacon stored before is never changed (sending behaviour of existing configs: user decision) - it only
  gets a warning.
"""
from ax25aprs.aprs_route_provider import beacon_path, path_hops

BEACON_MIN_INTERVAL_MIN = 10
BEACON_MAX_HOPS = 2


def _interval(cfg: dict) -> int:
    try:
        return int(float((cfg.get('be_scheduler_cfg') or {}).get('repeat_min', 0) or 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def beacon_problems(cfg: dict) -> list:
    """ the limits a beacon cfg breaks: [('interval', min)] / [('hops', hops)]; repeat 0 (fixed times) is none """
    out = []
    rep = _interval(cfg)
    if 0 < rep < BEACON_MIN_INTERVAL_MIN:
        out.append(('interval', rep))
    hops = path_hops(beacon_path(cfg))
    if hops > BEACON_MAX_HOPS:
        out.append(('hops', hops))
    return out


def enforce_new_beacon(cfg: dict) -> list:
    """ brings a new beacon cfg into the limits (in place); -> what was changed: ('interval', old),
    ('wide', old), ('off', hops) """
    done = []
    rep = _interval(cfg)
    if 0 < rep < BEACON_MIN_INTERVAL_MIN:
        cfg['be_scheduler_cfg'] = dict(cfg.get('be_scheduler_cfg') or {}, repeat_min=BEACON_MIN_INTERVAL_MIN)
        done.append(('interval', rep))
    try:
        wide = int(cfg.get('be_wide', 0) or 0)
    except (TypeError, ValueError):
        wide = 0
    via_hops = path_hops(beacon_path(dict(cfg, be_wide=0)))
    if wide and via_hops + wide > BEACON_MAX_HOPS:
        cfg['be_wide'] = max(0, BEACON_MAX_HOPS - via_hops)
        done.append(('wide', wide))
    hops = path_hops(beacon_path(cfg))
    if hops > BEACON_MAX_HOPS and cfg.get('be_enabled'):
        cfg['be_enabled'] = False
        done.append(('off', hops))
    return done
