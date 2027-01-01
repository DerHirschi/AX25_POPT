"""
PRIO 144 A16 (R83, sketch DEV-Plan-Wizard/berichte/SKIZZE_PRIO144_AX25_CONNECT_KETTE.md, decisions F1-F4): the
chains of the panel "Connect chain" in the route audit's AX.25 area (gui/netmap/chain_panel.Chain). Tk-free.

    history_chain   the way of the chosen table row itself (route id 'port|TARGET|D1,D2' and its facts from
                    route_detail): always first - the way that has worked
    graph_chains    the ways of net.route (spec 5.3/5.4: short / best / safe, mixed chains over nodes); one with
                    the digis of the history is not shown again, only its certainty goes into the history chain
    checked         a chain after "check way": net.station of each link - its last heard time into the reason,
                    a link not heard for STALE_S (or unknown) becomes uncertain

Texts through s (get_strTab of the window). Nothing here sends: a chain is a suggestion (spec 5.4).
"""
import time

from gui.netmap import model
from gui.netmap.chain_panel import Chain, dial_of

CERT_RANK = {'proven': 0, 'reported': 1, 'uncertain': 2}
STALE_S = 24 * 3600.0           # "check way": a link not heard for a day is uncertain
REASON_KEYS = ('mh', 'conn', 'live')        # net.route's source names with a text (ra_cc_reason_<name>)
COLUMNS = ('link', 'cert', 'reason')        # the panel's columns
MAX_HOPS = 12                   # net.route max_hops (spec 5.4)
DIGIS_MAX = 8                   # AX.25: a connect has at most 8 digis (spec 5.3 too_many_digis)


def age_text(seconds) -> str:
    """ '5 min', '3 h', '2 d' """
    seconds = max(0.0, float(seconds))
    if seconds < 5400:
        return f'{max(1, int(seconds // 60))} min'
    if seconds < 2 * 86400:
        return f'{int(seconds // 3600)} h'
    return f'{int(seconds // 86400)} d'


def _better(a: str, b: str) -> str:
    return a if CERT_RANK.get(a, 2) <= CERT_RANK.get(b, 2) else b


def split_route_id(rid) -> tuple:
    """ 'port|TARGET|D1,D2' (core/statistics/ax25_routes_provider.route_id) -> (port or -1, target, [digis]) """
    parts = str(rid or '').split('|')
    if len(parts) != 3:
        return -1, '', []
    try:
        port = int(parts[0])
    except ValueError:
        port = -1
    return port, parts[1].strip().upper(), [d for d in parts[2].split(',') if d]


def _connect(target: str, digis) -> str:
    return f"C {target} via {' '.join(digis)}" if digis else f'C {target}'


def _same_way(path: model.Path, digis) -> bool:
    return path.kind == 'ax25' and path.digis == list(digis)


def _cert_text(s, cert) -> str:
    return s('nm_cert_' + (cert if cert in CERT_RANK else 'uncertain'))


def _reason(s, hop: model.Hop, first: bool = False) -> str:
    if hop.link == 'node_connect':
        return s('ra_cc_reason_node').format(at=hop.a)
    if hop.link == 'netrom':
        return s('ra_cc_reason_netrom').format(at=hop.a)
    names = [n for n in str(hop.reason or '').replace(',', ' ').split() if n in REASON_KEYS]
    if names:       # the first link starts at the own station: heard directly
        return ', '.join(s('ra_cc_reason_mh_direct' if n == 'mh' and first else 'ra_cc_reason_' + n).format(
            digi=hop.a) for n in names)
    return hop.reason or '-'


def history_chain(s, rid: str, facts, period: str, route: model.RouteResult = None, now: float = None) -> Chain:
    """ the way of the table row: digis with the connects of the period, the destination with its last heard time;
    the certainty of a net.route way over the same digis goes in (the better one) """
    now = time.time() if now is None else now
    port, target, digis = split_route_id(rid)
    facts = facts if isinstance(facts, dict) else {}
    n, ok = int(facts.get('connects') or 0), int(facts.get('ok') or 0)
    cert = 'proven' if ok else ('uncertain' if n else 'reported')
    graph = next((p for p in (route.paths if route is not None else ()) if _same_way(p, digis)), None)
    hops = {h.b: (k, h) for k, h in enumerate(graph.hops)} if graph is not None else {}
    rows = []
    for digi in digis:
        k, hop = hops.get(digi, (0, None))
        c = _better(cert, hop.cert) if hop is not None else cert
        reason = s('ra_cc_reason_hist').format(ok=ok, n=n, period=period) if n else (
            _reason(s, hop, k == 0) if hop is not None else s('ra_cc_reason_heard_way'))
        rows.append((digi, _cert_text(s, c), reason))
    heard = facts.get('heard')
    reason = s('ra_cc_reason_target').format(age=age_text(now - heard)) if isinstance(heard, (int, float)) else (
        s('ra_cc_reason_hist').format(ok=ok, n=n, period=period) if n else s('ra_cc_reason_heard_way'))
    _k, hop = hops.get(target, (0, None))
    rows.append((target, _cert_text(s, _better(cert, hop.cert) if hop is not None else cert), reason))
    connect = _connect(target, digis)
    too_long = len(digis) > DIGIS_MAX
    text = s('ra_cc_too_many') if too_long else connect
    if any(row[1] == s('nm_cert_uncertain') for row in rows):
        text += '  ' + s('nm_nr_has_uncertain')
    return Chain(title=s('ra_cc_chain_hist').format(i=1, n=len(digis)), rows=rows, calls=list(digis) + [target],
                 dial='' if too_long else dial_of(connect), port=port, copy=connect, text=text)


def graph_chains(s, route: model.RouteResult, digis=(), first: int = 2) -> list:
    """ the ways of net.route, numbered from first; the one with the history's digis left out """
    out = []
    for path in (route.paths if route is not None else ()):
        if _same_way(path, digis):
            continue
        i = first + len(out)
        mode = s('ra_cc_mode_' + path.mode) if path.mode in ('short', 'best', 'safe') else (path.mode or '-')
        rows = [(h.b, _cert_text(s, h.cert), _reason(s, h, k == 0)) for k, h in enumerate(path.hops)]
        calls = [h.b for h in path.hops]
        if path.kind == 'mixed' and path.stages:
            title = s('ra_cc_chain_mixed').format(i=i, mode=mode, n=len(path.stages))
            steps = [st.connect for st in path.stages if st.connect]
            first_connect = path.stages[0].connect or path.connect
            copy = '\n'.join(steps)
            text = ' → '.join(steps)
        else:
            title = s('ra_cc_chain_graph').format(i=i, mode=mode, n=len(path.digis))
            first_connect = path.connect
            copy = model.connect_hint(path)
            text = path.connect or s('ra_cc_too_many')
        if path.uncertain:
            text += '  ' + s('nm_nr_has_uncertain')
        out.append(Chain(title=title, rows=rows, calls=calls, dial=dial_of(first_connect), port=path.port,
                         copy=copy, text=text))
    return out


def checked(s, chain: Chain, stations: dict, now: float = None) -> Chain:
    """ "check way": stations {call: net.station answer}; the reason of each link gets its last heard time, a
    link not heard for STALE_S or not known becomes uncertain. A call without an answer stays as it is """
    now = time.time() if now is None else now
    rows = []
    for call, row in zip(chain.calls, chain.rows):
        st = stations.get(call)
        if not isinstance(st, dict):
            rows.append(row)
            continue
        row = list(row)
        last = st.get('last')
        if not st.get('known'):
            row[1], note = s('nm_cert_uncertain'), s('ra_cc_check_unknown')
        elif isinstance(last, (int, float)) and now - last > STALE_S:
            row[1], note = s('nm_cert_uncertain'), s('ra_cc_check_stale').format(age=age_text(now - last))
        elif isinstance(last, (int, float)):
            note = s('ra_cc_check_heard').format(age=age_text(now - last))
        else:
            note = s('ra_cc_check_unknown')
        row[2] = f'{row[2]} · {note}' if row[2] and row[2] != '-' else note
        rows.append(tuple(row))
    return Chain(title=chain.title, rows=rows, calls=list(chain.calls), dial=chain.dial, port=chain.port,
                 copy=chain.copy, text=chain.text)
