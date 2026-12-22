
#####################################################
# YAPP CRC
CRC16_POLY = 0x1021                 # x^16 + x^12 + x^5 + 1 (CCITT), MSB first


def init_crctab(poly: int = CRC16_POLY) -> list:
    """ Table for get_crc: entry n = n * x^16 mod poly, built from the polynomial (no table from other sources). """
    table = []
    for n in range(256):
        reg = n << 8
        for _ in range(8):
            reg = ((reg << 1) ^ poly) if reg & 0x8000 else (reg << 1)
        table.append(reg & 0xFFFF)
    return table


CRC_TAB = init_crctab()


def get_crc(data: b'', crc: int = 0):
    """ AutoBIN/YAPP CRC (table from CRC16_POLY). crc: value of the data before, for block-wise use:
        get_crc(b + c) == get_crc(c, get_crc(b)) """
    for byte in data:
        crc = CRC_TAB[(crc >> 8) & 0xFF] ^ ((crc << 8) & 0xFFFF) ^ byte
    return crc

###################################################################
# SMACK CRC (CRC16-CCITT)
def _init_ccitt_tab():
    """ CRC-16/CCITT-FALSE (poly 0x1021, MSB first) for every byte value: 8x faster than bit by bit
        (PRP frames before the login, SECURITY>PRP-38) """
    tab = []
    for n in range(256):
        crc = n << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
        tab.append(crc)
    return tuple(tab)


_CCITT_TAB = _init_ccitt_tab()


def crc16_ccitt(data: bytes):
    """SMACK CRC wie in The Firmware 2.42"""
    """
    by Grok AI
    Protokoll                , CRC-16 Polynom,Init  ,RefIn/RefOut,XorOut,Byte-Reverse?
    "KISS (DireWolf, normal)", 0x1021        ,0xFFFF,Yes/Yes     ,0xFFFF,Ja
    "SMACK (TF 2.42, TNC3S)" , 0x1021        ,0xFFFF,No/No       ,0x0000,Nein
    """
    crc = 0xFFFF
    tab = _CCITT_TAB
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ tab[((crc >> 8) ^ byte) & 0xFF]
    return crc.to_bytes(2, 'little')  # Little-Endian! (wie TF sendet)
