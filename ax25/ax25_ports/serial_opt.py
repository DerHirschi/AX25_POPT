"""
pyserial is optional (PRIO 26 F5, user decision): PoPT starts without it and offers the network ports
(KISS-TCP, AXIP, Telnet, ...); only a serial port (KISS serial, 6PACK, serial pipe) needs it and reports
'pyserial not installed' when it is opened.
Modules import serial from here instead of 'import serial'; mod.serial stays the pyserial module, so tests
can still patch <module>.serial.Serial.
"""
import logging

from ax25.ax25Error import AX25DeviceFAIL
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

try:
    import serial
except ImportError:         # not installed: network ports only
    serial = None


class _NoSerialError(Exception):
    """ stands in for serial.SerialException without pyserial: never raised, an except on it matches nothing """


SerialException = serial.SerialException if serial is not None else _NoSerialError


def require_serial(log_tag: str = ''):
    """ pyserial or AX25DeviceFAIL with one clear line (throttled, the port retries) """
    if serial is None:
        log_throttled(logger, logging.ERROR, ('no_pyserial', log_tag),
                      f"{log_tag}pyserial is not installed (pip install pyserial): serial device not opened")
        raise AX25DeviceFAIL
    return serial
