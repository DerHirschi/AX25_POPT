"""
Is a connection really our forward partner? (Rights review L7)

The partner config (fwd_bbs_cfg, key = base call) names the call (dest_call) and the way (port_id, AXIP
address). Before L7, any call over any way (port, Telnet, NET/ROM L4, AXIP) got a forward session, skipped the
BBS login and could feed in mails.

Rules for an INCOMING connection (our own outgoing forward is not checked here):
- base call as dest_call; the SSID does not count (user decision BBS-76: digis and nodes change it). Only if
  several partners share the base call, the exact SSID picks one; without an exact match it is refused;
- radio port: the configured port_id;
- AXIP: the configured port_id and the configured address (an AXIP partner without address is
  refused: any IP could claim the call);
- NET/ROM L4 circuit: only if the partner config allows it (fwd_in_l4, off by default);
- Telnet: never;
- local link (node -> box on the same host, R47 KOORDINATION>BBS-72, SECURITY>BBS-37): only exactly one hop,
  followed back by object reference to the caller's own connection at the node, which must be alive, incoming,
  wired to this very link, with a proven call equal to dest_call; that connection must then pass the rules above
  (port, AXIP address, L4 only with fwd_in_l4, Telnet never). Anything unknown refuses.
Pure module, no Tk.
"""
import logging
import threading
import time

WAY_PORT   = 'PORT'
WAY_AXIP   = 'AXIP'
WAY_TELNET = 'TELNET'
WAY_L4     = 'L4'
WAY_LOCAL  = 'LOCAL'


def norm_call(call) -> str:
    call = str(call or '').strip().upper()
    if call.endswith('-0'):
        call = call[:-2]
    return call


def base_call(call) -> str:
    return norm_call(call).split('-')[0]


def _is_l4_session(conn) -> bool:
    for cls in type(conn).__mro__:
        if cls.__name__ in ('NetRomL4Session', 'LocalLinkSession'):
            return True
    return False


# Host names of AXIP partners, resolved off the CLI/port thread (review R19d SOLL 1): a slow DNS must
# not stall an incoming connect. {host: (ips, next_due_stamp, last_ok)}; a name not resolved yet does not match.
DNS_TTL = 600           # s, then resolved again in the background (the old IPs count meanwhile)
DNS_STALE_MAX = 3600    # s after the last successful lookup the old IPs count at most (review P19 SOLL-3)
DNS_NEG_TTL = 30        # s after a FAILED lookup until the next try (review P19R S1)
DNS_WARN_EVERY = 3600   # s, one log line per host name and hour for a failed lookup
DNS_WAIT = 0.5          # s the caller waits at most for the FIRST lookup of a name (cache miss)
_dns_cache = {}
_dns_pending = {}       # host -> Event, set when the lookup is done
_dns_warned = {}        # host -> time of the last log line about a failed lookup
_dns_lock = threading.Lock()


def _resolve(host: str):
    import socket
    try:
        ips = frozenset(info[4][0] for info in socket.getaddrinfo(host, None))
    except Exception:       # OSError/UnicodeError, ValueError (NUL in the name), a broken resolver: a failed lookup
        # before only OSError/UnicodeError: anything else ended the thread with a CRITICAL and left the host in
        # _dns_pending for good - never looked up again until the restart (logscan r42)
        ips = None
    now = time.time()
    warn = False
    with _dns_lock:
        done = _dns_pending.pop(host, None)
        if ips is not None:
            _dns_cache[host] = (ips, now, now)
        else:
            # failed: keep old IPs up to DNS_STALE_MAX after the last good lookup (a DDNS address can
            # belong to someone else by then, review P19 SOLL-3), try again after DNS_NEG_TTL
            # (stamp backdated, review P19R S1/N2)
            old, _stamp, last_ok = _dns_cache.get(host, (frozenset(), 0, 0))
            if now - last_ok >= DNS_STALE_MAX:
                old = frozenset()
            _dns_cache[host] = (old, now - DNS_TTL + DNS_NEG_TTL, last_ok)
            if now - _dns_warned.get(host, 0) >= DNS_WARN_EVERY:
                _dns_warned[host] = now
                warn = True
    if warn:
        from cfg.log_helpers import mask_host        # host name only masked in the log (log guide rule 7)
        logging.getLogger('PoPT').warning(f'BBS: AXIP address {mask_host(host)} of a forward partner not resolved '
                                          f'(DNS), the old addresses count at most {DNS_STALE_MAX // 60} min '
                                          f'after the last good lookup, then the partner is refused until it is '
                                          f'(retry in {DNS_NEG_TTL} s)')
    if done is not None:
        done.set()


def _is_ip(host: str) -> bool:
    import ipaddress
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def resolve_later(host: str, now=None):
    """ Start the background lookup of `host` unless it is an IP, cached and fresh, or running.
        Returns the Event of a running lookup (None if nothing runs). """
    if not host or _is_ip(host):
        return None
    now = time.time() if now is None else now
    with _dns_lock:
        hit = _dns_cache.get(host)
        if host in _dns_pending:
            return _dns_pending[host]
        if hit is not None and now - hit[1] < DNS_TTL:
            return None
        done = _dns_pending[host] = threading.Event()
    threading.Thread(target=_resolve, args=(host,), name='BBS-AXIP-DNS', daemon=True).start()
    return done


def prime_hosts(fwd_cfgs: dict) -> None:
    """ BBS start / config change: look up the AXIP host names of all partners in the background. """
    hosts = set()
    for cfg in dict(fwd_cfgs or {}).values():
        axip = (cfg or {}).get('axip_add') or ('', 0)
        host = str(axip[0] if isinstance(axip, (list, tuple)) and axip else '').strip()
        if host:
            hosts.add(host)
        resolve_later(host)
    with _dns_lock:                     # names of removed partners (review P19R N3)
        for host in [h for h in _dns_cache if h not in hosts and h not in _dns_pending]:
            del _dns_cache[host]


def _same_host(cfg_host: str, conn_host: str) -> bool:
    """ The configured AXIP address (IP or host name) against the IP of the connection.
        A host name matches from the cache, refreshed in the background; only a name never looked up
        (normally done at BBS start, prime_hosts) waits up to DNS_WAIT for its first lookup. """
    if not cfg_host or not conn_host:
        return False
    if cfg_host == conn_host:
        return True
    if _is_ip(cfg_host):
        return False                    # an IP that differs
    done = resolve_later(cfg_host)
    with _dns_lock:
        hit = _dns_cache.get(cfg_host)
    if hit is None and done is not None:
        done.wait(DNS_WAIT)
        with _dns_lock:
            hit = _dns_cache.get(cfg_host)
    if not hit or conn_host not in hit[0]:
        return False
    # also when no lookup ran for long (e.g. a hanging resolver): no old address past DNS_STALE_MAX
    return time.time() - hit[2] < DNS_STALE_MAX


def conn_way(conn) -> str:
    check = getattr(conn, 'is_local_link', None)
    try:
        if callable(check) and check() is True:
            return WAY_LOCAL
    except Exception as ex:
        # fail closed (B-0318): unknown whether a local link -> treat it as one, it is no forward partner
        from cfg.log_helpers import log_throttled
        log_throttled(logging.getLogger('PoPT'), logging.ERROR, ('bbs_conn_way', type(ex).__name__),
                      f'BBS: local link check failed ({type(ex).__name__}), connection taken as local link')
        return WAY_LOCAL
    # NET/ROM L4: not only by the circuit (it can still be missing while the session is built)
    if getattr(conn, 'circuit', None) is not None or _is_l4_session(conn):
        return WAY_L4
    port = getattr(conn, 'own_port', None)
    if getattr(port, 'port_kind', '') == 'TELNET':
        return WAY_TELNET
    if str(getattr(port, 'port_typ', '') or '').upper() == 'AXIP':
        return WAY_AXIP
    return WAY_PORT


def _conn_alive(conn) -> bool:
    """ The connection still runs: an AX.25 link in state 5+ and not closed, an L4/local session not ended. Unknown
        kind: no (fail closed). """
    if getattr(conn, '_disconnected', None) is True or getattr(conn, 'closed', False) is True:
        return False
    state = getattr(conn, '_l3_state_exec', None)
    if state is not None:
        return int(getattr(state, 'stat_index', 0)) >= 5
    return getattr(conn, '_disconnected', None) is False


def _is_incoming(conn) -> bool:
    try:
        return getattr(conn, 'is_incoming_conn', False) is True
    except Exception:          # property of a half built connection: not incoming (fail closed, logged by caller)
        return False


def local_origin(conn):
    """ (origin connection, '') of a local link target session, or (None, reason). Object references only
        (target -> _wire -> LINK_Connection), never a search by call (SECURITY>BBS-37 a). """
    chain = tuple(getattr(conn, 'local_chain', ()) or ())
    if len(chain) != 2:
        return None, f'local chain of {len(chain)} stations'
    wire = getattr(conn, '_wire', None)
    if wire is None or getattr(wire, '_wire', None) is not conn or getattr(wire, 'cli_uplink', False) is not True:
        return None, 'link not wired'
    if getattr(wire, '_wire_end', '') or not _conn_alive(wire):
        return None, 'link ended'
    origin = getattr(wire, 'LINK_Connection', None)
    if origin is None or origin is conn or origin is wire:
        return None, 'no origin'
    if getattr(origin, 'LINK_Connection', None) is not wire:
        return None, 'origin linked elsewhere'
    check = getattr(origin, 'is_local_link', None)
    if callable(check) and check() is not False:
        return None, 'origin is a local link'
    if not _conn_alive(origin):
        return None, 'origin ended'
    if not _is_incoming(origin):
        return None, 'origin not incoming'
    if getattr(conn, 'call_unproven', None) is not False:
        return None, 'call unproven'
    if norm_call(getattr(origin, 'to_call_str', '')) != norm_call(getattr(conn, 'to_call_str', '')):
        return None, 'other call at the node'
    return origin, ''


def _origin_way(conn) -> str:
    """ The way of the origin at the node: a known kind or '' (unknown kind refuses, SECURITY>BBS-37 b). """
    if getattr(conn, 'circuit', None) is not None or _is_l4_session(conn):
        return WAY_L4
    port = getattr(conn, 'own_port', None)
    if port is None or getattr(conn, '_l3_state_exec', None) is None:
        return ''
    if getattr(port, 'port_kind', '') == 'TELNET':
        return WAY_TELNET
    if str(getattr(port, 'port_typ', '') or '').upper() == 'AXIP':
        return WAY_AXIP
    return WAY_PORT


AMBIGUOUS = '_ambiguous_partners'


def partner_key(fwd_cfgs: dict, call: str):
    """ (key of the partner entry for this call or None, dest calls when several entries share the base call and
        none has the exact SSID, else ()). The ONE lookup of a partner: the partner check, the S&F password
        challenge and the forward session all take this entry (H48F-BBS-2). """
    cfgs = fwd_cfgs or {}
    want = norm_call(call)
    same = []
    for key, cfg in cfgs.items():
        if not isinstance(cfg, dict):
            continue
        dest = norm_call(cfg.get('dest_call', '') or key)
        if base_call(dest) == base_call(want):
            same.append((dest, key))
    if len(same) > 1:
        exact = [key for dest, key in same if dest == want]
        if len(exact) == 1:
            return exact[0], ()
        return None, tuple(sorted(dest for dest, _k in same))
    if same:
        return same[0][1], ()
    key = base_call(call)
    return (key, ()) if isinstance(cfgs.get(key), dict) else (None, ())


def partner_cfg(fwd_cfgs: dict, call: str) -> dict:
    """ The config of the partner with this base call or {}. User decision (BBS-76): the SSID of a partner does not
        count, digis and nodes change it. Only if several entries share the base call, the exact SSID picks one;
        without an exact match -> a marker config that why_not_partner refuses (never the first of the list). """
    key, several = partner_key(fwd_cfgs, call)
    if several:
        return {AMBIGUOUS: several, 'dest_call': base_call(norm_call(call))}
    return dict((fwd_cfgs or {}).get(key) or {}) if key is not None else {}


def ssid_ignored(cfg: dict, conn) -> bool:
    """ the call of conn differs from dest_call in the SSID only (for the log line that names the SSID) """
    dest = norm_call((cfg or {}).get('dest_call', ''))
    call = norm_call(getattr(conn, 'to_call_str', ''))
    return bool(dest) and call != dest and base_call(call) == base_call(dest)


def why_not_partner(cfg: dict, conn) -> str:
    """ '' if the connection matches the partner config, else a short reason (for the log). """
    if not cfg:
        return 'no partner'
    dest = norm_call(cfg.get('dest_call', ''))
    call = norm_call(getattr(conn, 'to_call_str', ''))
    if cfg.get(AMBIGUOUS):
        return f"several partners for {base_call(call)} ({', '.join(cfg[AMBIGUOUS])}), SSID {call} not unique"
    way = conn_way(conn)
    if way != WAY_LOCAL and not _is_incoming(conn):
        # H48-BBS-6 B (SECURITY>BBS-50): only a connection that says is_incoming_conn True; missing, not True or an
        # error -> refused. The own forward runs on the task's own session; the local link checks its origin itself
        return 'outgoing connection'
    # user decision (BBS-76): the base call counts on every way; the SSID is changed by digis and nodes
    if not dest or base_call(call) != base_call(dest):
        return f'call {call} is not {dest}'
    if way == WAY_LOCAL:
        return _why_not_local(cfg, conn)
    return _why_not_direct(cfg, conn, way)


def _why_not_local(cfg: dict, conn) -> str:
    try:
        origin, why = local_origin(conn)
        if origin is None:
            return f'way {WAY_LOCAL}: {why}'
        way = _origin_way(origin)
        if not way:
            return f'way {WAY_LOCAL}: origin of unknown kind'
        why = _why_not_direct(cfg, origin, way)
    except Exception as ex:
        # B-0318 (SECURITY>BBS-37 d): any error while looking -> refuse, one throttled line
        from cfg.log_helpers import log_throttled
        log_throttled(logging.getLogger('PoPT'), logging.ERROR, ('bbs_local_origin', type(ex).__name__),
                      f'BBS: origin of a local link not checked ({type(ex).__name__}), no forward partner')
        return f'way {WAY_LOCAL}: origin not checked'
    return f'way {WAY_LOCAL} via {way}: {why}' if why else ''


def _why_not_direct(cfg: dict, conn, way: str) -> str:
    if way in (WAY_TELNET, WAY_LOCAL):
        return f'way {way}'
    if way == WAY_L4:
        return '' if cfg.get('fwd_in_l4', False) else 'way L4 not allowed'
    try:
        port_ok = int(getattr(conn, 'port_id', -1)) == int(cfg.get('port_id', -2))
    except (TypeError, ValueError):
        port_ok = False
    if not port_ok:
        return f'port {getattr(conn, "port_id", "?")}'
    if way == WAY_AXIP:
        host = str((cfg.get('axip_add') or ('', 0))[0] or '').strip()     # ' ' is no address (as check_partner)
        conn_host = str((getattr(conn, 'axip_add', None) or ('', 0))[0] or '')
        if not host:
            # N148 (user, BBS-75 c): no address entered -> accepted; a set S&F password is checked in the forward
            # session (fail closed there). Switch axip_no_addr_strict: without a password refused.
            if cfg.get('axip_no_addr_strict', False) and not _has_sf_pw(cfg):
                return 'AXIP partner without address and without password'
            return ''
        if not _same_host(host, conn_host):
            return 'AXIP address'
    return ''


def _has_sf_pw(cfg: dict) -> bool:
    return str((cfg or {}).get('sf_pw_type', 'OFF') or 'OFF').upper() != 'OFF'


def axip_without_address(cfg: dict, conn) -> bool:
    """ the partner came over AXIP (directly or as the origin of the local link) and has no address entered: its
        call is not checked by the address (for the session log, N148). Never raises. """
    try:
        if str(((cfg or {}).get('axip_add') or ('', 0))[0] or '').strip():
            return False
        way = conn_way(conn)
        if way == WAY_LOCAL:
            origin = local_origin(conn)[0]
            return origin is not None and _origin_way(origin) == WAY_AXIP
        return way == WAY_AXIP
    except Exception:          # only for the log line: no line rather than a wrong one
        return False


def sysop_hint(cfg: dict, conn, reason: str) -> str:
    """ One line for the sysop: what does the partner entry lack (KOORDINATION>BBS-72). Addresses masked.
        Never raises: '' if no hint fits or anything fails. """
    try:
        return _sysop_hint(cfg, conn, reason)
    except Exception:          # only a log hint, the refusal stands; the reason is logged by the caller anyway
        return ''


def _sysop_hint(cfg: dict, conn, reason: str) -> str:
    from cfg.log_helpers import mask_host
    name = base_call(cfg.get('dest_call', '') or getattr(conn, 'to_call_str', ''))
    if reason.endswith('AXIP partner without address and without password'):
        return f'{name}: no AXIP address and no forward password, but "without address only with password" is ' \
               f'set (forward config)'
    if reason.endswith('AXIP address'):
        origin = local_origin(conn)[0] if conn_way(conn) == WAY_LOCAL else conn
        host = str((getattr(origin, 'axip_add', None) or ('', 0))[0] or '')
        return f'{name} came from {mask_host(host) or "?"}, not from the AXIP address in forward config'
    if reason.endswith('way L4 not allowed'):
        return f'forward over NET/ROM L4 not allowed for {name} in forward config (fwd_in_l4)'
    if ': port ' in reason or reason.startswith('port '):
        came = reason.rsplit('port ', 1)[-1]
        return f"{name} came in on port {came}, forward config has port {cfg.get('port_id', '?')}"
    if reason.startswith('several partners'):
        return f'{name}: several forward partner entries with this call and none with this SSID - give each entry ' \
               f'its exact SSID or keep only one (forward config)'
    if reason.startswith('call '):
        return f"call must be {base_call(cfg.get('dest_call', ''))} with any SSID (forward config)"
    if 'TELNET' in reason:
        return f'{name} came over Telnet: forward over Telnet is never accepted'
    if reason.startswith(f'way {WAY_LOCAL}'):
        return f'{name} came over the local link, but its own connection to the node is not checkable ({reason})'
    return ''


def is_partner_conn(fwd_cfgs: dict, conn) -> bool:
    return not why_not_partner(partner_cfg(fwd_cfgs, getattr(conn, 'to_call_str', '')), conn)
