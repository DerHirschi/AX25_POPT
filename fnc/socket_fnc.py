import socket
import sys

from cfg.logger_config import logger


def get_ip_by_hostname(socket_add: ''):
    try:
        return socket.gethostbyname(socket_add)
    except socket.gaierror:
        return ''
    except Exception as ex:
        logger.error(f"get_ip_by_hostname: {ex}")
        return ''


def check_ip_add_format(ip_add: ''):
    check_ip = ip_add.split('.')
    if len(check_ip) != 4:
        return False
    for el in check_ip:
        if not el.isdigit():
            return False
        if 0 > int(el) > 255:
            return False
    return True

def get_my_hostname():
    try:
        return socket.gethostname()
    except Exception as ex:
        logger.error(f"get_my_hostname: {ex}")
        return ''



def set_listen_reuse(sock) -> str:
    """ Before bind() of a TCP listener (KOORDINATION>TELNET-25, audit P11). Linux/macOS: SO_REUSEADDR - a restart
    binds again while old connections are in TIME_WAIT, a second listener on the port still fails. Windows: there
    SO_REUSEADDR lets a second socket bind the same port without an error (connections land at random), so
    SO_EXCLUSIVEADDRUSE instead (a port in use fails as on the other systems); never SO_REUSEADDR there.
    -> name of the option set, '' if none. Never raises (the bind itself reports a port in use). """
    if sys.platform == 'win32':
        name = 'SO_EXCLUSIVEADDRUSE'
        option = getattr(socket, name, None)
    else:
        name = 'SO_REUSEADDR'
        option = getattr(socket, name, None)
    if option is None:
        return ''
    try:
        sock.setsockopt(socket.SOL_SOCKET, option, 1)
    except OSError as ex:
        logger.warning(f"Listener: {name} not set: {ex}")
        return ''
    return name
