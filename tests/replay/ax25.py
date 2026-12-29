"""
PRIO 178 (KOORDINATION>CORE-213): an AX.25 frame of the replay corpus (corpus.py, one line's frame['ax25']) back to
bytes with PoPT's own encoder (AX25Frame.encode_ax25frame), for the real receive path of a port.

    frame_bytes(ax25, netrom=None) -> bytes        the frame without CRC (AXUDP / AXIP: axip_replay.with_crc)
    datagram(line, netrom=None) -> bytes | None    an AXUDP datagram of a corpus line (with CRC); a 'bad' line gives
                                                   made-up bytes of its length (the port must drop them); None: no
                                                   frame in the line
    filler(info) -> bytes                          a payload of the recorded form: len octets, CR at the line ends

The corpus keeps only the form of a payload (len, lines, character classes), never its content: the payload here
is made up. NET/ROM (PID 0xCF): netrom(ax25) -> bytes builds the NET/ROM payload from the 'netrom' fields
(DEV-PRP's tests/replay/netrom.payload_of); without it the frame carries the filler as text (PID 0xF0) - layer 2
runs the same, layer 3 sees no made-up NET/ROM header. XID: PoPT's own field (ax25_xid.encode_xid_info).
Modulo 128 ('mod': 128): two control octets. Calls as in the corpus (MD5AAA.., pseudonyms).
"""
import cli  # noqa: F401  import order of PoPT

from ax25.ax25_l2.ax25_xid import encode_xid_info
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from axip_replay import with_crc
from replay.corpus import call_str

PID_TEXT, PID_NETROM = 0xF0, 0xCF
INFO_TYPES = ('I', 'UI', 'XID', 'FRMR')
ALL_TYPES = ('I', 'RR', 'RNR', 'REJ', 'SREJ', 'SABM', 'SABME', 'DISC', 'DM', 'UA', 'UI', 'XID', 'FRMR')


def filler(info) -> bytes:
    """ len octets of printable text, a CR at the end of each recorded line (info['lines']: line lengths) """
    info = info if isinstance(info, dict) else {}
    size = max(0, min(int(info.get('len') or 0), 4096))
    out = bytearray()
    for n in info.get('lines') or [size]:
        n = max(0, int(n or 0))
        out += b'x' * max(0, n - 1) + b'\r' if n else b''
    out = out[:size]
    return bytes(out + b'x' * (size - len(out)))


def _via(digi) -> list:
    out = []
    for item in digi or []:
        if isinstance(item, (list, tuple)) and item:
            out.append(call_str(item[:2]) + ('*' if len(item) > 2 and item[2] else ''))
    return out


def frame_bytes(ax25: dict, netrom=None) -> bytes:
    typ = ax25.get('type')
    if typ not in ALL_TYPES:
        raise ValueError(f'replay: frame type {typ!r}')
    frame = AX25Frame(dict(from_call_str=call_str(ax25.get('src')), to_call_str=call_str(ax25.get('dst')),
                           via_calls=_via(ax25.get('digi'))))
    if ax25.get('mod') == 128:
        frame.modulo = 128
    ctl = frame.ctl_byte
    ctl.pf = bool(ax25.get('pf'))
    ctl.nr = int(ax25.get('nr', 0) or 0)
    ctl.ns = int(ax25.get('ns', 0) or 0)
    getattr(ctl, f'{typ}cByte')()
    ctl.cmd = ax25.get('cr') == 'cmd'
    if typ == 'UI':                 # UIcByte sets P (PoPT's own UI); the recorded frame keeps its bit
        ctl.pf = bool(ax25.get('pf'))
        ctl.hex = hex(0x13 if ctl.pf else 0x03)
    if typ in ('I', 'UI'):
        pid = int(ax25.get('pid') or PID_TEXT)
        payload = None
        if pid == PID_NETROM and netrom is not None and ax25.get('netrom'):
            payload = netrom(ax25)
        if payload is None:
            pid, payload = (PID_TEXT if pid == PID_NETROM else pid), filler(ax25.get('info'))
        frame.pid_byte.decode(pid)
        frame.payload = bytearray(payload)
    elif typ == 'XID':
        frame.payload = bytearray(encode_xid_info(modulo=128 if ax25.get('mod') == 128 else 8))
    elif typ == 'FRMR':
        frame.payload = bytearray(b'\x00\x00\x01')
    frame.encode_ax25frame(digi=bool(ax25.get('digi')))
    return bytes(frame.data_bytes)


def datagram(line: dict, netrom=None):
    frame = (line or {}).get('frame') or {}
    if 'bad' in frame:
        size = int(((frame.get('shape') or {}).get('len')) or 0)
        return bytes((7 * i + 1) & 0xFF for i in range(max(0, min(size, 512))))
    ax25 = frame.get('ax25')
    if not ax25:
        return None
    return with_crc(frame_bytes(ax25, netrom))
