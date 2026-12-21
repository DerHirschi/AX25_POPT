"""
APRS-IS passcode check for setup dialogs (PLAN-WIZARD W4). Core, no tkinter.

Only answers whether a typed passcode fits the call - it never returns or logs the expected value
(the passcode is confidential).
"""
import aprslib


def passcode_matches(call, code) -> bool:
    """ True if code is the APRS-IS passcode of call (SSID ignored); invalid input, '-1' -> False """
    call = str(call or '').strip()
    if not call or not call.split('-')[0].isalnum():
        return False
    try:
        number = int(str(code).strip())
    except (TypeError, ValueError):
        return False
    if number < 0:
        return False
    try:
        return number == aprslib.passcode(call)
    except (AssertionError, TypeError, ValueError):
        return False
