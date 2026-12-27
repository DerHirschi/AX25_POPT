"""
Converse settings (DEV-Converse, released KOORDINATION>CONFIG-21, host keys KOORDINATION>CONVERSE-8).
Tk-free core module without imports from the converse package (no import cycle).

    POPT_CFG.get_converse_cfg() -> {'rate_lines': 20, 'rate_window': 10, 'host_enabled': False, ...}

rate_lines    flood protection: lines per window and user, 0 = off (0..200)
rate_window   length of the window in seconds (1..120)
host_enabled  master switch of the conversd host links (default off; nothing is dialed or accepted)
hostname      converse host name, '' = node call; 4..9 characters [a-z0-9.-] with a letter
host_ssid     SSID of the own call when dialing a partner (0..15)
station_call  own converse station (PRIO 55): call of a PoPT station with CLI 'CONV'; host links dial
              from it. '' (default) = node call with host_ssid, as before. Connects to any CONV station
              land in the converse; an invalid call is read as ''
nodes_alias   alias of the converse station in the NET/ROM broadcast (NODES), like xnet's 'CONV'
              node: '' (default) = not announced. Needs station_call; the routing engine adds it as
              a local station (with_converse_alias), an entry of the sysop in the routing list
              'local' for the same call wins. Up to 6 characters A-Z 0-9 - _ (TNN alias)
host_links    configured partners (TNN permlinks), at most 10, names unique; one entry:
              {'name': 'md2nod', 'call': 'MD2NOD-3', 'mode': 'l2'|'l4'|'accept'|'tcp',
               'port_id': 0, 'via': ['MD5DIG'], 'enabled': True}
              mode 'tcp' (PRIO 56 S1, host link over TCP to PoPT/TNN/conversd) adds
               'addr': host name or IP, 'tcp_port': 1..65535,
               'fallback': ''|'l2'|'l4' (dialed when TCP fails; needs the call, 'l2' a port),
               'to_radio': False - lines of this partner may go to radio links and radio users
               (radio boundary, default off: an internet partner stays off the air);
              the call may be '' for a 'tcp' partner without fallback (conversd has none)
              invalid entries are dropped, not repaired
host_limits   overrides of the link limits (HOST_LIMITS of converse/hostcmds.py), each within
              HOST_LIMIT_RANGES; unknown keys and invalid values are dropped (built-in value then)
trace         protocol trace of the host links to channel 32767 (default off)
web_hostnet   users of the web converse (PRIO 42) are visible in the host network (default off:
              they and their texts stay on this host)
tcp_listen    TCP server for host links (PRIO 56 S2, default off; only with host_enabled): accepts
              only configured partners - way 'tcp', or 'accept' with an 'addr' - from their address
tcp_bind      IP address of the server (default 127.0.0.1; '0.0.0.0' / '::' = all)
tcp_listen_port  port of the server (default 3600, 1..65535)
guard         protection of the host network (PRIO 56 S3, converse/guard.py), see normalize_guard:
              {'rate_host': 150, 'rate_user': 40, 'rate_channel': 100, 'rate_window': 10,
               'bans': [{'kind': 'host'|'call'|'channel', 'value': 'md2nod', 'reason': '',
                         'until': 0 (= no end, else epoch seconds), 'on': True}],
               'filters': [{'kind': 'word'|'regex'|'len'|'ctrl', 'value': 'text' or a length,
                            'dir': 'from_net'|'to_net'|'both'|'all', 'action': 'drop'|'count',
                            'on': True}]}
              rates: host lines per window per origin host / user / channel, 0 = off;
              filter 'dir': from_net = lines of internet links, to_net = lines to them, both = the
              two, all = every host link

admins        converse admins of this host (N118): calls without SSID, at most 20; operator rights in
              the converse like a node sysop. Only the sysop changes the list; never sent to other hosts
admin_needs_sys  the admin list applies only to a user who also passed the SYS login (default off: an
              AX.25 call on the list is enough; over Telnet, web, mesh or TCP never without a verified login)
chanops       fixed channel operators (N118): [{'call': 'MD2BBB', 'channel': 5}], at most 50; +o when
              the call joins that channel

Unknown keys are kept (settings of a newer PoPT). IRC only after its own release.
"""
import re

LIMITS = {
    'rate_lines': (0, 200),
    'rate_window': (1, 120),
    'host_ssid': (0, 15),
}
HOST_LIMIT_RANGES = {
    'links_max':        (1, 10),
    'link_rate_lines':  (0, 2000),
    'link_rate_window': (1, 120),
    'link_fwd_lines':   (0, 200),
    'link_fwd_len':     (16, 1024),
    'link_queue':       (4096, 1048576),
    'remote_users_max': (10, 5000),
    'dests_max':        (10, 1000),
    'host_timeout':     (10, 600),
    'dump_max':         (65536, 16777216),
    'chan_per_remote':  (1, 1000),
    'remote_members_link': (100, 100000),
}
GUARD_RANGES = {
    'rate_host':    (0, 2000),
    'rate_user':    (0, 2000),
    'rate_channel': (0, 2000),
    'rate_window':  (1, 120),
}
GUARD_BAN_KINDS    = ('host', 'call', 'channel')
GUARD_FILTER_KINDS = ('word', 'regex', 'len', 'ctrl')
GUARD_FILTER_DIRS  = ('from_net', 'to_net', 'both', 'all')
GUARD_ACTIONS      = ('drop', 'count')
GUARD_BANS_MAX     = 500
GUARD_FILTERS_MAX  = 100
GUARD_PATTERN_LEN  = 200
GUARD_REASON_LEN   = 80
GUARD_REGEX_TEXT   = 1024       # a regex filter searches only this many characters of a text
MAX_HOST_LINKS = 10         # TNN MAXCVSHOST
LINK_MODES     = ('l2', 'l4', 'accept', 'tcp')
FALLBACK_MODES = ('', 'l2', 'l4')
TCP_PORT_DEFAULT = 3600         # conversd / TNN IPCONV

_CALL_RE = re.compile(r'^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?\Z')
_LINK_NAME_RE = re.compile(r'^[a-z0-9.\-]{1,15}\Z')
_HOSTNAME_RE = re.compile(r'^(?=.*[a-z])[a-z0-9.\-]{4,9}\Z')
_DNS_RE = re.compile(r'^(?=.{1,253}\Z)[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?)*\Z')


def normalize_tcp_addr(raw) -> str:
    """ Host name or IP address of a TCP partner, lower case; '' if not usable """
    import ipaddress
    addr = str(raw or '').strip().lower()
    if addr.startswith('[') and addr.endswith(']'):
        addr = addr[1:-1]
    try:
        return str(ipaddress.ip_address(addr))
    except ValueError:
        pass                # no IP literal: maybe a DNS name, checked below
    return addr if _DNS_RE.match(addr) and not addr.replace('.', '').isdigit() else ''


def parse_tcp_target(text: str):
    """ 'host:port', '[v6]:port' or 'host' (port TCP_PORT_DEFAULT) -> (addr, port) or None """
    text = str(text or '').strip()
    port = TCP_PORT_DEFAULT
    if text.startswith('['):
        end = text.find(']')
        if end < 0:
            return None
        host, rest = text[1:end], text[end + 1:]
        if rest:
            if not rest.startswith(':'):
                return None
            port = rest[1:]
    elif text.count(':') == 1:
        host, port = text.split(':')
    else:
        host = text                     # a bare host or an IPv6 address without port
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    addr = normalize_tcp_addr(host)
    if not addr or not 1 <= port <= 65535:
        return None
    return addr, port


def tcp_target_text(addr: str, port: int) -> str:
    return f"[{addr}]:{port}" if ':' in addr else f"{addr}:{port}"


def getNew_converse_cfg() -> dict:
    return dict(
        rate_lines=20,
        rate_window=10,
        host_enabled=False,
        hostname='',
        host_ssid=0,
        station_call='',
        nodes_alias='',
        host_links=[],
        host_limits={},
        trace=False,
        web_hostnet=False,
        tcp_listen=False,
        tcp_bind='127.0.0.1',
        tcp_listen_port=TCP_PORT_DEFAULT,
        guard=guard_defaults(),
        admins=[],
        admin_needs_sys=False,
        chanops=[],
    )


def guard_defaults() -> dict:
    return dict(rate_host=150, rate_user=40, rate_channel=100, rate_window=10, bans=[], filters=[])


def _guard_ban(raw):
    if not isinstance(raw, dict) or raw.get('kind') not in GUARD_BAN_KINDS:
        return None
    value = str(raw.get('value', '')).strip().lower()
    kind = raw['kind']
    if kind == 'channel':
        if not value.isdigit() or int(value) > 32767:
            return None
        value = str(int(value))
    elif kind == 'call':
        value = value.split('-')[0]
        if not re.match(r'^[a-z0-9]{1,15}\Z', value):
            return None
    elif not re.match(r'^[a-z0-9.\-]{1,15}\Z', value):
        return None
    until = raw.get('until', 0)
    if isinstance(until, bool) or not isinstance(until, (int, float)) or until < 0:
        until = 0
    reason = ''.join(c for c in str(raw.get('reason', '')) if c.isprintable())[:GUARD_REASON_LEN]
    return {'kind': kind, 'value': value, 'reason': reason, 'until': until, 'on': raw.get('on', True) is not False}


def _guard_filter(raw):
    if not isinstance(raw, dict) or raw.get('kind') not in GUARD_FILTER_KINDS:
        return None
    kind = raw['kind']
    value = raw.get('value', '')
    if kind == 'len':
        value = _int_in(value, 1, 10000, None)
        if value is None:
            return None
    elif kind == 'ctrl':
        value = ''
    else:
        value = str(value)
        if not value or len(value) > GUARD_PATTERN_LEN:
            return None
        if kind == 'regex':
            try:
                re.compile(value)
            except (re.error, RecursionError, OverflowError):
                return None
            if regex_risky(value):
                return None
    return {'kind': kind, 'value': value,
            'dir': raw.get('dir') if raw.get('dir') in GUARD_FILTER_DIRS else 'both',
            'action': raw.get('action') if raw.get('action') in GUARD_ACTIONS else 'drop',
            'on': raw.get('on', True) is not False}


def regex_risky(pattern: str) -> bool:
    """ Classic catastrophic backtracking (SECURITY>CONVERSE-8 SOLL-1): an unbounded repeat (+ * {n,})
    of something that holds an unbounded repeat itself - (a+)+, (.*)+, (\\w+\\s?)* - and back references.
    Not complete, it catches the known forms; the filter only searches the first GUARD_REGEX_TEXT chars. """
    try:
        import re._parser as sre_parse          # Python >= 3.11
    except ImportError:                         # Python 3.8 .. 3.10
        import sre_parse
    try:
        tree = sre_parse.parse(pattern)
    except Exception:
        return True                             # not parsable here: refused, never compiled
    unbounded = sre_parse.MAXREPEAT

    def walk(items, in_repeat: bool) -> bool:
        for op, av in items:
            name = getattr(op, "name", str(op))
            if name in ('GROUPREF', 'GROUPREF_EXISTS'):
                return True
            if name in ('MAX_REPEAT', 'MIN_REPEAT', 'POSSESSIVE_REPEAT'):
                low, high, sub = av
                open_end = high == unbounded
                if open_end and in_repeat:
                    return True
                if walk(sub, in_repeat or open_end):
                    return True
            elif name == 'SUBPATTERN':
                if walk(av[-1], in_repeat):
                    return True
            elif name == 'BRANCH':
                if any(walk(branch, in_repeat) for branch in av[1]):
                    return True
            elif name in ('ASSERT', 'ASSERT_NOT'):
                if walk(av[1], in_repeat):
                    return True
        return False
    return walk(tree, False)


def normalize_guard(raw) -> dict:
    """ 'guard' value -> a new, valid dict; invalid bans and filters are dropped, not repaired """
    raw = raw if isinstance(raw, dict) else {}
    result = guard_defaults()
    for key, (low, high) in GUARD_RANGES.items():
        result[key] = _int_in(raw.get(key, result[key]), low, high, result[key])
    seen = set()
    for item in raw.get('bans', []) if isinstance(raw.get('bans'), list) else []:
        ban = _guard_ban(item)
        if ban is not None and (ban['kind'], ban['value']) not in seen and len(result['bans']) < GUARD_BANS_MAX:
            seen.add((ban['kind'], ban['value']))
            result['bans'].append(ban)
    for item in raw.get('filters', []) if isinstance(raw.get('filters'), list) else []:
        rule = _guard_filter(item)
        if rule is not None and len(result['filters']) < GUARD_FILTERS_MAX:
            result['filters'].append(rule)
    return result


def _int_in(value, low: int, high: int, default: int) -> int:
    """ int within low..high; out of range is clamped, no number (or bool) gives the default """
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, low), high)


def base_call(call) -> str:
    return str(call or '').split('-')[0].strip().upper()


def normalize_host_link(raw):
    """ One host_links entry -> clean dict, or None if it is not usable (dropped, not repaired) """
    if not isinstance(raw, dict):
        return None
    call = str(raw.get('call', '')).strip().upper()
    mode = str(raw.get('mode', 'l2')).lower()
    if mode not in LINK_MODES:
        return None
    fallback = str(raw.get('fallback', '') or '').lower() if mode == 'tcp' else ''
    if fallback not in FALLBACK_MODES:
        return None
    tcp_accept = mode == 'accept' and bool(str(raw.get('addr', '') or '').strip())
    if not _CALL_RE.match(call) and not ((mode == 'tcp' and not fallback) or tcp_accept) or \
            (call and not _CALL_RE.match(call)):
        return None
    name = str(raw.get('name', '') or base_call(call)).strip().lower()
    if not _LINK_NAME_RE.match(name):
        return None
    if isinstance(raw.get('port_id', -1), bool):
        return None
    try:
        port_id = int(raw.get('port_id', -1))
    except (TypeError, ValueError):
        return None
    via = raw.get('via', []) or []
    if not isinstance(via, (list, tuple)) or len(via) > 7:
        return None
    via = [str(v).strip().upper() for v in via]
    if not all(_CALL_RE.match(v) for v in via):
        return None
    if (mode == 'l2' or fallback == 'l2') and port_id < 0:
        return None
    # converse host name the partner announces in /..HOST; '' = learned at the first link (like
    # TNN, which keeps it per partner: cvs_cmds.c h_host_command, p->cname). Not the key: that is 'name'.
    host = str(raw.get('host', '') or '').strip().lower()
    if host == 'auto':
        host = ''                   # 'auto' = learned at the first link, like ''
    if host and not _LINK_NAME_RE.match(host):
        return None
    entry = {'name': name, 'call': call, 'mode': mode, 'port_id': port_id, 'via': via,
             'enabled': raw.get('enabled', True) is not False, 'host': host}
    if mode == 'tcp':
        addr = normalize_tcp_addr(raw.get('addr', ''))
        port = raw.get('tcp_port', TCP_PORT_DEFAULT)
        if not addr or isinstance(port, bool):
            return None
        try:
            port = int(port)
        except (TypeError, ValueError):
            return None
        if not 1 <= port <= 65535:
            return None
        entry.update(addr=addr, tcp_port=port, fallback=fallback, to_radio=raw.get('to_radio', False) is True)
    elif tcp_accept:
        # 'accept' with an address (PRIO 56 S2): the partner may also come over TCP from there
        addr = normalize_tcp_addr(raw.get('addr', ''))
        if not addr:
            return None
        entry.update(addr=addr, to_radio=raw.get('to_radio', False) is True)
    return entry


def normalize_host_links(raw) -> list:
    """ List of valid entries, at most MAX_HOST_LINKS, first entry of a name wins """
    result, names = [], set()
    for entry in raw if isinstance(raw, (list, tuple)) else []:
        link = normalize_host_link(entry)
        if link is None or link['name'] in names:
            continue
        names.add(link['name'])
        result.append(link)
        if len(result) >= MAX_HOST_LINKS:
            break
    return result


def normalize_station_call(raw) -> str:
    """ Call of the converse station, upper case; '' if empty or not a call """
    if not isinstance(raw, str):
        return ''
    call = raw.strip().upper()
    return call if _CALL_RE.match(call) else ''


def normalize_nodes_alias(raw) -> str:
    """ NODES alias like the routing alias (core/routing/config.norm_alias, not imported: cfg stays
    free of core): up to 6 characters, upper case, A-Z 0-9 - _, no leading '#' """
    if not isinstance(raw, str):
        return ''
    alias = ''.join(raw.split()).upper().lstrip('#')
    return ''.join(ch for ch in alias if ch.isalnum() and ch.isascii() or ch in '-_')[:6]


def converse_local_entry(converse_cfg):
    """ The routing 'local' entry that announces the converse station in NODES, or None (off,
    no station). """
    cfg = converse_cfg if isinstance(converse_cfg, dict) else {}
    alias = normalize_nodes_alias(cfg.get('nodes_alias', ''))
    call = normalize_station_call(cfg.get('station_call', ''))
    if not alias or not call:
        return None
    return dict(call=call, alias=alias, typ='L', hidden=False, enabled=True)


def with_converse_alias(routing, converse_cfg):
    """ Routing config as the engine reads it, plus the converse station as local station with its
    NODES alias (hook of the routing engine, DEV-NetRom). Returns a new dict and never changes the
    given one; unchanged (same object) when the alias is off or the sysop has an own 'local' entry
    for the call (his entry wins). """
    entry = converse_local_entry(converse_cfg)
    if entry is None or not isinstance(routing, dict):
        return routing
    local = [e for e in list(routing.get('local', []) or []) if isinstance(e, dict)]
    if any(str(e.get('call', '')).upper() == entry['call'] for e in local):
        return routing
    result = dict(routing)
    result['local'] = local + [entry]
    return result


def normalize_hostname(raw) -> str:
    name = str(raw or '').strip().lower()
    return name if _HOSTNAME_RE.match(name) else ''


def _host_limits(raw) -> dict:
    result = {}
    if not isinstance(raw, dict):
        return result
    for key, (low, high) in HOST_LIMIT_RANGES.items():
        value = raw.get(key)
        if value is None or isinstance(value, bool):
            continue
        number = _int_in(value, low, high, None)
        if number is not None:
            result[key] = number
    return result


def normalize_converse_cfg(raw) -> dict:
    """ Config value -> a new, valid dict (defaults for missing or invalid values). """
    result = dict(raw) if isinstance(raw, dict) else {}
    defaults = getNew_converse_cfg()
    for key, (low, high) in LIMITS.items():
        result[key] = _int_in(result.get(key, defaults[key]), low, high, defaults[key])
    result['host_enabled'] = result.get('host_enabled') is True
    result['trace']        = result.get('trace') is True
    result['web_hostnet']  = result.get('web_hostnet') is True
    result['admin_needs_sys'] = result.get('admin_needs_sys') is True
    result['hostname']     = normalize_hostname(result.get('hostname', ''))
    result['station_call'] = normalize_station_call(result.get('station_call', ''))
    result['nodes_alias']  = normalize_nodes_alias(result.get('nodes_alias', ''))
    result['host_links']   = normalize_host_links(result.get('host_links', []))
    result['host_limits']  = _host_limits(result.get('host_limits', {}))
    result['tcp_listen']   = result.get('tcp_listen') is True
    result['tcp_bind']     = normalize_bind(result.get('tcp_bind', defaults['tcp_bind']))
    result['tcp_listen_port'] = _int_in(result.get('tcp_listen_port', TCP_PORT_DEFAULT), 1, 65535,
                                        TCP_PORT_DEFAULT)
    result['guard'] = normalize_guard(result.get('guard'))
    result['admins'] = normalize_admins(result.get('admins'))
    result['chanops'] = normalize_chanops(result.get('chanops'))
    return result


ADMINS_MAX  = 20
CHANOPS_MAX = 50
CHANNEL_MAX = 32767


def _role_call_ok(call: str) -> bool:
    return bool(_CALL_RE.match(call)) and any(c.isalpha() for c in call)


def normalize_admins(raw) -> list:
    """ admin calls -> sorted unique base calls; invalid entries dropped """
    out = []
    for item in raw if isinstance(raw, list) else []:
        call = base_call(item)
        if _role_call_ok(call) and call not in out:
            out.append(call)
    return sorted(out)[:ADMINS_MAX]


def normalize_chanops(raw) -> list:
    """ fixed channel operators -> [{'call', 'channel'}], unique, sorted; invalid entries dropped """
    seen = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        call = base_call(item.get('call'))
        channel = item.get('channel')
        if not _role_call_ok(call) or isinstance(channel, bool) or not isinstance(channel, int) \
                or not 0 <= channel < CHANNEL_MAX:
            continue
        seen.add((call, channel))
    return [{'call': c, 'channel': n} for c, n in sorted(seen)][:CHANOPS_MAX]


def normalize_bind(raw) -> str:
    """ Bind address of the TCP server: an IP literal, else the safe default 127.0.0.1 """
    import ipaddress
    try:
        return str(ipaddress.ip_address(str(raw or '').strip()))
    except ValueError:
        return '127.0.0.1'


def is_loopback(addr: str) -> bool:
    import ipaddress
    try:
        return ipaddress.ip_address(addr).is_loopback
    except ValueError:
        return False
