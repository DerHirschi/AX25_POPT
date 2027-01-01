"""
S2 (Fern-GUI, security review S4/S5): no secret crosses the facade.

    find_secrets(value) -> [(path, reason), ...]    keys that name a secret or an address, values that look like an
                                                    IP address or a host name
    redact(value)                                   copy with the values of secret and address keys replaced by
                                                    '***' (audit)
    redact_secrets(value)                           only secrets and key material '***' (cfg.get of an admin on a
                                                    safe transport without reveal, WEB>CORE-20)
    redact_result(value)                            the same for what goes out to a network client (results of
                                                    commands and queries, SECURITY>KOORDINATION-421), but a
                                                    bool or None under such a key stays: a state, no secret
                                                    (pw_set, with_secrets)
    error_text(ex, plain)                           the error a network client gets: 'Type: text' as locally,
                                                    secret values '***', without plain also addresses and host
                                                    names (user decisions 29.12.)

The rule: no query and no snapshot below the role admin returns a password, token, host mask, AXIP/Telnet address,
host name or a live link parameter. The test runs every registered query with sample data through find_secrets (window orders
add their sample data when they add queries).

Tk-free, standard library only (Python >= 3.8).
"""
import re

# the mark of a redacted value (audit and network answers). DEV-Core (KOORDINATION>CORE-135): cfg.set from the
# network takes a value equal to REDACTED as unchanged - never write the mark back as a password
REDACTED = '***'

# a key that names a secret: pw, passwd, password, pass, passcode (APRS-IS, KOORDINATION 29.12.), secret, token,
# api_key, apikey, host_mask, priv(ate)_key
# GCV-6/7 (R83, KOORDINATION): 'pw' of a paned window's sash (gui_parm_mon_pw_pos, _pw_ratio: place and share of the
# monitor pane) is no password - a 'pw' followed by pos / ratio is none
_SECRET_KEY_RE = re.compile(r'(?i)(^|[_\-.])(pw(?![_\-.](?:pos|ratio)(?:$|[_\-.]))|passw\w*|pass|passcode|pin|secret\w*|token\w*|api_?key|host_?mask'
                            r'|priv\w*_?key|cookie|session_?id)($|[_\-.])')
# KOORDINATION>CORE-257 (TESTBBS F1): a GPIO pin is a BCM number, no PIN code - these exact keys only (no looser
# pattern): the port page of the remote GUI got '***' and could not save any port. Each new one needs DEV-Security
# (a test holds the list)
NOT_SECRET_KEYS = frozenset(('parm_dcd_gpio_pin', 'parm_ptt_gpio_pin'))


class _KeyRule:
    """ a key pattern with exact exceptions: .search(key) as the pattern's, but None for a key of `exempt` (the
    whole key, any case) - every caller of SECRET_KEY / ADDR_KEY keeps its code. A dotted key (a cfg.patch path
    '0.parm_telnet.show_monitor', KOORDINATION F4 follow-up): the pattern's separators hold '.', so it matches
    the path exactly where it matches one of its parts - an exact exception counts per part, a path is a secret
    if a part that is no exception matches """

    def __init__(self, regex, exempt: frozenset):
        self._re, self._exempt = regex, exempt
        self.pattern, self.flags = regex.pattern, regex.flags

    def search(self, key, *args):
        if not isinstance(key, str) or args:
            return self._re.search(key, *args)
        if key.lower() in self._exempt:
            return None
        if '.' not in key:
            return self._re.search(key)
        for part in key.split('.'):
            if part.lower() not in self._exempt:
                hit = self._re.search(part)
                if hit is not None:
                    return hit
        return None


SECRET_KEY = _KeyRule(_SECRET_KEY_RE, NOT_SECRET_KEYS)
# key material (SECURITY>CORE-68 KANN 1, CORE-69): always '***' for a network client, with and without secret_read,
# also when no SECRET_KEY / ADDR_KEY names it (pair_key, sync_key). Narrow on purpose: blhash, msg_hash, cache_key,
# a bare key stay (no secret). A part of NEVER_READ (a test holds it). bool / None stay: "set" is allowed
KEY_MATERIAL = re.compile(r'(?i)(^|[_\-.])(salt|priv\w*_?key|pair_?key|\w*sync_?key|sha\d+|(?:pw|pass\w*)_?hash)'
                          r'($|[_\-.])')
# a key that names an address (SECURITY>KOORDINATION-252 SOLL 4a): host, addr, address, ip, axip..., telnet...
_ADDR_KEY_RE = re.compile(r'(?i)(^|[_\-.])(hosts?|host_?name|addr\w*|address\w*|ip|ipv[46]|ip_?add\w*|axip\w*'
                          r'|telnet\w*)($|[_\-.])')
# KOORDINATION>CORE-257 (TESTBBS F1, DEV-GUI-2): port keys the address rule took although they hold no address -
# AXIP numbers and switches, the Telnet port's settings dict (a secret or an address key inside it is still masked:
# the redact goes down into it) and its limits per IP. These exact keys only; each new one needs DEV-Security
NOT_ADDR_KEYS = frozenset(('parm_axip_i_dupe_s', 'parm_axip_block_after', 'parm_axip_block_for',
                           'parm_axip_block_answer_s', 'parm_axip_multicast', 'parm_axip_watch',
                           'parm_axip_watch_block', 'parm_telnet', 'max_per_ip', 'takeover_same_ip'))
ADDR_KEY = _KeyRule(_ADDR_KEY_RE, NOT_ADDR_KEYS)
# KOORDINATION>CORE-257 / SECURITY>CORE-187: the pins of this computer, bound to their place - only inside the area
# gpio_cfg (its value under the key 'gpio_cfg', or the 'value' of an answer {'area': 'gpio_cfg', ...}) an entry
# pin_<n> is no secret, and inside such an entry only 'pin' and 'pin_dir_in' (BCM number, direction). Every other
# key there is checked as everywhere; outside the area 'pin', pin_<n> stay secrets. A test freezes it (DEV-Security)
GPIO_AREA = 'gpio_cfg'
GPIO_PIN_ENTRY = re.compile(r'pin_\d{1,2}\Z')
GPIO_PIN_FIELDS = frozenset(('pin', 'pin_dir_in'))
_IN_AREA, _IN_PIN = 'gpio_area', 'gpio_pin'


def _area_of(container):
    try:
        return container.get('area')
    except Exception:       # noqa: BLE001  an odd mapping: no area
        return None


# KOORDINATION>GUI-322 (GCV-2, Testwache; Security reading R84): the routing area - its key 'axip_share' and 'ip'
# looked like addresses, ADDR_KEY masked the whole dict: the remote GUI showed the factory values of the eight AXIP
# share settings and the whole IP setup. Bound to their place (the value under 'routing', or the 'value' of an answer
# {'area': 'routing', ...}), as gpio_cfg: there the two sections go down, and only their address fields are address
# keys - axip_share.allow; ip: my_ip, kernel.ip, arp[].ip (ADDR_KEY as before), routes[].dest / gateway and
# allowed_nets. Server names (telnet.<n>, a dotted key the address rule took), the port switches {ip, arp} and
# no_ip_links (calls) hold no address there. Every other key is checked as everywhere; outside the area nothing
# changes. Plain only where it was: an admin on a safe transport (Standing / Masked, P137). A test freezes it
ROUTING_AREA = 'routing'
ROUTING_SECTIONS = frozenset(('axip_share', 'ip'))
SHARE_ADDR_FIELDS = frozenset(('allow',))
RIP_ADDR_FIELDS = frozenset(('dest', 'gateway', 'allowed_nets'))
RIP_NOT_ADDR = frozenset(('no_ip_links',))
RIP_PORT_FLAGS = frozenset(('ip', 'arp'))
_IN_ROUTING, _IN_SHARE, _IN_RIP = 'routing_area', 'routing_share', 'routing_ip'
_IN_RIP_SERVERS, _IN_RIP_PORTS, _IN_RIP_PORT = 'routing_ip_servers', 'routing_ip_ports', 'routing_ip_port'
_ROUTING_PLACES = (_IN_ROUTING, _IN_SHARE, _IN_RIP, _IN_RIP_SERVERS, _IN_RIP_PORTS, _IN_RIP_PORT)


def _child_ctx(container, k, ctx):
    """ the place of the value under key k: _IN_AREA, _IN_PIN, a routing place or None """
    if k == GPIO_AREA or (k == 'value' and _area_of(container) == GPIO_AREA):
        return _IN_AREA
    if ctx == _IN_AREA and isinstance(k, str) and GPIO_PIN_ENTRY.match(k):
        return _IN_PIN
    if ctx is None and (k == ROUTING_AREA or (k == 'value' and _area_of(container) == ROUTING_AREA)):
        return _IN_ROUTING
    if ctx == _IN_ROUTING:
        return {'axip_share': _IN_SHARE, 'ip': _IN_RIP}.get(k)
    if ctx == _IN_RIP:
        return {'servers': _IN_RIP_SERVERS, 'ports': _IN_RIP_PORTS}.get(k, _IN_RIP)   # routes / arp / kernel too
    if ctx == _IN_RIP_PORTS:
        return _IN_RIP_PORT
    if ctx in (_IN_RIP_SERVERS, _IN_RIP_PORT):
        return _IN_RIP          # inside a server / port entry: checked as the rest of the section
    return None


_NO_VALUE = object()


def _is_map(v) -> bool:
    return isinstance(v, dict) or hasattr(v, 'items')


def _routing_free(k, v, ctx) -> bool:
    """ the exceptions of the routing place rule, each only for the form its place has (a text under one of these
    keys - an address in an odd config - is masked as before) """
    if ctx in (_IN_SHARE, _IN_RIP) and (v == '' or (isinstance(v, (list, tuple)) and not v)):
        return True             # an empty address field there: no address ("none set" is no secret, A13)
    if ctx == _IN_ROUTING:
        return k in ROUTING_SECTIONS and _is_map(v)
    if ctx == _IN_RIP_SERVERS:
        return _is_map(v)                                       # {on, port, ax25} under a server name
    if ctx == _IN_RIP_PORT:
        return k in RIP_PORT_FLAGS and isinstance(v, bool)
    if ctx == _IN_RIP:
        return k in RIP_NOT_ADDR and isinstance(v, (list, tuple)) and all(
            isinstance(c, str) and not _scan_str('', c) for c in v)
    return False


# KOORDINATION>GUI-322 (GCV key inventory of the Testwache, all ADDR_KEY hits of the config): keys the address rule
# took although they hold no address - each only in the form its value has (an address there is masked as before).
# 'int' a number (not bool), 'bool', 'map' / 'list' go down (an address key inside is still masked), 'name' a text
# without an address or host name. A test holds the inventory (DEV-Security)
NOT_ADDR_FORMS = {
    'max_conn_ip': 'int',               # bbs_mail_servers.*, web.*: connections per IP
    'didadit_blocksize_ip': 'int', 'didadit_timeout_ip_s': 'int',      # ft_cfg: DIDADIT over IP
    'rate_host': 'int',                 # converse.guard: rate limit per converse host
    'host_ssid': 'int', 'host_enabled': 'bool',                        # converse: the own converse host
    'netx_tell_ip_links': 'bool',       # bbs_main: name IP links (the kind only)
    'hostname': 'name',                 # converse: converse host name (4..9 of [a-z0-9.-]), not a network host
    'host_limits': 'map', 'host_links': 'list',      # converse: limits / partners ('addr' inside stays masked)
    'telnet_guest': 'map',              # right_level_tab: the command rights of a telnet guest
    'axip_garbage': 'map',              # security.rules: a detection rule (mode, count, window, per_service)
}


def _text_addr(v, deep: bool = False) -> bool:
    """ an address or host name in a text of v: a text, a list of texts (deep: in dicts too) """
    if isinstance(v, str):
        return bool(_scan_str('', v))
    if isinstance(v, (list, tuple)):
        return any(_text_addr(e, deep) for e in v)
    if deep and _is_map(v):
        return any(_text_addr(e, deep) or _text_addr(str(k)) for k, e in v.items())
    return False


def _key_addr(k, v, ctx) -> bool:
    """ a dict of a routing place whose keys hold an address (a key is never masked itself): the server names of
    routing.ip.servers (server_name_ok: 'web.bbs' looks like a host name) are none """
    if not _is_map(v):
        return False
    names = ctx == _IN_RIP and k == 'servers'
    if names:
        from core.routing.ip.ip_config import server_name_ok
    return any(_scan_str('', str(name)) and not (names and server_name_ok(name)) for name in v)


def _form_ok(form: str, v) -> bool:
    if form == 'int':
        return isinstance(v, int) and not isinstance(v, bool)
    if form == 'bool':
        return isinstance(v, bool)
    if form == 'map':                   # nowhere an address in it (a key inside is checked anyway)
        return _is_map(v) and not _text_addr(v, deep=True)
    if form == 'list':
        return isinstance(v, (list, tuple)) and all(_is_map(e) for e in v) and not _text_addr(
            [e for row in v for k, e in row.items() if not ADDR_KEY.search(str(k))], deep=True)
    if form == 'name':
        return isinstance(v, str) and not _scan_str('', v)
    return False


def _addr(k, ctx=None, v=_NO_VALUE) -> bool:
    """ ADDR_KEY for key k at its place (ctx), its value v: the routing place rule (ROUTING_AREA) and the forms of
    NOT_ADDR_FORMS; without a value (v not given) only the key counts, as before """
    if not isinstance(k, str):
        return False
    form = NOT_ADDR_FORMS.get(k.lower())
    if form is not None and v is not _NO_VALUE and _form_ok(form, v):
        return False
    if ctx in _ROUTING_PLACES:
        if v is not _NO_VALUE and (_text_addr(v) or _key_addr(k, v, ctx)):
            return True         # Gegenlesung 1: an address in a text or a key of an opened section, under any key
        if v is not _NO_VALUE and _routing_free(k, v, ctx):
            return False
        if (ctx == _IN_SHARE and k in SHARE_ADDR_FIELDS) or (ctx == _IN_RIP and k in RIP_ADDR_FIELDS):
            return True
    return bool(ADDR_KEY.search(k))


def gpio_unpinned(area_value):
    """ the gpio_cfg area for a check by key only (net_admin: is a secret set?): an entry pin_<n> under a neutral
    name '#<n>', without its 'pin' / 'pin_dir_in' - the same place rule as the redact; anything else as it is """
    if not (isinstance(area_value, dict) or hasattr(area_value, 'items')):
        return area_value
    out = {}
    for k, v in area_value.items():
        if isinstance(k, str) and GPIO_PIN_ENTRY.match(k) and (isinstance(v, dict) or hasattr(v, 'items')):
            out['#' + k[4:]] = {ik: iv for ik, iv in v.items() if ik not in GPIO_PIN_FIELDS}
        else:
            out[k] = v
    return out


def _secret(k, ctx=None) -> bool:
    """ SECRET_KEY for key k at its place (ctx): a GPIO pin of gpio_cfg is none """
    if not isinstance(k, str):
        return False
    if (ctx == _IN_AREA and GPIO_PIN_ENTRY.match(k)) or (ctx == _IN_PIN and k in GPIO_PIN_FIELDS):
        return False
    return bool(SECRET_KEY.search(k))
# a host name: labels and any top-level domain of letters (SOLL 4b) - but not a file name (x.txt, popt_cfg.popt)
FILE_EXTS = ('py', 'pyc', 'txt', 'log', 'json', 'popt', 'cfg', 'ini', 'conf', 'md', 'rst', 'html', 'htm', 'css', 'js',
             'png', 'jpg', 'jpeg', 'gif', 'ico', 'svg', 'wav', 'mp3', 'ogg', 'zip', 'gz', 'tgz', 'bz2', 'xz', 'tar',
             'csv', 'xml', 'pdf', 'db', 'sqlite', 'bak', 'tmp', 'old', 'new', 'exe', 'sh', 'bat', 'yml', 'yaml',
             'pem', 'crt', 'key', 'so', 'dll', 'lock', 'pid', 'spec', 'toml', 'service', 'desktop')
# '#' before a label: the region part of a hierarchical BBS address (MD3OPS@MD4BBS.#XX.DEU.EU, R: lines) - radio
# data, no host name (USERDB>CORE-12)
HOSTNAME = re.compile(r'(?i)(?<![\w.#-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?!(?:' + '|'.join(FILE_EXTS) +
                      r')(?![a-z0-9-]))[a-z]{2,24}(?![\w-])|(?i:\blocalhost\b)')
# a key that names a file (BBS>CORE-15, KOORDINATION>CORE-75): received file names are free (logbook.adi,
# DATEI.7PL), so their value - and the items of a list under it - is not checked for a host name. Only a file
# name without a colon, or below folders without a dot (_is_file_name); IP addresses are checked there too
# GCV-6/7 (R83, KOORDINATION): a count or size of files is no file name - not after 'max_' (rx_batch_max_files,
# share_max_file_kb), not before a size (history_file_max_kb); the hit only frees a string value from the host name
# check, so leaving a key out checks more, never less
FILE_KEY = re.compile(r'(?i)(^|[_\-.])(?<!max_)(file|files|file_?names?|fname|name83)(?![_\-.](?:max_)?[kmg]i?b(?:$|[_\-.]))'
                      r'($|[_\-.])')
# R73 RE-DOLLAR: \Z, and no control character after the first either - '[^/\\:]' took '\n', so
# 'a.adi\nmail.example.org' passed as a file name and its host name was never looked at
FILE_NAME = re.compile(r'^[^/\\:\s][^/\\:\x00-\x1f\x7f]{0,254}\Z')
# a received file below its folder (BBS>CORE-19: unpacked ZIP members, 'logbook_zip/a.adi'): folders without a
# dot (never 'mail.example.org/x'), no '..', no absolute path; the last part a FILE_NAME
DIR_PART = re.compile(r'^[^/\\:\s.][^/\\:.\x00-\x1f\x7f]{0,127}\Z')
PATH_MAX = 1024
IPV4 = re.compile(r'(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])')
# full form, or shortened with '::' and a group after it (a time like 12:30:45, a port :10093 or std::string is
# none)
_H = r'[0-9a-f]{1,4}'
IPV6 = re.compile(r'(?i)(?<![0-9a-f:])(?:(?:' + _H + r':){7}' + _H +
                  r'|(?:' + _H + r'(?::' + _H + r'){0,6})?::' + _H + r'(?::' + _H + r'){0,6})(?![0-9a-f:])')


def _is_file_name(text: str) -> bool:
    if len(text) > PATH_MAX:
        return False
    *dirs, last = text.split('/')
    return bool(FILE_NAME.match(last)) and len(dirs) <= 8 and all(DIR_PART.match(d) for d in dirs)


def _walk(value, path, file_ctx=False, ctx=None):
    """ (path, key, item, file_ctx, ctx): file_ctx - the item is the value of a file name key or an item of a list
    under one (not deeper in a dict); ctx - the place of the key (the gpio_cfg area, _child_ctx) """
    if isinstance(value, dict) or hasattr(value, 'items'):
        for key, item in value.items():
            sub = f'{path}.{key}' if path else str(key)
            is_file = isinstance(key, str) and bool(FILE_KEY.search(key))
            yield sub, key, item, is_file, ctx
            yield from _walk(item, sub, is_file, _child_ctx(value, key, ctx))
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield f'{path}[{i}]', None, item, file_ctx, ctx
            yield from _walk(item, f'{path}[{i}]', file_ctx, ctx)


def find_secrets(value) -> list:
    found = []
    if isinstance(value, str):
        found.extend(_scan_str('', value))
    for path, key, item, file_ctx, ctx in _walk(value, ''):
        if _secret(key, ctx):
            found.append((path, 'secret key'))
        elif _addr(key, ctx, item):
            found.append((path, 'address key'))
        if isinstance(item, str):
            found.extend(_scan_str(path, item, file_name=file_ctx and _is_file_name(item)))
    return found


def _scan_str(path, text, file_name=False):
    out = []
    if any(all(int(p) <= 255 for p in m.groups()) for m in IPV4.finditer(text)):
        out.append((path, 'IPv4 address'))
    if IPV6.search(text):
        out.append((path, 'IPv6 address'))
    if not file_name and HOSTNAME.search(text):
        out.append((path, 'host name'))
    return out


def _key_material(k, v) -> bool:
    return isinstance(k, str) and bool(KEY_MATERIAL.search(k)) and not (v is None or isinstance(v, bool))


ERROR_TEXT_MAX = 500
# 'password=geheim', "pw: 'x'", 'token "abc"', "{'pw': 'x'}": a secret key (maybe quoted), then = or : (or a space
# and a quote), then its value
_SECRET_PAIR = re.compile(r'(?i)(?<![\w])((?:[\w.\-]*[_\-.])?(?:pw|passw\w*|passcode|pass|pin|secret\w*|token\w*'
                          r'|api_?key|host_?mask|priv\w*_?key|cookie|session_?id)[\'"]?)(\s*[=:]\s*|\s+(?=[\'"]))'
                          r'(\'[^\']*\'|"[^"]*"|[^\s,;)\]}\'"]+)')

# an APRS-IS login line or a Dire Wolf log: 'user MD1ABC pass 12345 vers ...', 'Passcode 12345' - the word, a space,
# a number (with '=' / ':' / quotes _SECRET_PAIR takes it)
_PASS_NUMBER = re.compile(r'(?i)(?<![\w\-])(pass(?:code)?)(\s+)(-?\d+)(?!\w)')
# Dire Wolf's config / log: 'IGLOGIN MD1ABC-10 12345' - the call, then the passcode
_IGLOGIN = re.compile(r'(?i)(?<![\w\-])(IGLOGIN\s+\S+)(\s+)(-?\d+)(?!\w)')


def secret_text(text: str) -> str:
    """ text with the value of every 'secret key = value', every 'pass(code) <number>' and Dire Wolf's 'IGLOGIN
    <call> <number>' '***' """
    text = _SECRET_PAIR.sub(lambda m: m.group(1) + m.group(2) + REDACTED, str(text))
    for pattern in (_PASS_NUMBER, _IGLOGIN):
        text = pattern.sub(lambda m: m.group(1) + m.group(2) + REDACTED, text)
    return text


def error_text(ex, plain: bool = False) -> str:
    """ KOORDINATION>CORE-205 (user decision 29.12., S1 off): the error of a query or command for a network client
    as the local user interface shows it - 'Type: text' (the job runner's form) - with the value of every
    'secret key = value' in it '***'; at most ERROR_TEXT_MAX characters. plain=False (no gate: no standing, no
    granted reveal - SECURITY>CORE-162 after the user's answer 03:45): IPv4/IPv6 addresses (with a port or /n)
    and host names '***' too. Paths stay (neither address nor secret) """
    try:
        text = f'{type(ex).__name__}: {ex}'
    except Exception:           # noqa: BLE001  a __str__ that raises: the type only
        text = type(ex).__name__
    text = secret_text(text)
    if not plain:
        text = mask_addresses(text)
    return text if len(text) <= ERROR_TEXT_MAX else text[:ERROR_TEXT_MAX - 3] + '...'


_PORT_TAIL = re.compile(r'(?::\d{1,5}|/\d{1,3})?')


def _cut(pattern, text, ok=lambda m: True):
    out, pos = [], 0
    for m in pattern.finditer(text):
        if m.start() < pos or not ok(m):
            continue
        start, end = m.start(), m.end()
        if start > pos and text[start - 1] == '[' and text[end:end + 1] == ']':     # [2001:db8::7]:10093
            start, end = start - 1, end + 1
        end = _PORT_TAIL.match(text, end).end()
        out += [text[pos:start], REDACTED]
        pos = end
    out.append(text[pos:])
    return ''.join(out)


def mask_addresses(text: str) -> str:
    """ text with every IPv4/IPv6 address (with ':port' or '/n') and host name (HOSTNAME) '***' """
    text = _cut(IPV4, text, lambda m: all(int(p) <= 255 for p in m.groups()))
    text = _cut(IPV6, text)
    return _cut(HOSTNAME, text, lambda m: not _KEY_OF_MASKED.match(text, m.end()))


# 'db.password: ***' - the key of a secret value masked before, no host name
_KEY_OF_MASKED = re.compile(r'[\'"]?\s*[=:]\s*\*\*\*')


def redact(value, _ctx=None):
    if isinstance(value, dict) or hasattr(value, 'items'):
        return {k: (REDACTED if _secret(k, _ctx) or _addr(k, _ctx, v)
                    or _key_material(k, v) else redact(v, _child_ctx(value, k, _ctx)))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, _ctx) for v in value]
    return value


def redact_result(value, _ctx=None):
    """ redact() for an answer to a network client: the values of secret and address keys become '***', except
    a bool or None (pw_set, prp_set, with_secrets say whether, never what) and an empty string (A13, P172 rest: an
    unset password came as '***', the remote GUI showed "password is set" - '' says only "not set", like pw_set).
    A secret without such a key (a bare code, {'key': ...}) is not found here: such a command or query carries
    secret_result (commands.py).
    Until secret_read (fern_gui.md 8, S4): then a remote admin sees what the local user interface sees, with
    switch, warning and audit (N172/N173) - this redact is the transition, not the lasting rule """
    if isinstance(value, dict) or hasattr(value, 'items'):
        return {k: _whitelist_result(v) if k == WHITELIST_KEY and _is_service_map(v)
                else (v if v is None or isinstance(v, bool) or v == '' else REDACTED)
                if _secret(k, _ctx) or _addr(k, _ctx, v) or isinstance(k, str) and KEY_MATERIAL.search(k)
                else redact_result(v, _child_ctx(value, k, _ctx))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_result(v, _ctx) for v in value]
    return value


# TW-145 (KOORDINATION>SECURITY-207): the security whitelist {service: {'enabled', 'nets': [{'net', 'note'}]}} is
# keyed by service names - 'telnet', 'axip' are no address keys there (ADDR_KEY would mask the whole service, the
# remote admin could not edit it). Its addresses are the 'net' values: a value still plain is '***' here; one the
# security area already masked (core/security/net_mask: '***#<hex>', a token the commands resolve) stays as it is
WHITELIST_KEY = 'whitelist'
_WL_ADDR_KEYS = ('net',)


def _is_service_map(value) -> bool:
    return (isinstance(value, dict) or hasattr(value, 'items')) and all(
        isinstance(k, str) and (isinstance(v, dict) or hasattr(v, 'items')) and isinstance(v.get('nets', []), list)
        for k, v in value.items())


def _whitelist_net(item):
    if isinstance(item, str):
        return item if item.startswith(REDACTED) else REDACTED
    if isinstance(item, dict) or hasattr(item, 'items'):
        return {k: (_whitelist_net(v) if k in _WL_ADDR_KEYS and isinstance(v, str) else v) for k, v in item.items()}
    return item


def _whitelist_result(value) -> dict:
    out = {}
    for service, ent in value.items():
        if SECRET_KEY.search(service) or KEY_MATERIAL.search(service):
            out[service] = REDACTED
            continue
        ent = redact_result(ent)
        if isinstance(ent.get('nets'), list):
            ent['nets'] = [_whitelist_net(n) for n in ent['nets']]
        out[service] = ent
    return out


def redact_secrets(value, _ctx=None):
    """ WEB>CORE-20 (cfg.get for an admin on a safe transport without reveal): only the secrets and key material
    '***' (SECRET_KEY, KEY_MATERIAL, NEVER_READ), the addresses stay; a bool, None or '' stays (a state, A13) """
    if isinstance(value, dict) or hasattr(value, 'items'):
        return {k: (v if v is None or isinstance(v, bool) or v == '' else REDACTED)
                if _secret(k, _ctx) or isinstance(k, str) and (KEY_MATERIAL.search(k) or _never_read_at(k, _ctx))
                else redact_secrets(v, _child_ctx(value, k, _ctx))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_secrets(v, _ctx) for v in value]
    return value


# Never readable, also not for a remote admin with secret_read (SKIZZE_FERN_ADMIN_TRANSPORT §4, N173): hashes and key
# material - the local GUI does not show them either; the PRP hash is itself the access (N169). Set, renew, remove:
# allowed by their own commands. Only a key the redact masks counts (SECRET_KEY / ADDR_KEY first).
# P145 F3 (KOORDINATION): code_secret - the FTP one-time code secret (UserDB ftp_code_secret)
# GCV-6/7/10 (R83, DEV-Testwache, KOORDINATION): 'sha' from a word start and only as sha / sha<digits> (sha1,
# sha256, prp_pw_sha256) - 'sha\w*' without the anchor took share_*, handshake_*, shared_ports, p2_share_pct:
# redact_secrets (cfg.get of a remote admin) sent '***' for plain numbers and switches, the settings page showed and
# saved the factory value. The rest unchanged (no anchor: pwdhash, userhash, blhash stay as before)
NEVER_READ = re.compile(r'(?i)(hash\w*|(?<![a-z0-9])sha\d*(?![a-z])\w*|salt|host_?mask|priv\w*_?key|pair_?key'
                        r'|sync_?key|code_?secret)($|[_\-.])')
# an address key (ADDR_KEY: axip_share) keeps the match from before the anchor - its masking is DEV-GUI's part
# (KOORDINATION R83), this change leaves it as it was
_NEVER_READ_ADDR = re.compile(r'(?i)(hash\w*|sha\d*\w*|salt|host_?mask|priv\w*_?key|pair_?key|sync_?key'
                              r'|code_?secret)($|[_\-.])')


def _never_read(k) -> bool:
    return isinstance(k, str) and bool(NEVER_READ.search(k) or ADDR_KEY.search(k) and _NEVER_READ_ADDR.search(k))


def _never_read_at(k, ctx) -> bool:
    """ _never_read, but a section of the routing area (axip_share: 'sha' of 'share' before the anchor) goes down -
    only its fields are checked (GCV-2, the part _NEVER_READ_ADDR leaves to DEV-GUI) """
    if ctx == _IN_ROUTING and k in ROUTING_SECTIONS:
        return False
    return _never_read(k)


def _masked_key(k, v, ctx=None) -> bool:
    return isinstance(k, str) and bool(_secret(k, ctx) or _addr(k, ctx, v)) and not (v is None
                                                                                       or isinstance(v, bool))


def reveal(value, path: str = ''):
    """ secret_read (S4): (answer, paths) for a remote admin who asked to see the secrets. The answer is plain like
    the local one, but a value under a NEVER_READ key stays REDACTED; paths: the places redact_result would have
    masked and that go out now ('db_cfg.password', 'ports.3.axip_add') - for the audit, never a value """
    paths = []
    out = _reveal(value, path, paths)
    return out, paths


def _reveal(value, path, paths, ctx=None):
    if isinstance(value, dict) or hasattr(value, 'items'):
        out = {}
        for k, v in value.items():
            sub = f'{path}.{k}' if path else str(k)
            if _key_material(k, v):          # never readable, also when no SECRET_KEY names it (CORE-69)
                out[k] = REDACTED
                continue
            if _masked_key(k, v, ctx):
                if _never_read_at(k, ctx):
                    out[k] = REDACTED
                    continue
                paths.append(sub)
            out[k] = _reveal(v, sub, paths, _child_ctx(value, k, ctx))
        return out
    if isinstance(value, (list, tuple)):
        return [_reveal(v, f'{path}.{i}' if path else str(i), paths, ctx) for i, v in enumerate(value)]
    return value

