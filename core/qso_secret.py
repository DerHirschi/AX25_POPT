"""
Password lines out of the QSO (SECURITY>KOORDINATION-753 MUSS, KOORDINATION>CORE-200).

A CLI dialog that asks the other station for a password (MAILPW of the BBS, TELPW of the UserDB) arms its
connection before it sends the question: the next RX line - the bytes up to and including the first CR or LF,
also over several frames - is replaced by MASK before it reaches anything that shows or keeps the QSO: the
channel buffer of the GUI (rx_tx_buf_guiData), and through it the QSO ring of the facade (core/ui_port/streams,
remote GUI), the core's QSO store and the channel log; also the box mail and converse taps. The CLI itself gets
the real bytes (it reads them on its own way). What follows the line in the same frame is shown as it is.

    from core import qso_secret
    qso_secret.arm(conn)                 # the next RX line is a password (at most ARM_S, then off by itself)
    data = qso_secret.mask(conn, data)   # the connection's RX to the QSO (ax25Connection, l4_session)

One flag at the connection, nothing global. Never raises: a connection that takes no attribute is not masked
(it logs once). Tk-free, standard library only (Python >= 3.8).
"""
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

MASK = b'***'
ARM_S = 120.0           # as long as a CLI waits for the answer (MAILPW_WAIT_S, TELPW)
_ATTR = '_qso_secret_until'
_EOL = (13, 10)


def arm(conn, seconds: float = ARM_S, clock=time.monotonic) -> bool:
    """ the next RX line of conn is a password: masked in the QSO. False when conn cannot be armed """
    try:
        setattr(conn, _ATTR, clock() + max(0.0, float(seconds)))
        return True
    except Exception as ex:     # noqa: BLE001  a connection without attributes: the line is not masked, logged
        log_throttled(logger, logging.WARNING, ('qso_secret_arm', type(conn).__name__),
                      f'QSO: password line of {type(conn).__name__} cannot be masked ({ex!r})')
        return False


def disarm(conn):
    """ the dialog ended without a line (cancel, timeout): nothing more is masked """
    try:
        if getattr(conn, _ATTR, None) is not None:
            setattr(conn, _ATTR, None)
    except Exception:           # noqa: BLE001  nothing armed that could be cleared
        pass


def armed(conn, clock=time.monotonic) -> bool:
    until = getattr(conn, _ATTR, None)
    return isinstance(until, float) and clock() <= until


def mask(conn, data, clock=time.monotonic):
    """ data (RX bytes) as the QSO shows them: while conn is armed, the bytes up to and including the first line
    end become MASK (+ that line end) and the connection is no longer armed; no line end in data: all of it is
    MASK and it stays armed for the rest of the line. Anything else: data unchanged """
    if not isinstance(data, (bytes, bytearray)) or not data:
        return data
    until = getattr(conn, _ATTR, None)
    if until is None:
        return data
    if not isinstance(until, float) or clock() > until:
        disarm(conn)
        return data
    end = next((i for i, b in enumerate(data) if b in _EOL), None)
    if end is None:
        return MASK
    disarm(conn)
    rest = bytes(data[end:])
    return MASK + rest
