"""
Field checks for wizards (DEV-Wizard S0). Tk-free, no config access.

Each check has the Field.check signature: check(value, state) -> None or (error key, args).
Error keys live in cfg/string_tab_wizard.py.
"""
from __future__ import annotations
import ipaddress
import re

from fnc.ax25_fnc import validate_ax25Call

# Maidenhead: field AA-RR, square 00-99, subsquare AA-XX, extended 00-99, then AA-XX again
_LOC_RE = re.compile(r'^[A-R]{2}(?:[0-9]{2}(?:[A-X]{2}(?:[0-9]{2}(?:[A-X]{2})?)?)?)?$')
PORT_RANGE = (1, 65535)


def clean_call(call) -> str:
    return str(call or '').upper().replace(' ', '').replace('\n', '').strip()


def is_valid_call(call) -> bool:
    """ validate_ax25Call without exceptions: 'MD1-A-B' raises ValueError there (plan W3). """
    call = clean_call(call)
    # AX.25 addresses are ASCII A-Z/0-9 only; validate_ax25Call takes 'Ä' (str.isupper)
    if not call or call.count('-') > 1 or not re.match(r'^[A-Z0-9-]+$', call):
        return False
    try:
        return bool(validate_ax25Call(call))
    except (ValueError, TypeError):
        return False


def check_call(value, _state=None):
    if not is_valid_call(value):
        return 'wz_err_call', (clean_call(value),)
    return None


def clean_locator(loc) -> str:
    """ 'jo62 qm' -> 'JO62QM' (Maidenhead is case-insensitive, stored upper case like the config) """
    return re.sub(r'[^A-Z0-9]', '', str(loc or '').upper())


def is_valid_locator(loc, min_len: int = 4) -> bool:
    loc = clean_locator(loc)
    return len(loc) >= min_len and len(loc) % 2 == 0 and bool(_LOC_RE.match(loc))


def check_locator(value, _state=None):
    """ 4, 6, 8 or 10 characters. The config takes at least 6 (popt_config.set_guiCFG_locator),
    a 4-character locator is refused with its own text instead of being dropped (plan W4). """
    loc = clean_locator(value)
    if not is_valid_locator(loc):
        return 'wz_err_locator', (loc,)
    if len(loc) < 6:
        return 'wz_err_locator_short', (loc,)
    return None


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
    if re.match(r'^[0-9.]+$', host):
        return False    # looks like an IPv4 address, but is none
    labels = host.rstrip('.').split('.')
    return all(re.match(r'^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$', lab) for lab in labels)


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
