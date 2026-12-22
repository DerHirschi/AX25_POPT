"""
What is left of the old pipe tool: the loopback check and the warning for a pipe TCP server outside loopback
(SECURITY-57), used by core/pipe/backends/tcp_server.py. The old AX25Pipe class (pipe tool before S6) is gone
(SECURITY Härte R40 MUSS-3: no limits, file read whole into memory, connect without timeout in the GUI thread);
pipes run in core/pipe (PipeManager).
"""
import ipaddress

from cfg.logger_config import logger
from ax25.ax25Error import fmt_addr
from core.security import get_security


def is_loopback(host) -> bool:
    """ True for 127.0.0.0/8 and ::1; anything else (0.0.0.0, LAN, names) counts as reachable from outside """
    try:
        return ipaddress.ip_address(str(host).strip()).is_loopback
    except ValueError:
        return str(host).strip().lower() == 'localhost'


def warn_pipe_server_not_loopback(host, port, port_id=-1) -> bool:
    """ SECURITY-57: a pipe TCP server that does not listen on loopback only is an open way to send on air
    (no login). Warning in the log and a security notice for the sysop; the address is masked, the
    wildcard is named as such. Returns True when it warned. Never raises. """
    if is_loopback(host):
        return False
    try:
        unspecified = ipaddress.ip_address(str(host).strip()).is_unspecified
    except ValueError:
        unspecified = False
    where = f'all addresses ({host}):{port}' if unspecified else fmt_addr((host, port))
    text = (f"Pipe TCP server on port {port_id} listens on {where}, not only on loopback: whoever reaches it "
            f"can send on air with this station's call (no login). Use 127.0.0.1 or a whitelist.")
    logger.warning(text)
    try:
        get_security().notice('pipe', 'open_service', text=text, severity='warn', ref=f'port:{port_id}',
                              key=f'pipe|open_service|{port_id}|{where}')
    except Exception as ex:
        logger.error(f"Pipe: security notice failed: {ex!r}")
    return True
