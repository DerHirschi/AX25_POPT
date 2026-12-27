"""
S4 (KOORDINATION>CORE-138, DEV-GUI INVENTUR_EINSTELLUNGEN_FERN_R70 point 2): what the core's computer has, for the
settings pages of a remote GUI (which can not look at the core's computer itself).

    sys.serial_ports   query, admin, local only - for a network admin open (net_admin SAFE_REMOTE: device names
                       only, port.* sets a serial port up from afar anyway; KOORDINATION 26.12.): the serial
                       device names of the core's computer, sorted (pyserial serial.tools.list_ports; [] without
                       pyserial, without devices or when listing fails)

Tk-free (Python >= 3.8).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.queries import query

MAX_PORTS = 256


def serial_device_names() -> list:
    try:
        import serial.tools.list_ports
    except ImportError:
        return []
    try:
        names = sorted({str(p.device) for p in serial.tools.list_ports.comports() if getattr(p, 'device', None)})
    except Exception as ex:     # noqa: BLE001  a driver or permission error lists nothing (logged, throttled)
        log_throttled(logger, logging.WARNING, ('sys_serial_ports',), f'sys.serial_ports: listing failed: {ex!r}')
        return []
    return names[:MAX_PORTS]


@query('sys.serial_ports', role='admin', local_only=True, args={})
def _serial_ports(core):
    """ the serial device names of the core's computer (sorted, at most MAX_PORTS) """
    return serial_device_names()
