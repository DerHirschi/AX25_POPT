"""
Field checks for wizards (DEV-Wizard S0). Tk-free, no config access.

Each check has the Field.check signature: check(value, state) -> None or (error key, args).
Error keys live in cfg/string_tab_wizard.py.
"""
from __future__ import annotations
import ipaddress
import re

from fnc.ax25_fnc import validate_ax25Call


def clean_locator(value) -> str:
    """ fnc.loc_fnc.clean_locator, shared with the settings (review R17 S4). Loaded on the call: fnc.loc_fnc
    imports the logger, this module stays pure at import (R58, tests/test_import_allowed_pure.py) """
    from fnc.loc_fnc import clean_locator as clean
    return clean(value)


def is_valid_locator(value) -> bool:
    """ fnc.loc_fnc.is_valid_locator (see clean_locator) """
    from fnc.loc_fnc import is_valid_locator as valid
    return valid(value)

PORT_RANGE = (1, 65535)


def clean_call(call) -> str:
    """ Same cleaning as core/console_setup._clean_call (private there; core/console_setup loads the
    config on import, so it is not imported here). """
    return str(call or '').upper().replace(' ', '').replace('\n', '').strip()


def is_valid_call(call) -> bool:
    """ validate_ax25Call without exceptions: 'MD1-A-B' raises ValueError there (plan W3). """
    call = clean_call(call)
    # AX.25 addresses are ASCII A-Z/0-9 only; validate_ax25Call takes 'Ä' (str.isupper)
    if not call or call.count('-') > 1 or not re.fullmatch(r'[A-Z0-9-]+', call):
        return False
    try:
        return bool(validate_ax25Call(call))
    except (ValueError, TypeError):
        return False


def check_call(value, _state=None):
    if not is_valid_call(value):
        return 'wz_err_call', (clean_call(value),)
    return None


def check_locator(value, _state=None):
    """ 4, 6, 8 or 10 characters. The config takes at least 6 (popt_config.set_guiCFG_locator),
    a 4-character locator is refused with its own text instead of being dropped (plan W4). """
    loc = clean_locator(value)
    if not is_valid_locator(loc):
        return 'wz_err_locator', (loc,)
    if len(loc) < 6:
        return 'wz_err_locator_short', (loc,)
    return None


LOCAL_HOST_NAMES = ('localhost', '127.0.0.1', '::1')


def same_host(a, b) -> bool:
    """ Host names equal for a clash check: case and the local names (localhost = 127.0.0.1 = ::1). """
    a, b = str(a or '').strip().lower(), str(b or '').strip().lower()
    if a in LOCAL_HOST_NAMES and b in LOCAL_HOST_NAMES:
        return True
    return a == b


def to_int(value):
    try:
        return int(str(value).strip())
    except (ValueError, TypeError):
        return None


def check_port_number(value, _state=None):
    num = to_int(value)
    if num is None or not PORT_RANGE[0] <= num <= PORT_RANGE[1]:
        return 'wz_err_port_number', PORT_RANGE
    return None


def is_valid_host(host) -> bool:
    """ IPv4/IPv6 address or a host name (letters, digits, '-', '.'), no spaces. """
    host = str(host or '').strip()
    if not host or len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if re.fullmatch(r'[0-9.]+', host):
        return False    # looks like an IPv4 address, but is none
    labels = host.rstrip('.').split('.')
    return all(re.fullmatch(r'[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?', lab) for lab in labels)


def check_host(value, _state=None):
    if not is_valid_host(value):
        return 'wz_err_host', (str(value or '').strip(),)
    return None


def check_name(value, _state=None, max_len: int = 20):
    """ Free text without line breaks, limited length (port names, op name). """
    value = str(value or '')
    if '\n' in value or '\r' in value or len(value) > max_len:
        return 'wz_err_text', (max_len,)
    return None
