"""
Link probe lines (PRIO 112, doc/protokolle/linkprobe_lmin.md section 2): build and check them.

Pure functions, no state, no Tk, no I/O. Every check is a full match on one whole line (CR, LF or CRLF at the
end are stripped first); anything else is "not a link probe line" and stays what it was (user input, C-text).
"""
from __future__ import annotations

import re
import secrets

from fnc.ax25_fnc import validate_ax25Call

VERSION = '1'
LINE_MAX = 160                  # bytes of an ACK line including CR (2.2)
TEXT_MAX = 1024                 # measurer: C-text collected while listening (5.2)
MESS_RANGE = (60, 3600)         # mess= of a request (2.3)
FIELD_MAX = dict(up=99999, lq=65535, rx=999999999, rej=999999999)
LINK_REQ_SW_IDS = ('PoPT', 'PoPTNode')     # idents that send the flag 'L' (2.4), the same the reader takes

_PROBE = re.compile(r'//POPT-LP 1 ([0-9a-f]{8})')
FIELDS_MAX = 12
_KEY = re.compile(r'[a-z]{1,8}')
_VALUE = re.compile(r'[!-~]{1,24}')
_ACK = re.compile(r'//POPT-LP-ACK 1 ([0-9a-f]{8})((?: [a-z]{1,8}=[!-~]{1,24}){0,%d})' % FIELDS_MAX)
_REQ = re.compile(r'//POPT-LP-REQ 1 call=([A-Z0-9]{1,6}) test=([A-Z0-9]{1,6}(?:-[0-9]{1,2})?) typ=L- '
                  r'mess=([0-9]{2,4})')
_SW = re.compile(r'PoPT/[0-9.]{1,12}')
_PORTS = re.compile(r'([0-9]{1,2})/([0-9]{1,2})')
_IDENT = re.compile(r'\{(' + '|'.join(LINK_REQ_SW_IDS) + r')-[0-9.]{1,20}-([0-9A-Z?]{1,8})\}')


def _line(data) -> str:
    """ one line as text: bytes are read as ASCII (anything else -> ''), CR/LF at the end stripped """
    if isinstance(data, (bytes, bytearray)):
        try:
            data = bytes(data).decode('ascii')
        except UnicodeDecodeError:
            return ''
    return str(data or '').rstrip('\r\n')


def call_ok(call: str) -> bool:
    """ CALL or CALL-n (n 1..15, no leading 0), the base call as the login and the UserDB check it """
    base, dash, ssid = call.partition('-')
    if dash and not (ssid.isdigit() and 1 <= int(ssid) <= 15 and str(int(ssid)) == ssid):
        return False
    return bool(validate_ax25Call(base))


def new_nonce() -> str:
    return secrets.token_hex(4)


def probe_line(nonce: str) -> bytes:
    return f'//POPT-LP {VERSION} {nonce}\r'.encode('ascii')


def parse_probe(data) -> str:
    """ nonce of a probe line, '' if it is none """
    match = _PROBE.fullmatch(_line(data))
    return match.group(1) if match else ''


def _put(key: str, value):
    """ the text of a status field as parse_ack reads it, None if parse_ack would drop it (one source, TW-P112-1) """
    if key == 'ports' and isinstance(value, (tuple, list)) and len(value) == 2:
        value = f'{value[0]}/{value[1]}'
    text = str(value)
    if not _KEY.fullmatch(str(key)) or not _VALUE.fullmatch(text) or _field(key, text) is None:
        return None
    return text


def ack_line(nonce: str, status: dict | None = None) -> bytes:
    """ ACK with the nonce and the status fields that fit into LINE_MAX (in the order given); a field parse_ack
        would not take is left out, so the line always parses """
    line, n = f'//POPT-LP-ACK {VERSION} {nonce}', 0
    for key, value in dict(status or {}).items():
        text = _put(key, value)
        if text is None:
            continue
        part = f' {key}={text}'
        if n >= FIELDS_MAX or len(line) + len(part) + 1 > LINE_MAX:
            break
        line += part
        n += 1
    return (line + '\r').encode('ascii', 'replace')


def _field(key: str, value: str):
    if key == 'sw':
        return value if _SW.fullmatch(value) else None
    if key == 'ports':
        match = _PORTS.fullmatch(value)
        return (int(match.group(1)), int(match.group(2))) if match else None
    if key in FIELD_MAX:
        if not value.isdigit() or len(value) > 9:
            return None
        number = int(value)
        return number if number <= FIELD_MAX[key] else None
    return None                 # unknown field (a later version): ignored


def parse_ack(data, nonce: str):
    """ dict of the known status fields of an ACK with this nonce; None if the line is no such ACK """
    if isinstance(data, (bytes, bytearray)) and len(data) > LINE_MAX + 1:
        return None
    text = _line(data)
    if len(text) + 1 > LINE_MAX:
        return None
    match = _ACK.fullmatch(text)
    if not match or not nonce or match.group(1) != nonce:
        return None
    fields, seen = {}, set()
    for part in match.group(2).split():
        key, _, value = part.partition('=')
        if key in seen:
            continue                    # the first of a key decides, also a bad one
        seen.add(key)
        value = _field(key, value)
        if value is not None:
            fields[key] = value
    return fields


def req_line(call: str, test: str, mess: int) -> bytes:
    return f'//POPT-LP-REQ {VERSION} call={call} test={test} typ=L- mess={int(mess)}\r'.encode('ascii')


def parse_req(data):
    """ (call, test, mess) of a request line, None if the line is none (2.3, full match, calls checked) """
    match = _REQ.fullmatch(_line(data))
    if not match:
        return None
    call, test, mess = match.group(1), match.group(2), int(match.group(3))
    if not (MESS_RANGE[0] <= mess <= MESS_RANGE[1]) or not call_ok(call) or not call_ok(test):
        return None
    return call, test, mess


def ident_knows_req(text) -> bool:
    """ True: one whole line of the text is a PoPT ident with the flag 'L' (2.4). Never trust, only "send?" """
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode('ascii', 'replace')
    for line in str(text or '').replace('\r\n', '\r').replace('\n', '\r').split('\r'):
        match = _IDENT.fullmatch(line.strip())
        if match and 'L' in match.group(2):
            return True
    return False
