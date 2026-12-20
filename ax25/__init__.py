""" AX.25 package: the frame checksums used by the ports (no external CRC library).

    crc_x25(data)   CRC-16/X-25: poly 0x1021 reflected (0x8408), init 0xFFFF, xorout 0xFFFF
                    (AX.25 FCS, AXIP, KISS FlexNet CRC); check '123456789' -> 0x906E
    crc16_arc(data) CRC-16/ARC: poly 0x8005 reflected (0xA001), init 0, xorout 0
                    (SMACK); check '123456789' -> 0xBB3D
    Same results as crcmod.predefined 'x-25' / 'crc-16' (tests/test_ax25_crc.py).
"""


def _reflected_table(poly: int) -> tuple:
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
        table.append(crc)
    return tuple(table)


_TAB_X25 = _reflected_table(0x8408)
_TAB_ARC = _reflected_table(0xA001)


def crc_x25(data, crc: int = 0xFFFF) -> int:
    tab = _TAB_X25
    for byte in data:
        crc = (crc >> 8) ^ tab[(crc ^ byte) & 0xFF]
    return crc ^ 0xFFFF


def crc16_arc(data, crc: int = 0) -> int:
    tab = _TAB_ARC
    for byte in data:
        crc = (crc >> 8) ^ tab[(crc ^ byte) & 0xFF]
    return crc
