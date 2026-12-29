"""
PRIO 160 / GUI-247 (user 28.12., sketch DEV-GUI/berichte/SKIZZE_GUI247_OHNE_GUI_START.md): "start without GUI" in
the start choice - the model part, Tk-free and without a display (also used by PoPT.py with --nogui, where tkinter
may be missing: no tkinter import here, a test keeps it so).

- The start choice runs before the core: PoPT.py hands in what it read of the remote GUI listener (web.gui, the
  same start check as the listener: enabled, start_problem, TLS key) as a plain dict - this module imports neither
  the core nor web (S2).
- addresses(): where a remote GUI connects to - a bind address 0.0.0.0 / :: / '' becomes the addresses of this
  computer's interfaces (host name and the default route, standard library only) and 127.0.0.1.
- log_line() / stop_line(): the console and log lines of a start without GUI (also --nogui, user F2), English as
  every log line.
- The start choice remembers "without GUI" (user F3, remote_gui.json start_pick): the countdown then starts without
  GUI - only while the remote GUI is usable (usable()), never without a way to operate PoPT.
Python >= 3.8.
"""
import ipaddress
import socket

HEADLESS = 'headless'
LOCAL = 'local'
PICKS = (LOCAL, HEADLESS)
# reasons the start without GUI has its own text for (PoPT.py maps the core's to these); others are shown as they are
OFF = 'off'
NO_ADMIN = 'no_admin'               # SECURITY 719 MUSS 5: no usable remote GUI login with role admin
PORT_BUSY = 'port_busy'             # MUSS 6: something listens on the port already
# variants of "switch on for this start" (DEV-Core web/gui_runtime STORED / LOOPBACK)
STORED = 'stored'
LOOPBACK = 'loopback'
ANY_HOSTS = ('', '0.0.0.0', '::', '[::]', '*')
ROUTE_PROBE = ('192.0.2.1', 9)          # RFC 5737: only the route is looked up, nothing is sent (UDP connect)


def start_pick(value) -> str:
    """ the remembered pick of the start choice: 'headless' or 'local' (a broken value: local) """
    return HEADLESS if value == HEADLESS else LOCAL


def info_of(area_cfg, problem: str = '', tls: bool = False, unreadable: str = '') -> dict:
    """ the remote GUI listener as the start choice shows it, from what PoPT.py read before the core:
        {'on', 'host', 'port', 'tls', 'problem'}; problem: the reason it would not start ('' none, 'off' when
        switched off); unreadable: the config could not be read (then that is the problem) """
    area_cfg = area_cfg if isinstance(area_cfg, dict) else {}
    on = area_cfg.get('enabled') is True
    port = area_cfg.get('port')
    if unreadable:
        problem = unreadable
    elif not on:
        problem = 'off'
    return {'on': on and not unreadable, 'host': str(area_cfg.get('host') or ''),
            'port': port if isinstance(port, int) and not isinstance(port, bool) else 0,
            'tls': bool(tls), 'problem': str(problem or '')}


def usable(info) -> bool:
    """ a remote GUI can connect after the start: switched on and nothing that stops the listener """
    return bool(info) and bool(info.get('on')) and not info.get('problem') and bool(info.get('port'))


def ready_of(nogui) -> str:
    """ '' when a start without GUI has a remote GUI (MUSS 6, PoPT.py's ready()), else why; without ready(): the
        stored listener alone """
    ready = (nogui or {}).get('ready')
    if ready is not None:
        try:
            return str(ready() or '')
        except Exception as ex:     # noqa: BLE001 - a broken check never starts without a way to operate PoPT
            return f'check failed ({type(ex).__name__})'
    info = (nogui or {}).get('info') or {}
    return '' if usable(info) else (info.get('problem') or OFF)


def is_loopback(host: str) -> bool:
    host = str(host or '').strip().strip('[]')
    if host.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _ip(text):
    try:
        return ipaddress.ip_address(str(text).split('%', 1)[0])
    except ValueError:
        return None


def interface_addresses(hostname=None, resolve=None, route=None) -> list:
    """ IPv4 addresses of this computer a remote GUI may reach (no loopback, no link-local), host name first,
        then the default route's; standard library only. hostname/resolve/route: stand-ins (tests) """
    found = []
    try:
        name = socket.gethostname() if hostname is None else hostname
        infos = (resolve or socket.getaddrinfo)(name, None, socket.AF_INET, socket.SOCK_STREAM)
        found += [info[4][0] for info in infos]
    except (OSError, UnicodeError):
        pass                    # no name or no resolver: the route below still tells one
    try:
        found.append(route() if route else _route_address())
    except OSError:
        pass                    # no default route
    ret = []
    for text in found:
        ip = _ip(text)
        if ip is None or ip.version != 4 or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            continue
        if str(ip) not in ret:
            ret.append(str(ip))
    return ret


def _route_address() -> str:
    """ the source address of the default route: a UDP socket 'connects' (no packet goes out) """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(ROUTE_PROBE)
        return sock.getsockname()[0]
    finally:
        sock.close()


def _with_port(host: str, port: int) -> str:
    ip = _ip(host)
    return f'[{host}]:{port}' if ip is not None and ip.version == 6 else f'{host}:{port}'


def addresses(host: str, port: int, interfaces=None) -> list:
    """ 'address:port' a remote GUI connects to; host: the bind address of the listener. 0.0.0.0 / :: / '':
        every interface (interfaces(): stand-in list in tests) and 127.0.0.1 last; else the address itself """
    host = str(host or '').strip()
    if host.lower() in ANY_HOSTS:
        found = list(interface_addresses() if interfaces is None else interfaces)
        found.append('::1' if host.strip('[]') == '::' and not found else '127.0.0.1')
        return [_with_port(h, port) for h in found]
    return [_with_port(host.strip('[]'), port)]


def reach(info) -> str:
    """ who can connect: 'loopback' (this computer only), 'tls', 'plain' (N199: no TLS, clear text; WEB-68: public
    addresses too, with a warning) """
    if is_loopback(info.get('host')):
        return 'loopback'
    return 'tls' if info.get('tls') else 'plain'


# KOORDINATION>GUI-2-137 / WEB-68 (user 29.12.): without TLS public addresses get in too (asked, warned, audited) -
# not 'home network only' any more (as the console warning, README and help)
REACH_LOG = {'loopback': 'this computer only', 'tls': 'TLS',
             'plain': 'without TLS: clear text, public addresses with a warning'}


def log_line(info, interfaces=None) -> str:
    """ the console/log line of a start without GUI (English); info: as info_of, or the running listener's """
    if not usable(info):
        why = info.get('problem') if info else 'unknown'
        return (f"PoPT: no GUI - the remote GUI is not available ({why or 'off'}): this PoPT is operated only on "
                f"the console or with the CLI")
    where = ', '.join(addresses(info.get('host'), info.get('port'), interfaces=interfaces))
    return f"PoPT: no GUI - remote GUI: {where} ({REACH_LOG[reach(info)]})"


def stop_line(pid: int) -> str:
    """ how this PoPT ends without a window (English, console/log) """
    return (f"PoPT: to stop - remote GUI 'end station', Ctrl+C in this console or closing it, "
            f"SIGTERM to PID {pid}")


def running_info(status) -> dict:
    """ info_of for the running listener: web.service status()['gui'] {'running', 'address', 'tls', 'problem'} """
    status = status if isinstance(status, dict) else {}
    address = list(status.get('address') or []) + ['', 0]
    running = bool(status.get('running'))
    return {'on': running, 'host': str(address[0] or ''), 'port': address[1] if isinstance(address[1], int) else 0,
            'tls': bool(status.get('tls')), 'problem': '' if running else str(status.get('problem') or 'off')}
