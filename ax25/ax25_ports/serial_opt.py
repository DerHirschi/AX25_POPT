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

WRITE_TIMEOUT_MIN_S = 3.0       # Fehlerjagd R42 A1: without write_timeout a TNC that takes no bytes (hung USB
TTY_OUT_BUF = 4096              # serial, RTS/CTS held) blocked write() for ever: port thread and close() hung


def tnc_write_timeout(baud) -> float:
    """ seconds a write to a serial TNC may block before the device counts as lost: twice the time the line
        needs for a full tty output buffer (10 bits a byte), at least WRITE_TIMEOUT_MIN_S """
    try:
        baud = int(baud)
    except (TypeError, ValueError):
        baud = 0
    if baud <= 0:
        return WRITE_TIMEOUT_MIN_S * 10
    return max(WRITE_TIMEOUT_MIN_S, 2.0 * TTY_OUT_BUF * 10 / baud)


def require_serial(log_tag: str = ''):
    """ pyserial or AX25DeviceFAIL with one clear line (throttled, the port retries) """
    if serial is None:
        log_throttled(logger, logging.ERROR, ('no_pyserial', log_tag),
                      f"{log_tag}pyserial is not installed (pip install pyserial): serial device not opened")
        raise AX25DeviceFAIL
    return serial


# B25 (R82, P39 G2): line format, flow control and write timeout of a serial TNC as port keys. The factory values are
# the pyserial defaults PoPT used so far (8 N 1, no RTS/CTS, write timeout from the baud rate): an old config without
# these keys opens the port exactly as before - only a value other than the factory one goes to serial.Serial.
from ax25.ax25_ports.serial_const import SERIAL_BYTESIZES, SERIAL_PARITIES, SERIAL_STOPBITS  # noqa: E402
SERIAL_DEFAULTS = dict(parm_serial_bytesize=8, parm_serial_parity='N', parm_serial_stopbits='1',
                       parm_serial_rtscts=False, parm_serial_write_timeout=0)
SERIAL_WRITE_TIMEOUT_MAX_S = 120


def serial_write_timeout(port_cfg, baud) -> float:
    """ parm_serial_write_timeout in s; 0, missing or bad: computed from the baud rate (tnc_write_timeout) """
    try:
        value = int(float((port_cfg or {}).get('parm_serial_write_timeout', 0)))
    except (TypeError, ValueError, AttributeError):
        value = 0
    if value <= 0:
        return tnc_write_timeout(baud)
    return float(min(value, SERIAL_WRITE_TIMEOUT_MAX_S))


def serial_format_kwargs(port_cfg) -> dict:
    """ the serial.Serial keywords of the line format that differ from the factory values (8 N 1, no RTS/CTS);
        {} for an old config and for bad values (the factory value, as before) """
    cfg = port_cfg or {}
    out = {}
    size = cfg.get('parm_serial_bytesize', 8)
    if size in SERIAL_BYTESIZES and size != 8:
        out['bytesize'] = int(size)
    parity = str(cfg.get('parm_serial_parity', 'N') or 'N').upper()
    if parity in SERIAL_PARITIES and parity != 'N':
        out['parity'] = parity
    stop = str(cfg.get('parm_serial_stopbits', '1'))
    if stop in SERIAL_STOPBITS and stop != '1':
        out['stopbits'] = float(stop) if stop == '1.5' else int(stop)
    if cfg.get('parm_serial_rtscts', False) is True:
        out['rtscts'] = True
    return out
