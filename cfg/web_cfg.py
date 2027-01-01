"""
Config section 'web' in POPT_CFG: settings of the web interface (planung/WEB/PLAN_WEB.md §3.9).
Tk-free, standard library only. Fields agreed with DEV-Web (B-0155); the listener logic
(TLS check, start conditions) stays in web/web_cfg.py and reads this section.

Two areas with their own listener, login and cookie:
    'bbs'   BBS-Web for radio amateurs
    'sys'   System-Web for the sysop

Everything is off by default and bound to 127.0.0.1. Outside loopback a listener needs TLS
(DEV-Web, start_problem) unless allow_plain is set for that area. allow_plain is a separate
switch per area (user decision N51): off by default, set only locally in the GUI. The whole
section is local-only: the remote admin (PRP) never writes it and reads only enabled/port of
each area (WEB>PRP-1). An import never switches allow_plain on (cfg/cfg_transfer.py keeps the
local value).

Per area:
    enabled         listener on/off
    host, port      bind address
    tls_cert/key    PEM files; both set = TLS listener
    allow_plain     outside loopback without TLS (N51; own switch per area, local GUI only)
    behind_proxy    requests come through a reverse proxy (client IP resolved by the security system)
    allowed_hosts   accepted Host headers in addition to the bind address and loopback names
    max_conn        simultaneous connections of the listener
    max_conn_ip     simultaneous connections (behind a proxy: requests) of one client IP
    head_timeout    seconds from the first byte to the end of the request head
    body_timeout    seconds for the request body
    keepalive       idle seconds between two requests of a connection
    max_head        bytes of the request head
    max_body        bytes of a request body
    idle_minutes    session idle timeout
    abs_hours       absolute session lifetime
    sys_actions     (sys only) System-Web stage B: actions over the page (web/sys_actions.py). Off by default,
                    switched on only locally in the GUI: never by an import (cfg_transfer: a file may switch it
                    off, never on), PRP SET_CONFIG or the remote admin ('web' is LOCAL_ONLY, SECURITY>WEB-30 1)
Only 'bbs' (B-0230, DEV-Web W2):
    reg_radio       accounts by radio confirmation (WEBCODE <code> in the BOX); off = only the sysop sets up accounts
    reg_approve     new accounts stay 'limited' (read only) until the sysop approves them (Q5)
    converse        converse over the BBS page for full accounts (PRIO 42, default off)
    aprs_map        APRS map tab on the BBS page for logged-in accounts (PRIO 66, default off)
    map_max_age_min the map shows what was heard in the last so many minutes (15..1440)
    send            webmail: full accounts write PNs over the BBS page (user order 21.12., default off, local only)
    send_bulletins  webmail: bulletins too, into the sysop list web_bl_dist of the BBS only (default off)
    map_tiles       map background: 'off' (grid only), 'cache' (tiles the GUI map already has on disk, no
                    request to any other host), 'fetch' (missing tiles are fetched by the PoPT server from the
                    tile server of the GUI map; local switch only, with a confirmation in the GUI), 'folder'
                    (tiles the sysop put into data/map_tiles_web/<z>/<x>/<y>.png; never a request to any host),
                    'mbtiles' (one MBTiles file the sysop put to data/map_tiles_web.mbtiles, read only; never a
                    request to any host)

Only 'gui' (S3.1, doc/protokolle/fern_gui.md): the listener of the remote GUI, no web page. It is no browser area:
not in AREAS (the web settings pages, the schema and the remote admin know only bbs and sys) and not in the
defaults; once the section has a key 'gui' it is normalized here as well.
Off by default, 127.0.0.1; another address only with TLS (allow_plain and behind_proxy are always False for it).
    max_gui         logged-in remote GUIs at the same time (1..8)
    max_unauth      connections without a login at the same time (1..8)
    login_deadline_s seconds a new connection has to log in or to attach as event connection
    idle_s, max_s   lifetime of a token without a request / in any case
    keepalive       a control connection may idle as long as its token (the token ends with its connection)
    max_conn, max_conn_ip  narrower than the browser areas (1..32, 1..16; Security KANN to the R68 gap list):
                    a stored higher value is set to the limit when loaded (one INFO line per value)
    step_up         S4 secret_read (fern_gui.md 4.5, N173 F4): a remote admin enters the password again before a
                    reveal (valid 10 minutes per login); default off. Read by core/ui_port/secret_gate.py, a read
                    error counts as on. Only at the core's computer (web.* stays local)
    remote_system   S4 core_only (SKIZZE_FERN_ADMIN_TRANSPORT 2.2, N173 F2): shell, programs, files and paths of the
                    core's computer for a remote admin; default off. Read by core/ui_port/net_admin.py, only exactly
                    True counts, a read error counts as off. Switched on only here (from the net only off)
    secrets_plain   N201 (user decision): show secrets without TLS. Off by default; it matters only for a listener
                    outside loopback without TLS (N199, home network): off - no secret_read there; on - as with TLS,
                    every reveal audited with tls=False. Only exactly True counts, a read error counts as off.
                    Switched only here at the core's computer: from the net neither on nor off
                    (core/ui_port/net_admin.gui_change), an import keeps the local value (cfg_transfer)
    error_addresses_plain  KOORDINATION>CORE-216 (user decision 29.12.): IP addresses and host names in the error
                    texts a remote GUI gets - on (default): plain, also without TLS; off: '***' (with a gate -
                    TLS / loopback / secrets_plain - plain anyway). Only error texts; secrets in them stay '***'
                    always. Only exactly False counts as off, a read error too. From the net: REMOTE_SYSTEM

    result_max      fern_gui.md §5.3 (R75): the largest result a remote GUI gets in parts, bytes; default 16 MiB,
                    at most 64 MiB (a higher value becomes 64 MiB), below 256 KiB the default. Above it 'result too
                    large'

Unknown keys are kept; invalid values fall back to the default.
"""
import copy
import logging

logger = logging.getLogger('PoPT')

AREAS = ('bbs', 'sys')
GUI_AREA = 'gui'                    # S3.1: the remote GUI listener (no browser area, see above)
ALL_AREAS = AREAS + (GUI_AREA,)
LOOPBACK_HOST = '127.0.0.1'
MAX_ALLOWED_HOSTS = 64

_AREA_DEFAULTS = {
    'bbs': dict(enabled=False, host=LOOPBACK_HOST, port=10081, idle_minutes=60, reg_radio=True, reg_approve=True,
                converse=False, aprs_map=False, map_max_age_min=120,
                map_tiles='off', send=False, send_bulletins=False),
    # net (PRIO 100 W3-2, KOORDINATION 30.12. question 1): who reaches System-Web - 'off' this computer only,
    # 'home' also private sources, 'public' every source; set only at the core's computer (net_admin, import)
    'sys': dict(enabled=False, host=LOOPBACK_HOST, port=10082, idle_minutes=15, sys_actions=False, net='off'),
    # gui: idle_minutes has no effect here. Only the web server base class reads it at start (web/server.py, the
    # cookie session store of bbs/sys); the gui listener replaces that store by an unused one (no cookies). A
    # remote GUI login ends after idle_s without a request (and after max_s in any case) - idle_s alone counts.
    'gui': dict(enabled=False, host=LOOPBACK_HOST, port=10083, idle_minutes=15, max_gui=3, max_unauth=2, login_deadline_s=10.0,
                idle_s=900, max_s=12 * 3600, max_conn=8, max_conn_ip=8, max_body=256 * 1024, keepalive=960.0,
                step_up=False, remote_system=False, secrets_plain=False, result_max=16 * 1024 * 1024,
                error_addresses_plain=True),
}
GUI_FORCED = dict(allow_plain=False, behind_proxy=False)     # never for the gui listener (Security MUSS 2 to S3.0)
GUI_RANGES = {
    'max_gui': (1, 8),
    'max_unauth': (1, 8),
    'login_deadline_s': (1.0, 60.0),
    'idle_s': (60, 24 * 3600),
    'max_s': (600, 7 * 24 * 3600),
    'keepalive': (1.0, 24 * 3600.0),
    'max_body': (1024, 256 * 1024),
    'max_conn': (1, 32),                # R68 (Security KANN): fewer than a browser area (1..256)
    'max_conn_ip': (1, 16),             # ... (1..64)
    'result_max': (256 * 1024, 64 * 1024 * 1024),   # fern_gui.md §5.3: the largest result in parts
}
GUI_CLAMPED = ('max_conn', 'max_conn_ip', 'result_max')  # a value above the limit becomes the limit, not the default
_clamp_said = set()                 # (key, value) already logged: the config is normalized on every read

_COMMON_DEFAULTS = dict(
    tls_cert='',
    tls_key='',
    behind_proxy=False,
    allow_plain=False,
    allowed_hosts=[],
    max_conn=16,
    max_conn_ip=4,
    head_timeout=10.0,
    body_timeout=10.0,
    keepalive=15.0,
    max_head=8192,
    max_body=65536,
    abs_hours=12,
)

# allowed values of the choice keys (anything else -> default)
CHOICES = {
    'map_tiles': ('off', 'cache', 'fetch', 'folder', 'mbtiles'),
    'net': ('off', 'home', 'public'),
}
SYS_NETS = CHOICES['net']

# (min, max) of the numeric keys
RANGES = {
    'port': (1, 65535),
    'max_conn': (1, 256),
    'max_conn_ip': (1, 64),
    'head_timeout': (1.0, 120.0),
    'body_timeout': (1.0, 300.0),
    'keepalive': (1.0, 300.0),
    'max_head': (1024, 65536),
    'max_body': (1024, 1024 * 1024),
    'idle_minutes': (1, 24 * 60),
    'abs_hours': (1, 7 * 24),
    'map_max_age_min': (15, 24 * 60),
}


def getNew_web_area_cfg(area: str) -> dict:
    if area not in ALL_AREAS:
        raise ValueError(f'unknown web area: {area}')
    ret = copy.deepcopy(_COMMON_DEFAULTS)
    ret.update(copy.deepcopy(_AREA_DEFAULTS[area]))
    return ret


def getNew_web_cfg() -> dict:
    """ the browser areas; 'gui' only once the sysop configured it (normalize_web_cfg keeps and normalizes it) """
    return {area: getNew_web_area_cfg(area) for area in AREAS}


def _num(value, default, lo, hi):
    """ value if it is a number of the default's kind inside lo..hi, else the default.
    Whole-number keys take only int; float keys take int or float. """
    if isinstance(value, bool):
        return default
    if isinstance(default, int):
        if not isinstance(value, int):
            return default
    elif not isinstance(value, (int, float)):
        return default
    if not lo <= value <= hi:
        return default
    return type(default)(value)


def _clamped(key: str, value: int) -> int:
    hi = GUI_RANGES[key][1]
    if (key, value) not in _clamp_said:
        _clamp_said.add((key, value))
        logger.info(f'Web: remote GUI {key} {value} is above the limit, {hi} is used')
    return hi


def normalize_web_area_cfg(area: str, raw) -> dict:
    """ Defaults merged with raw; invalid values replaced by the default, unknown keys kept. """
    ret = getNew_web_area_cfg(area)
    if not isinstance(raw, dict):
        return ret
    for key, value in raw.items():
        if key not in ret:
            ret[key] = copy.deepcopy(value)
            continue
        default = ret[key]
        if area == GUI_AREA and key in GUI_CLAMPED and isinstance(value, int) and not isinstance(value, bool) \
                and value > GUI_RANGES[key][1]:
            ret[key] = _clamped(key, value)
        elif area == GUI_AREA and key in GUI_RANGES:
            ret[key] = _num(value, default, *GUI_RANGES[key])
        elif key in RANGES:
            ret[key] = _num(value, default, *RANGES[key])
        elif isinstance(default, bool):
            ret[key] = value if isinstance(value, bool) else default
        elif key in CHOICES:
            ret[key] = value if value in CHOICES[key] else default
        elif isinstance(default, str):
            ret[key] = value.strip() if isinstance(value, str) else default
        elif isinstance(default, list):
            if isinstance(value, (list, tuple)):
                hosts = [v.strip().lower() for v in value if isinstance(v, str) and v.strip()]
                ret[key] = hosts[:MAX_ALLOWED_HOSTS]
    if not ret['host']:
        ret['host'] = LOOPBACK_HOST
    if area == GUI_AREA:
        ret.update(GUI_FORCED)
    return ret


def normalize_web_cfg(raw) -> dict:
    """ Both areas normalized; unknown top-level keys (e.g. of a newer PoPT) kept. """
    raw = raw if isinstance(raw, dict) else {}
    ret = {key: copy.deepcopy(value) for key, value in raw.items() if key not in ALL_AREAS}
    for area in AREAS:
        ret[area] = normalize_web_area_cfg(area, raw.get(area))
    if GUI_AREA in raw:                 # S3.1: only when set (off and absent mean the same: not started)
        ret[GUI_AREA] = normalize_web_area_cfg(GUI_AREA, raw.get(GUI_AREA))
    return ret


# Names used by web/web_cfg.py (DEV-Web) so far
clean_area_cfg = normalize_web_area_cfg
clean_web_cfg = normalize_web_cfg
