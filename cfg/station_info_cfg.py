"""
Config area 'station_info' (P159, KOORDINATION>WEB-49/50, SECURITY>KOORDINATION-716): which access of this station
the CLI command MAP (station map) shows to other users, and the public address the sysop typed in for it.

    {'access': {<key>: {'public': bool, 'addr': str}}}

<key>: the access as accesses() names it - tnport_<port>, axport_<port>, mcast_<port>, web_bbs, web_sys, web_gui,
ftp_lan, mail_pop3|nntp|smtp, aprs_srv, nrip_<server> (no dots: one step of a config path; no segment that the
address rule of core/ui_port/leaks.ADDR_KEY names - telnet, axip, ip, host ... -, or a remote read would give the
whole entry as '***').
Fail closed: a missing entry, an unknown key, anything not exactly True is 'home network only'. Old configs have no
entries: nothing is shown. 'addr' is kept only in the form fnc/pub_addr gives (a global IP or a host name with TLD,
optional port, IPv6 allowed); anything else is stored as ''. The key name 'addr' falls under
core/ui_port/leaks.ADDR_KEY: a remote cfg.get shows '***', and '***' sent back means 'unchanged' (keep_addr()).

widened(old, new) - SECURITY-716 MUSS 2: what a write opens wider (public False->True, a new or changed addr, an
unknown key or access); the net admin rules count it as protection_off (step-up, notice). Narrowing is free.
audit_lines(old, new) - what the audit gets: access key and 'public on/off' or 'addr set/cleared', never the value.
Pure, Tk-free, Python 3.8.
"""
import re

from fnc import pub_addr

AREA = 'station_info'
ADDR_MAX = pub_addr.MAX_LEN
ACCESS_MAX = 64                     # more accesses than any station has: the rest is dropped
REDACTED = '***'
# no dots: a key is one step of a config path (station_info.access.<key>.public, cfg.patch, schema '*')
KEY_RE = re.compile(r'^(?:(?:tnport|axport|mcast)_\d{1,3}|web_(?:bbs|sys|gui)|ftp_lan|mail_(?:pop3|nntp|smtp)'
                    r'|aprs_srv|nrip_(?:web_bbs|pop3|nntp|smtp|ftp|tn_\d{1,3}))\Z')
ENTRY_KEYS = frozenset(('public', 'addr'))


# access keys in display order (no dots: they are one step of a config path, station_info.access.<key>.public);
# tnport/axport/mcast/nrip get '_<port id or server name>' appended, a '.' of a server name written as '_' and
# its 'telnet' as 'tn' (the names leaks.ADDR_KEY knows as an address are left out, see above)
ACCESS_LABELS = (
    ('tnport', 'Telnet'),
    ('axport', 'AXIP'),
    ('mcast', 'MCast'),
    ('web_bbs', 'Web BBS'),
    ('web_sys', 'System-Web'),
    ('web_gui', 'Remote GUI'),
    ('ftp_lan', 'FTP (LAN)'),
    ('mail_pop3', 'POP3'),
    ('mail_nntp', 'NNTP'),
    ('mail_smtp', 'SMTP'),
    ('aprs_srv', 'APRS server'),
    ('nrip', 'NET/ROM IP'),
)
_LABEL = dict(ACCESS_LABELS)
_ORDER = {key: i for i, (key, _label) in enumerate(ACCESS_LABELS)}

def access_label(key: str) -> str:
    """ 'tnport_3' -> 'Telnet [3]', 'nrip_tn_3' -> 'NET/ROM IP telnet.3', 'web_bbs' -> 'Web BBS' """
    if key in _LABEL:
        return _LABEL[key]
    base, _sep, rest = key.partition('_')
    if base in ('tnport', 'axport', 'mcast'):
        return '{} [{}]'.format(_LABEL[base], rest)
    if base == 'nrip':
        name = rest.replace('_', '.')
        return '{} {}'.format(_LABEL['nrip'], 'telnet' + name[2:] if name.startswith('tn.') else name)
    return key


def ip_key(name) -> str:
    """ the key of a server over the NET/ROM IP: 'telnet.3' -> 'nrip_tn_3', 'web.bbs' -> 'nrip_web_bbs' """
    name = str(name)
    if name.startswith('telnet.'):
        name = 'tn.' + name[len('telnet.'):]
    return 'nrip_' + name.replace('.', '_')


def _order(key: str):
    base = key if key in _ORDER else key.partition('_')[0]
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
            rows.append(('tnport_{}'.format(port_id), True))
        elif typ == 'AXIP':
            base = 'mcast' if cfg.get('parm_axip_Multicast') else 'axport'
            rows.append(('{}_{}'.format(base, port_id), True))
    for area in ('bbs', 'sys', 'gui'):
        area_cfg = (web_cfg or {}).get(area) if isinstance(web_cfg, dict) else None
        if isinstance(area_cfg, dict):
            rows.append(('web_' + area, bool(area_cfg.get('enabled'))))
    if isinstance(ft_cfg, dict) and 'ftp_lan_enabled' in ft_cfg:
        rows.append(('ftp_lan', bool(ft_cfg.get('ftp_lan_enabled'))))
    for name in ('pop3', 'nntp', 'smtp'):
        srv = (mail_cfg or {}).get(name) if isinstance(mail_cfg, dict) else None
        if isinstance(srv, dict):
            rows.append(('mail_' + name, bool(srv.get('on'))))
    if isinstance(aprs_srv_cfg, dict):
        rows.append(('aprs_srv', bool(aprs_srv_cfg.get('on'))))
    for name, srv in sorted((ip_servers or {}).items()):
        if isinstance(srv, dict):
            rows.append((ip_key(name), bool(srv.get('on'))))
    return sorted(rows, key=lambda row: _order(row[0]))


def getNew_station_info_cfg() -> dict:
    return {'access': {}}


# host names that only live in a home network (RFC 6762 .local, RFC 8375 home.arpa, router names): pub_addr takes
# them as names with a TLD, the station map refuses them in addition
LAN_NAME_ENDS = ('.local', '.lan', '.home', '.arpa', '.internal', '.intranet', '.box', '.corp', '.private',
                 '.localdomain', '.localhost')


def public_addr(text) -> str:
    """ the sysop's address text as it may be shown, '' if it may not: the shared positive list fnc/pub_addr
    (SECURITY>KOORDINATION-716 MUSS 1: a global unicast IP or a host name with TLD, optional port, at most 80
    printable ASCII characters, every error refused) with IPv6 and without required port, and no home network
    host name. Checked when the sysop saves it and again before every output. """
    try:
        value = pub_addr.check(text, need_port=False, ipv6=True)
        if not value:
            return ''
        host = value.rsplit(':', 1)[0] if not value.endswith(']') and value.count(':') == 1 else value
        if host.lower().endswith(LAN_NAME_ENDS):
            return ''
        return value
    except Exception:       # noqa: BLE001 - a check that breaks shows nothing
        return ''


def clean_addr(value) -> str:
    """ the stored form of an address text (public_addr), '' for an empty or refused one """
    if not isinstance(value, str) or not value.strip():
        return ''
    return public_addr(value)


def normalize_station_info_cfg(raw) -> dict:
    """ a valid area from anything: known keys only, public only if exactly True, addr only if pub_addr takes it;
    an entry with neither is dropped (it means the default) """
    out = getNew_station_info_cfg()
    access = raw.get('access') if isinstance(raw, dict) else None
    if not isinstance(access, dict):
        return out
    for key in sorted(k for k in access if isinstance(k, str)):
        entry = access[key]
        if not KEY_RE.match(key) or not isinstance(entry, dict):
            continue
        public = entry.get('public') is True
        addr = clean_addr(entry.get('addr', ''))
        if public or addr:
            out['access'][key] = {'public': public, 'addr': addr}
        if len(out['access']) >= ACCESS_MAX:
            break
    return out


def keep_addr(old, new):
    """ new with every addr '***' (a remote client's redacted copy) replaced by the stored value """
    if not isinstance(new, dict) or not isinstance(new.get('access'), dict):
        return new
    old_access = (old or {}).get('access') if isinstance(old, dict) else None
    old_access = old_access if isinstance(old_access, dict) else {}
    access = {}
    for key, entry in new['access'].items():
        if isinstance(entry, dict) and entry.get('addr') == REDACTED:
            stored = old_access.get(key) if isinstance(old_access.get(key), dict) else {}
            entry = dict(entry, addr=stored.get('addr', ''))
        access[key] = entry
    return dict(new, access=access)


def _unknown(new, path) -> list:
    """ paths of keys a normalize would drop - each counts as a widening (fail closed) """
    if not isinstance(new, dict):
        return [path]
    out = ['{}.{}'.format(path, k) for k in new if k != 'access']
    access = new.get('access', {})
    if not isinstance(access, dict):
        return out + ['{}.access'.format(path)]
    for key, entry in access.items():
        where = '{}.access.{}'.format(path, key)
        if not isinstance(key, str) or not KEY_RE.match(key) or not isinstance(entry, dict):
            out.append(where)
            continue
        out += ['{}.{}'.format(where, k) for k in entry if k not in ENTRY_KEYS]
        if 'public' in entry and not isinstance(entry['public'], bool):
            out.append(where + '.public')
        if 'addr' in entry and not isinstance(entry['addr'], str):
            out.append(where + '.addr')
    return out


def widened(old, new, path: str = AREA) -> list:
    """ paths that new opens wider than old (SECURITY-716 MUSS 2); [] = only narrowing or no change.
    Never raises: an error is [path] (fail closed). """
    try:
        out = _unknown(new, path)
        old_n = normalize_station_info_cfg(old)['access']
        new_n = normalize_station_info_cfg(keep_addr(old, new))['access']
        for key, entry in sorted(new_n.items()):
            before = old_n.get(key, {})
            if entry['public'] and not before.get('public'):
                out.append('{}.access.{}.public'.format(path, key))
            if entry['addr'] and entry['addr'] != before.get('addr', ''):
                out.append('{}.access.{}.addr'.format(path, key))
        return out
    except Exception:       # noqa: BLE001 - fail closed: in doubt it opens
        return [path]


def audit_lines(old, new) -> list:
    """ [(access key, what)] for the audit, what in 'public on', 'public off', 'addr set', 'addr cleared' - never
    the address itself (no addresses in the audit) """
    old_n = normalize_station_info_cfg(old)['access']
    new_n = normalize_station_info_cfg(new)['access']
    out = []
    for key in sorted(set(old_n) | set(new_n)):
        before, after = old_n.get(key, {}), new_n.get(key, {})
        if bool(before.get('public')) != bool(after.get('public')):
            out.append((key, 'public on' if after.get('public') else 'public off'))
        if before.get('addr', '') != after.get('addr', ''):
            out.append((key, 'addr set' if after.get('addr') else 'addr cleared'))
    return out
