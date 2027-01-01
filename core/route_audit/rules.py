"""
    PoPT - route audit rules (PRIO 73 R6, planung/ROUTEN_AUDIT/PLAN.md §5, spec doc/specs/route_audit_spec.txt
    section 6). Pure functions, no Tk, no I/O, no writes: every rule reads the data the engine collected and
    returns suggestions. A suggestion never changes anything (R6 is read only; taking one over comes in R7).

    data = {route_kind: {'routes': [row, ...] (ROUTE_COLUMNS, the last window_days), 'facts': {...}}}
    rule(data, now, cfg) -> [Suggestion]

    Rules of R6:
      A1  ax25    station connected over digis, but heard direct within a1_direct_days        risk medium
      A2  ax25    a connect path with >= a2_min_tries tries and < a2_bad_pct % ok, another path to the same
                  station (same port) with >= a2_good_min tries and >= a2_good_pct % ok           risk low
      A3  ax25    a digi of a used connect path not heard for a3_dead_days (MH and every heard path) risk low
      N1  netrom  the best route to a destination changed >= n1_changes times in 24 h            risk medium
      N3  netrom  route_check says 'dead' for a pair for >= n3_dead_h hours and it is not blocked risk medium
      N4  netrom  a neighbour took part in >= n4_changes best route changes at >= n4_dests destinations
                  within 24 h (facts 'suspects')                                                risk high
      N5  netrom  a destination's best route changed >= n5_changes times in 24 h only between two
                  neighbours whose quality differs by < n5_diff_pct % (facts 'pingpong')         risk high
    N4/N5 act on the whole network: hint and jump to the routing window only, never a take-over.
      P1  aprs    own beacon path asks for more hops than needed: more than p1_max_hops in all and more
                  than the own echo came back over (no echo: rule of thumb, fixed 1, mobile 2) risk medium
      P2  aprs    a digi carries more than p2_share_pct % of the RF paths of 24 h and was not heard
                  for p2_silent_min minutes                                                     risk low
    P1 is a hint only (the beacon is sending behaviour, PLAN F-decision): never a take-over.
      B1  bbs     (a) a destination not seen over any path for b1_path_days, (b) a partner without a good
                  session for b1_partner_days and with entries waiting, (c) no path to a destination over a
                  partner that is still configured                                               risk low
      B2  bbs     the newest path to a destination is costly: more than b2_max_hops hops, or >= b2_gain hops more
                  than a path over another configured partner                                     risk medium
      B3  bbs     a loop: a foreign call twice in a path seen within window_days, one per destination (hint
                  only; paths with the own box are hidden, BBS-215)                                risk low
      B4  bbs     a partner forwards badly: errors for b4_err_h hours, or the last session failed and is
                  older than b4_err_h, or < b4_bad_pct % ok at >= b4_min_tries of the last sessions (since the
                  start of the BBS)                                                              risk medium
      B5  bbs     the queue of a partner is stuck: an open entry older than b5_queue_h hours, an entry with
                  >= b5_tries tries, or more than b5_queue_n open entries (hint)                  risk low
    R71 (PRIO 101 c, DEV-BBS by the owner exception of KOORDINATION>BBS-402; hints only, never a take-over):
      B6  bbs     a partner suggestion of the BBS (58c: 'direct', 'second', 'partner_bad'), the same list and
                  the same quiet state (declined 91 days, accepted) as in the forward settings     risk low
      B7  bbs     a member of a confirmed bulletin group got no bulletin over the other members for 30 days risk low
      B8  bbs     PN balance (58d): every partner with the switch is down (medium), or a partner with the
                  switch was never measured (low)
      B9  bbs     mails from a partner take b9_slow_h hours or more to us (median of the 58c edge partner ->
                  own box, 30 days, at least b9_min_n mails)                                     risk low
      B10 bbs     a finished FWDNEG negotiation waits for the sysop for b10_wait_h hours        risk low
    B6-B10 name the box and the partner they are about in params['box'] / params['partner'] ('' if none).
    R83 A6 (bbs_netx.md 3.5/3.6, NETX automatic mode stage 1; the logic in bbs/bbs_netx_auto):
      B11 bbs     shorter reported way: a working partner P reports a BBS T in its last 2 NETX runs (30 days) with
                  hops_P, the own newest way to T goes via another partner with more than hops_P + 1 hops;
                  draft "T via P"                                                                 risk medium
      B12 bbs     dead way: we send T via P, P's newest links run has its link to T down and no fresh path to T
                  (hint)                                                                          risk low
    B11/B12 need the section 'reported' of the BBS source (only at route_auto >= 1); the reporter, its date and
    whether the report was signed are in the reason.
    BBS data: facts['source'] of core/statistics/bbs_routes_provider (analyse() is shared with its table).
    B1b/B1c/B2/B4 carry 'apply' drafts (PRIO 87 R7, user decision N146): the BBS dialog opens prefilled, the
    sysop checks and saves himself; nothing is changed here.
"""
import hashlib
import time
from dataclasses import dataclass, field
from typing import Optional

from core.statistics.provider import ROUTE_COLUMNS

COL = {c: i for i, c in enumerate(ROUTE_COLUMNS)}
DAY = 86400.0
RISKS = ('low', 'medium', 'high')
DEFAULTS = {
    'window_days': 30,          # routes() window the rules read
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


@dataclass
class Suggestion:
    id: str                         # stable: rule + what it is about (same situation -> same id)
    kind: str                       # 'ax25' | 'aprs' | 'netrom' | 'bbs'
    rule: str                       # 'A1', ...
    title_key: str
    params: dict
    reason_key: str
    reason_params: dict
    benefit_key: str
    risk: str                       # 'low' | 'medium' | 'high'
    target: tuple = ()              # (owner window, key) to jump to
    basis: tuple = ()               # what the reason rests on; hidden until it changes (PLAN F4)
    apply: Optional[dict] = None    # R7: {'owner', 'action', 'args', 'undo_hint_key'}; None in R6
    since: Optional[float] = None
    evidence: list = field(default_factory=list)    # [(time, text_key, params)]
    # KOORDINATION>BBS-296 ('resolved'): the time of the newest incident the suggestion rests on, where it is not
    # since (B3: since is the oldest path with the loop, last the newest)
    last: Optional[float] = None

    @property
    def incident(self) -> Optional[float]:
        """ the newest incident (engine.is_resolved): last, else the newest evidence time, else since; None: only a
            change of the basis brings a resolved suggestion back """
        times = [ev[0] for ev in self.evidence or () if ev and isinstance(ev[0], (int, float))
                 and not isinstance(ev[0], bool)]
        for value in ([self.last] if self.last is not None else []) + ([max(times)] if times else []) + [self.since]:
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        return None

    @property
    def basis_sig(self) -> str:
        return hashlib.sha1(repr(self.basis).encode('utf-8', 'replace')).hexdigest()[:16]


def settings(cfg=None) -> dict:
    """ thresholds: DEFAULTS overlaid with cfg, clamped to LIMITS """
    out = dict(DEFAULTS)
    for key, (low, high) in LIMITS.items():
        try:
            out[key] = min(high, max(low, int((cfg or {}).get(key, out[key]))))
        except (TypeError, ValueError):
            pass                                    # not a number: keep the default
    return out


def _rows(data, kind):
    return [r for r in ((data or {}).get(kind) or {}).get('routes') or [] if isinstance(r, (list, tuple))]


def _facts(data, kind) -> dict:
    facts = ((data or {}).get(kind) or {}).get('facts')
    return facts if isinstance(facts, dict) else {}


def _get(row, name, default=None):
    idx = COL[name]
    return row[idx] if len(row) > idx else default


def _num(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _pct(ok, tries) -> int:
    return int(round(100.0 * ok / tries)) if tries else 0


def _path(row) -> tuple:
    return tuple(str(h) for h in (_get(row, 'path') or ()))


def _ax25_groups(rows) -> dict:
    """ {(target, port): [row, ...]} """
    out = {}
    for row in rows:
        out.setdefault((str(_get(row, 'target', '')), str(_get(row, 'port', '') or '')), []).append(row)
    return out


# R83 B13 (PLAN 5.3, N73/N146): the drafts of AX.25 and NET/ROM - data only, nothing is written here; the GUI opens
# the owner's window prefilled (gui/route_audit/take_over.py), the user confirms there
def _port_id(port):
    """ the port id of the provider's port column ('1 AXIP' -> 1), None when it has none """
    head = str(port or '').strip().split(' ')[0]
    return int(head) if head.isdigit() else None


def _connect_draft(target, port, path) -> dict:
    """ the connect dialog prefilled (A1 direct: path ''); saved as a favourite it is the default way """
    via = [h for h in str(path or '').split(',') if h and h != '-']
    return {'owner': 'connect', 'action': 'connect_draft',
            'args': {'target': str(target), 'port': _port_id(port), 'via': via}, 'undo_hint_key': 'ra_s_ax_undo'}


def _lock_draft(dest, nbr='') -> dict:
    """ the routing window, tab Check, the way chosen; "Lock" (routing.check_block) stays with the sysop """
    return {'owner': 'routing', 'action': 'lock_draft', 'args': {'dest': str(dest), 'nbr': str(nbr or '')},
            'undo_hint_key': 'ra_s_nr_undo'}


# ---------------------------------------------------------------- AX.25
def rule_a1(data, now, cfg):
    c = settings(cfg)
    out = []
    for (target, port), rows in _ax25_groups(_rows(data, 'ax25')).items():
        direct = [r for r in rows if not _path(r)]
        heard = max((_get(r, 'heard') or 0 for r in direct), default=0)
        if not heard or now - heard > c['a1_direct_days'] * DAY:
            continue
        via = [r for r in rows if _path(r) and _num(_get(r, 'connects'))]
        direct_tries = sum(_num(_get(r, 'connects')) for r in direct)
        via_tries = sum(_num(_get(r, 'connects')) for r in via)
        if not via or via_tries <= direct_tries:
            continue
        best = max(via, key=lambda r: _num(_get(r, 'connects')))
        path = ','.join(_path(best))
        out.append(Suggestion(
            id=f'A1|ax25|{target}|{port}', kind='ax25', rule='A1', title_key='ra_s_a1',
            params={'target': target, 'port': port, 'path': path},
            reason_key='ra_s_a1_reason',
            reason_params={'target': target, 'n': via_tries, 'path': path, 'days': c['a1_direct_days']},
            benefit_key='ra_s_a1_benefit', risk='medium', target=('connect', target),
            basis=('A1', target, port, tuple(sorted(','.join(_path(r)) for r in via))), since=heard,
            apply=_connect_draft(target, port, ''),
            evidence=[(heard, 'ra_s_ev_heard_direct', {'target': target})]))
    return out


def rule_a2(data, now, cfg):
    c = settings(cfg)
    out = []
    for (target, port), rows in _ax25_groups(_rows(data, 'ax25')).items():
        bad, good = [], []
        for r in rows:
            tries, ok = _num(_get(r, 'connects')), _num(_get(r, 'ok'))
            if tries >= c['a2_min_tries'] and _pct(ok, tries) < c['a2_bad_pct']:
                bad.append(r)
            elif tries >= c['a2_good_min'] and _pct(ok, tries) >= c['a2_good_pct']:
                good.append(r)
        if not bad or not good:
            continue
        best = max(good, key=lambda r: (_pct(_num(_get(r, 'ok')), _num(_get(r, 'connects'))),
                                        _num(_get(r, 'connects'))))
        for r in bad:
            tries, ok = _num(_get(r, 'connects')), _num(_get(r, 'ok'))
            path = ','.join(_path(r)) or '-'
            alt = ','.join(_path(best)) or '-'
            out.append(Suggestion(
                id=f'A2|ax25|{target}|{port}|{path}', kind='ax25', rule='A2', title_key='ra_s_a2',
                params={'target': target, 'port': port, 'path': path, 'alt': alt},
                reason_key='ra_s_a2_reason',
                reason_params={'target': target, 'path': path, 'ok': ok, 'n': tries, 'alt': alt,
                               'alt_pct': _pct(_num(_get(best, 'ok')), _num(_get(best, 'connects')))},
                benefit_key='ra_s_a2_benefit', risk='low', target=('connect', target),
                basis=('A2', target, port, path, alt), since=_get(r, 'last'),
                apply=_connect_draft(target, port, alt)))
    return out


def rule_a3(data, now, cfg):
    c = settings(cfg)
    rows = _rows(data, 'ax25')
    last_heard = {}
    for call, ts in (_facts(data, 'ax25').get('last_heard') or {}).items():
        last_heard[str(call)] = max(last_heard.get(str(call), 0.0), float(ts or 0.0))
    for r in rows:                                  # a digi in any heard path was alive then
        heard = float(_get(r, 'heard') or 0.0)
        for hop in _path(r):
            if heard > last_heard.get(hop, 0.0):
                last_heard[hop] = heard
    used = {}
    for r in rows:
        if _num(_get(r, 'connects')) and _path(r):
            for hop in _path(r):
                used.setdefault(hop, set()).add(str(_get(r, 'target', '')))
    out = []
    for hop, targets in sorted(used.items()):
        seen = last_heard.get(hop)
        if not seen:                                # never heard: unknown, not dead
            continue
        days = int((now - seen) // DAY)
        if days < c['a3_dead_days']:
            continue
        out.append(Suggestion(
            id=f'A3|ax25|{hop}', kind='ax25', rule='A3', title_key='ra_s_a3', params={'digi': hop},
            reason_key='ra_s_a3_reason', reason_params={'digi': hop, 'days': days, 'n': len(targets)},
            benefit_key='ra_s_a3_benefit', risk='low', target=('mh', hop),
            basis=('A3', hop, tuple(sorted(targets))), since=seen))
    return out


# ---------------------------------------------------------------- NET/ROM
def rule_n1(data, now, cfg):
    c = settings(cfg)
    out = []
    for dest, n in sorted((_facts(data, 'netrom').get('best_changes_24h') or {}).items()):
        n = _num(n)
        if n < c['n1_changes']:
            continue
        out.append(Suggestion(
            id=f'N1|netrom|{dest}', kind='netrom', rule='N1', title_key='ra_s_n1', params={'dest': dest},
            reason_key='ra_s_n1_reason', reason_params={'dest': dest, 'n': n}, benefit_key='ra_s_n1_benefit',
            risk='medium', target=('routing', dest), basis=('N1', dest), apply=_lock_draft(dest)))
    return out


def rule_n3(data, now, cfg):
    """ facts['check'] = {'dest|nbr': state} or {'dest|nbr': {'state', 'since', 'blocked'}}; without 'since'
    the pair is not old enough to tell (no suggestion), a blocked pair needs none """
    c = settings(cfg)
    out = []
    for key, info in sorted((_facts(data, 'netrom').get('check') or {}).items()):
        if isinstance(info, dict):
            state, since, blocked = info.get('state'), info.get('since'), bool(info.get('blocked'))
        else:
            state, since, blocked = info, None, False
        if state != 'dead' or blocked or not since:
            continue
        hours = int((now - float(since)) // 3600)
        if hours < c['n3_dead_h']:
            continue
        dest, _sep, nbr = str(key).partition('|')
        out.append(Suggestion(
            id=f'N3|netrom|{dest}|{nbr}', kind='netrom', rule='N3', title_key='ra_s_n3',
            params={'dest': dest, 'nbr': nbr}, reason_key='ra_s_n3_reason',
            reason_params={'dest': dest, 'nbr': nbr, 'h': hours}, benefit_key='ra_s_n3_benefit', risk='medium',
            target=('routing', dest), basis=('N3', dest, nbr), since=float(since), apply=_lock_draft(dest, nbr)))
    return out


def rule_n4(data, now, cfg):
    """ facts['suspects'] = {neighbour: {'changes': n, 'dests': m}} (best changes of the last 24 h the
    neighbour took part in, from or to it; DEV-NetRom) """
    c = settings(cfg)
    out = []
    for nbr, info in sorted((_facts(data, 'netrom').get('suspects') or {}).items()):
        if not isinstance(info, dict):
            continue
        n, m = _num(info.get('changes')), _num(info.get('dests'))
        if n < c['n4_changes'] or m < c['n4_dests']:
            continue
        out.append(Suggestion(
            id=f'N4|netrom|{nbr}', kind='netrom', rule='N4', title_key='ra_s_n4', params={'nbr': nbr},
            reason_key='ra_s_n4_reason', reason_params={'nbr': nbr, 'n': n, 'm': m}, benefit_key='ra_s_n4_benefit',
            risk='high', target=('routing', nbr), basis=('N4', nbr)))
    return out


def rule_n5(data, now, cfg):
    """ facts['pingpong'] = [{'dest', 'a', 'qa', 'b', 'qb', 'changes'}]: destinations whose changes of the last
    24 h ran only between the neighbours a and b, with their quality now (0..255) """
    c = settings(cfg)
    out = []
    for item in (_facts(data, 'netrom').get('pingpong') or []):
        if not isinstance(item, dict):
            continue
        dest, a, b = str(item.get('dest', '')), str(item.get('a', '')), str(item.get('b', ''))
        qa, qb, n = _num(item.get('qa')), _num(item.get('qb')), _num(item.get('changes'))
        top = max(qa, qb)
        if not dest or n < c['n5_changes'] or top <= 0:
            continue
        diff = int(round(100.0 * abs(qa - qb) / top))
        if diff >= c['n5_diff_pct']:
            continue
        pair = tuple(sorted((a, b)))
        out.append(Suggestion(
            id=f'N5|netrom|{dest}', kind='netrom', rule='N5', title_key='ra_s_n5',
            params={'dest': dest, 'a': pair[0], 'b': pair[1]}, reason_key='ra_s_n5_reason',
            reason_params={'dest': dest, 'a': pair[0], 'b': pair[1], 'n': n, 'diff': diff},
            benefit_key='ra_s_n5_benefit', risk='high', target=('routing', dest), basis=('N5', dest) + pair))
    return out


def rule_p1(data, now, cfg):
    """ facts['own_beacon_paths'] = [{'call', 'port', 'path', 'hops', 'echo_hops', 'fixed'}] (DEV-APRS R4) """
    c = settings(cfg)
    out = []
    for item in (_facts(data, 'aprs').get('own_beacon_paths') or []):
        if not isinstance(item, dict):
            continue
        call, port, path = str(item.get('call', '')), str(item.get('port', '')), str(item.get('path', ''))
        hops, echo = _num(item.get('hops')), item.get('echo_hops')
        if echo is not None:
            need, basis_key = max(1, _num(echo)), 'echo'
        else:
            need, basis_key = (1 if item.get('fixed') else 2), 'rule'
        if not call or hops <= c['p1_max_hops'] or hops <= need:
            continue
        out.append(Suggestion(
            id=f'P1|aprs|{call}|{port}', kind='aprs', rule='P1', title_key='ra_s_p1',
            params={'call': call, 'port': port}, reason_key=f'ra_s_p1_reason_{basis_key}',
            reason_params={'path': path, 'hops': hops, 'need': need}, benefit_key='ra_s_p1_benefit',
            risk='medium', target=('aprs_settings', call), basis=('P1', call, port, path, need)))
    return out


def rule_p2(data, now, cfg):
    """ facts['digi_share'] = {digi: share 0..1 of the RF paths of 24 h}, facts['digi_last'] = {digi: epoch} """
    c = settings(cfg)
    facts = _facts(data, 'aprs')
    last = facts.get('digi_last') or {}
    out = []
    for digi, share in sorted((facts.get('digi_share') or {}).items()):
        try:
            pct = int(round(float(share) * 100))
            seen = float(last[digi])
        except (KeyError, TypeError, ValueError):
            continue                        # share or last heard unknown: no suggestion
        silent = int((now - seen) // 60)
        if pct <= c['p2_share_pct'] or silent < c['p2_silent_min']:
            continue
        out.append(Suggestion(
            id=f'P2|aprs|{digi}', kind='aprs', rule='P2', title_key='ra_s_p2', params={'digi': digi},
            reason_key='ra_s_p2_reason', reason_params={'digi': digi, 'pct': pct, 'min': silent},
            benefit_key='ra_s_p2_benefit', risk='low', target=('aprs', digi), basis=('P2', digi, seen),
            since=seen))
    return out



# ---------------------------------------------------------------- BBS (PRIO 87)
def _bbs_res(data, now, cfg):
    """ (provider module, analyse() of the BBS source with the thresholds or None without a source) """
    from core.statistics import bbs_routes_provider as br      # it imports this module: import late
    src = _facts(data, 'bbs').get('source')
    return br, (br.analyse(src, now, settings(cfg)) if isinstance(src, dict) else None)


def _configured(res, call) -> bool:
    return bool(res['partners'].get(call, {}).get('configured', call in res['partners']))


def _alt_partner(res, call, dests):
    """ the configured partner (not call) that knows most of dests, '' if none """
    score = {}
    for p in res['pairs']:
        if p['via'] != call and p['dest'] in dests and _configured(res, p['via']) and p['state'] != 'loop':
            score[p['via']] = score.get(p['via'], 0) + 1
    return max(sorted(score), key=lambda c: score[c]) if score else ''


def _pause(call) -> dict:
    return {'owner': 'bbs', 'action': 'pause_partner', 'args': {'partner': call}, 'undo_hint_key': 'ra_s_b_undo'}


def _route_rule(dest, region, partner) -> dict:
    return {'owner': 'bbs', 'action': 'route_rule', 'args': {'dest': dest, 'region': region, 'partner': partner},
            'undo_hint_key': 'ra_s_b_undo'}


def _base(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def rule_b1(data, now, cfg):
    br, res = _bbs_res(data, now, cfg)
    if res is None:
        return []
    c = settings(cfg)
    out = []
    by_dest = {}
    for p in res['pairs']:
        by_dest.setdefault(p['dest'], []).append(p)
    for dest, pairs in sorted(by_dest.items()):
        seen = max((p['seen'] for p in pairs if p['seen'] is not None), default=None)
        if seen is not None and now - seen >= c['b1_path_days'] * DAY:
            days = int((now - seen) // DAY)
            out.append(Suggestion(
                id=f'B1|bbs|{dest}|old', kind='bbs', rule='B1', title_key='ra_s_b1a', params={'dest': dest},
                reason_key='ra_s_b1a_reason', reason_params={'dest': dest, 'days': days},
                benefit_key='ra_s_b1a_benefit', risk='low', target=('route_audit', dest),
                basis=('B1a', dest, seen), since=seen))
        # PRIO 125: a pair via == dest is the box itself as a former direct partner (old R: lines), no path
        # over another box - no B1c (and no sysop report to the box about the way to itself)
        others = {p['via'] for p in pairs if _base(p['via']) != _base(dest)}
        if others and not any(p['configured'] for p in pairs):
            vias = ','.join(sorted(others))
            region = next((p['region'] for p in pairs if p['region']), '')
            out.append(Suggestion(
                id=f'B1|bbs|{dest}|gone', kind='bbs', rule='B1', title_key='ra_s_b1c', params={'dest': dest},
                reason_key='ra_s_b1c_reason', reason_params={'dest': dest, 'via': vias},
                benefit_key='ra_s_b1c_benefit', risk='low', target=('bbs_fwd', dest),
                basis=('B1c', dest, vias), apply=_route_rule(dest, region, _alt_partner(res, '', {dest}))))
    for call in sorted(res['partners']):
        info, q = res['partners'][call], res['queue'].get(call, {})
        if not _configured(res, call) or not br.partner_dead(info, q, now, c['b1_partner_days']):
            continue
        ref, _alive = br.partner_alive(info)
        days = int((now - ref) // DAY)
        out.append(Suggestion(
            id=f'B1|bbs|{call}|partner', kind='bbs', rule='B1', title_key='ra_s_b1b', params={'partner': call},
            reason_key='ra_s_b1b_reason', reason_params={'partner': call, 'days': days, 'n': _num(q.get('open'))},
            benefit_key='ra_s_b1b_benefit', risk='low', target=('bbs_fwd', call), basis=('B1b', call, ref),
            since=ref, apply=_pause(call)))
    return out


def rule_b2(data, now, cfg):
    _br, res = _bbs_res(data, now, cfg)
    if res is None:
        return []
    c = settings(cfg)
    newest = {}
    for p in res['pairs']:
        if p['state'] == 'loop' or not p['configured']:
            continue
        cur = newest.get(p['dest'])
        if cur is None or (p['seen'] or 0) > (cur['seen'] or 0):
            newest[p['dest']] = p
    out = []
    for dest, p in sorted(newest.items()):
        if p['state'] != 'costly':
            continue
        alt = ''
        if p['other_best'] is not None and p['hops'] - p['other_best'] >= c['b2_gain']:
            alt = next((q['via'] for q in sorted(res['pairs'], key=lambda q: (q['hops'], q['via']))
                        if q['dest'] == dest and q['via'] != p['via'] and q['configured']
                        and q['state'] != 'loop'), '')
        key = 'ra_s_b2_reason_alt' if alt else 'ra_s_b2_reason_long'
        out.append(Suggestion(
            id=f'B2|bbs|{dest}|{p["via"]}', kind='bbs', rule='B2', title_key='ra_s_b2',
            params={'dest': dest, 'via': p['via']}, reason_key=key,
            reason_params={'dest': dest, 'via': p['via'], 'hops': p['hops'], 'alt': alt,
                           'alt_hops': p['other_best'] if alt else '', 'max': c['b2_max_hops'],
                           'path': _br.flow_text(p['path'])},
            benefit_key='ra_s_b2_benefit', risk='medium', target=('route_audit', dest),
            basis=('B2', dest, p['via'], p['hops'], alt), since=p['seen'],
            apply=_route_rule(dest, p['region'], alt) if alt else None))
    return out


def rule_b3(data, now, cfg):
    """ KOORDINATION>BBS-214/215: a foreign box twice in a path seen within window_days, one suggestion per
        destination (the newest path as example, the count of paths). Paths with the own box never (bbs_routes
        hides them: learned before R79, today impossible - the BID table refuses a mail we had). Risk low: our
        forward is fine, the foreign box took the mail twice (a new BID or no BID check there). """
    br, res = _bbs_res(data, now, cfg)
    if res is None:
        return []
    c = settings(cfg)
    groups = {}
    for p in res['paths']:
        if br.recent_loop(p, now, c):
            groups.setdefault(p['dest'], []).append(p)
    out = []
    for dest in sorted(groups):
        items = sorted(groups[dest], key=lambda p: (-(p['seen'] or 0), br.path_id(p['path'])))
        newest, n = items[0], len(items)
        boxes = sorted({call for p in items for call in br.twice(p['path'])})
        params = {'dest': dest, 'path': br.flow_text(newest['path']), 'box': ', '.join(boxes), 'n': n}
        out.append(Suggestion(
            id=f'B3|bbs|{dest}', kind='bbs', rule='B3', title_key='ra_s_b3', params={'dest': dest},
            reason_key='ra_s_b3_reason' if n == 1 else 'ra_s_b3_reason_n', reason_params=params,
            benefit_key='ra_s_b3_benefit', risk='low', target=('route_audit', dest),
            basis=('B3', dest) + tuple(boxes), since=min(p['seen'] for p in items),
            last=max(p['seen'] for p in items)))    # BBS-296: a newer path with the loop is a new incident
    return out


def rule_b4(data, now, cfg):
    br, res = _bbs_res(data, now, cfg)
    if res is None:
        return []
    c = settings(cfg)
    out = []
    for call in sorted(res['partners']):
        info = res['partners'][call]
        if not _configured(res, call):
            continue
        limit = c['b4_err_h'] * 3600
        since, last = br.epoch(info.get('fail_since')), br.epoch(info.get('last_ts'))
        rate = br.pct(info.get('ok'), info.get('tries'))
        if _num(info.get('errors')) > 0 and since is not None and now - since >= limit:
            key, params, basis = 'ra_s_b4_reason_err', {'h': int((now - since) // 3600)}, ('err', since)
        elif info.get('last_ok') is False and last is not None and now - last >= limit:
            key, params, basis = 'ra_s_b4_reason_last', {'h': int((now - last) // 3600)}, ('last', last)
        elif rate is not None and _num(info.get('tries')) >= c['b4_min_tries'] and rate < c['b4_bad_pct']:
            key, params, basis = 'ra_s_b4_reason_pct', {'pct': rate, 'n': _num(info.get('tries'))}, ('pct',)
        else:
            continue
        dests = {p['dest'] for p in res['pairs'] if p['via'] == call}
        alt = _alt_partner(res, call, dests)
        params.update(partner=call, alt=alt)
        out.append(Suggestion(
            id=f'B4|bbs|{call}', kind='bbs', rule='B4', title_key='ra_s_b4', params={'partner': call},
            reason_key=key, reason_params=params,
            benefit_key='ra_s_b4_benefit_alt' if alt else 'ra_s_b4_benefit', risk='medium',
            target=('bbs_fwd', call), basis=('B4', call) + basis + (alt,), since=since or last,
            apply=_pause(call)))
    return out


def rule_b5(data, now, cfg):
    br, res = _bbs_res(data, now, cfg)
    if res is None:
        return []
    c = settings(cfg)
    out = []
    for call in sorted(res['queue']):
        q = res['queue'][call]
        n, oldest, tries = _num(q.get('open')), br.epoch(q.get('oldest')), _num(q.get('max_try'))
        if n <= 0:
            continue
        if oldest is not None and now - oldest >= c['b5_queue_h'] * 3600:
            key, params = 'ra_s_b5_reason_age', {'h': int((now - oldest) // 3600)}
        elif tries >= c['b5_tries']:
            key, params = 'ra_s_b5_reason_try', {'tries': tries}
        elif n > c['b5_queue_n']:
            key, params = 'ra_s_b5_reason_n', {}
        else:
            continue
        params.update(partner=call, n=n)
        out.append(Suggestion(
            id=f'B5|bbs|{call}', kind='bbs', rule='B5', title_key='ra_s_b5', params={'partner': call},
            reason_key=key, reason_params=params, benefit_key='ra_s_b5_benefit', risk='low',
            target=('bbs_fwd', call), basis=('B5', call, key), since=oldest))
    return out


# ---------------------------------------------------------------- BBS forward network (R71, PRIO 101 c)
def _bn_src(data) -> dict:
    src = _facts(data, 'bbs').get('source')
    return src if isinstance(src, dict) else {}


def _bn_rows(src, key) -> list:
    return [r for r in (src.get(key) or ()) if isinstance(r, dict)]


def _bn_call(value) -> str:
    return str(value or '').strip().upper()


def _bn_net(rule, ident, box, partner, title, reason, rparams, benefit, risk, target, basis, since=None):
    return Suggestion(id=f'{rule}|bbs|{ident}', kind='bbs', rule=rule, title_key=title,
                      params={'box': box, 'partner': partner}, reason_key=reason,
                      reason_params=dict(rparams, box=box, partner=partner), benefit_key=benefit, risk=risk,
                      target=target, basis=(rule, ident) + tuple(basis), since=since)


B6_KINDS = ('direct', 'second', 'partner_bad')


def rule_b6(data, now, cfg):
    out = []
    for sug in _bn_rows(_bn_src(data), 'suggestions'):
        kind, subject, via = str(sug.get('kind') or ''), _bn_call(sug.get('subject')), _bn_call(sug.get('via'))
        if kind not in B6_KINDS or not subject:
            continue
        if kind == 'direct':
            out.append(_bn_net('B6', f'direct|{subject}', subject, via, 'ra_s_b6_direct', 'ra_s_b6_direct_reason',
                            {'n': _num(sug.get('n')), 'hops': sug.get('hops') or '', 'how': sug.get('how') or ''},
                            'ra_s_b6_benefit', 'low', ('bbs_fwd', subject), (via,)))
        elif kind == 'second':
            out.append(_bn_net('B6', f'second|{subject}', '', via, 'ra_s_b6_second', 'ra_s_b6_second_reason',
                            {'region': subject, 'n': _num(sug.get('n'))}, 'ra_s_b6_benefit', 'low',
                            ('bbs_fwd', via), (via,)))
        else:
            reasons = [str(r) for r in (sug.get('reasons') or ())]
            key = 'ra_s_b6_bad_reason_dup' if 'dup' in reasons else 'ra_s_b6_bad_reason_conn'
            out.append(_bn_net('B6', f'partner_bad|{subject}', subject, subject, 'ra_s_b6_bad', key,
                            {'dup': _num(sug.get('dup')), 'offers': _num(sug.get('offers')),
                             'err': _num(sug.get('conn_err')), 'connects': _num(sug.get('connects'))},
                            'ra_s_b6_benefit', 'low', ('bbs_fwd', subject), tuple(sorted(reasons))))
    return out


def rule_b7(data, now, cfg):
    out = []
    for row in _bn_rows(_bn_src(data), 'bl_groups'):
        group, member = str(row.get('group') or '')[:20], _bn_call(row.get('member'))
        if not group or not member:
            continue
        out.append(_bn_net('B7', f'{group}|{member}', member, member, 'ra_s_b7', 'ra_s_b7_reason', {'group': group},
                        'ra_s_b7_benefit', 'low', ('bbs_fwd', member), ()))
    return out


def rule_b8(data, now, cfg):
    partners = {_bn_call(c): v for c, v in (_bn_src(data).get('partners') or {}).items() if isinstance(v, dict)}
    bal = sorted(c for c, v in partners.items() if v.get('balance_pn') and v.get('configured', True))
    out = []
    if bal and all(partners[c].get('down') for c in bal):
        calls = ', '.join(bal)
        out.append(_bn_net('B8', 'all_down', '', '', 'ra_s_b8_down', 'ra_s_b8_down_reason',
                        {'n': len(bal), 'calls': calls}, 'ra_s_b8_benefit', 'medium', ('bbs_fwd', bal[0]),
                        (calls,)))
    for call in bal:
        if _num(partners[call].get('measured')) <= 0:
            out.append(_bn_net('B8', f'{call}|unmeasured', call, call, 'ra_s_b8_unmeasured',
                            'ra_s_b8_unmeasured_reason', {}, 'ra_s_b8_benefit', 'low', ('bbs_fwd', call), ()))
    return out


def rule_b9(data, now, cfg):
    c = settings(cfg)
    out = []
    for edge in _bn_rows(_bn_src(data), 'edges_in'):
        src, n, med = _bn_call(edge.get('src')), _num(edge.get('n')), edge.get('med_s')
        if not src or isinstance(med, bool) or not isinstance(med, (int, float)) or n < c['b9_min_n']:
            continue
        if med < c['b9_slow_h'] * 3600:
            continue
        h = int(med // 3600)
        out.append(_bn_net('B9', src, src, src, 'ra_s_b9', 'ra_s_b9_reason', {'h': h, 'n': n}, 'ra_s_b9_benefit',
                        'low', ('bbs_fwd', src), (h,)))
    return out


def rule_b10(data, now, cfg):
    c = settings(cfg)
    out = []
    for draft in _bn_rows(_bn_src(data), 'fwdneg'):
        call, ts = _bn_call(draft.get('call')), draft.get('time')
        if not call or isinstance(ts, bool) or not isinstance(ts, (int, float)):
            continue
        if now - ts < c['b10_wait_h'] * 3600:
            continue
        out.append(_bn_net('B10', call, call, call, 'ra_s_b10', 'ra_s_b10_reason', {'h': int((now - ts) // 3600)},
                        'ra_s_b10_benefit', 'low', ('bbs_fwd', call), (ts,), since=ts))
    return out


def _rep_day(ts) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(ts)) if isinstance(ts, (int, float)) else '?'


def rule_b11(data, now, cfg):
    _br, res = _bbs_res(data, now, cfg)
    rep = (_facts(data, 'bbs').get('source') or {}).get('reported')
    if res is None or not rep:
        return []
    from bbs import bbs_netx_auto as na
    out = []
    for s in na.b11(res['pairs'], rep, na.working(res['partners']), res['own']):
        dest, via = s['dest'], s['via']
        out.append(Suggestion(
            id=f'B11|bbs|{dest}|{via}', kind='bbs', rule='B11', title_key='ra_s_b11',
            params={'dest': dest, 'via': via, 'box': dest, 'partner': via},
            reason_key='ra_s_b11_reason' if s['signed'] else 'ra_s_b11_reason_u',
            reason_params={'dest': dest, 'via': via, 'hops': s['rep_hops'], 'own_via': s['own_via'],
                           'own_hops': s['own_hops'], 'day': _rep_day(s['gen'])},
            benefit_key='ra_s_b11_benefit', risk='medium', target=('route_audit', dest),
            basis=('B11', dest, via, s['rep_hops'], s['own_via'], s['own_hops']), since=s['gen'],
            apply=_route_rule(dest, s['region'], via)))
    return out


def rule_b12(data, now, cfg):
    _br, res = _bbs_res(data, now, cfg)
    rep = (_facts(data, 'bbs').get('source') or {}).get('reported')
    if res is None or not rep:
        return []
    from bbs import bbs_netx_auto as na
    out = []
    for s in na.b12(res['pairs'], rep, res['own']):
        dest, via = s['dest'], s['via']
        out.append(Suggestion(
            id=f'B12|bbs|{dest}|{via}', kind='bbs', rule='B12', title_key='ra_s_b12',
            params={'dest': dest, 'via': via, 'box': dest, 'partner': via},
            reason_key='ra_s_b12_reason' if s['signed'] else 'ra_s_b12_reason_u',
            reason_params={'dest': dest, 'via': via, 'day': _rep_day(s['gen'])},
            benefit_key='ra_s_b12_benefit', risk='low', target=('bbs_fwd', via),
            basis=('B12', dest, via), since=s['gen']))
    return out


RULES = (('A1', 'ax25', rule_a1), ('A2', 'ax25', rule_a2), ('A3', 'ax25', rule_a3),
         ('N1', 'netrom', rule_n1), ('N3', 'netrom', rule_n3), ('N4', 'netrom', rule_n4),
         ('N5', 'netrom', rule_n5), ('P1', 'aprs', rule_p1), ('P2', 'aprs', rule_p2),
         ('B1', 'bbs', rule_b1), ('B2', 'bbs', rule_b2), ('B3', 'bbs', rule_b3), ('B4', 'bbs', rule_b4),
         ('B5', 'bbs', rule_b5), ('B6', 'bbs', rule_b6), ('B7', 'bbs', rule_b7), ('B8', 'bbs', rule_b8),
         ('B9', 'bbs', rule_b9), ('B10', 'bbs', rule_b10), ('B11', 'bbs', rule_b11), ('B12', 'bbs', rule_b12))
RISK_ORDER = {r: i for i, r in enumerate(reversed(RISKS))}


def evaluate(data, now, cfg=None, rules=RULES, on_error=None) -> list:
    """ every rule whose kind has data; a failing rule is reported through on_error(rule, exc) and skipped """
    out = []
    for name, kind, fnc in rules:
        if kind not in (data or {}):
            continue
        try:
            out.extend(fnc(data, now, cfg))
        except Exception as exc:                    # one bad rule must not hide the others
            if on_error is not None:
                on_error(name, exc)
    return sorted(out, key=lambda s: (RISK_ORDER.get(s.risk, 9), s.rule, s.id))
