"""
AXIP replay helper (KOORDINATION R39 (3)): raw AXIP payloads (AX.25 frame + CRC) through the real receive checks of
PoPT, without a port, a socket or the GUI (Tk-free).

    decode_and_classify(datagram) -> Verdict(accepted, reason, detail, frame)

The steps are the ones of the port: AXIP.axip_unwrap() (size, CRC; the same function _rx_datagram uses), then
AX25Frame.decode_ax25frame() (what AX25Port._process_rx_buf does, modulo 8 as there). reason:
    ''            accepted (frame: the decoded AX25Frame, summary(): a short dict for asserts)
    'oversize'    >= AXIP_RX_SIZE octets (probably truncated)        port: dropped, security report 'oversize'
    'short'       no room for a CRC                                  port: dropped, security report 'crc_error'
    'crc_error'   CRC-16/X.25 wrong                                  port: dropped, security report 'crc_error'
    'decode_error' AX.25 not decodable (detail: the decoder's text)  port: dropped, WARNING, report 'decode_error'
What comes after decoding (security bans by IP, digi, connections) is not judged here.

Live captures: never commit real calls, IPs or texts. anonymize() maps the address field calls (and scrubs the
information field, except FRMR/XID fields which carry no text), keeping the CRC as valid or as broken as it was.
Case files (load_cases): one datagram per line, `<hex> <expected reason or 'ok'>  # comment`, '#' lines ignored.
"""
import cli  # noqa: F401  (import order: avoids circular imports)

from ax25 import crc_x25
from ax25.ax25Error import AX25DecodingERROR
from ax25.ax25_l2.ax25dec_enc import AX25Frame, describe_frmr
from ax25.ax25_ports.ax25Port_AXIP import axip_unwrap

OK = ''
REASONS = ('oversize', 'short', 'crc_error', 'decode_error')


class Verdict:
    def __init__(self, reason='', detail='', frame=None):
        self.reason = reason
        self.detail = detail
        self.frame = frame

    @property
    def accepted(self) -> bool:
        return self.reason == OK

    def summary(self) -> dict:
        """ the decoded frame in a few plain values ({} if not accepted) """
        f = self.frame
        if f is None:
            return {}
        out = dict(
            from_call=f.from_call.call_str,
            to_call=f.to_call.call_str,
            via=[v.call_str for v in f.via_calls],
            ctl=f.ctl_byte.flag,
            pf=bool(f.ctl_byte.pf),
            cmd=bool(f.ctl_byte.cmd),
            info_len=len(f.payload or b'') if isinstance(f.payload, (bytes, bytearray)) else 0,
        )
        if getattr(f.ctl_byte, 'pid', False):
            out['pid'] = f.pid_byte.hex if hasattr(f.pid_byte, 'hex') else None
        if f.ctl_byte.flag == 'FRMR' and f.frmr_info:
            out['frmr'] = describe_frmr(f.frmr_info)
        return out

    def __repr__(self):
        return f'Verdict({"accepted" if self.accepted else self.reason}{", " + self.detail if self.detail else ""})'


def decode_and_classify(datagram: bytes) -> Verdict:
    """ never raises: an unexpected decoder exception is a 'decode_error' with its repr (and a finding) """
    pack, reason = axip_unwrap(datagram)
    if pack is None:
        return Verdict(reason)
    frame = AX25Frame()
    try:
        frame.decode_ax25frame(pack)
    except AX25DecodingERROR as ex:
        return Verdict('decode_error', str(ex))
    except Exception as ex:         # the port would count it as a loop error: report it as such
        return Verdict('decode_error', f'unexpected {ex!r}')
    return Verdict(OK, frame=frame)


# ------------------------------------------------------------------ building and anonymizing
def with_crc(frame_bytes: bytes) -> bytes:
    """ AX.25 frame -> AXIP datagram (CRC-16/X.25, low byte first) """
    crc = crc_x25(bytes(frame_bytes))
    return bytes(frame_bytes) + bytes((crc & 0xFF, crc >> 8))


def _address_len(frame: bytes) -> int:
    """ octets of the address field (7 per call, the last one has bit 0 set); 0 if malformed """
    for end in range(7, min(len(frame), 7 * 10) + 1, 7):
        if frame[end - 1] & 0x01:
            return end
    return 0


def _encode_call(call: str, ssid_octet: int) -> bytes:
    base, _, ssid = call.upper().partition('-')
    ssid = int(ssid or 0)
    if len(base) > 6 or not base.isalnum() or not 0 <= ssid <= 15:
        raise ValueError(f'not an AX.25 call: {call!r}')
    return bytes((ord(c) << 1) for c in base.ljust(6)) + bytes(((ssid_octet & 0xE1) | (ssid << 1),))


def _decode_call(block: bytes) -> str:
    base = ''.join(chr(b >> 1) for b in block[:6]).strip()
    ssid = (block[6] >> 1) & 0x0F
    return f'{base}-{ssid}' if ssid else base


def anonymize(datagram: bytes, call_map: dict, scrub_info=True) -> bytes:
    """ Replace the calls of the address field by call_map ({'REAL-1': 'MD1AAA-1'}; a call not in the map is
    refused: nothing real slips through) and, with scrub_info, every octet of the information field by 'x' (same
    length; FRMR and XID fields stay, they carry no text). The CRC stays valid if it was, broken if it was not
    (the same error pattern). Datagrams whose address field cannot be found are refused (ValueError). """
    datagram = bytes(datagram)
    if len(datagram) < 3:
        return datagram
    frame, old_crc = bytearray(datagram[:-2]), datagram[-2:]
    crc_ok = with_crc(bytes(frame))[-2:] == old_crc
    end = _address_len(frame)
    if not end:
        raise ValueError('no address field found: anonymize by hand')
    for pos in range(0, end, 7):
        call = _decode_call(frame[pos:pos + 7])
        new = call_map.get(call, call_map.get(call.split('-')[0]) if '-' not in call else None)
        if new is None:
            raise ValueError(f'call {call!r} not in call_map')
        frame[pos:pos + 7] = _encode_call(new, frame[pos + 6])
    if scrub_info and len(frame) > end:
        ctl = frame[end]
        is_frmr_xid = ctl & 0x03 == 0x03 and (ctl & 0xEF) in (0x87, 0xAF)
        if not is_frmr_xid:
            # I frame (mod 8): ctl + PID; UI: ctl + PID; other U/S frames carry no info
            head = end + 1 + (1 if (ctl & 0x01 == 0 or (ctl & 0xEF) == 0x03) else 0)
            for i in range(head, len(frame)):
                frame[i] = ord('x')
    out = with_crc(bytes(frame))
    if not crc_ok:
        out = out[:-2] + bytes((out[-2] ^ 0x5A, out[-1]))       # keep it broken
    return out


def load_cases(path) -> list:
    """ [(datagram bytes, expected reason ('' = accepted), comment)] from a case file """
    cases = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            text, _, comment = line.partition('#')
            parts = text.split()
            if not parts:
                continue
            expect = parts[1] if len(parts) > 1 else 'ok'
            cases.append((bytes.fromhex(parts[0]), '' if expect == 'ok' else expect, comment.strip()))
    return cases
