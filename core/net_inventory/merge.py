"""Network inventory: merge one tick into rows for the store (DATENMODELL_NETZINVENTAR.md sections 3.4, 5).

Pure: takes the drained buffer and the current station rows, returns what to write. No DB, no thread.
Row keys are the column names of the store interface (planung/NETZ_LAGEBILD/SKIZZE.md section 3):
station rows carry 'seen_n_add' (added by the store), first_seen/last_seen are min/max in the store.
"""
import math

from core.net_inventory import catalog as cat
from core.net_inventory.buffer import Drained

DAY_S = 86400
_PENDING_MAX = 5000         # stations with an unconfirmed position jump


def distance_m(lat1, lon1, lat2, lon2) -> float:
    """ Great circle distance in metres. """
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000.0 * math.asin(min(1.0, math.sqrt(a)))


def base_call(call: str) -> str:
    return call.split('-', 1)[0]


class Plan:
    """ Rows of one tick for the store methods of the same name. """

    def __init__(self):
        self.net_station = []
        self.net_seen_day = []
        self.net_link = []
        self.net_link_day = []
        self.net_pos_hist = []
        self.net_event = []


class PositionGuard:
    """ Unconfirmed position jumps of fixed stations across ticks: call -> [lat, lon, count]. """

    def __init__(self):
        self.pending = {}

    def note(self, call, lat, lon, near_m) -> int:
        old = self.pending.get(call)
        if old is not None and distance_m(old[0], old[1], lat, lon) <= near_m:
            old[2] += 1
        else:
            if call not in self.pending and len(self.pending) >= _PENDING_MAX:
                self.pending.pop(next(iter(self.pending)))
            old = self.pending[call] = [lat, lon, 1]
        return old[2]

    def clear(self, call):
        self.pending.pop(call, None)


def _expired(src, at, now, cfg) -> bool:
    return src not in cat.NEVER_EXPIRES and at is not None and now - at > cfg['rank_expire_d'] * DAY_S


def _pick(entries, key, rank):
    """ (value, src, ts) with the highest rank, then newest; None if no entry has the field. """
    best = None
    for e in entries:
        if key in e.fields:
            cand = (rank.get(e.src, 0), e.last, e.fields[key], e.src)
            if best is None or cand[:2] > best[:2]:
                best = cand
    return None if best is None else (best[2], best[3], best[1])


def _position_of(fields):
    """ (lat, lon, loc) of a sighting, None if it has no usable position. """
    from fnc.loc_fnc import coordinates_to_locator, locator_to_coordinates
    lat, lon, loc = fields.get('lat'), fields.get('lon'), fields.get('loc', '')
    if lat is not None and lon is not None:
        try:
            loc = loc or coordinates_to_locator(lat, lon)[:6]
        except Exception:   # coordinates were range-checked in validate; no locator then, the position stays
            loc = loc or ''
        return lat, lon, loc
    if loc:
        try:
            lat, lon = locator_to_coordinates(loc)
        except Exception:   # locator syntax was checked in validate; an unusable one only means: no position
            return None
        return lat, lon, loc
    return None


def _merge_station(call, entries, cur, windows, now, cfg, guard, plan):
    cur = cur or {}
    row = dict(cur)
    row.pop('seen_n', None)                     # the store adds seen_n_add
    row['callsign'], row['base_call'] = call, base_call(call)
    first = min([e.first for e in entries] + [e.first_seen for e in entries if e.first_seen is not None])
    last_e = max(entries, key=lambda e: e.last)
    row['first_seen'] = first if cur.get('first_seen') is None else min(cur['first_seen'], first)
    row['last_seen'] = last_e.last if cur.get('last_seen') is None else max(cur['last_seen'], last_e.last)
    if cur.get('last_seen') is None or last_e.last >= cur['last_seen']:
        row['last_src'] = last_e.src
        row['last_how'] = last_e.fields.get('how', '')
        row['last_port'] = None if last_e.port == cat.NO_PORT else last_e.port
    row['seen_n_add'] = windows
    events = plan.net_event
    if not cur:
        events.append(dict(ts=last_e.last, callsign=call, kind='new_station', old='', new='', src=last_e.src))

    # type by rank (3.4)
    cand = _pick(entries, 'typ', cat.TYP_RANK)
    if cand is not None:
        typ, src, ts = cand
        cur_typ, cur_src, cur_at = cur.get('typ') or '', cur.get('typ_src') or '', cur.get('typ_time')
        if typ == cur_typ:
            row['typ_time'] = ts
            if cat.TYP_RANK.get(src, 0) > cat.TYP_RANK.get(cur_src, 0):
                row['typ_src'] = src
        elif not cur_typ or cat.TYP_RANK.get(src, 0) >= cat.TYP_RANK.get(cur_src, 0) \
                or _expired(cur_src, cur_at, now, cfg):
            row['typ'], row['typ_src'], row['typ_time'] = typ, src, ts
            if cur_typ:
                events.append(dict(ts=ts, callsign=call, kind='typ_change', old=cur_typ, new=typ, src=src))

    # alias: NET/ROM is the only source
    nr = [e for e in entries if e.src == 'NR' and 'alias' in e.fields]
    if nr:
        e = max(nr, key=lambda x: x.last)
        alias, hidden = e.fields['alias'], 1 if e.fields.get('hidden') else 0
        if alias != (cur.get('alias') or ''):
            if cur.get('alias'):
                events.append(dict(ts=e.last, callsign=call, kind='alias_change', old=cur['alias'], new=alias,
                                   src='NR'))
            row['alias'] = alias
        row['alias_hidden'] = hidden

    # software: newest non-empty value
    soft = [e for e in entries if e.fields.get('software')]
    if soft:
        e = max(soft, key=lambda x: x.last)
        new = e.fields['software']
        if new != (cur.get('software') or ''):
            if cur.get('software'):
                events.append(dict(ts=e.last, callsign=call, kind='software_change', old=cur['software'], new=new,
                                   src=e.src))
            row['software'] = new

    if any(e.fields.get('mobile') for e in entries):
        row['mobile'] = 1
    row.setdefault('mobile', 0)
    row.setdefault('alias_hidden', 0)
    _merge_position(call, entries, cur, row, now, cfg, guard, plan)
    return row


def _merge_position(call, entries, cur, row, now, cfg, guard, plan):
    best = None
    for e in entries:
        pos = _position_of(e.fields)
        if pos is not None:
            cand = (cat.POS_RANK.get(e.src, 0), e.last, pos, e.src)
            if best is None or cand[:2] > best[:2]:
                best = cand
    if best is None:
        return
    rank, ts, (lat, lon, loc), src = best
    cur_lat, cur_lon = cur.get('lat'), cur.get('lon')
    cur_src, cur_at = cur.get('pos_src') or '', cur.get('pos_time')
    has_cur = cur_lat is not None and cur_lon is not None
    if has_cur and rank < cat.POS_RANK.get(cur_src, 0) and not _expired(cur_src, cur_at, now, cfg):
        return                                  # lower rank never overwrites
    moved = distance_m(cur_lat, cur_lon, lat, lon) if has_cur else None
    mobile = bool(row.get('mobile'))
    hist = dict(callsign=call, ts=ts, lat=lat, lon=lon, loc=loc, src=src, accepted=1, mobile=1 if mobile else 0)
    if has_cur and not mobile and moved > cfg['pos_jump_km'] * 1000 and cur_at is not None \
            and ts - cur_at < DAY_S:
        count = guard.note(call, lat, lon, cfg['pos_min_move_m'])
        if count < cfg['pos_confirm_n']:
            hist['accepted'] = 0
            plan.net_pos_hist.append(hist)
            if count == 1:
                plan.net_event.append(dict(ts=ts, callsign=call, kind='pos_jump', old=cur.get('loc') or '',
                                           new=loc, src=src))
            return
    guard.clear(call)
    changed = not has_cur or moved > cfg['pos_min_move_m'] or loc[:6] != (cur.get('loc') or '')[:6]
    throttled = mobile and cur_at is not None and ts - cur_at < cfg['pos_track_s']
    if changed and not throttled:
        plan.net_pos_hist.append(hist)
    row.update(lat=lat, lon=lon, loc=loc, pos_src=src, pos_time=ts)


def build_plan(drained: Drained, current: dict, now: float, cfg: dict, guard: PositionGuard, calls=None) -> Plan:
    """ Rows for the stations in calls (default: all of the tick) and, without calls, for the links too.
        current: {callsign: row} from the store for these calls. """
    plan = Plan()
    by_call = {}
    for key, ent in drained.stations.items():
        by_call.setdefault(key[0], []).append(ent)
    for call in (calls if calls is not None else sorted(by_call)):
        entries = by_call.get(call)
        if not entries:
            continue
        plan.net_station.append(_merge_station(call, entries, current.get(call), drained.station_windows.get(call, 0),
                                               now, cfg, guard, plan))
        for e in entries:
            for day, (n, first, last, frames, nbytes) in sorted(e.days.items()):
                plan.net_seen_day.append(dict(day=day, callsign=call, src=e.src, port_id=e.port, n=n, first_ts=first,
                                              last_ts=last, frames=frames, bytes=nbytes))
    if calls is None:
        add_links(drained, plan)
    return plan


def add_links(drained: Drained, plan: Plan, keys=None):
    """ Link rows of the tick; keys: only these link keys (a, b, kind, port). """
    items = sorted(drained.links.items()) if keys is None else [(k, drained.links[k]) for k in keys]
    for (a, b, kind, port), e in items:
        plan.net_link.append(dict(a=a, b=b, kind=kind, port_id=port, first_seen=e.first, last_seen=e.last, n=e.n,
                                  quality=e.quality, src=e.src))
        if kind in cat.LINK_DAY_KINDS:
            for day, (n, q_min, q_max, q_last, first, last) in sorted(e.days.items()):
                plan.net_link_day.append(dict(day=day, a=a, b=b, kind=kind, n=n, q_min=q_min, q_max=q_max,
                                              q_last=q_last, first_ts=first, last_ts=last))
