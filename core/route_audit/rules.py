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
    BBS (B1/B2) follow with its provider (R5).
"""
import hashlib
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
}
LIMITS = {'window_days': (1, 365), 'a1_direct_days': (1, 90), 'a2_min_tries': (2, 1000), 'a2_bad_pct': (0, 100),
          'a2_good_pct': (0, 100), 'a2_good_min': (1, 1000), 'a3_dead_days': (1, 3650), 'n1_changes': (2, 1000),
          'n3_dead_h': (1, 8760), 'n4_changes': (2, 10000), 'n4_dests': (1, 1000), 'n5_changes': (2, 1000),
          'n5_diff_pct': (1, 100), 'p1_max_hops': (1, 7), 'p2_share_pct': (1, 100),
          'p2_silent_min': (1, 10080)}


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
                basis=('A2', target, port, path, alt), since=_get(r, 'last')))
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
            risk='medium', target=('routing', dest), basis=('N1', dest)))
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
            target=('routing', dest), basis=('N3', dest, nbr), since=float(since)))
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


RULES = (('A1', 'ax25', rule_a1), ('A2', 'ax25', rule_a2), ('A3', 'ax25', rule_a3),
         ('N1', 'netrom', rule_n1), ('N3', 'netrom', rule_n3), ('N4', 'netrom', rule_n4),
         ('N5', 'netrom', rule_n5), ('P1', 'aprs', rule_p1), ('P2', 'aprs', rule_p2))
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
