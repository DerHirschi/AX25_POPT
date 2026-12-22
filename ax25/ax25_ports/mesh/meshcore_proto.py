"""
MeshCore companion protocol (serial / TCP), the part PoPT needs. Pure functions, no I/O, no threads.

Source: MeshCore companion firmware v1.19.0 (examples/companion_radio/MyMesh.cpp, docs/companion_protocol.md),
read 2026-12-20, see planung/MESHTASTIC/ANALYSE_MESHCORE.md (appendix A: byte layouts). Where the document
and the firmware code differ, the code wins (e.g. 0x03 answers 0x00 OK, not 0x06).

Transport frame:   host -> device  '<' len(uint16 LE) body      device -> host  '>' len(uint16 LE) body
                   body <= 176 bytes, body[0] = command / response / push code.
Codes >= 0x80 are pushes and may arrive at any time, also between a command and its answer.
Codes <  0x80 answer the one running command (strictly one command at a time).

Used by PoPT:
  0x16 DEVICE_QUERY (app_target_ver 3 -> V3 receive formats)  -> 0x0D DEVICE_INFO
  0x01 APP_START                                               -> 0x05 SELF_INFO (node name)
  0x0A SYNC_NEXT_MESSAGE -> 0x08/0x11 channel text, 0x07/0x10 direct text, 0x1B channel data, 0x0A no more
  0x03 SEND_CHANNEL_TXT_MSG  -> 0x00 OK / 0x01 ERR
  0x3E SEND_CHANNEL_DATA     -> 0x00 OK / 0x01 ERR
  push 0x83 MSG_WAITING: fetch with 0x0A until 0x0A comes back
Nothing here reads positions, keys or contact lists; the public key in SELF_INFO is skipped.
"""
import struct

FRAME_TO_DEVICE = 0x3C          # '<'
FRAME_FROM_DEVICE = 0x3E        # '>'
MAX_FRAME = 176

# commands (host -> device)
CMD_APP_START = 0x01
CMD_SEND_CHANNEL_TXT_MSG = 0x03
CMD_SYNC_NEXT_MESSAGE = 0x0A
CMD_DEVICE_QUERY = 0x16
CMD_SEND_CHANNEL_DATA = 0x3E

# responses (device -> host, < 0x80)
RESP_OK = 0x00
RESP_ERR = 0x01
RESP_SELF_INFO = 0x05
RESP_MSG_SENT = 0x06            # direct messages; tolerated as success for channel text
RESP_CONTACT_MSG = 0x07
RESP_CHANNEL_MSG = 0x08
RESP_NO_MORE_MESSAGES = 0x0A
RESP_DEVICE_INFO = 0x0D
RESP_DISABLED = 0x0F
RESP_CONTACT_MSG_V3 = 0x10
RESP_CHANNEL_MSG_V3 = 0x11
RESP_CHANNEL_DATA = 0x1B

# pushes (device -> host, >= 0x80)
PUSH_MIN = 0x80
PUSH_MSG_WAITING = 0x83

ERR_NAMES = {1: 'unsupported', 2: 'not_found', 3: 'table_full', 4: 'bad_state', 5: 'file_io', 6: 'illegal_arg'}

APP_TARGET_VER = 3
APP_NAME = 'PoPT'
MAX_CHANNEL_DATA = 165          # payload of 0x3E (MAX_GROUP_DATA_LENGTH)
MAX_CHANNEL_TEXT = 160          # whole channel text incl. "<name>: " prefix, cut silently by the firmware
MAX_NAME = 32
DATA_TYPE_MIN = 0xFF00          # data types free for testing / private use
DATA_TYPE_MAX = 0xFFFE
DATA_TYPE_POPT = 0xFF50         # PoPT AX.25 envelope (see codec.py)
PATH_FLOOD = 0xFF

MESSAGE_CODES = frozenset((RESP_CONTACT_MSG, RESP_CHANNEL_MSG, RESP_CONTACT_MSG_V3, RESP_CHANNEL_MSG_V3,
                           RESP_CHANNEL_DATA))


class MeshCoreProtoError(ValueError):
    pass


def is_push(body: bytes) -> bool:
    return bool(body) and body[0] >= PUSH_MIN


# ------------------------------------------------------------------ framing
def encode_frame(body: bytes) -> bytes:
    """ One command for the device. The firmware cuts longer bodies: refuse them here. """
    body = bytes(body)
    if not body or len(body) > MAX_FRAME:
        raise MeshCoreProtoError(f'frame body must be 1..{MAX_FRAME} bytes, got {len(body)}')
    return bytes((FRAME_TO_DEVICE,)) + struct.pack('<H', len(body)) + body


class FrameReader:
    """ Byte stream from the device -> frame bodies. Skips garbage and resyncs on the next '>'. """

    def __init__(self, max_buffer: int = 4 * (MAX_FRAME + 3)):
        self._buf = bytearray()
        self._max = max_buffer
        self.garbage = 0            # skipped bytes (boot messages, noise, frames over MAX_FRAME)

    def feed(self, data: bytes) -> list:
        self._buf.extend(data)
        frames = []
        while True:
            start = self._buf.find(FRAME_FROM_DEVICE)
            if start < 0:
                self.garbage += len(self._buf)
                self._buf.clear()
                break
            if start:
                self.garbage += start
                del self._buf[:start]
            if len(self._buf) < 3:
                break
            length = self._buf[1] | (self._buf[2] << 8)
            if length == 0 or length > MAX_FRAME:
                self.garbage += 1           # not a frame start: drop the '>' and search again
                del self._buf[:1]
                continue
            if len(self._buf) < 3 + length:
                break
            frames.append(bytes(self._buf[3:3 + length]))
            del self._buf[:3 + length]
        if len(self._buf) > self._max:      # cannot happen with the checks above; bound it anyway
            self.garbage += len(self._buf)
            self._buf.clear()
        return frames


# ------------------------------------------------------------------ commands
def cmd_device_query(app_target_ver: int = APP_TARGET_VER) -> bytes:
    return bytes((CMD_DEVICE_QUERY, app_target_ver & 0xFF))


def cmd_app_start(app_name: str = APP_NAME) -> bytes:
    # 7 reserved bytes are required (the firmware checks len >= 8)
    return bytes((CMD_APP_START,)) + bytes(7) + app_name.encode('utf-8')[:32]


def cmd_sync_next() -> bytes:
    return bytes((CMD_SYNC_NEXT_MESSAGE,))


def cmd_send_channel_text(channel: int, text: str, timestamp: int) -> bytes:
    data = text.encode('utf-8')
    body = bytes((CMD_SEND_CHANNEL_TXT_MSG, 0, channel & 0xFF)) + struct.pack('<I', int(timestamp) & 0xFFFFFFFF)
    if len(body) + len(data) > MAX_FRAME:
        raise MeshCoreProtoError(f'channel text too long ({len(data)} bytes)')
    return body + data


def cmd_send_channel_data(channel: int, payload: bytes, data_type: int = DATA_TYPE_POPT) -> bytes:
    payload = bytes(payload)
    if not 1 <= data_type <= 0xFFFF:
        raise MeshCoreProtoError('data_type must be 1..0xFFFF')
    if len(payload) > MAX_CHANNEL_DATA:
        raise MeshCoreProtoError(f'channel data too long ({len(payload)} > {MAX_CHANNEL_DATA} bytes)')
    return bytes((CMD_SEND_CHANNEL_DATA, channel & 0xFF, PATH_FLOOD)) + struct.pack('<H', data_type) + payload


# ------------------------------------------------------------------ responses
def result_of(body: bytes) -> tuple:
    """ Answer of a send command -> (ok, error name). """
    if not body:
        return False, 'empty'
    code = body[0]
    if code in (RESP_OK, RESP_MSG_SENT):
        return True, ''
    if code == RESP_ERR:
        return False, ERR_NAMES.get(body[1], f'err_{body[1]}') if len(body) > 1 else 'error'
    if code == RESP_DISABLED:
        return False, 'disabled'
    return False, f'unexpected_0x{code:02x}'


def parse_device_info(body: bytes) -> dict:
    if len(body) < 4 or body[0] != RESP_DEVICE_INFO:
        raise MeshCoreProtoError('no DEVICE_INFO')
    result = dict(fw_ver=body[1], max_channels=body[3], version='')
    if len(body) >= 80:
        result['version'] = body[60:80].split(b'\0', 1)[0].decode('ascii', 'replace')
    return result


def parse_self_info(body: bytes) -> dict:
    """ Only the node name is kept (offset 58, no terminator). Key and position are skipped on purpose. """
    if len(body) < 58 or body[0] != RESP_SELF_INFO:
        raise MeshCoreProtoError('no SELF_INFO')
    return dict(name=body[58:58 + MAX_NAME].split(b'\0', 1)[0].decode('utf-8', 'replace'))


def _snr(byte: int) -> float:
    return (byte - 256 if byte > 127 else byte) / 4.0


def trim_utf8_tail(data: bytes) -> bytes:
    """ Cuts an incomplete UTF-8 sequence at the end (text cut by the firmware); other bytes stay. """
    for back in range(1, min(4, len(data)) + 1):
        byte = data[-back]
        if byte & 0xC0 == 0x80:
            continue                                    # continuation byte: look further back
        need = 2 if byte & 0xE0 == 0xC0 else 3 if byte & 0xF0 == 0xE0 else 4 if byte & 0xF8 == 0xF0 else 1
        return data[:-back] if need > back else data
    return data


def split_sender(text: str) -> tuple:
    """ 'Name: message' -> ('Name', 'message'); the name is NOT verified by the mesh (free text). """
    name, sep, rest = text.partition(': ')
    if not sep or not name or len(name) > MAX_NAME:
        return '', text
    return name, rest


def parse_message(body: bytes):
    """
    Message fetched with SYNC_NEXT_MESSAGE -> dict, or None for codes PoPT does not use.
        kind 'channel_text': channel, sender, text, snr, path_len, timestamp
        kind 'direct_text':  (counted only, PoPT does not read direct messages of MeshCore)
        kind 'channel_data': channel, data_type, payload, snr, path_len
    """
    if not body:
        return None
    code = body[0]
    if code == RESP_CHANNEL_MSG_V3 and len(body) >= 11:
        snr, channel, path_len, timestamp, text = _snr(body[1]), body[4], body[5], body[7:11], body[11:]
    elif code == RESP_CHANNEL_MSG and len(body) >= 8:
        snr, channel, path_len, timestamp, text = None, body[1], body[2], body[4:8], body[8:]
    elif code in (RESP_CONTACT_MSG, RESP_CONTACT_MSG_V3):
        return dict(kind='direct_text')
    elif code == RESP_CHANNEL_DATA and len(body) >= 9:
        length = body[8]
        payload = body[9:9 + length]
        if len(payload) != length:
            raise MeshCoreProtoError('channel data cut short')
        return dict(kind='channel_data', channel=body[4], path_len=body[5], snr=_snr(body[1]),
                    data_type=struct.unpack('<H', body[6:8])[0], payload=bytes(payload))
    elif code in MESSAGE_CODES:
        raise MeshCoreProtoError(f'message 0x{code:02x} too short')
    else:
        return None
    # the firmware may cut the text inside a UTF-8 sequence: drop that cut character (no '\ufffd' at the end)
    sender, message = split_sender(trim_utf8_tail(bytes(text)).decode('utf-8', 'replace'))
    return dict(kind='channel_text', channel=channel, path_len=path_len, snr=snr,
                timestamp=struct.unpack('<I', bytes(timestamp))[0], sender=sender, text=message)


def hops_of(path_len: int) -> int:
    """ Flood path_len: bits 0-5 hop count; 0xFF = direct route (unknown hops) -> -1. """
    return -1 if path_len == PATH_FLOOD else path_len & 0x3F


def text_budget(node_name: str) -> int:
    """ Bytes of text that fit one channel message after the firmware's "<name>: " prefix. """
    return max(16, MAX_CHANNEL_TEXT - len(node_name.encode('utf-8')) - 2)
