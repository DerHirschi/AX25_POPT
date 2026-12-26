""" PRIO 58c: network data from the R: lines of received mails and the partner suggestion.

Collect (read only, no network traffic):
  every received mail (also heard passively) gives its R: chain. From it come
  - edges 'from -> to' per day with count and median transit time (negative times are dropped,
    the edge still counts),
  - per origin box: through which of our partners and with how many hops its mail reaches us.
  The day in progress is kept in memory (bounded) and written to the DB layer every few minutes;
  older days live only in the DB.

Suggest (only on request or once a month as a local PN to the sysop, never a connect, never a saved
partner):
  1. 'direct'      a box sends us a lot of mail over >= 2 hops (or slowly) and is reachable for us
  2. 'second'      a region reaches us through one partner only
  3. 'partner_bad' a partner offers nearly only duplicates or its connects fail often

No Tk here; the DB layer and the reachability lookup are passed in.
"""
import re
import time
from datetime import datetime, timezone, timedelta

# memory bounds of the day store
DAY_KEYS_MAX    = 5000      # edges / origins per day
SAMPLES_MAX     = 101       # transit times kept per key and day (median)
HOPS_MAX        = 30        # R: lines read per mail (loop guard)
RESEED_SAMPLES  = 15        # after a restart: today's median from the DB counts as this many samples

# suggestion thresholds (window WINDOW_DAYS)
WINDOW_DAYS     = 30
DIRECT_MIN_N    = 20        # mails from the origin in the window
DIRECT_MIN_DAYS = 5         # on at least this many days ('regularly')
DIRECT_MIN_HOPS = 2         # median boxes on the way (1 = straight from a partner)
DIRECT_SLOW_S   = 6 * 3600  # median transit time that counts as slow even with one hop between
SECOND_MIN_N    = 20        # mails from a region in the window
BAD_MIN_OFFERS  = 50
BAD_DUP_SHARE   = 0.8
BAD_MIN_CONN    = 10
BAD_CONN_SHARE  = 0.5
DECLINE_DAYS    = 91        # 'declined' keeps a suggestion quiet for 3 months

HINT_DIRECT, HINT_SECOND, HINT_PARTNER_BAD = 'direct', 'second', 'partner_bad'


def _text(line) -> str:
    if isinstance(line, (bytes, bytearray)):
        return bytes(line).decode('ASCII', 'ignore')
    return str(line or '')


def _is_call(call: str) -> bool:
    return 3 <= len(call) <= 6 and call.isalnum() and any(c.isdigit() for c in call) \
        and any(c.isalpha() for c in call)


def parse_r_line(line):
    """ 'R:231004/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 ...' -> (call, address, ts|None) or None.
        ts is a UTC epoch; None if the stamp can't be read. """
    s = _text(line).strip()
    if not s.upper().startswith('R:'):
        return None
    parts = s.split()
    host = next((p for p in parts[1:] if '@' in p), '')
    if not host:
        return None
    address = host.split('@', 1)[1].lstrip(':').upper().strip('.')
    call = address.split('.')[0].split('-')[0]
    if not _is_call(call):
        return None
    ts = None
    stamp = parts[0][2:]
    try:
        dt = datetime(2000 + int(stamp[0:2]), int(stamp[2:4]), int(stamp[4:6]),
                      int(stamp[7:9]), int(stamp[9:11]), tzinfo=timezone.utc)
        ts = dt.timestamp()
    except (ValueError, IndexError):
        pass        # stamp unreadable: the hop still counts, only without a time
    return call, address, ts


def hops_from_lines(lines) -> list:
    """ R: lines (newest first, as in the mail) -> [(call, address, ts), ...] newest first.
        Other header lines are skipped; a box that stamps twice in a row counts once. """
    hops = []
    for line in list(lines or ())[:HOPS_MAX * 2]:
        hop = parse_r_line(line)
        if hop is None:
            continue
        if hops and hops[-1][0] == hop[0]:
            continue
        hops.append(hop)
        if len(hops) >= HOPS_MAX:
            break
    return hops


def _dur(later, earlier):
    if later is None or earlier is None:
        return None
    dur = later - earlier
    return int(dur) if dur >= 0 else None


def analyse_mail(lines, rx_ts: float, own_call: str, via_call: str = ''):
    """ -> (edges, origin, nodes)
        edges:  [(src, dst, dur_s|None), ...] including the last hop to us
        origin: (origin_call, via_call, hops, dur_s|None) or None
        nodes:  [(call, address), ...] """
    own = (own_call or '').upper().split('-')[0]
    hops = [h for h in hops_from_lines(lines) if h[0] != own]
    if not hops:
        return [], None, []
    edges = []
    for newer, older in zip(hops, hops[1:]):
        if newer[0] != older[0]:
            edges.append((older[0], newer[0], _dur(newer[2], older[2])))
    via = (via_call or '').upper().split('-')[0] or hops[0][0]
    if own and hops[0][0] != own:
        edges.append((hops[0][0], own, _dur(rx_ts, hops[0][2])))
    origin = (hops[-1][0], via, len(hops), _dur(rx_ts, hops[-1][2]))
    nodes = [(h[0], h[1]) for h in hops]
    return edges, origin, nodes


def utc_day(ts: float) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(ts))


def median(values):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    if len(vals) % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) // 2


class _Acc:
    __slots__ = ('n', 'n_pn', 'n_bl', 'samples', 'hops', 'max_s')

    def __init__(self):
        self.n, self.n_pn, self.n_bl, self.max_s = 0, 0, 0, None
        self.samples, self.hops = [], []

    def add(self, dur, typ='', hops=None):
        self.n += 1
        if typ == 'P':
            self.n_pn += 1
        elif typ == 'B':
            self.n_bl += 1
        if dur is not None:
            if len(self.samples) < SAMPLES_MAX:
                self.samples.append(dur)
            if self.max_s is None or dur > self.max_s:
                self.max_s = dur
        if hops is not None and len(self.hops) < SAMPLES_MAX:
            self.hops.append(hops)


class NetDayStore:
    """ Today's edges / origins / nodes in memory, written to the DB layer with flush().
        db must offer bbs_net_edges_upsert(rows), bbs_net_origins_upsert(rows),
        bbs_net_node_upsert(callsign, address, src) (DEV-DB DB>BBS-11/12) and, for the reseed after a restart,
        bbs_net_edges_since(day) / bbs_net_origins_since(day) (may be missing). """
    def __init__(self, own_call: str = ''):
        self.own_call = (own_call or '').upper().split('-')[0]
        self._edges = {}            # (day, src, dst) -> _Acc
        self._origins = {}          # (day, origin, via) -> _Acc
        self._nodes = {}            # call -> (address, src), pending write
        self._dirty = set()
        self.dropped = 0
        self._seeded = set()        # days already reseeded from the DB

    def add_mail(self, lines, rx_ts: float = None, typ: str = '', via_call: str = '', src: str = 'r', db=None,
                 passive: bool = False):
        """ passive: heard between two other stations, it never reached us -> only the edges between the boxes
            of the R: lines, no last hop to us and no origin row """
        rx_ts = time.time() if rx_ts is None else rx_ts
        edges, origin, nodes = analyse_mail(lines, rx_ts, '' if passive else self.own_call, via_call)
        if origin is None:
            return False
        if passive:
            origin = None
        day = utc_day(rx_ts)
        if db is not None and day not in self._seeded:
            self.reseed(db, day)
        for src_call, dst_call, dur in edges:
            acc = self._get(self._edges, (day, src_call, dst_call))
            if acc is not None:
                acc.add(dur, typ)
        if origin is not None:
            o_call, via, hops, dur = origin
            acc = self._get(self._origins, (day, o_call, via))
            if acc is not None:
                acc.add(dur, typ, hops)
        for call, address in nodes:
            self._nodes[call] = (address, src)
        return True

    def _get(self, table: dict, key):
        acc = table.get(key)
        if acc is None:
            if len(table) >= DAY_KEYS_MAX:       # holds today (and yesterday until the next flush)
                self.dropped += 1
                return None
            acc = table[key] = _Acc()
        self._dirty.add((id(table), key))
        return acc

    def reseed(self, db, day: str):
        """ After a restart today's rows are in the DB already: continue counting from them, so the next
            flush doesn't replace them with smaller numbers. """
        self._seeded.add(day)
        for name, table, is_origin in (('bbs_net_edges_since', self._edges, False),
                                       ('bbs_net_origins_since', self._origins, True)):
            fnc = getattr(db, name, None)
            if fnc is None:
                continue
            for row in fnc(day) or ():
                if row.get('day') != day:
                    continue
                key = (day, row['origin_call'], row['via_call']) if is_origin else \
                      (day, row['src_call'], row['dst_call'])
                if key in table:
                    continue
                acc = table[key] = _Acc()
                acc.n = int(row.get('n') or 0)
                acc.n_pn, acc.n_bl = int(row.get('n_pn') or 0), int(row.get('n_bl') or 0)
                acc.max_s = row.get('max_s')
                if row.get('med_s') is not None:
                    acc.samples = [row['med_s']] * min(acc.n, RESEED_SAMPLES)
                if is_origin and row.get('med_hops') is not None:
                    acc.hops = [row['med_hops']] * min(acc.n, RESEED_SAMPLES)

    def edge_rows(self, only_dirty=True) -> list:
        return [dict(day=k[0], src_call=k[1], dst_call=k[2], n=a.n, n_pn=a.n_pn, n_bl=a.n_bl,
                     med_s=median(a.samples), max_s=a.max_s)
                for k, a in self._edges.items() if not only_dirty or (id(self._edges), k) in self._dirty]

    def origin_rows(self, only_dirty=True) -> list:
        return [dict(day=k[0], origin_call=k[1], via_call=k[2], n=a.n, med_hops=median(a.hops),
                     med_s=median(a.samples), max_s=a.max_s)
                for k, a in self._origins.items() if not only_dirty or (id(self._origins), k) in self._dirty]

    def flush(self, db, now: float = None) -> int:
        """ Writes what changed and forgets days before today. -> rows written """
        edges, origins = self.edge_rows(), self.origin_rows()
        if edges:
            db.bbs_net_edges_upsert(edges)
        if origins:
            db.bbs_net_origins_upsert(origins)
        for call, (address, src) in self._nodes.items():
            db.bbs_net_node_upsert(call, address, src)
        written = len(edges) + len(origins) + len(self._nodes)
        self._nodes.clear()
        self._dirty.clear()
        today = utc_day(time.time() if now is None else now)
        for table in (self._edges, self._origins):
            for key in [k for k in table if k[0] < today]:
                del table[key]
        self._seeded = {d for d in self._seeded if d >= today}
        return written


# ---------------------------------------------------------------------------------------------- suggestions

def region_of(address: str) -> str:
    """ 'MD2BBS.#SAW.SAA.DEU.EU' -> 'SAA.DEU.EU' (state level); shorter addresses as they are. """
    parts = [p for p in (address or '').upper().split('.')[1:] if p and p != 'WW']
    if not parts:
        return ''
    return '.'.join(parts[-3:]).lstrip('#')


def _hint_quiet(hints: dict, kind: str, subject: str, now: float) -> bool:
    state = (hints or {}).get((kind, subject))
    if not state:
        return False
    if state.get('state') == 'accepted':
        return True
    if state.get('state') == 'declined':
        until = state.get('until_ts') or ''        # DEV-DB DB>BBS-11: until_ts, NULL = no end
        if not until:
            return True
        return until > time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(now))
    return False


def suggest(origin_rows, partners, own_call: str, reachable=None, nodes: dict = None,
            statistics: dict = None, hints: dict = None, now: float = None) -> list:
    """ -> [dict(kind, subject, ...facts), ...], strongest first.
        origin_rows: rows of bbs_net_origins_since(start of window)
        partners:    our forward partner calls
        reachable:   call -> '' or how ('netrom', 'mh', 'axip', 'beacon', 'passive')
        nodes:       call -> address (for regions)
        statistics:  partner -> forward statistic (getNew_fwdStatistic_cfg)
        hints:       (kind, subject) -> row of bbs_net_hints() (state, until_ts) """
    now = time.time() if now is None else now
    own = (own_call or '').upper().split('-')[0]
    partners = {p.upper().split('-')[0] for p in (partners or ())}
    first_day = utc_day(now - WINDOW_DAYS * 86400)
    rows = [r for r in (origin_rows or ()) if r.get('day', '') >= first_day]
    out = []

    # 1. direct partner
    per_origin = {}
    total = 0
    for r in rows:
        n = int(r.get('n') or 0)
        total += n
        o = per_origin.setdefault(r['origin_call'], dict(n=0, days=set(), hops=[], dur=[], via={}))
        o['n'] += n
        o['days'].add(r['day'])
        if r.get('med_hops') is not None:
            o['hops'] += [r['med_hops']] * min(n, RESEED_SAMPLES)
        if r.get('med_s') is not None:
            o['dur'] += [r['med_s']] * min(n, RESEED_SAMPLES)
        o['via'][r['via_call']] = o['via'].get(r['via_call'], 0) + n
    for call, o in per_origin.items():
        if call in partners or call == own or o['n'] < DIRECT_MIN_N or len(o['days']) < DIRECT_MIN_DAYS:
            continue
        hops, dur = median(o['hops']), median(o['dur'])
        many_hops = hops is not None and hops >= DIRECT_MIN_HOPS
        slow = dur is not None and dur >= DIRECT_SLOW_S
        if not (many_hops or slow):
            continue
        how = reachable(call) if reachable else ''
        if not how or _hint_quiet(hints, HINT_DIRECT, call, now):
            continue
        out.append(dict(kind=HINT_DIRECT, subject=call, n=o['n'], days=len(o['days']),
                        share=round(o['n'] / total, 3) if total else 0.0,
                        hops=hops, saved_hops=max((hops or 1) - 1, 0), med_s=dur, how=how,
                        via=max(o['via'], key=o['via'].get), window=WINDOW_DAYS))

    # 2. second way for a region
    if len(partners) >= 2 and nodes:
        per_region = {}
        for r in rows:
            region = region_of(nodes.get(r['origin_call'], ''))
            if not region:
                continue
            g = per_region.setdefault(region, dict(n=0, via={}))
            g['n'] += int(r.get('n') or 0)
            g['via'][r['via_call']] = g['via'].get(r['via_call'], 0) + int(r.get('n') or 0)
        for region, g in per_region.items():
            if g['n'] < SECOND_MIN_N or len(g['via']) != 1:
                continue
            only = next(iter(g['via']))
            if only not in partners or _hint_quiet(hints, HINT_SECOND, region, now):
                continue
            out.append(dict(kind=HINT_SECOND, subject=region, n=g['n'], via=only, window=WINDOW_DAYS))

    # 3. partner that offers nearly only duplicates or fails to connect
    for call, st in sorted((statistics or {}).items()):
        call = call.upper().split('-')[0]
        if call not in partners or _hint_quiet(hints, HINT_PARTNER_BAD, call, now):
            continue
        # R70: the duplicates are our '-' answers (mail_rx_no, BID known); mail_rx_rej are the R/E refusals. Up to
        # R69 they were taken as duplicates: a partner offering only known mails was never told
        ok = int(st.get('mail_pn_rx', 0)) + int(st.get('mail_bl_rx', 0))
        dup = int(st.get('mail_rx_no', 0) or 0)
        ok += int(st.get('mail_rx_rej', 0) or 0)        # refused offers count as offers, not as duplicates
        conn_ok, conn_err = int(st.get('connect_c', 0)), int(st.get('connect_e', 0))
        reasons = []
        if ok + dup >= BAD_MIN_OFFERS and dup / (ok + dup) >= BAD_DUP_SHARE:
            reasons.append('dup')
        if conn_ok + conn_err >= BAD_MIN_CONN and conn_err / (conn_ok + conn_err) >= BAD_CONN_SHARE:
            reasons.append('conn')
        if reasons:
            out.append(dict(kind=HINT_PARTNER_BAD, subject=call, reasons=reasons, offers=ok + dup, dup=dup,
                            connects=conn_ok + conn_err, conn_err=conn_err))

    order = {HINT_DIRECT: 0, HINT_SECOND: 1, HINT_PARTNER_BAD: 2}
    out.sort(key=lambda h: (order[h['kind']], -h.get('n', 0), h['subject']))
    return out


def decline_until(now: float = None) -> str:
    """ 'declined' -> quiet for 3 months """
    now = time.time() if now is None else now
    return (datetime.fromtimestamp(now, timezone.utc) + timedelta(days=DECLINE_DAYS)).strftime('%Y-%m-%d %H:%M:%S')


# ---------------------------------------------------------------------------------------------- old mails
_R_ITEM = re.compile(r"R:\d{6}/\d{4}[zZ][^'\"\r\n]*")


def path_lines_from_column(value) -> list:
    """ The column pms_in_msg.path holds str(list of R: lines) (db_main). Read without eval: every 'R:...' item,
        newest first as stored. A cut (VARCHAR) last item is kept only if it is a whole stamp. """
    return [m.group(0).strip() for m in _R_ITEM.finditer(_text(value))]


def local_sql_ts(value):
    """ rx_time of pms_in_msg ('%Y-%m-%d %H:%M:%S', local time of the box) -> epoch, None if unreadable """
    try:
        return time.mktime(time.strptime(_text(value).strip()[:19], '%Y-%m-%d %H:%M:%S'))
    except (ValueError, OverflowError):
        return None


def import_page(store, rows, cutoff_day: str, first_day: str, db=None) -> tuple:
    """ One page of bbs_in_paths_page rows [(MSGID, path, rx_time, typ)] into store (NetDayStore).
        Only days in [first_day, cutoff_day): later days are counted live already. -> (last MSGID, mails used) """
    last, used = 0, 0
    for msgid, path, rx_time, typ in rows:
        last = max(last, int(msgid or 0))
        ts = local_sql_ts(rx_time)
        if ts is None:
            continue
        day = utc_day(ts)
        if not first_day <= day < cutoff_day:
            continue
        lines = path_lines_from_column(path)
        if lines and store.add_mail(lines, ts, typ=_text(typ), db=db):
            used += 1
    return last, used


# ---------------------------------------------------------------------------------------------- monthly PN
_KIND_TEXT = {HINT_DIRECT: 'Direct partner', HINT_SECOND: 'Second way', HINT_PARTNER_BAD: 'Check partner'}


def format_suggestions(sugs, max_items: int = 10) -> str:
    """ Plain text for the monthly PN to the sysop (local, English like the other system mails) """
    out = ['Partner suggestions from the received mail of the last 30 days.',
           'Nothing was changed and no connection was made. Accept or decline them in the',
           'forward settings (button "Suggest partners"); declined ones stay quiet for 3 months.', '']
    for h in list(sugs or ())[:max_items]:
        head = f"{_KIND_TEXT.get(h.get('kind'), h.get('kind'))}: {h.get('subject')}"
        if h.get('kind') == HINT_DIRECT:
            mins = '' if h.get('med_s') is None else f", median {int(h['med_s']) // 60} min"
            out.append(f"{head} - {h.get('n')} mails on {h.get('days')} days ({round(100 * h.get('share', 0))} %), "
                       f"{h.get('hops')} hops via {h.get('via')}{mins}, reachable: {h.get('how')}")
        elif h.get('kind') == HINT_SECOND:
            out.append(f"{head} - {h.get('n')} mails, all via {h.get('via')}")
        else:
            why = ', '.join({'dup': f"{h.get('dup')} of {h.get('offers')} offers were duplicates",
                             'conn': f"{h.get('conn_err')} of {h.get('connects')} connects failed"}[r]
                            for r in h.get('reasons', ()))
            out.append(f"{head} - {why}")
    if len(sugs or ()) > max_items:
        out.append(f"... and {len(sugs) - max_items} more.")
    return '\n'.join(out) + '\n'
