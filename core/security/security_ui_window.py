"""
S2 facade of the security window (R63, Fern-GUI S2 for gui/security, KOORDINATION>SECURITY): what the window reads.
Every query is role admin (addresses, notes, the audit), local_only (S4: a remote admin reads them; R80,
SECURITY>KOORDINATION-770: the answer through net_mask.mask - no address, only tokens, but for P137) and slow
(worker thread, the answer as job_done.result, at most queries.RESULT_MAX_BYTES in the wire form). Without a
running security system the answers say so (active False, empty parts) - never 'allowed' or 'open'. Tk-free.

    query security.window(parts, known)   the asked parts of the published snapshot of the engine:
                {'active', 't', 'seq', 'same', 'truncated': [part], <part>: ...}; known = [t, seq] of the
                snapshot the window has: unchanged -> {'active', 't', 'seq', 'same': True} only. A part too large
                for the answer is cut (lists: the newest rows stay) and named in truncated; status carries the
                time of the latest ban (last_ban) of the whole list
    query security.cfg()                  the security config the engine runs with: {'cfg': {...}}
                (fields: version, enabled, tx_block, ban_*, retention_days, notice_keep_days, f2b_log,
                auto_protect, protect_private, protect, whitelist, trusted_proxies, own_call_guard, rules,
                port_allow, incoming_mode, cli_rights - no password, no key: host_mask.key is no config field)
    query security.archive(kind, since, until, skip)   one page of the archive 'events' | 'audit', newest first
                as read, given oldest first: {'rows', 'more', 'until', 'skip'} - more: older rows wait, asked
                with the until / skip given back (rows of the same second are never lost between pages)
    query security.stats(range_key)       the statistics tab of a range (core.security.stats.load_stats)
    query security.port_allow()           the allow lists per port: {'ports': [{port_id, name, typ, entry,
                state}], 'global'}
"""
import logging
import time
from collections.abc import Mapping

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.security.net_mask import net_answer
from core.ui_port.queries import RESULT_MAX_BYTES, query

WINDOW_PARTS = ('status', 'bans', 'calls', 'events', 'alerts', 'actions', 'audit', 'login_waits', 'notices',
                'own_call', 'hours', 'traffic', 'services', 'protect')
TAIL_PARTS = frozenset(('events', 'alerts', 'actions', 'audit'))     # lists with the newest row last
BUDGET = RESULT_MAX_BYTES - 24 * 1024       # room for the frame of the answer and the job_done fields
ARCHIVE_KINDS = ('events', 'audit')
ARCHIVE_SPAN_MAX = 400 * 86400              # since: at most this far back (retention is at most 3650 days, the
#                                             window asks 180 days at most)
ARCHIVE_PAGE_ROWS = 2000                    # rows of one page at most (and the byte budget)
SKIP_MAX = 100000
CFG_FIELDS = ('version', 'enabled', 'tx_block', 'ban_base_min', 'ban_factor', 'ban_max_min', 'ban_forget_days',
              'ban_permanent_after', 'retention_days', 'notice_keep_days', 'f2b_log', 'auto_protect',
              'protect_private', 'protect', 'whitelist', 'trusted_proxies', 'own_call_guard', 'rules', 'port_allow',
              'incoming_mode', 'cli_rights')     # security.cfg answers these only (RECHTE>KOORDINATION-84)


def _security(core):
    get = getattr(core, 'get_security', None)
    try:
        return get() if callable(get) else None
    except Exception as ex:             # B-0318: a broken getter is 'not running', never 'allowed'
        log_throttled(logger, logging.ERROR, ('sec_ui_window_get',), f'Security window facade: {ex!r}')
        return None


def _active(security) -> bool:
    try:
        return bool(security is not None and security.is_active())
    except Exception as ex:             # B-0318: not known is 'not running'
        log_throttled(logger, logging.ERROR, ('sec_ui_window_active',), f'Security window facade: state {ex!r}')
        return False


def _size(value) -> int:
    from core.ui_port import wire
    return len(wire.dumps(value).encode('utf-8'))


def _fit(out: dict, parts) -> list:
    """ cut the largest list part in half until the answer fits BUDGET; the parts cut """
    from core.ui_port.plain import plain
    cut = []
    sizes = {part: _size(plain(out[part])) for part in parts if part in out}
    while sum(sizes.values()) > BUDGET:
        lists = [p for p in sizes if isinstance(out[p], (list, tuple)) and out[p]]
        if not lists:
            break
        part = max(lists, key=lambda p: sizes[p])
        rows = out[part]
        keep = len(rows) // 2
        out[part] = rows[len(rows) - keep:] if part in TAIL_PARTS else rows[:keep]
        sizes[part] = _size(plain(out[part]))
        if part not in cut:
            cut.append(part)
    return cut


@query('security.window', role='admin', local_only=True, slow=True, with_client=True,
       args={'parts': list, 'known': (list, None)})
@net_answer
def _window(core, parts, known):
    """ the window's snapshot parts (WINDOW_PARTS) -> {active, t, seq, parts} or {same: True} when known = [t, seq]
    is unchanged; fitted to the result budget, cut parts named in truncated. A failing getter: active False (B-0318) """
    if not parts or len(parts) > len(WINDOW_PARTS) or any(p not in WINDOW_PARTS for p in parts):
        raise ValueError(f'parts: some of {", ".join(WINDOW_PARTS)}')
    security = _security(core)
    active = _active(security)
    try:
        snap = security.snapshot() if security is not None else {}
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('sec_ui_window_snap',), f'Security window facade: snapshot {ex!r}')
        snap = {}
    snap = snap if isinstance(snap, Mapping) else {}       # the engine's snapshot may come frozen
    head = {'active': active, 't': snap.get('t', 0), 'seq': snap.get('seq', 0)}
    if known is not None and list(known) == [head['t'], head['seq']] and snap:
        return dict(head, same=True)
    out = dict(head, same=False)
    for part in parts:
        value = snap.get(part)
        if part == 'status':
            value = dict(value or {})
            bans = snap.get('bans') or ()
            value['last_ban'] = max((b.get('start', 0) for b in bans if isinstance(b, Mapping)), default=0)
            per = value.get('per_service')
            if isinstance(per, Mapping) and isinstance(per.get('lines'), Mapping):
                # keys (service, port) are no wire data: rows [service, port, counts] (core.security.lines reads both)
                value['per_service'] = dict(per, lines=[[key[0], key[1], ent] for key, ent in per['lines'].items()
                                                        if isinstance(key, tuple) and len(key) == 2])
        elif value is None:
            value = {} if part in ('own_call', 'traffic') else []
        out[part] = value
    out['truncated'] = _fit(out, parts)
    return out


@query('security.cfg', role='admin', local_only=True, slow=True, with_client=True)
@net_answer
def _cfg(core):
    """ the security config for the rules tab -> {cfg} (None without a running system); no secret field in it """
    security = _security(core)
    admin = getattr(security, 'admin', None)
    if admin is None:
        return {'cfg': None}
    try:
        cfg = admin.get_cfg()
    except Exception as ex:             # B-0318: no config is 'not known', never an empty (open) one
        log_throttled(logger, logging.ERROR, ('sec_ui_window_cfg',), f'Security window facade: config {ex!r}')
        return {'cfg': None}
    if not isinstance(cfg, Mapping):
        return {'cfg': None}
    # only the documented fields: a field added to the config later is not sent until it is listed here
    return {'cfg': {k: cfg[k] for k in CFG_FIELDS if k in cfg}}


@query('security.archive', role='admin', local_only=True, slow=True, with_client=True,
       args={'kind': str, 'since': float, 'until': (float, None), 'skip': (int, 0)})
@net_answer
def _archive(core, kind, since, until, skip):
    """ one page of the events or audit archive (newest first read, answered oldest first) since .. until, skip rows
    of the second of until already shown; bounded by rows, budget, SKIP_MAX and ARCHIVE_SPAN_MAX """
    if kind not in ARCHIVE_KINDS:
        raise ValueError(f'kind: one of {", ".join(ARCHIVE_KINDS)}')
    if not 0 <= skip <= SKIP_MAX:
        raise ValueError(f'skip: 0 .. {SKIP_MAX}')
    now = time.time()
    since = max(float(since), now - ARCHIVE_SPAN_MAX)
    security = _security(core)
    reader = getattr(security, 'iter_archive_newest', None)
    if not callable(reader):
        return {'rows': [], 'more': False, 'until': None, 'skip': 0}
    from core.ui_port.plain import plain
    rows, used, more = [], 0, False
    for num, rec in enumerate(reader(kind, since, until)):
        if num < skip:
            continue
        size = _size(plain(rec)) + 2
        if len(rows) >= ARCHIVE_PAGE_ROWS or used + size > BUDGET:
            more = True
            break
        rows.append(rec)
        used += size
    if not rows:
        return {'rows': [], 'more': False, 'until': None, 'skip': 0}
    rows = [rec for rec in rows if isinstance(rec, Mapping)]
    if not rows:
        return {'rows': [], 'more': False, 'until': None, 'skip': 0}
    oldest = rows[-1].get('t', 0)
    same = sum(1 for rec in rows if rec.get('t', 0) == oldest)
    # the next page: every row up to the oldest second (until just above it), without the ones of that second
    # given already - the archive reads in a fixed order, so they come first again
    nxt_until = float(oldest) + 1e-6
    nxt_skip = same + (skip if until is not None and nxt_until == until else 0)
    rows.reverse()
    return {'rows': rows, 'more': more, 'until': nxt_until, 'skip': nxt_skip}


@query('security.stats', role='admin', local_only=True, slow=True, with_client=True,
       args={'range_key': str})
@net_answer
def _stats(core, range_key):
    """ the statistics tab's data of one range (24h, 7d, 30d, 180d): hour buckets and top counts """
    from core.security.stats import RANGES, load_stats
    if range_key not in RANGES:
        raise ValueError(f'range_key: one of {", ".join(RANGES)}')
    security = _security(core)
    if security is None:
        return None
    try:
        snap = security.snapshot()
    except Exception as ex:             # as _window: a broken snapshot gives no hours, never an exception
        log_throttled(logger, logging.ERROR, ('sec_ui_window_snap',), f'Security window facade: snapshot {ex!r}')
        snap = {}
    snap = snap if isinstance(snap, Mapping) else {}
    return load_stats(security, range_key, list(snap.get('hours') or []))


def _ports() -> list:
    """ [(port_id, name, typ)] of the configured ports """
    from cfg.popt_config import POPT_CFG
    out = []
    for port_id, cfg in (POPT_CFG.get_port_CFGs() or {}).items():
        try:
            out.append((int(port_id), str(cfg.get('parm_PortName', '') or ''), str(cfg.get('parm_PortTyp', '') or '')))
        except (TypeError, ValueError, AttributeError):
            continue
    return sorted(out)


@query('security.port_allow', role='admin', local_only=True, slow=True, with_client=True)
@net_answer
def _port_allow(core):
    """ the port allow page -> {active, ports: [{port_id, name, typ, entry, state}]}; state None while the system
    does not run (unknown, never open) """
    security = _security(core)
    admin = getattr(security, 'admin', None)
    active = _active(security)
    cfg = (admin.get_cfg().get('port_allow') or {}) if admin is not None else {}
    cfg = cfg if isinstance(cfg, Mapping) else {}
    rows = []
    for port_id, name, typ in _ports():
        state = security.port_allow_state(port_id) if active else None
        rows.append({'port_id': port_id, 'name': name, 'typ': typ, 'entry': cfg.get(str(port_id)),
                     'state': state})
    return {'active': active, 'ports': rows}
