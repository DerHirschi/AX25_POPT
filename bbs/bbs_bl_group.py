""" PRIO 58d: bulletin partner groups ('equal' partners, off by default, user decision 22.12. question 4).

Without a group every matching partner gets a bulletin (flooding like FBB), that stays the default.
The sysop may put partners into a named group ('fwd_bl_group' per partner) and must confirm the group
('fwd_bl_groups_ok', global list of names): the members forward among themselves. Only then:
  - a bulletin that fits several members goes to one of them only, the fastest one that is not down
    (same choice as the PN balancing, bbs_main._pick_balanced),
  - a bulletin that came from a member (R: path or heard passively) goes to no other member,
    they get it through their own network.
A group with less than two members or without the confirmation does nothing.

The check 'did a member get our group's bulletins from the others?' reads the network data of 58c
(edges per day with bulletin count): a member that in WINDOW_DAYS never received a bulletin from another
member is reported, the confirmation may be wrong.

No Tk, no DB access here; bbs_main passes the config, the path and the picker in.
"""
import re

GROUP_KEY       = 'fwd_bl_group'        # per partner: group name, '' = none
GROUPS_OK_KEY   = 'fwd_bl_groups_ok'    # global: confirmed group names
NAME_MAX        = 16
WINDOW_DAYS     = 30

_NAME_RE = re.compile(r'^[A-Z0-9_-]{1,%d}$' % NAME_MAX)


def norm_name(name) -> str:
    """ 'nord ' -> 'NORD'; '' for anything that is no valid group name """
    text = str(name or '').strip().upper()
    return text if _NAME_RE.match(text) else ''


def confirmed_names(pms_cfg: dict) -> set:
    raw = (pms_cfg or {}).get(GROUPS_OK_KEY, []) or []
    if isinstance(raw, str):
        raw = [raw]
    try:
        return {n for n in (norm_name(x) for x in raw) if n}
    except TypeError:
        return set()


def overview(pms_cfg: dict) -> list:
    """ For the settings window (also unsaved input): every group name used by a partner, sorted:
        [dict(name, members, confirmed, active)], active = confirmed and at least two members """
    ok = confirmed_names(pms_cfg)
    named = {}
    for call, cfg in ((pms_cfg or {}).get('fwd_bbs_cfg') or {}).items():
        name = norm_name((cfg or {}).get(GROUP_KEY, '')) if isinstance(cfg, dict) else ''
        if name:
            named.setdefault(name, []).append(call)
    return [dict(name=name, members=sorted(calls), confirmed=name in ok, active=name in ok and len(calls) > 1)
            for name, calls in sorted(named.items())]


def confirm(pms_cfg: dict, names) -> list:
    """ The new value of fwd_bl_groups_ok: the given names that are valid, sorted, each once. Names no partner
        uses are kept too (the sysop may confirm before filling the group). """
    return sorted({n for n in (norm_name(x) for x in (names or ())) if n})


def groups(fwd_cfg: dict, pms_cfg: dict) -> dict:
    """ {name: [partner, ...]} of the active groups: confirmed and at least two members (config order) """
    ok = confirmed_names(pms_cfg)
    if not ok:
        return {}
    ret = {}
    for call, cfg in (fwd_cfg or {}).items():
        name = norm_name((cfg or {}).get(GROUP_KEY, '')) if isinstance(cfg, dict) else ''
        if name in ok:
            ret.setdefault(name, []).append(call)
    return {name: calls for name, calls in ret.items() if len(calls) > 1}


def reduce_targets(targets: list, path_calls, active: dict, pick) -> tuple:
    """ The partners a bulletin goes to, with the groups applied.
        targets: matching partners in rule order, path_calls: boxes on the R: path and passively heard,
        active: groups(), pick(list) -> the chosen member.
        Returns (new targets, notes) - notes are short texts for the log. """
    if not active or not targets:
        return list(targets), []
    path = set(path_calls or ())
    keep, notes, done = [], [], set()
    member_of = {call: name for name, calls in active.items() for call in calls}
    for call in targets:
        name = member_of.get(call)
        if name is None:
            keep.append(call)
            continue
        if name in done:
            continue
        done.add(name)
        members = active[name]
        on_path = [m for m in members if m in path]
        if on_path:
            notes.append(f"group {name}: came from {on_path[0]}, no member gets it")
            continue
        cands = [m for m in targets if member_of.get(m) == name]
        best = pick(cands) if len(cands) > 1 else cands[0]
        if len(cands) > 1:
            notes.append(f"group {name}: {best} of {cands}")
        keep.append(best)
    return keep, notes


def check_groups(active: dict, edge_rows) -> list:
    """ [(group, member), ...]: members that in the window of edge_rows never received a bulletin from
        another member of their group (edge src -> dst with n_bl > 0). Empty edge data -> nothing to say. """
    rows = list(edge_rows or ())
    if not rows or not active:
        return []
    got = set()
    for row in rows:
        try:
            if int(row.get('n_bl', 0) or 0) > 0:
                got.add((str(row.get('src_call', '')), str(row.get('dst_call', ''))))
        except (TypeError, ValueError, AttributeError):
            continue
    ret = []
    for name, members in sorted(active.items()):
        for member in members:
            if not any((other, member) in got for other in members if other != member):
                ret.append((name, member))
    return ret
