"""
Web interface settings (DEV-Web, planung/WEB/PLAN_WEB.md §3.9, W0). Tk-free, standard library only.

Two areas with their own listener, login and cookie:
    'bbs'   BBS-Web for radio amateurs (role bbs_user only)
    'sys'   System-Web for the sysop (later, needs core/iface C2)

Everything is off by default. A listener on a non-loopback address only starts with TLS
(tls_cert + tls_key) or behind a reverse proxy (behind_proxy + the proxy IPs in the security
configuration, trusted_proxies, DEV-Security A4), or with allow_plain. allow_plain is a separate
switch per area (user decision N51, KOORDINATION 2026-12-20): off by default, set only locally in
the GUI, never remotely (PRP/web can neither set nor change the 'web' section); System-Web needs
TLS unless its own switch is on, and then warns much louder (sysop password in clear text).
No second factor (N51: W7 dropped).

Per area:
    enabled         listener on/off
    host, port      bind address
    tls_cert/key    PEM files; both set = TLS listener
    allow_plain     outside loopback without TLS (N51; own switch per area, local GUI only, warns)
    behind_proxy    requests come through a reverse proxy (client IP from X-Forwarded-For,
                    resolved by core.security.proxy.client_ip – never by the web server itself)
    allowed_hosts   accepted Host headers in addition to the bind address and loopback names
                    (DNS rebinding); 'name' or 'name:port'
    max_conn        simultaneous connections of the listener
    max_conn_ip     simultaneous connections of one IP; behind a proxy: simultaneous requests
                    of one client IP (after client_ip)
    head_timeout    seconds from the first byte to the end of the request head (Slowloris)
    body_timeout    seconds for the request body
    keepalive       idle seconds between two requests of a connection
    max_head        bytes of the request head
    max_body        bytes of a request body
    idle_minutes    session idle timeout
    abs_hours       absolute session lifetime
BBS-Web only (W2, PLAN_WEB §3.4):
    reg_radio       accounts by radio confirmation (WEBCODE <code> in the BOX); off = only the sysop sets up accounts
    reg_approve     new accounts stay 'limited' (read only) until the sysop approves them (Q5)

Unknown keys are kept; invalid values fall back to the default.

Note (R20b W-N6): without TLS on loopback the session cookie is a plain cookie. Browsers do not bind
cookies to a port, so other local web services on 127.0.0.1 (other ports) can see it. On a shared
machine use TLS or keep the BBS-Web off; with TLS the cookie is __Host- and Secure.
"""
import ipaddress

# One source for the defaults and the normalization of the 'web' section: cfg/web_cfg.py (DEV-Config,
# fields agreed with DEV-Web B-0155). The names are re-exported here for the web server and its tests.
from cfg.web_cfg import (AREAS, GUI_AREA, LOOPBACK_HOST, SYS_NETS, clean_area_cfg, clean_web_cfg,  # noqa: F401
                         getNew_web_area_cfg, getNew_web_cfg)

# Ports browsers refuse to connect to (WHATWG Fetch Standard, "bad port"; Chrome and Firefox).
# 10080 is on it since 2021 (NAT Slipstreaming). A listener on one of them would never be reachable.
BROWSER_BLOCKED_PORTS = frozenset((
    1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95, 101, 102, 103,
    104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139, 143, 161, 179, 389, 427, 465, 512, 513,
    514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720,
    1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080,
))

def is_loopback(host: str) -> bool:
    host = str(host or '').strip().strip('[]')
    if host.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def uses_tls(area_cfg: dict) -> bool:
    return bool(area_cfg.get('tls_cert')) and bool(area_cfg.get('tls_key'))


def sys_net(area_cfg) -> str:
    """ PRIO 100 W3-2: the net stage of System-Web ('off' / 'home' / 'public'); anything else: 'off' (fail closed) """
    try:
        value = (area_cfg or {}).get('net')
    except AttributeError:
        return 'off'
    return value if value in SYS_NETS else 'off'


def sys_plain(area_cfg) -> bool:
    """ System-Web outside loopback without TLS (W3-2: only with web.sys.net; password and contents in clear text).
    W3-3: behind a reverse proxy TLS ends at the proxy - the listener takes no request the proxy did not get by
    https (web/server.py proxy_https), so that is no clear text """
    area_cfg = area_cfg or {}
    return not is_loopback(area_cfg.get('host')) and not uses_tls(area_cfg) and not area_cfg.get('behind_proxy')


def gui_plain(area_cfg: dict) -> bool:
    """ N199: the remote GUI listener outside loopback without TLS - only private sources, password and contents
    in clear text through the network (the warnings of SOLL A/C, the source filter of SOLL B, no secret_read) """
    return not is_loopback((area_cfg or {}).get('host')) and not uses_tls(area_cfg or {})


def start_problem(area: str, area_cfg: dict, proxy_support: bool = False, security_active: bool = True,
                  proxy_ready: bool = True) -> str:
    """ '' if the listener may start, else the reason (English, for the log).
    security_active: the real security system runs (not the NullSecurity before the core start).
    proxy_ready: security.trusted_proxies has an entry for the service of the area.
    Outside loopback: TLS, or (BBS only) a reverse proxy that the security system knows. """
    if not security_active:
        return 'security system not running'
    if area_cfg.get('port') in BROWSER_BLOCKED_PORTS:
        return f'port {area_cfg.get("port")} is blocked by browsers'
    if area_cfg.get('behind_proxy'):
        if not proxy_support:
            return 'behind_proxy needs the security system with trusted proxies (core.security.proxy)'
        if not proxy_ready:
            return 'behind_proxy needs an entry in security trusted_proxies for this service'
    if is_loopback(area_cfg.get('host')):
        return ''
    if area == GUI_AREA:
        # N199 (user decision, SECURITY>KOORDINATION-594): the remote GUI may listen in the home network without
        # TLS - the listener then takes only private source addresses (web/gui_listener, SOLL B), the page warns
        # in red (SOLL A), no secret_read (SOLL D). gui_plain() tells the callers which case it is.
        return ''
    if area == 'sys':
        # PRIO 100 W3-2: outside loopback only with web.sys.net (home network or public) - then also without TLS,
        # with the red warning (the page, the login) and never a secret (the bridge: clear_net)
        return '' if sys_net(area_cfg) != 'off' else 'System-Web outside loopback needs web.sys.net (home or public)'
    if uses_tls(area_cfg) or area_cfg.get('allow_plain'):
        return ''
    if area_cfg.get('behind_proxy'):
        return ''
    return 'listener outside loopback needs TLS or behind_proxy'
