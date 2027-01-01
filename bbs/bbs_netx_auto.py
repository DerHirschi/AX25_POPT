"""
NETX automatic mode (bbs_netx.md 3.5, 3.6; PRIO 129 d, R83 A6), stages 0 and 1: the rules B11 "shorter reported
way" and B12 "dead way" from what NETX partners reported (kind routes / links in core/netrep, 3.4). Box switch
route_auto (bbs_cfg_compat NEW_KEYS, default 0):

    0  off       no section 'reported' in fwd_route_data, no B11/B12, no PN
    1  suggest   B11/B12 in the route audit (core/route_audit/rules.py, kind bbs) and a weekly sysop PN
    2  apply     as 1, and B11 only is applied with limits (3.6.2): T into pn_fwd_bbs_out of P, only added, undone
                 by the self-check, by hand (bbs.route_auto_undo) or when the stage leaves 2

Stages 0/1 change no route: a suggestion is shown, the sysop takes it over himself (the route audit's draft).
Stage 2: the pure parts here (basis, seen times, limits, pick, self-check, the state), BBS._netx_auto_task does
the I/O (config under BBS._APPLY_LOCK, audit, PN).
reported() reads the store, AutoState keeps data/netx_auto.json (0600: the time of the last PN); the rest is pure
(no Tk, no I/O). A reported row never goes into the own tables
(3.5.1 "never mixed"); it is only the reason of a suggestion, the reporter and its date named.

B11  partner P reports target T (a BBS, tkind B) with hops_P; the own way to T (the newest own pair, as rule B2)
     goes via Q != P with hops_Q > hops_P + 1; P is configured, not blocked and had a good session; P names T in
     its last RUNS complete runs, each not older than REPORT_DAYS and not via the own box -> "T via P".
     More than one such P: the one with the fewest hops (then the call). One suggestion per T.
B12  the own way to T goes via P; P's newest links run (REPORT_DAYS) has T with state 0 and P's newest routes run
     has no row for T or one with age_d > REPORT_DAYS -> "check the way to T via P".
"""
import json
import os
import tempfile
import threading
import time

from bbs import bbs_netx
from cfg.logger_config import BBS_LOG

STAGES = (0, 1, 2)
REPORT_DAYS = 30
RUNS = 2                    # B11: at least two reports of P in a row
DAY = 86400.0
PARTNERS_MAX = 200
PN_EVERY_S = 7 * DAY        # the sysop PN of stage 1
PN_LINES_MAX = 40
FILE_NAME = 'netx_auto.json'
FILE_MODE = 0o600
LOG_TAG = 'BBS NETX auto: '


def stage(value) -> int:
    """ the stage of the box switch; anything else is 0 (off) """
    return value if isinstance(value, int) and not isinstance(value, bool) and value in STAGES else 0


def _runs(store, call: str, skind: str, now: float, n: int) -> list:
    """ the newest n complete whole runs of call and kind within REPORT_DAYS, newest first """
    out = []
    for period in store.periods(call, skind)[:n]:
        got = store.get(call, skind, period)
        data = (got or {}).get('data')
        if not isinstance(data, dict) or not data.get('complete') or data.get('delta'):
            break                               # a run in parts: no run "in a row" past it
        ts = bbs_netx.gen_epoch(got.get('gen'))
        if ts is None or now - ts > REPORT_DAYS * DAY:
            break
        received = got.get('received')
        out.append({'gen': ts, 'signed': bool(got.get('signed')), 'rows': data.get('rows') or [],
                    'received': float(received) if _ts_ok(received) else None,
                    'via': bbs_netx.base(got.get('via') or '')})
    return out


def reported(store, partners, now=None) -> list:
    """ [{'call', 'routes': [run, ...] newest first (at most RUNS), 'links': [run] (at most 1)}] for the given
        partner calls that reported anything; run = {'gen' (epoch), 'signed', 'rows' (the stored rows)} """
    now = time.time() if now is None else now
    out = []
    for call in sorted({bbs_netx.base(c) for c in partners or () if c})[:PARTNERS_MAX]:
        routes = _runs(store, call, 'netx_routes', now, RUNS)
        links = _runs(store, call, 'netx_links', now, 1)
        if routes or links:
            out.append({'call': call, 'routes': routes, 'links': links})
    return out


def _num(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _route_rows(run) -> dict:
    """ {target: (via, hops, age_d)} of the BBS rows (tkind B) of a routes run """
    out = {}
    for row in run.get('rows') or ():
        if isinstance(row, (list, tuple)) and len(row) >= 6 and row[1] == 'B':
            out[str(row[0])] = (bbs_netx.base(row[2]), _num(row[3]), _num(row[4]))
    return out


def _link_states(run) -> dict:
    out = {}
    for row in run.get('rows') or ():
        if isinstance(row, (list, tuple)) and len(row) >= 6:
            out[bbs_netx.base(row[0])] = str(row[3])
    return out


def newest_ways(pairs) -> dict:
    """ {dest: pair} - the newest own pair per destination over a configured partner, no loop (as rule B2) """
    newest = {}
    for p in pairs or ():
        if p.get('state') == 'loop' or not p.get('configured'):
            continue
        cur = newest.get(p['dest'])
        if cur is None or (p.get('seen') or 0) > (cur.get('seen') or 0):
            newest[p['dest']] = p
    return newest


def b11(pairs, rep, working, own: str) -> list:
    """ [{'dest', 'region', 'via', 'rep_hops', 'own_via', 'own_hops', 'gen', 'signed', 'runs'}] sorted by dest.
        working(call) -> bool: P is a configured partner that forwards (not blocked, a good session) """
    own = bbs_netx.base(own)
    ways = newest_ways(pairs)
    best = {}
    for entry in rep or ():
        call = entry.get('call')
        runs = entry.get('routes') or []
        if len(runs) < RUNS or not working(call):
            continue
        tables = [_route_rows(run) for run in runs[:RUNS]]
        for dest in sorted(set(tables[0]).intersection(*tables[1:])):
            vals = [t[dest] for t in tables]
            if any(via == own or hops is None for via, hops, _age in vals):
                continue                        # P forwards T over us: no shorter way, a loop
            hops = max(h for _v, h, _a in vals)
            way = ways.get(dest)
            if way is None or bbs_netx.base(way['via']) == call or way['hops'] <= hops + 1:
                continue
            cand = {'dest': dest, 'region': way.get('region') or '', 'via': call, 'rep_hops': hops,
                    'own_via': way['via'], 'own_hops': way['hops'], 'gen': runs[0]['gen'],
                    'signed': all(r['signed'] for r in runs[:RUNS]), 'runs': len(runs)}
            cur = best.get(dest)
            if cur is None or (hops, call) < (cur['rep_hops'], cur['via']):
                best[dest] = cand
    return [best[d] for d in sorted(best)]


def b12(pairs, rep, own: str) -> list:
    """ [{'dest', 'via', 'gen', 'signed', 'age_d'}] sorted by dest: we send T via P and P reports its link to T
        down and no fresh path to T """
    by_call = {e.get('call'): e for e in rep or ()}
    out = []
    for dest, way in sorted(newest_ways(pairs).items()):
        call = bbs_netx.base(way['via'])
        entry = by_call.get(call)
        if not entry or not entry.get('links'):
            continue
        link = entry['links'][0]
        if _link_states(link).get(bbs_netx.base(dest)) != '0':
            continue
        routes = entry.get('routes') or []
        row = _route_rows(routes[0]).get(dest) if routes else None
        age = row[2] if row else None
        if row is not None and (age is None or age <= REPORT_DAYS):
            continue                            # P still has a fresh path to T
        out.append({'dest': dest, 'via': call, 'gen': link['gen'], 'signed': link['signed'], 'age_d': age})
    return out


def pn_due(last, now: float) -> bool:
    return not isinstance(last, (int, float)) or isinstance(last, bool) or now - last >= PN_EVERY_S or last > now


def pn_text(s11, s12, fmt_day) -> str:
    """ the weekly sysop PN of stage 1 (English, as the other automatic notes), '' without a suggestion """
    if not s11 and not s12:
        return ''
    lines = ['NETX automatic mode, stage 1 (suggest): suggestions from what partners reported.',
             'Nothing was changed. The route audit shows them (rules B11/B12) and opens the draft.', '']
    for s in s11:
        lines.append(f"B11 {s['dest']} via {s['via']}: reported {s['rep_hops']} hops, own way via "
                     f"{s['own_via']} {s['own_hops']} hops (by {s['via']}, {fmt_day(s['gen'])}, "
                     f"{'signed' if s['signed'] else 'unsigned'})")
    for s in s12:
        lines.append(f"B12 {s['dest']} via {s['via']}: {s['via']} reports its link to {s['dest']} down and no "
                     f"fresh path ({fmt_day(s['gen'])}, {'signed' if s['signed'] else 'unsigned'})")
    if len(lines) > PN_LINES_MAX:
        lines = lines[:PN_LINES_MAX] + [f'... {len(lines) - PN_LINES_MAX} more in the route audit']
    lines += ['', 'Switch: BBS settings, "Exchange / reroute ...", NETX automatic mode.']
    return '\n'.join(lines)


def working(partners: dict):
    """ working(call) for b11: a configured partner, not blocked, with a known good session (the route audit's
        partners of bbs_routes_provider.analyse) """
    from core.statistics import bbs_routes_provider as br      # it imports the route audit: import late

    def ok(call) -> bool:
        info = (partners or {}).get(call)
        if not isinstance(info, dict) or not info.get('configured', True) or info.get('blocked'):
            return False
        return br.partner_alive(info)[1] is True
    return ok


# ---------------------------------------------------------------- stage 2 (3.6.2): apply B11 with limits
# constants on purpose (KOORDINATION>BBS-587 F2), named in the spec and the handbook
RUNS_APART_DAYS = 7         # the two signed runs of P received at least so far apart
SEEN_DAYS = 7               # the suggestion found in every check for so long
GAP_S = 2 * 3600.0          # no check for longer (a restart, a clock jump): the seen days start anew
PAUSE_DAYS = 30             # T after an undo
REFUSE_MAX = 3              # refused saves of T in a row -> T pauses PAUSE_DAYS
MAX_DAY = 1                 # changes in 24 h (rolling, undone ones too)
MAX_WEEK = 3                # changes in 7 days (rolling)
MAX_ACTIVE = 10             # changes active + kept
MAX_PER_PARTNER = 3         # changes active + kept per partner P
STUCK_H = 24                # a mail to T waits in P's queue so long (window open): undo at once
CHECK_DAYS = 7              # the self-check compares after so many days ...
CHECK_MAX_DAYS = 14         # ... or keeps after so many without MIN_TRIED_H tried hours
MIN_TRIED_H = 6
WORSE_FACTOR = 1.5          # undo if after > base * WORSE_FACTOR + WORSE_MIN
WORSE_MIN = 0.05
STORED_MAX = 50             # stored changes; the oldest finished ones go first
OPEN_STATES = ('active', 'kept')
STATES = ('active', 'kept', 'undone', 'by_hand')
UNDO_BY = ('sysop', 'self_check', 'switch_off')


def box_call(call, own: str, partners) -> bool:
    """ T may be a target of stage 2: a box call (the call rule of bbs_cfg_check, with a digit, no SSID; no
        distribution, region or '*'), not the own call and no configured partner """
    from bbs.bbs_cfg_check import check_call
    call = str(call or '')
    if not call or call != call.strip().upper() or any(c in call for c in '.*#@-'):
        return False
    if check_call(call, ssid=False)[1] or not any(c.isdigit() for c in call):
        return False
    return call != bbs_netx.base(own) and call not in {bbs_netx.base(p) for p in partners or ()}


def ruled_targets(fwd_cfg) -> set:
    """ every call in the pn_fwd_bbs_out of any partner (a rule of the sysop, or an own change) """
    out = set()
    for p_cfg in (fwd_cfg or {}).values():
        for call in (p_cfg or {}).get('pn_fwd_bbs_out') or ():
            out.add(str(call).strip().upper())
    return out


def own_min_hops(paths, dest: str, not_via: str, now: float, partners=None):
    """ the smallest hop count of the own paths to dest over any configured partner but not_via, seen in the last
        REPORT_DAYS (not the newest pair: a forged R: path cannot raise it); None without such a path """
    best = None
    for p in paths or ():
        via = bbs_netx.base(p.get('via') or '')
        if p.get('dest') != dest or p.get('loop') or via == not_via or (partners is not None and via not in partners):
            continue
        seen, hops = p.get('seen'), p.get('hops')
        if not _ts_ok(seen) or now - min(seen, now) > REPORT_DAYS * DAY or _num(hops) is None:
            continue
        best = hops if best is None else min(best, hops)
    return best


def basis(sug, rep, paths, fwd_cfg, own: str, now: float):
    """ the stage 2 basis of one B11 suggestion (3.6.2 "When"), the suggestion with 'own_min' or None:
        both runs of P signed, delivered by P (via == P), received RUNS_APART_DAYS apart, the newer in the last
        REPORT_DAYS; the smallest own way to T over another partner longer than hops_P + 1; T a box call in no
        rule of any partner """
    dest, call = sug.get('dest'), sug.get('via')
    if not box_call(dest, own, fwd_cfg) or dest in ruled_targets(fwd_cfg) or call not in (fwd_cfg or {}):
        return None
    entry = next((e for e in rep or () if e.get('call') == call), None)
    runs = (entry or {}).get('routes') or []
    if len(runs) < RUNS:
        return None
    runs = runs[:RUNS]
    if not all(r.get('signed') and r.get('via') == call and _ts_ok(r.get('received')) for r in runs):
        return None
    got = sorted(min(r['received'], now) for r in runs)     # a time in the future counts as now (fail closed)
    if got[-1] - got[0] < RUNS_APART_DAYS * DAY or now - got[-1] > REPORT_DAYS * DAY:
        return None
    hops_p = sug.get('rep_hops')
    if (fwd_cfg[call] or {}).get('noConnect'):
        return None
    hops_q = own_min_hops(paths, dest, call, now, {bbs_netx.base(c) for c in fwd_cfg})
    if _num(hops_p) is None or hops_p < 1 or hops_q is None or hops_q <= hops_p + 1:     # review F8: 0 hops
        return None
    return dict(sug, own_min=hops_q)


def seen_key(dest: str, call: str) -> str:
    return f'{dest}>{call}'


def seen_update(seen, keys, now: float, last_check, was_on: bool) -> dict:
    """ the first seen time per (T, P) key of the stage 2 checks: kept only while found in every check; anew after
        a gap of more than GAP_S, a clock moved back, or when stage 2 was not on at the last check """
    fresh = not was_on or not _ts_ok(last_check) or last_check > now or now - last_check > GAP_S
    seen = {} if fresh else dict(seen or {})
    return {k: (seen[k] if _ts_ok(seen.get(k)) and seen[k] <= now else now) for k in keys}


def _ago(ts, now: float) -> float:
    """ how long ago, a time in the future counting as now (fail closed: it stays in every window) """
    return max(0.0, now - ts) if _ts_ok(ts) else 0.0


def limits_ok(changes, call: str, now: float) -> str:
    """ '' or the limit that holds the next change of P back (rolling windows, 3.6.2) """
    made = [c for c in changes or ()]
    if sum(1 for c in made if _ago(c.get('ts'), now) < DAY) >= MAX_DAY:
        return 'day'
    if sum(1 for c in made if _ago(c.get('ts'), now) < 7 * DAY) >= MAX_WEEK:
        return 'week'
    open_ = [c for c in made if c.get('state') in OPEN_STATES]
    if len(open_) >= MAX_ACTIVE:
        return 'active'
    if sum(1 for c in open_ if c.get('partner') == call) >= MAX_PER_PARTNER:
        return 'partner'
    return ''


def paused(pauses, dest: str, now: float) -> bool:
    until = (pauses or {}).get(dest)
    return _ts_ok(until) and until > now


def pick(cands, seen, changes, pauses, now: float):
    """ the one change of this check (B11 order: fewest hops, then the call) or None """
    open_targets = {c.get('target') for c in changes or () if c.get('state') in OPEN_STATES}
    for c in sorted(cands or (), key=lambda x: (x['rep_hops'], x['dest'], x['via'])):
        first = (seen or {}).get(seen_key(c['dest'], c['via']))
        if not _ts_ok(first) or now - first < SEEN_DAYS * DAY:
            continue
        if c['dest'] in open_targets or paused(pauses, c['dest'], now) or limits_ok(changes, c['via'], now):
            continue
        return c
    return None


def rule_still(fwd_cfg, target: str, call: str) -> bool:
    """ the rule is as the change left it: T in P's list and in no other partner's list """
    if target not in [str(x).strip().upper() for x in ((fwd_cfg or {}).get(call) or {}).get('pn_fwd_bbs_out') or ()]:
        return False
    return not any(target in [str(x).strip().upper() for x in (p_cfg or {}).get('pn_fwd_bbs_out') or ()]
                   for other, p_cfg in (fwd_cfg or {}).items() if other != call)


def with_target(cfg: dict, target: str, call: str, add: bool):
    """ a copy of the BBS config with T added to / taken out of P's pn_fwd_bbs_out, None if P is gone """
    import copy
    new = copy.deepcopy(cfg)
    p_cfg = (new.get('fwd_bbs_cfg') or {}).get(call)
    if not isinstance(p_cfg, dict):
        return None
    rules = [str(x).strip().upper() for x in p_cfg.get('pn_fwd_bbs_out') or ()]
    rules = (rules + [target]) if add else [x for x in rules if x != target]
    p_cfg['pn_fwd_bbs_out'] = rules
    return new


def failed_share(tried) -> tuple:
    """ (tried hours, failed share 0..1 or None) of a (tried, failed) count """
    n, failed = tried
    return n, (failed / n if n else None)


def self_check(change, now: float, tried_since) -> tuple:
    """ the 7 day self-check of an active change: ('undo', 'worse') / ('keep', '') / ('', '') (wait).
        tried_since = (tried hours, failed hours) of P since the change """
    age = _ago(change.get('ts'), now)
    if age < CHECK_DAYS * DAY:
        return '', ''
    n, after = failed_share(tried_since)
    if n >= MIN_TRIED_H:
        base = change.get('base') if _share_ok(change.get('base')) else 0.0
        return ('undo', 'worse') if after > base * WORSE_FACTOR + WORSE_MIN else ('keep', '')
    return ('keep', '') if age >= CHECK_MAX_DAYS * DAY else ('', '')


def _share_ok(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1


def trim(changes) -> list:
    """ at most STORED_MAX, the oldest finished ones go first (open ones are never dropped) """
    changes = list(changes or ())
    while len(changes) > STORED_MAX:
        done = [c for c in changes if c.get('state') not in OPEN_STATES]
        if not done:
            break
        changes.remove(min(done, key=lambda c: c.get('ts') or 0))
    return changes


def change_rows(changes) -> list:
    """ the list of bbs.netx_state 'auto_changes', newest first """
    keys = ('id', 'ts', 'target', 'partner', 'state', 'reason', 'undo_ts', 'by')
    return [{k: c.get(k) for k in keys} for c in sorted(changes or (), key=lambda c: -(c.get('id') or 0))]


def set_pn(c, reason_text: str) -> str:
    return '\n'.join([
        'NETX automatic mode, stage 2 (apply with limits): a route was changed.', '',
        f"Mail to {c['dest']} now goes over {c['via']} (rule: BBS {c['dest']} at partner {c['via']}).",
        reason_text, '',
        'The box checks it: a mail to the target held in the queue for more than 24 h, or a worse reach of the '
        'partner after 7 days, undoes it.',
        'Undo by hand: BBS settings > Housekeeping > Exchange / reroute > Automatic changes ...'])


def undo_pn(rows, by: str) -> str:
    head = {'self_check': 'the self-check undid an automatic change.',
            'switch_off': 'stage 2 was switched off: the automatic changes were taken back.',
            'sysop': 'an automatic change was undone.'}[by]
    lines = [f'NETX automatic mode: {head}', '']
    for r in rows:
        lines.append(f"{r['target']} over {r['partner']}: {r.get('reason') or by}")
    lines += ['', 'Mails already in the queue of the partner stay there; the message center reroutes them.',
              'The target pauses for 30 days.']
    return '\n'.join(lines)


def lost_pn(broken: bool) -> str:
    what = 'was broken (set aside as .bad)' if broken else 'was missing'
    return '\n'.join([
        f'NETX automatic mode, stage 2: the state file {FILE_NAME} {what}. Stage 2 starts empty.',
        'The list of automatic changes is lost; the rules of the partners still show them (the security audit '
        "lines 'bbs_route_auto_set' name them). Check pn_fwd_bbs_out of the partners."])


def undo_failed_pn(rows) -> str:
    """ review F5: switched off, but the config refused the undo (the whole BBS config does not pass its check) """
    lines = ['NETX automatic mode: stage 2 is off, but these automatic changes could not be taken back (the BBS '
             'config does not pass its check). The box tries again every hour.', '']
    lines += [f"{r['target']} over {r['partner']} (change {r['id']})" for r in rows]
    lines += ['', 'Check the BBS settings, or take the targets out of pn_fwd_bbs_out of the partners by hand.']
    return '\n'.join(lines)


def save_failed_pn() -> str:
    """ review F3: the state file could not be written - stage 2 changes no route until it can """
    return '\n'.join([
        f'NETX automatic mode, stage 2: the state file {FILE_NAME} could not be written (see the BBS log). Stage 2 '
        'changes no route until it can be written again; the self-check and the undo keep running.'])


# ---------------------------------------------------------------- state (data/netx_auto.json)
def _ts_ok(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _call_ok(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 10 and value.isalnum() and value == value.upper()


def _clean_change(c):
    if not isinstance(c, dict) or not _num(c.get('id')) or not _ts_ok(c.get('ts')):
        return None
    if not _call_ok(c.get('target')) or not _call_ok(c.get('partner')) or c.get('state') not in STATES:
        return None
    out = {'id': c['id'], 'ts': float(c['ts']), 'target': c['target'], 'partner': c['partner'], 'state': c['state'],
           'base': float(c['base']) if _share_ok(c.get('base')) else None,
           'reason': str(c.get('reason') or '')[:40], 'by': c.get('by') if c.get('by') in UNDO_BY else '',
           'stuck_s': float(c['stuck_s']) if _ts_ok(c.get('stuck_s')) else 0.0,
           'undo_ts': float(c['undo_ts']) if _ts_ok(c.get('undo_ts')) else None}
    return out


def _clean(data) -> dict:
    """ the known keys with valid values only: pn_ts (stage 1 PN), s2_on / check_ts (stage 2 at the last check),
        seen {'T>P': first seen}, pauses {T: until}, refused {T: [n, last, logged]}, changes [...], next_id """
    data = data if isinstance(data, dict) else {}
    out = {}
    for key in ('pn_ts', 'check_ts'):
        if _ts_ok(data.get(key)):
            out[key] = float(data[key])
    if data.get('s2_on') is True:
        out['s2_on'] = True
    seen = data.get('seen')
    if isinstance(seen, dict):
        out['seen'] = {k: float(v) for k, v in list(seen.items())[:PARTNERS_MAX * 4]
                       if isinstance(k, str) and '>' in k and len(k) <= 21 and _ts_ok(v)}
    pauses = data.get('pauses')
    if isinstance(pauses, dict):
        out['pauses'] = {k: float(v) for k, v in list(pauses.items())[:STORED_MAX * 4] if _call_ok(k) and _ts_ok(v)}
    refused = data.get('refused')
    if isinstance(refused, dict):
        out['refused'] = {k: [int(v[0]), float(v[1]), float(v[2])] for k, v in list(refused.items())[:STORED_MAX]
                          if _call_ok(k) and isinstance(v, (list, tuple)) and len(v) == 3 and _num(v[0]) is not None
                          and _ts_ok(v[1]) and _ts_ok(v[2])}
    changes = data.get('changes')
    if isinstance(changes, list):
        out['changes'] = trim([c for c in (_clean_change(x) for x in changes[:STORED_MAX * 2]) if c])
    nid = _num(data.get('next_id'))
    if nid is not None and nid > 0:
        out['next_id'] = nid
    return out


class AutoState:
    def __init__(self, folder: str, persist: bool = True):
        self._path = os.path.join(folder, FILE_NAME)
        self._persist = persist
        self._lock = threading.Lock()
        self._save_lock = threading.Lock()          # review F4: one writer of the file at a time
        self._data = {}
        self.load_status = 'ok'     # 'missing' / 'broken' at the start (stage 2: one sysop PN, 3.6.2 Restart)
        if persist:
            self._load()

    def _load(self):
        try:
            with open(self._path, encoding='utf-8') as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raise ValueError('not an object')
            self._data = _clean(raw)
        except FileNotFoundError:
            self._data, self.load_status = {}, 'missing'
        except (OSError, ValueError) as ex:
            BBS_LOG.warning(LOG_TAG + f'{FILE_NAME} not read, set aside as .bad, starting empty: {ex!r}')
            self._data, self.load_status = {}, 'broken'
            try:
                os.replace(self._path, self._path + '.bad')
            except OSError:
                pass                        # it stays; the next save writes over it

    def data(self) -> dict:
        """ a copy of the whole state (the stage 2 check works on it and puts it back with update) """
        import copy
        with self._lock:
            return copy.deepcopy(self._data)

    def update(self, data: dict):
        with self._lock:
            self._data = _clean(data)


    def get(self, key: str):
        with self._lock:
            return self._data.get(key)

    def set(self, key: str, value):
        with self._lock:
            self._data = _clean(dict(self._data, **{key: value}))

    def save(self) -> bool:
        if not self._persist:
            return True
        with self._save_lock:
            # review F4: the newest state under one writer, a temp file of its own (mkstemp: 0600), fsync before
            # the replace - two threads never write the same temp file, a power cut leaves the old or the new file
            with self._lock:
                text = json.dumps(dict(self._data, v=1), sort_keys=True)
            folder = os.path.dirname(self._path) or '.'
            tmp = ''
            try:
                os.makedirs(folder, exist_ok=True)
                fd, tmp = tempfile.mkstemp(prefix=FILE_NAME + '.', suffix='.tmp', dir=folder)
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                os.chmod(tmp, FILE_MODE)
                os.replace(tmp, self._path)
                return True
            except OSError as ex:
                BBS_LOG.error(LOG_TAG + f'{FILE_NAME} not written: {ex!r}')
                try:
                    if tmp:
                        os.remove(tmp)
                except OSError:
                    pass                        # nothing left to clean up: the old file stays as it was
                return False
