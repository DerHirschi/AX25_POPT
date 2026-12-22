""" call_ok(): the call check for user input of the CLI (C parser, BEACON). """
import re

from fnc.ax25_fnc import validate_ax25Call

CALL_RE = re.compile(r'[A-Z0-9]{2,6}(-(1[0-5]|[0-9]))?')   # SECURITY>CLI-19 SOLL 1: no MD1AA-+1, no Unicode


def call_ok(call: str) -> bool:
    """ validate_ax25Call for user input: never raises ('MD3-XY-1' raised ValueError) and ASCII only
        ('MDÄXYZ', 'MD1²', fullwidth letters passed isupper/isdigit and broke the frame encoding later) """
    try:
        return bool(call) and call.isascii() and CALL_RE.fullmatch(call) is not None and validate_ax25Call(call) is True
    except Exception:   # noqa: BLE001 - any doubt: not a call
        return False
