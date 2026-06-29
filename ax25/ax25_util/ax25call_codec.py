from __future__ import annotations


SSID_SPARE = 0b01100000


def encode_ax25call(callsign: str) -> bytes:
    """Encode a callsign[-SSID] string into 7 AX.25 address bytes.

    Matches Linux kernel AX.25 encoding (net/ax25/ax25_subr.c):
    - Each byte = (ASCII char << 1) & 0xFE, left-padded with spaces (0x40)
    - SSID byte = (ssid << 1) | AX25_SSID_SPARE (0x60)
    - Callsign truncated to 6 characters, empty -> fully spaced
    """
    if '-' in callsign:
        parts = callsign.split('-', 1)
        call_part = parts[0].upper().ljust(6)[:6]
        ssid = int(parts[1]) if parts[1].isdigit() else 0
    else:
        call_part = callsign.upper().ljust(6)[:6]
        ssid = 0
    b = bytearray()
    for c in call_part:
        b.append((ord(c) << 1) & 0xFE)
    b.append((ssid << 1) | SSID_SPARE)
    return bytes(b)


def decode_ax25call(inp: bytes) -> tuple:
    """Decode 7 AX.25 address bytes into (callsign[-SSID], raw_ssid_byte).

    Returns ('INVALID', 0) if input is not exactly 7 bytes or the
    decoded callsign is empty or exceeds 6 characters.
    """
    if len(inp) != 7:
        return 'INVALID', 0
    call = ''
    for c in inp[:-1]:
        char = chr(int(c) >> 1)
        call += char if (char.isalnum() or char in ' -') else '?'
    call = call.strip().upper()
    if len(call) < 1 or len(call) > 6:
        return 'INVALID', 0
    ssid = (inp[-1] >> 1) & 0x0F
    callsign = f"{call}-{ssid}" if ssid else call
    return callsign, inp[-1]
