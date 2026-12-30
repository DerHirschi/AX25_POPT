"""
BB-01 / BB-02 (R82, test watch fuzz): aprslib.parse() raises more than UnknownFormat / ParseError on foreign
packets - IndexError in parse_user_defined for a body of only '{P', NameError 'parse_thirdparty is not defined'
(a bug in aprslib itself) for a nested third-party packet. One foreign frame over the air stopped the RX path,
the monitor line and the APRS-IS stream.

parse(packet) is the one place PoPT calls aprslib.parse(): its own exceptions pass unchanged, every other one
becomes aprslib.ParseError ('not readable'), counted (unreadable()) and logged throttled. Callers keep catching
UnknownFormat / ParseError as before.
"""
import logging

import aprslib

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

_count = {'n': 0}


def parse(packet):
    """ aprslib.parse(); an exception other than aprslib's own raised as aprslib.ParseError """
    try:
        return aprslib.parse(packet)
    except (aprslib.UnknownFormat, aprslib.ParseError):
        raise
    except Exception as ex:     # noqa: BLE001 - aprslib's own bugs on foreign packets (module text)
        _count['n'] += 1
        log_throttled(logger, logging.WARNING, ('aprs_parse_crash', type(ex).__name__),
                      f'APRS: packet not readable (aprslib {type(ex).__name__}: {ex})')
        raise aprslib.ParseError(f'aprslib {type(ex).__name__}: {ex}', packet) from ex


def unreadable() -> int:
    """ packets aprslib failed on with an exception of its own bugs, since start """
    return _count['n']
