"""
Is a connection really our forward partner? (Rights review L7)

The partner config (fwd_bbs_cfg, key = base call) names the exact call (dest_call, SSID included)
and the way (port_id, AXIP address). Before, any SSID of the base call over any way (port, Telnet,
NET/ROM L4, AXIP) got a forward session, skipped the BBS login and could feed in mails.

Rules for an INCOMING connection (our own outgoing forward is not checked here):
- call with SSID exactly as dest_call (no SSID = SSID 0);
- radio port: the configured port_id;
- AXIP: the configured port_id and the configured address (an AXIP partner without address is
  refused: any IP could claim the call);
- NET/ROM L4 circuit: only if the partner config allows it (fwd_in_l4, off by default);
- Telnet and the local link: never.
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


def partner_cfg(fwd_cfgs: dict, call: str) -> dict:
    """ The config of the partner with this base call or {}. """
    return dict((fwd_cfgs or {}).get(base_call(call), {}) or {})


def why_not_partner(cfg: dict, conn) -> str:
    """ '' if the connection matches the partner config, else a short reason (for the log). """
    if not cfg:
        return 'no partner'
    dest = norm_call(cfg.get('dest_call', ''))
    call = norm_call(getattr(conn, 'to_call_str', ''))
    if not dest or call != dest:
        return f'call {call} is not {dest}'
    way = conn_way(conn)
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
        host = str((cfg.get('axip_add') or ('', 0))[0] or '')
        conn_host = str((getattr(conn, 'axip_add', None) or ('', 0))[0] or '')
        if not host:
            return 'AXIP partner without address'
        if not _same_host(host, conn_host):
            return 'AXIP address'
    return ''


def is_partner_conn(fwd_cfgs: dict, conn) -> bool:
    return not why_not_partner(partner_cfg(fwd_cfgs, getattr(conn, 'to_call_str', '')), conn)
