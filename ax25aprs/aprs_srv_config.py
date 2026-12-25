"""
Tk-free and core-free configuration checks of the built-in APRS server (R58, way to S2 ratchet 0): the
settings dialog uses them directly, aprs_server re-exports them. No state, no side effects on import; a new
password is hashed with telnet_auth (stdlib only, imported on use).
"""
import ipaddress

from ax25aprs.aprs_limits_constant import MAX_CLIENTS, SECRET_MIN_LEN
from cfg.aprs_srv_cfg import getNew_APRS_srv_cfg

LOOPBACK_BINDS = ('127.0.0.1', '::1', 'localhost')
V4_PRIVATE = tuple(ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
V6_ULA = ipaddress.ip_network('fc00::/7')
V4_LOCAL = tuple(ipaddress.ip_network(n) for n in ('127.0.0.0/8', '169.254.0.0/16'))
V6_LOCAL = tuple(ipaddress.ip_network(n) for n in ('fc00::/7', 'fe80::/10', '::1/128'))


def is_loopback_bind(bind: str) -> bool:
    if bind in LOOPBACK_BINDS:
        return True
    try:
        return ipaddress.ip_address(bind).is_loopback
    except ValueError:
        return False


def parse_allow(allow) -> list:
    nets = []
    for text in allow or ():
        try:
            nets.append(ipaddress.ip_network(str(text).strip(), strict=False))
        except ValueError:
            continue
    return nets


def network_is_private(net) -> bool:
    """ an allow entry counts as private only inside RFC 1918, fc00::/7, link-local or loopback (Python's
    is_private would also take documentation and other reserved ranges) """
    if net.version == 4:
        return any(net.subnet_of(p) for p in V4_PRIVATE + V4_LOCAL)
    return any(net.subnet_of(p) for p in V6_LOCAL)


def check_config(cfg: dict) -> str:
    """ '' = startable, else the reason (text key suffix) """
    bind = str(cfg.get('bind', '') or '')
    try:
        port = int(cfg.get('port', 0))
    except (TypeError, ValueError):
        return 'bad_port'
    if not 1024 <= port <= 65535:
        return 'bad_port'
    if not is_loopback_bind(bind):
        try:
            ipaddress.ip_address(bind)
        except ValueError:
            return 'bad_bind'
        if not cfg.get('secret'):
            return 'no_secret'          # MUSS-P1: outside loopback only with server password
        allow = [a for a in (cfg.get('allow') or ()) if str(a).strip()]
        nets = parse_allow(allow)
        if len(nets) != len(allow):
            return 'bad_allow'          # R40 SOLL-4: an unreadable entry would widen the reach, not narrow it
        if any(not network_is_private(n) for n in nets) or not nets:
            if not cfg.get('public'):
                return 'not_confirmed'  # public reach only after the local confirmation
    return ''


def cfg_from_form(old: dict, on: bool, bind: str, port, allow_text: str, max_clients, feed_is: bool,
                  new_pw: str = '', new_pw2: str = '', clear_pw: bool = False):
    """ settings tab -> (cfg, error, error_arg, needs_confirm); Tk-free. error '' = ok. A new password is
    hashed here, the clear text is not kept. needs_confirm: public reach that was not confirmed yet. """
    cfg = dict(getNew_APRS_srv_cfg(), **(old or {}))
    bind = str(bind or '').strip() or '127.0.0.1'
    try:
        port = int(str(port).strip())
    except (TypeError, ValueError):
        return cfg, 'bad_port', '', False
    try:
        max_clients = max(1, min(MAX_CLIENTS, int(str(max_clients).strip())))
    except (TypeError, ValueError):
        max_clients = 4
    allow = [part for part in str(allow_text or '').replace(',', ' ').split() if part][:32]
    for part in allow:
        try:
            ipaddress.ip_network(part, strict=False)
        except ValueError:
            return cfg, 'bad_allow', part[:40], False
    if new_pw or new_pw2:
        if new_pw != new_pw2:
            return cfg, 'pw_differ', '', False
        if len(new_pw) < SECRET_MIN_LEN:
            return cfg, 'pw_short', '', False
    old_reach = (cfg.get('bind'), list(cfg.get('allow') or []))
    cfg.update(on=bool(on), bind=bind, port=port, allow=allow, max_clients=max_clients, feed_is=bool(feed_is))
    if clear_pw:
        cfg['secret'] = ''
    if new_pw:
        cfg['secret'] = hash_secret(new_pw)
    if (bind, allow) != old_reach:
        cfg['public'] = False           # a new reach needs a new confirmation
    reason = check_config(cfg)
    if reason == 'not_confirmed':
        return cfg, '', '', bool(on)
    if reason and on:
        return cfg, reason, '', False
    return cfg, '', '', False


def hash_secret(password: str) -> str:
    from ax25.ax25_ports.telnet.telnet_auth import hash_password
    return hash_password(password)
