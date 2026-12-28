"""
P159 (KOORDINATION>WEB-48/49): data part of the CLI command MAP - pure functions, no I/O, no GUI, Python 3.8.

Sketch: DEV-Web/entwurf/SKIZZE_P159_STATIONSINFO.md (sections 5 and 6 read by DEV-Security).

Rules that this module holds:
  * Fail closed: an access is shown to other users only when the sysop set it 'public' in station_info. A missing
    entry, an unknown key or anything unreadable means 'home network only'.
  * Never an address from the configuration (bind address, parm_PortParm, axip_add, peer axip): the only address
    MAP prints is the text the sysop typed into station_info 'addr', and only when addr_ok() takes it.
  * Foreign text (QTH and locator from the UserDB, port names, calls) goes through safe_text(): 7-bit ASCII,
    no control characters, cut to its column.
"""
import ipaddress
import re
import time

from cli.cli_status_fmt import ascii_only
from fnc.loc_fnc import compass_point, is_valid_locator, locator_bearing, locator_distance
from fnc.str_fnc import convert_umlaute_to_ascii

ADDR_MAX = 64                       # characters of a sysop address text
BRAKE_S = 10.0                      # F2: at most one MAP per connection in this many seconds

# access keys in display order; telnet/axip/mcast/ip get '.<port id or server name>' appended
ACCESS_LABELS = (
    ('telnet', 'Telnet'),
    ('axip', 'AXIP'),
    ('mcast', 'MCast'),
    ('web.bbs', 'Web BBS'),
    ('web.sys', 'System-Web'),
    ('web.gui', 'Remote GUI'),
    ('ftp.lan', 'FTP (LAN)'),
    ('mail.pop3', 'POP3'),
    ('mail.nntp', 'NNTP'),
    ('mail.smtp', 'SMTP'),
    ('aprs_srv', 'APRS server'),
    ('ip', 'NET/ROM IP'),
)
_LABEL = dict(ACCESS_LABELS)
_ORDER = {key: i for i, (key, _label) in enumerate(ACCESS_LABELS)}

# host names that only live in a home network (RFC 6762 .local, RFC 8375 home.arpa, router names)
LAN_NAME_ENDS = ('.local', '.lan', '.home', '.arpa', '.internal', '.intranet', '.box', '.corp', '.private',
                 '.localdomain')
LAN_NAMES = ('localhost',)

# never shown: the private nets of core.security.config.PRIVATE_NETS plus what is no public address either
_BLOCKED_NETS = tuple(ipaddress.ip_network(net) for net in (
    '0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16', '172.16.0.0/12',
    '192.168.0.0/16', '224.0.0.0/4', '240.0.0.0/4',
    '::/128', '::1/128', 'fc00::/7', 'fe80::/10', 'ff00::/8'))

_V4_LIKE = re.compile(r'(?<![0-9A-Za-z.])\d+(?:\.\d+)+(?![0-9A-Za-z])')
_V6_LIKE = re.compile(r'[0-9A-Fa-f.%]*:[0-9A-Fa-f.:%]*:[0-9A-Fa-f.:%]*')
_WORD = re.compile(r'[A-Za-z0-9.-]+')


# ---------------------------------------------------------------------------
# text

def safe_text(text, width: int = 0) -> str:
    """ foreign text for one column: umlauts written out, every other non-printable or non-ASCII character '?',
    blanks squeezed, cut to width (0 = no cut). ESC and other control characters never pass. """
    if text is None:
        return ''
    try:
        text = convert_umlaute_to_ascii(str(text))
    except Exception:       # noqa: BLE001 - fail closed: unreadable text is no text
        return ''
    text = ' '.join(ascii_only(text).split())
    return text[:width] if width > 0 else text


# ---------------------------------------------------------------------------
# the sysop's public address text

def _ip_blocked(text: str) -> bool:
    """ True if text is an IP address of a blocked net, or no canonical address at all (fail closed) """
    host = text.strip('[]')
    if '%' in host:
        return True                                 # a zone id only exists on link-local addresses
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return True
    if addr.version == 4 and str(addr) != host:
        return True                                 # '010.0.0.5' and friends: never guess
    mapped = getattr(addr, 'ipv4_mapped', None)
    if mapped is not None:
        addr = mapped
    if addr.version == 4 and str(addr) == '255.255.255.255':
        return True
    return any(addr.version == net.version and addr in net for net in _BLOCKED_NETS)


def addr_ok(text, own_hosts=()) -> bool:
    """ True if the sysop's address text may be shown: printable ASCII, at most ADDR_MAX characters, no IP
    address of a home/loopback/link-local/CGNAT/multicast net, no address that is not written canonically, no
    bare number long enough to be an IP address, no home network host name and none of own_hosts (the bind
    addresses of the station's listeners). Anything else, also any error: False. """
    try:
        if not isinstance(text, str) or not text or len(text) > ADDR_MAX:
            return False
        if any(not (' ' <= c <= '~') for c in text):
            return False
        low = text.lower()
        own = {str(h).strip('[]').lower() for h in own_hosts if h}
        own.discard('')
        own.discard('0.0.0.0')
        own.discard('::')
        for match in _V6_LIKE.finditer(text):
            token = match.group(0).strip('.')
            if token.count(':') >= 2 and _ip_blocked(token):
                return False
        for match in _V4_LIKE.finditer(text):
            if _ip_blocked(match.group(0)):
                return False
        for word in _WORD.findall(low):
            word = word.strip('.-')
            if word.isdigit() and len(word) > 5:
                return False                        # '3232235777': an IPv4 address as one number
            if word.startswith('0x'):
                return False                        # '0xc0a80701': the same in hex
            if word in LAN_NAMES or word.endswith(LAN_NAME_ENDS) or word.endswith('.localhost'):
                return False
            if word in own:
                return False
        return True
    except Exception:       # noqa: BLE001 - a check that breaks shows nothing
        return False


# ---------------------------------------------------------------------------
# accesses

def access_label(key: str) -> str:
    """ 'telnet.3' -> 'Telnet [3]', 'ip.pop3' -> 'NET/ROM IP pop3', 'web.bbs' -> 'Web BBS' """
    if key in _LABEL:
        return _LABEL[key]
    base, _dot, rest = key.partition('.')
    if base in ('telnet', 'axip', 'mcast'):
        return '{} [{}]'.format(_LABEL[base], rest)
    if base == 'ip':
        return '{} {}'.format(_LABEL['ip'], rest)
    return key


def _order(key: str):
    base = key if key in _ORDER else key.partition('.')[0]
    return _ORDER.get(base, len(_ORDER)), key


def accesses(port_cfgs=None, web_cfg=None, ft_cfg=None, mail_cfg=None, aprs_srv_cfg=None, ip_servers=None) -> list:
    """ the configured accesses [(key, on)], in display order. Inputs are the plain config dicts (POPT_CFG
    getters); only on/off is read from them, never an address. A missing input gives no rows. """
    rows = []
    for port_id, cfg in sorted((port_cfgs or {}).items(), key=lambda item: str(item[0])):
        if not isinstance(cfg, dict):
            continue
        typ = str(cfg.get('parm_PortTyp', '') or '')
        if typ == 'TELNET':
            rows.append(('telnet.{}'.format(port_id), True))
        elif typ == 'AXIP':
            base = 'mcast' if cfg.get('parm_axip_Multicast') else 'axip'
            rows.append(('{}.{}'.format(base, port_id), True))
    for area in ('bbs', 'sys', 'gui'):
        area_cfg = (web_cfg or {}).get(area) if isinstance(web_cfg, dict) else None
        if isinstance(area_cfg, dict):
            rows.append(('web.' + area, bool(area_cfg.get('enabled'))))
    if isinstance(ft_cfg, dict) and 'ftp_lan_enabled' in ft_cfg:
        rows.append(('ftp.lan', bool(ft_cfg.get('ftp_lan_enabled'))))
    for name in ('pop3', 'nntp', 'smtp'):
        srv = (mail_cfg or {}).get(name) if isinstance(mail_cfg, dict) else None
        if isinstance(srv, dict):
            rows.append(('mail.' + name, bool(srv.get('on'))))
    if isinstance(aprs_srv_cfg, dict):
        rows.append(('aprs_srv', bool(aprs_srv_cfg.get('on'))))
    for name, srv in sorted((ip_servers or {}).items()):
        if isinstance(srv, dict):
            rows.append(('ip.{}'.format(name), bool(srv.get('on'))))
    return sorted(rows, key=lambda row: _order(row[0]))


def public_of(station_info, key: str):
    """ (public, addr) of one access from the station_info config; (False, '') for anything not readable """
    try:
        entry = ((station_info or {}).get('access') or {}).get(key)
        if not isinstance(entry, dict) or entry.get('public') is not True:
            return False, ''
        addr = entry.get('addr', '')
        return True, addr if isinstance(addr, str) else ''
    except Exception:       # noqa: BLE001 - fail closed
        return False, ''


def access_rows(rows, station_info, sysop: bool, own_hosts=()) -> list:
    """ rows of accesses() -> [{key, label, on, public, addr}] for the output. Other users only get public
    accesses that are on; the sysop gets all. addr is '' unless the text passes addr_ok(). """
    out = []
    for key, on in rows:
        public, addr = public_of(station_info, key)
        if not sysop and not (public and on):
            continue
        out.append(dict(key=key, label=access_label(key), on=bool(on), public=public,
                        addr=addr if public and addr_ok(addr, own_hosts) else ''))
    return out


# ---------------------------------------------------------------------------
# link partners and forward partners

def peer_rows(peers, sysop: bool) -> list:
    """ peer snapshots (Peer.snapshot() dicts) -> [{call, typ, quality, port_id, state, hidden}]. Other users
    never see hidden or disabled peers. Address and info fields of the snapshot are not taken. """
    out = []
    for peer in peers or ():
        if not isinstance(peer, dict):
            continue
        hidden = bool(peer.get('hidden'))
        enabled = peer.get('enabled', True) is not False
        if not sysop and (hidden or not enabled):
            continue
        out.append(dict(call=safe_text(peer.get('call'), 10), typ=safe_text(peer.get('soll_typ') or peer.get('typ'), 2),
                        quality=peer.get('quality') if isinstance(peer.get('quality'), int) else None,
                        port_id=peer.get('port_id'), state=safe_text(peer.get('link_state'), 10),
                        hidden=hidden, enabled=enabled))
    return sorted(out, key=lambda row: row['call'])


def distance_km(own_loc, loc):
    """ km between two valid locators, None otherwise (locator_distance() alone takes a bad locator as 0/0) """
    try:
        if not (is_valid_locator(own_loc) and is_valid_locator(loc)):
            return None
        return float(locator_distance(own_loc, loc))
    except Exception:   # noqa: BLE001 - a bad locator gives no distance
        return None


def fwd_rows(calls, fwd_cfgs, own_loc, lookup, info=None, sysop: bool = False) -> list:
    """ forward partners -> [{call, loc, qth, km, dir, port_id, fail}]. lookup(call) -> (locator, qth) from
    the UserDB; distance and bearing from own_loc. fail (since when the partner fails) only for the sysop. The
    axip_add of the forward config is never taken. """
    out = []
    for call in calls or ():
        try:
            loc, qth = lookup(call)
        except Exception:   # noqa: BLE001 - an unreadable entry is shown without location
            loc, qth = '', ''
        loc = safe_text(loc, 10).upper()
        cfg = (fwd_cfgs or {}).get(call) if isinstance(fwd_cfgs, dict) else None
        km = distance_km(own_loc, loc)
        partner = (info or {}).get(call) if isinstance(info, dict) else None
        out.append(dict(call=safe_text(call, 10), loc=loc, qth=safe_text(qth, 18), km=km,
                        dir=compass_point(locator_bearing(own_loc, loc)) if loc else '',
                        port_id=cfg.get('port_id') if isinstance(cfg, dict) else None,
                        fail=(partner or {}).get('fail_since') if sysop and isinstance(partner, dict) else None))
    return out


# ---------------------------------------------------------------------------
# brake

class MapBrake:
    """ F2: one MAP per connection in BRAKE_S seconds. allow() is True for the first call and again once the
    time is over; a refused call does not move the window. """
    __slots__ = ('_last', '_clock')

    def __init__(self, clock=time.monotonic):
        self._last = None
        self._clock = clock

    def allow(self) -> bool:
        now = self._clock()
        if self._last is not None and 0 <= now - self._last < BRAKE_S:
            return False
        self._last = now
        return True

    def wait_s(self) -> int:
        """ whole seconds until the next MAP is allowed (0 = now) """
        if self._last is None:
            return 0
        left = BRAKE_S - (self._clock() - self._last)
        return max(0, int(left + 0.999))
