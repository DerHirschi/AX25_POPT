"""
WA8DED hostmode framing (spec §8.1, §8.2, §8.6).

Computer -> TNC:  channel, kind (1 = command, else data), length-1, data (1..256 bytes)
TNC -> computer:  channel, code, [text 0x00 | length-1 data]

The parser has no resync logic of its own: like TF it simply completes every block, so the WA8DED
resync (single ^A bytes until an answer comes) works by itself. [PoPT] An optional timeout drops a
block that stays incomplete for too long (resync_timeout, default off).
"""
import time

from .host_const import (  # noqa: F401 (R62: the codes in their own module)
    C_OK, C_MSG, C_ERR, C_STATUS, C_MON_HEAD, C_MON_HEAD_INFO, C_MON_INFO, C_CONN_INFO,
)
from .tf_text import encode_text

KIND_DATA, KIND_CMD = 0, 1

XHOST_CHANNEL = 0xFF


class HostBlock:
    __slots__ = ('channel', 'is_cmd', 'data')

    def __init__(self, channel: int, is_cmd: bool, data: bytes):
        self.channel = channel
        self.is_cmd = is_cmd
        self.data = data

    def __repr__(self):
        return f'HostBlock(ch={self.channel}, cmd={self.is_cmd}, data={self.data!r})'


class HostParser:
    def __init__(self, timeout: float = 0.0, clock=time.monotonic):
        self.timeout = float(timeout or 0)
        self.clock = clock
        self._buf = bytearray()
        self._need = 3
        self._last = 0.0

    def reset(self):
        self._buf = bytearray()
        self._need = 3

    @property
    def in_block(self) -> bool:
        return bool(self._buf)

    def feed(self, data: bytes) -> list:
        """ Returns the complete blocks found in data (in order). """
        blocks = []
        now = self.clock()
        if self.timeout and self._buf and now - self._last > self.timeout:
            self.reset()
        if data:
            self._last = now
        for byte in bytes(data):
            self._buf.append(byte)
            if len(self._buf) == 3:
                self._need = 3 + self._buf[2] + 1
            if len(self._buf) >= self._need and len(self._buf) > 3:
                buf = bytes(self._buf)
                blocks.append(HostBlock(buf[0], buf[1] == KIND_CMD, buf[3:]))
                self.reset()
        return blocks


def _text(text) -> bytes:
    raw = text if isinstance(text, (bytes, bytearray)) else encode_text(text)
    return bytes(raw).replace(b'\x00', b'.')    # [PoPT] a 0x00 inside a text would end it early


def resp_short(channel: int, code: int = C_OK) -> bytes:
    return bytes((channel & 0xFF, code))


def resp_text(channel: int, code: int, text) -> bytes:
    return bytes((channel & 0xFF, code)) + _text(text) + b'\x00'


def resp_data(channel: int, code: int, data: bytes) -> bytes:
    data = bytes(data)
    if not data:
        raise ValueError('hostmode data block needs at least one byte')
    if len(data) > 256:
        raise ValueError('hostmode data block longer than 256 bytes')
    return bytes((channel & 0xFF, code, len(data) - 1)) + data


def resp_xhost(channels: list) -> bytes:
    return bytes((XHOST_CHANNEL, C_MSG)) + bytes(c & 0xFF for c in channels) + b'\x00'


def build_block(channel: int, is_cmd: bool, data: bytes) -> bytes:
    """ Computer -> TNC block (for tests and the test client). """
    data = bytes(data)
    return bytes((channel & 0xFF, KIND_CMD if is_cmd else KIND_DATA, len(data) - 1)) + data


class HostReader:
    """ Decodes TNC -> computer answers (test client side; each answer has a known end by its code). """

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data: bytes) -> list:
        self._buf += data
        out = []
        while len(self._buf) >= 2:
            channel, code = self._buf[0], self._buf[1]
            if code == C_OK:
                out.append((channel, code, b''))
                del self._buf[:2]
            elif code in (C_MSG, C_ERR, C_STATUS, C_MON_HEAD, C_MON_HEAD_INFO):
                end = self._buf.find(b'\x00', 2)
                if end < 0:
                    break
                out.append((channel, code, bytes(self._buf[2:end])))
                del self._buf[:end + 1]
            elif code in (C_MON_INFO, C_CONN_INFO):
                if len(self._buf) < 3 or len(self._buf) < 3 + self._buf[2] + 1:
                    break
                size = self._buf[2] + 1
                out.append((channel, code, bytes(self._buf[3:3 + size])))
                del self._buf[:3 + size]
            else:
                raise ValueError(f'unknown hostmode code {code}')
        return out
