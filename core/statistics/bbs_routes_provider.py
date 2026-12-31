"""
    PoPT - route audit provider 'bbs_routes': BBS mail forward routes (PRIO 87 R1/R2, sketch
    DEV-Statistik/berichte/SKIZZE_BBS_ROUTEN_AUDIT.md, spec doc/specs/route_audit_spec.txt section 7).

    One source, read only: get_source() -> dict or None (BBS off), built by DEV-BBS from what the BBS keeps
    (fwdPaths/fwdNodes of the DB, forward queue, bbs_status, connection history). Any part may be missing:
        own       own BBS call ('own_call' in bbs/fwd_route_data)
        paths     [{'path': [neighbour, ..., origin], 'dest': origin, 'region': text, 'hops': n, 'seen': epoch,
                    'loop': bool (optional: the BBS saw the own call in it - such a path is hidden, BBS-215)}]
                  (fwdPaths: the R: lines of incoming forward mails; seen = our receive time, no run time)
        nodes     [{'node', 'address', 'seen'}] (fwdNodes; a call may come with two H addresses)
        partners  {call: {'configured', 'port_id', 'state', 'blocked', 'last_ts', 'last_ok', 'errors',
                   'fail_since' (memory only: starts again with the BBS), 'runs', 'aborts' (the last sessions
                   since the start, bbs_status.speed), 'mails_48h': {'rx', 'tx'} (fwd_hourly), optional
                   'last_good' (epoch of the last good session)}}
        since_start  epoch the BBS started (fail_since and runs never reach further back)
        queue     {call: {'open', 'oldest', 'max_try'}} (open entries of the forward queue only)
    Never in it: bbs_status reason, passwords, AXIP host/port, via digis, subject/sender/receiver of mails.

    analyse() is pure and shared with the rules B1-B5 (core/route_audit/rules.py): every (destination, partner)
    pair with its state good / costly / dead / loop. Sysop area (public = False). Core module: no Tk,
    Python >= 3.8.
"""
import time

from core.statistics.provider import RouteProvider, log_source_error
from core.statistics.types import ColumnDef, Kpi, Table, TableDef

CACHE_S = 30.0                  # one source read serves kpis, routes and tables of one window refresh
DAY = 86400.0
STATES = ('good', 'costly', 'dead', 'loop')
TARGETS_TABLE = 'bbs_targets'
PARTNERS_TABLE = 'bbs_partners'
DETAIL_PATHS = 20               # other paths to the same destination listed in route_detail


def clean(call) -> str:
    return str(call or '').strip().upper()


def _num(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def epoch(value):
    """ epoch seconds as float, None if unknown """
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def pct(ok, tries):
    """ success rate in percent, None without tries """
    tries = _num(tries)
    return int(round(100.0 * _num(ok) / tries)) if tries > 0 else None


def path_id(path) -> str:
    return '>'.join(path)


def flow_text(path) -> str:
    """ a path as the mail ran: from the origin to our neighbour ('MD1AAA > MD2BBB > ...'). Stored paths follow
        the R: lines (newest first): neighbour first, origin last; reasons and reports name them in mail flow. """
    return ' > '.join(reversed([str(c) for c in path]))


def squeeze(calls) -> list:
    """ KOORDINATION>BBS-295 (user): a box that stamps two R: lines one under the other when it makes the mail (BCM /
        obcm: '... $:<BID>' and '... obcm') is in the path once - only the same call with other boxes between is
        a loop. Learning does it since R79 (db _fwd_hops, R7); this is for paths learned before and any source """
    out = []
    for c in calls:
        if not out or out[-1] != c:
            out.append(c)
    return out


def is_loop(path, own: str = '') -> bool:
    """ a call twice in the same path (not twice in a row: squeeze), or the own call in it (own given) """
    calls = squeeze([clean(c) for c in path])
    return len(set(calls)) != len(calls) or bool(own and clean(own) in calls)


def twice(path) -> list:
    """ the calls that are more than once in the path, in mail flow (the origin first); the same call twice in a
        row is one (squeeze) """
    calls = squeeze([clean(c) for c in reversed(list(path))])
    return [c for i, c in enumerate(calls) if calls.count(c) > 1 and c not in calls[:i]]


def own_in(p: dict, own: str) -> bool:
    """ KOORDINATION>BBS-214/215: a learned path with the own box (or the BBS flag 'loop': the same). Learned before
        R79 (ceb636e81 learns no such path) and before the BID table (PRIO 58a): the mail came back after its
        original was gone. Today impossible: no loop, hidden from the audit, only counted in the detail. """
    return bool(p.get('loop')) or bool(own and own in p['path'])


def recent_loop(p: dict, now: float, cfg: dict) -> bool:
    """ B3 / pair state 'loop': a foreign box twice in a path seen within the audit window (window_days) """
    return bool(twice(p['path'])) and p['seen'] is not None and now - p['seen'] <= cfg['window_days'] * DAY


def norm_paths(source) -> list:
    """ the paths of the source, cleaned: [{'path', 'dest', 'via', 'hops', 'region', 'seen'}]; broken entries
    are skipped """
    out = []
    for item in (source or {}).get('paths') or []:
        if not isinstance(item, dict):
            continue
        raw = [clean(c) for c in (item.get('path') or []) if clean(c)]
        path = squeeze(raw)         # BBS-295: twice in a row is once
        if not path:
            continue
        dest = clean(item.get('dest')) or path[-1]
        hops = max(1, (_num(item.get('hops')) or len(raw)) - (len(raw) - len(path)))     # the stamp twice: one hop
        out.append({'path': path, 'dest': dest, 'via': path[0], 'hops': hops, 'loop': item.get('loop') is True,
                    'region': str(item.get('region') or ''), 'seen': epoch(item.get('seen'))})
    return out


def regions(source) -> dict:
    """ {node: [region, ...]} of fwdNodes (more than one: the H address is not consistent) """
    out = {}
    for item in (source or {}).get('nodes') or []:
        if not isinstance(item, dict):
            continue
        node = clean(item.get('node'))
        addr = str(item.get('address') or '').strip().upper()
        if not node or not addr:
            continue
        region = addr.split('.', 1)[1] if '.' in addr else ''
        if region and region not in out.setdefault(node, []):
            out[node].append(region)
    return out


def norm_partner(info: dict) -> dict:
    """ a copy with 'tries' (sessions since the start), 'ok' (of them without abort) and 'mails' (rx + tx of
    48 h), each None if not given """
    out = dict(info)
    runs = info.get('runs')
    out['tries'] = None if runs is None else _num(runs)
    out['ok'] = None if runs is None else max(0, _num(runs) - _num(info.get('aborts')))
    mails = info.get('mails_48h')
    known = isinstance(mails, dict) and (mails.get('rx') is not None or mails.get('tx') is not None)
    out['mails'] = _num(mails.get('rx')) + _num(mails.get('tx')) if known else None   # no hourly ring: unknown
    return out


def partner_alive(info: dict):
    """ (reference time, alive) for B1b: the last good session, else the start of the failures; (None, None) if
    neither is known (a fresh start: unknown, not dead) """
    good = epoch(info.get('last_good'))
    if good is None and info.get('last_ok') is True:
        good = epoch(info.get('last_ts'))
    if good is not None:
        return good, True
    since = epoch(info.get('fail_since'))
    return (since, False) if since is not None else (None, None)


def partner_dead(info: dict, queue: dict, now: float, days: int) -> bool:
    """ B1b: no good session for days days and entries waiting """
    if _num((queue or {}).get('open')) <= 0:
        return False
    ref, _alive = partner_alive(info or {})
    return ref is not None and now - ref >= days * DAY


def analyse(source, now: float, cfg: dict) -> dict:
    """ {'own', 'pairs': [pair dict], 'partners', 'queue', 'regions', 'paths'}; one pair per (destination,
    partner): the shortest path over that partner, newest 'seen' of the pair, state and why.
    cfg: core/route_audit/rules.settings() """
    source = source if isinstance(source, dict) else {}
    own = clean(source.get('own') or source.get('own_call'))    # 'own_call': name of bbs/fwd_route_data
    partners = {clean(k): norm_partner(v) for k, v in (source.get('partners') or {}).items() if isinstance(v, dict)}
    queue = {clean(k): dict(v) for k, v in (source.get('queue') or {}).items() if isinstance(v, dict)}
    regs = regions(source)
    paths, own_old = [], {}
    for p in norm_paths(source):
        if own_in(p, own):
            own_old[p['dest']] = own_old.get(p['dest'], 0) + 1
        else:
            paths.append(p)
    groups = {}
    for p in paths:
        groups.setdefault((p['dest'], p['via']), []).append(p)
    pairs = []
    for (dest, via), items in sorted(groups.items()):
        best = min(items, key=lambda p: (p['hops'], -(p['seen'] or 0)))
        seen = max((p['seen'] for p in items if p['seen'] is not None), default=None)
        info, q = partners.get(via, {}), queue.get(via, {})
        configured = bool(info.get('configured', via in partners))
        others = [p['hops'] for (d, v), its in groups.items() if d == dest and v != via
                  and partners.get(v, {}).get('configured', v in partners) for p in its]
        other_best = min(others) if others else None
        why = []
        if any(recent_loop(p, now, cfg) for p in items):
            state, why = 'loop', ['loop']
        else:
            if seen is not None and now - seen >= cfg['b1_path_days'] * DAY:
                why.append('old')
            if not configured:
                why.append('unconfigured')
            if partner_dead(info, q, now, cfg['b1_partner_days']):
                why.append('partner_dead')
            if why:
                state = 'dead'
            else:
                if best['hops'] > cfg['b2_max_hops']:
                    why.append('long')
                if other_best is not None and best['hops'] - other_best >= cfg['b2_gain']:
                    why.append('detour')
                state = 'costly' if why else 'good'
        region = best['region'] or ' / '.join(regs.get(dest, []))
        pairs.append({'dest': dest, 'via': via, 'path': best['path'], 'hops': best['hops'], 'seen': seen,
                      'region': region, 'region_mixed': len(regs.get(dest, [])) > 1, 'state': state, 'why': why,
                      'other_best': other_best, 'configured': configured, 'n_paths': len(items),
                      'mails': info.get('mails'), 'ok_pct': pct(info.get('ok'), info.get('tries')),
                      'tries': info.get('tries'), 'ok': info.get('ok'),
                      'port_id': info.get('port_id'), 'open': q.get('open'), 'oldest': epoch(q.get('oldest'))})
    return {'own': own, 'pairs': pairs, 'partners': partners, 'queue': queue, 'regions': regs, 'paths': paths,
            'own_old': own_old, 'since_start': epoch(source.get('since_start'))}


class BbsRoutesProvider(RouteProvider):
    id = 'bbs_routes'
    title_key = 'ra_kind_bbs'
    order = 40
    route_kind = 'bbs'
    public = False

    def __init__(self, get_source, get_cfg=None, clock=time.time):
        """ get_source() -> dict (module doc) or None (BBS off); get_cfg() -> route_audit_cfg or None """
        self._get_source = get_source
        self._get_cfg = get_cfg or (lambda: None)
        self._clock = clock
        self._cache = None                      # (time, source)

    # ---------------------------------------------------------------- sources
    def _source(self):
        now = self._clock()
        if self._cache is not None and 0 <= now - self._cache[0] < CACHE_S:
            return self._cache[1]
        try:
            src = self._get_source()
        except Exception:
            log_source_error(self.id, 'BBS forward routes')
            src = None
        src = src if isinstance(src, dict) else None
        self._cache = (now, src)
        return src

    def _settings(self) -> dict:
        from core.route_audit.rules import settings      # rules import this module: import late
        try:
            cfg = self._get_cfg()
        except Exception:       # a config without the section (or none): the factory thresholds
            cfg = None
        return settings(cfg if isinstance(cfg, dict) else None)

    def _analysis(self):
        src = self._source()
        return None if src is None else analyse(src, self._clock(), self._settings())

    def available(self):
        return (True, '') if self._source() is not None else (False, 'stat_no_bbs')

    def tables(self):
        return [
            TableDef('routes', 'ra_t_routes', [
                ColumnDef('target', 'ra_c_target', 'text', cli_label='Target'),
                ColumnDef('path', 'ra_c_path', 'text', cli_label='Path'),
                ColumnDef('port', 'ra_c_port', 'text', cli_label='Port'),
                ColumnDef('last', 'ra_c_last', 'time', cli_label='Last'),
                ColumnDef('heard', 'ra_c_heard', 'time', cli_label='Seen'),
                ColumnDef('connects', 'ra_c_connects', 'count', cli_label='Sessions'),
                ColumnDef('ok', 'ra_c_ok', 'count', cli_label='OK'),
                ColumnDef('quality', 'ra_c_quality', 'percent', cli_label='OK %')], public=False),
            TableDef(TARGETS_TABLE, 'ra_t_bbs_targets', [
                ColumnDef('dest', 'ra_c_bbs_dest', 'text', cli_label='Target'),
                ColumnDef('region', 'ra_c_bbs_region', 'text', cli_label='Region'),
                ColumnDef('via', 'ra_c_bbs_via', 'text', cli_label='Via'),
                ColumnDef('hops', 'ra_c_hops', 'count', cli_label='Hops'),
                ColumnDef('seen', 'ra_c_bbs_seen', 'time', cli_label='Seen'),
                ColumnDef('mails', 'ra_c_bbs_mails', 'count', cli_label='Mails 48h'),
                ColumnDef('ok_pct', 'ra_c_bbs_ok_pct', 'percent', cli_label='OK %'),
                ColumnDef('queue', 'ra_c_bbs_queue', 'count', cli_label='Queue'),
                ColumnDef('oldest', 'ra_c_bbs_oldest', 'time', cli_label='Oldest'),
                ColumnDef('state', 'ra_c_bbs_state', 'key', cli_label='State')],
                default_sort='dest', public=False),
            TableDef(PARTNERS_TABLE, 'ra_t_bbs_partners', [
                ColumnDef('partner', 'ra_c_bbs_partner', 'text', cli_label='Partner'),
                ColumnDef('port', 'ra_c_port', 'text', cli_label='Port'),
                ColumnDef('configured', 'ra_c_bbs_configured', 'key', cli_label='Configured'),
                ColumnDef('last', 'ra_c_bbs_last_session', 'time', cli_label='Last session'),
                ColumnDef('tries', 'ra_c_bbs_tries', 'count', cli_label='Sessions'),
                ColumnDef('ok_pct', 'ra_c_bbs_ok_pct', 'percent', cli_label='OK %'),
                ColumnDef('errors', 'ra_c_bbs_errors', 'count', cli_label='Errors'),
                ColumnDef('queue', 'ra_c_bbs_queue', 'count', cli_label='Queue'),
                ColumnDef('oldest', 'ra_c_bbs_oldest', 'time', cli_label='Oldest'),
                ColumnDef('targets', 'ra_c_bbs_targets', 'count', cli_label='Targets')],
                default_sort='partner', public=False)]

    # ---------------------------------------------------------------- tables
    def table(self, table_id, start, end, entity_ids=None, limit=200):
        res = self._analysis()
        if res is None:
            return None
        if table_id == TARGETS_TABLE:
            order = {s: i for i, s in enumerate(reversed(STATES))}
            pairs = sorted(res['pairs'], key=lambda p: (order[p['state']], p['dest'], p['via']))
            return Table(TARGETS_TABLE, [
                [p['dest'], ('⚠ ' if p['region_mixed'] else '') + p['region'], p['via'], p['hops'], p['seen'],
                 p['mails'], p['ok_pct'], p['open'], p['oldest'], f"ra_bs_{p['state']}"] for p in pairs])
        if table_id == PARTNERS_TABLE:
            targets = {}
            for p in res['pairs']:
                targets.setdefault(p['via'], set()).add(p['dest'])
            rows = []
            for call in sorted(set(res['partners']) | set(res['queue']) | set(targets)):
                info, q = res['partners'].get(call, {}), res['queue'].get(call, {})
                configured = bool(info.get('configured', call in res['partners']))
                rows.append([call, '' if info.get('port_id') is None else str(info.get('port_id')),
                             'ra_bs_yes' if configured else 'ra_bs_no', epoch(info.get('last_ts')),
                             info.get('tries'), pct(info.get('ok'), info.get('tries')),
                             info.get('errors'), q.get('open'), epoch(q.get('oldest')), len(targets.get(call, ()))])
            return Table(PARTNERS_TABLE, rows)
        return None

    # ---------------------------------------------------------------- RouteProvider
    def _route_rows(self, res, start, end, filters=None):
        filters = filters or {}
        port = str(filters.get('port') or '').strip()
        search = str(filters.get('search') or '').strip().upper()
        rows = []
        for p in res['paths']:
            if p['seen'] is not None and not start <= p['seen'] <= end:
                continue
            info = res['partners'].get(p['via'], {})
            port_txt = '' if info.get('port_id') is None else str(info.get('port_id'))
            if port and port_txt != port:
                continue
            if search and search not in path_id(p['path']) and search not in p['dest']:
                continue
            hops = p['path'][:-1] if p['path'][-1] == p['dest'] else list(p['path'])
            rows.append([path_id(p['path']), p['dest'], hops, port_txt, p['seen'], p['seen'], info.get('tries'),
                         info.get('ok'), pct(info.get('ok'), info.get('tries')), p['hops'], False])
            # hops: the count of the path as in the detail 'ra_d_bbs_seen' (norm_paths; user find R71: '–')
        rows.sort(key=lambda r: (-(r[4] or 0), r[1], len(r[2])))
        return rows

    def routes(self, start, end, filters=None):
        res = self._analysis()
        if res is None:
            return None
        return Table('routes', self._route_rows(res, start, end, filters))

    def route_detail(self, rid, start, end):
        res = self._analysis()
        if res is None:
            return None
        path = next((p for p in res['paths'] if path_id(p['path']) == rid), None)
        if path is None:
            return None
        info = res['partners'].get(path['via'], {})
        q = res['queue'].get(path['via'], {})
        pair = next((p for p in res['pairs'] if p['dest'] == path['dest'] and p['via'] == path['via']), {})
        chain = ['*'] + list(path['path'])
        if chain[-1] != path['dest']:
            chain.append(path['dest'])
        rows = [[path['seen'], 'ra_d_bbs_seen', {'hops': path['hops']}]]
        if info.get('last_ts') is not None:
            rows.append([epoch(info.get('last_ts')), 'ra_d_bbs_session',
                         {'partner': path['via'],
                          'state': 'ra_d_ok' if info.get('last_ok') else 'ra_d_failed'}])
        others = [p for p in res['paths'] if p['dest'] == path['dest'] and p is not path]
        for p in sorted(others, key=lambda p: (p['hops'], -(p['seen'] or 0)))[:DETAIL_PATHS]:
            rows.append([p['seen'], 'ra_d_bbs_other', {'path': ' > '.join(p['path']), 'hops': p['hops']}])
        rows.sort(key=lambda r: r[0] or 0)
        if res['own_old'].get(path['dest']):        # BBS-215: hidden old paths with the own box, only counted
            rows.insert(0, [None, 'ra_d_bbs_own_old', {'n': res['own_old'][path['dest']]}])
        return {'chain': chain, 'rows': rows,
                'facts': {'partner': path['via'], 'hops': path['hops'], 'state': pair.get('state', ''),
                          'why': list(pair.get('why') or []), 'tries': info.get('tries'),
                          'ok_pct': pct(info.get('ok'), info.get('tries')), 'queue': q.get('open'),
                          'oldest': epoch(q.get('oldest')), 'region': pair.get('region', '')}}

    def kpis(self, start, end):
        res = self._analysis()
        if res is None:
            return []
        pairs = res['pairs']
        count = {s: len({p['dest'] for p in pairs if p['state'] == s}) for s in STATES}
        open_n = sum(_num(q.get('open')) for q in res['queue'].values())
        oldest = min((epoch(q.get('oldest')) for q in res['queue'].values() if epoch(q.get('oldest')) is not None
                      and _num(q.get('open')) > 0), default=None)
        age_h = int((self._clock() - oldest) // 3600) if oldest is not None else None

        def warn(n):
            return 'warn' if n else 'ok'
        return [Kpi('targets', 'ra_k_bbs_targets', float(len({p['dest'] for p in pairs})), 'count',
                    cli_label='Targets', public=False),
                Kpi('partners', 'ra_k_bbs_partners', float(len({p['via'] for p in pairs})), 'count',
                    cli_label='Via partners', public=False),
                Kpi('dead', 'ra_k_bbs_dead', float(count['dead']), 'count', severity=warn(count['dead']),
                    cli_label='Dead', public=False),
                Kpi('costly', 'ra_k_bbs_costly', float(count['costly']), 'count', severity=warn(count['costly']),
                    cli_label='Costly', public=False),
                Kpi('loop', 'ra_k_bbs_loop', float(count['loop']), 'count',
                    severity='alarm' if count['loop'] else 'ok', cli_label='Loops', public=False),
                Kpi('queue', 'ra_k_bbs_queue', float(open_n), 'count', cli_label='Queue', public=False),
                Kpi('queue_age', 'ra_k_bbs_queue_age', None if age_h is None else float(age_h), 'count',
                    cli_label='Oldest (h)', public=False)]

    def facts(self):
        """ rules B1-B5: the source as read (core/route_audit/rules analyses it with its own thresholds) """
        src = self._source()
        return {'kind': self.route_kind, 'source': src} if src is not None else {'kind': self.route_kind}


def make(popt_core):
    if popt_core is None:
        return None

    def source():
        bbs = popt_core.get_bbs()
        if bbs is None:
            return None
        getter = getattr(bbs, 'get_fwd_route_data', None)
        return getter() if callable(getter) else None

    def cfg():
        from cfg.popt_config import POPT_CFG
        return POPT_CFG.get_CFG_by_key('route_audit_cfg')
    return BbsRoutesProvider(get_source=source, get_cfg=cfg)
