"""
Texts of the TF interface (spec §4.2, §7.6, §8.2).

The message strings are part of the interface (hostmode programs parse them) and therefore verbatim.
Everything else here is own code.
"""
import time

# Responses (spec §8.2): code 0 success, 1 success with text, 2 failure with text
R_OK, R_MSG, R_ERR = 0, 1, 2

# Error / info texts
INVALID_COMMAND = 'INVALID COMMAND: '
INVALID_EXT_COMMAND = 'INVALID EXTENDED COMMAND: '
INVALID_VALUE = 'INVALID VALUE: '
INVALID_PARAMETER = 'INVALID PARAMETER'
INVALID_CALLSIGN = 'INVALID CALLSIGN'
INVALID_CHANNEL = 'INVALID CHANNEL NUMBER'
NO_SOURCE_CALL = 'NO SOURCE CALLSIGN'
CHANNEL_NOT_CONNECTED = 'CHANNEL NOT CONNECTED'
CHANNEL_ALREADY = 'CHANNEL ALREADY CONNECTED'
STATION_ALREADY = 'STATION ALREADY CONNECTED'
NOT_WHILE_CONNECTED = 'NOT WHILE CONNECTED'
LINE_IGNORED = 'TNC BUSY - LINE IGNORED'
MESSAGE_TOO_LONG = 'MESSAGE TOO LONG'
NO_MESSAGE = 'NO MESSAGE AVAILABLE'
FRAME_TOO_LONG = '[frame too long]'

# Link status events (spec §7.6) -> text
EV_CONNECTED = 'connected'
EV_DISCONNECTED = 'disconnected'
EV_BUSY = 'busy'
EV_FAILURE = 'failure'
EV_RESET_FM = 'reset_fm'
EV_RESET_TO = 'reset_to'
EV_FRMR_FM = 'frmr_fm'
EV_FRMR_TO = 'frmr_to'

EVENT_TEXT = {
    EV_CONNECTED:    'CONNECTED to',
    EV_DISCONNECTED: 'DISCONNECTED fm',
    EV_BUSY:         'BUSY fm',
    EV_FAILURE:      'LINK FAILURE with',
    EV_RESET_FM:     'LINK RESET fm',
    EV_RESET_TO:     'LINK RESET to',
    EV_FRMR_FM:      'FRAME REJECT fm',
    EV_FRMR_TO:      'FRAME REJECT to',
}
# events after which the channel is free again
EVENTS_LINK_DOWN = (EV_DISCONNECTED, EV_BUSY, EV_FAILURE)

CONNECT_REQUEST = 'CONNECT REQUEST fm'


def call_text(call: str) -> str:
    """ CALL / CALL-n; control characters as ^x. """
    out = []
    for char in str(call):
        code = ord(char)
        out.append('^' + chr(code + 64) if code < 0x20 else char)
    text = ''.join(out)
    if text.endswith('-0'):
        text = text[:-2]
    return text


def path_text(call: str, digis=()) -> str:
    text = call_text(call)
    if digis:
        text += ' via ' + ' '.join(call_text(d) for d in digis)
    return text


FRMR_INFO_MAX = 5       # FRMR information field: 3 bytes (modulo 8), 5 bytes (modulo 128)


def status_text(channel: int, event: str, call: str, digis=(), frmr: bytes = b'') -> str:
    text = f'({channel}) {EVENT_TEXT[event]} {path_text(call, digis)}'
    if event in (EV_FRMR_FM, EV_FRMR_TO):
        # the whole FRMR information field: 3 bytes (modulo 8) or 5 bytes (modulo 128, EAX.25; AX25>TNC-13)
        text += ' (' + ''.join(f'{b:02X}' for b in bytes(frmr)[:FRMR_INFO_MAX]) + ')'
    return text


def connect_request_text(call: str, digis=()) -> str:
    return f'{CONNECT_REQUEST} {path_text(call, digis)}'


def stamp_text(ts: float, european: bool = True) -> str:
    """ TF time stamp: 'DD.MM.YY hh:mm:ss' (European) or 'MM/DD/YY hh:mm:ss'. """
    tm = time.localtime(ts)
    if european:
        date = f'{tm.tm_mday:02d}.{tm.tm_mon:02d}.'
    else:
        date = f'{tm.tm_mon:02d}/{tm.tm_mday:02d}/'
    return f'{date}{tm.tm_year % 100:02d} {tm.tm_hour:02d}:{tm.tm_min:02d}:{tm.tm_sec:02d}'


def ctrl_text(byte: int) -> str:
    """ A command character as TF shows it in 'INVALID COMMAND: x'. """
    return '^' + chr(byte + 64) if byte < 0x20 else chr(byte)


def encode_text(text: str) -> bytes:
    return text.encode('latin-1', 'replace')


# Terminal mode framing (spec §4.2)
CRLF = b'\r\n'


def terminal_response(code: int, text: str) -> bytes:
    if code == R_OK:
        return b''
    out = b'* ' + encode_text(text)
    if code == R_ERR:
        return out + b' *\x07' + CRLF
    return out + b' *' + CRLF


def terminal_status(text: str) -> bytes:
    return CRLF + b'* ' + encode_text(text) + b' *\x07' + CRLF
