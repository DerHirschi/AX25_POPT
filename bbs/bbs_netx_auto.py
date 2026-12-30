"""
NETX automatic mode (bbs_netx.md 3.5, 3.6; PRIO 129 d, R83 A6), stages 0 and 1: the rules B11 "shorter reported
way" and B12 "dead way" from what NETX partners reported (kind routes / links in core/netrep, 3.4). Box switch
route_auto (bbs_cfg_compat NEW_KEYS, default 0):

    0  off       no section 'reported' in fwd_route_data, no B11/B12, no PN
    1  suggest   B11/B12 in the route audit (core/route_audit/rules.py, kind bbs) and a weekly sysop PN

Nothing here changes a route: a suggestion is shown, the sysop takes it over himself (the route audit's draft).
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
import threading
import time

from bbs import bbs_netx
from cfg.logger_config import BBS_LOG

STAGES = (0, 1)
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
        out.append({'gen': ts, 'signed': bool(got.get('signed')), 'rows': data.get('rows') or []})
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


# ---------------------------------------------------------------- state (data/netx_auto.json)
def _ts_ok(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _clean(data) -> dict:
    data = data if isinstance(data, dict) else {}
    return {'pn_ts': data['pn_ts']} if _ts_ok(data.get('pn_ts')) else {}


class AutoState:
    def __init__(self, folder: str, persist: bool = True):
        self._path = os.path.join(folder, FILE_NAME)
        self._persist = persist
        self._lock = threading.Lock()
        self._data = {}
        if persist:
            self._load()

    def _load(self):
        try:
            with open(self._path, encoding='utf-8') as f:
                self._data = _clean(json.load(f))
        except FileNotFoundError:
            self._data = {}
        except (OSError, ValueError) as ex:
            BBS_LOG.warning(LOG_TAG + f'{FILE_NAME} not read, starting empty: {ex!r}')
            self._data = {}

    def get(self, key: str):
        with self._lock:
            return self._data.get(key)

    def set(self, key: str, value):
        with self._lock:
            self._data = _clean(dict(self._data, **{key: value}))

    def save(self) -> bool:
        if not self._persist:
            return True
        with self._lock:
            text = json.dumps(dict(self._data, v=1), sort_keys=True)
        tmp = self._path + '.tmp'
        try:
            os.makedirs(os.path.dirname(self._path) or '.', exist_ok=True)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(text)
            os.chmod(tmp, FILE_MODE)
            os.replace(tmp, self._path)
            return True
        except OSError as ex:
            BBS_LOG.error(LOG_TAG + f'{FILE_NAME} not written: {ex!r}')
            try:
                os.remove(tmp)
            except OSError:
                pass                        # nothing left to clean up: the old file stays as it was
            return False
