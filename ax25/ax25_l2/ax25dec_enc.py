"""
    PoPT - AX25 L2
    AX.25 Packet enc-/decoding
    TODO: Cleanup/optimising
"""
import copy
import logging
import datetime

from ax25.ax25Error import AX25EncodingERROR, AX25DecodingERROR, logger
from cfg.log_helpers import log_throttled
from ax25.ax25_netrom.ax25NetRom import NetRom_decode_UI, NetRomDecodingERROR, NetRom_decode_I
from fnc.ax25_fnc import get_call_str, call_tuple_fm_call_str, reverse_uid


def bl2str(inp):
    """ Bool to String """
    if inp:
        return '+'
    else:
        return '-'


def format_hex2bin(inp=''):
    fl = hex(int(inp, 2))[2:]
    if len(fl) == 1:
        return '0' + fl
    return fl


def bytearray2hexstr(inp):
    return ''.join('{:02x}'.format(x) for x in inp)


def format_hexstr(inp):
    if type(inp) is int:
        return '{:02x}'.format(inp)
    elif type(inp) is str:
        return '{:02x}'.format(int(inp, 16))
    return ''

def encode_frmr_info(rejected_ctl: bytes, vs: int, vr: int, cr: bool,
                     w=False, x=False, y=False, z=False, modulo=8) -> bytes:
    """
    FRMR information field (AX.25 2.0 / 2.2 Spec-98 4.3.3.9; PE1CHL EXTENDED.txt p. 3):
      modulo 8  : 3 octets  [rejected ctl] [V(R) C/R V(S) 0] [0000 ZYXW]
      modulo 128: 5 octets  [rejected ctl 1] [rejected ctl 2] [V(S) 0] [V(R) C/R] [0000 ZYXW]
    A rejected U frame (one control octet) goes into the first octet, the second one is 0 (modulo 128).
    Codec only: PoPT does not send FRMR (2.2 Spec-J removed it), but must read it from 2.0 stations.
    """
    rejected_ctl = bytes(rejected_ctl)
    flags = (0x01 if w else 0) | (0x02 if x else 0) | (0x04 if y else 0) | (0x08 if z else 0)
    if modulo == 128:
        ctl = (rejected_ctl + b'\x00\x00')[:2]
        return ctl + bytes([(vs & 0x7F) << 1, ((vr & 0x7F) << 1) | (0x01 if cr else 0), flags])
    if modulo != 8:
        raise ValueError(f'modulo {modulo}')
    ctl = (rejected_ctl + b'\x00')[:1]
    return ctl + bytes([((vr & 0x07) << 5) | (0x10 if cr else 0) | ((vs & 0x07) << 1), flags])


def decode_frmr_info(info: bytes, modulo=8):
    """ Inverse of encode_frmr_info(): dict(rejected_ctl, vs, vr, cr, w, x, y, z) or None if the length
    does not fit the modulus (3 / 5 octets). Never raises. """
    try:
        info = bytes(info)
        if modulo == 128 and len(info) == 5:
            ctl, vs, vr, cr, flags = info[:2], info[2] >> 1, info[3] >> 1, bool(info[3] & 0x01), info[4]
        elif modulo == 8 and len(info) == 3:
            ctl, vs, vr, cr, flags = info[:1], (info[1] >> 1) & 0x07, info[1] >> 5, bool(info[1] & 0x10), info[2]
        else:
            return None
        return dict(rejected_ctl=ctl, vs=vs, vr=vr, cr=cr,
                    w=bool(flags & 0x01), x=bool(flags & 0x02), y=bool(flags & 0x04), z=bool(flags & 0x08))
    except Exception as ex:     # noqa: helper for monitor/L2, must never break the RX path
        logger.debug(f'FRMR info: {ex}')
    return None


_FRMR_U_NAMES = {0x2F: 'SABM', 0x6F: 'SABME', 0x43: 'DISC', 0x0F: 'DM', 0x63: 'UA', 0x87: 'FRMR', 0x03: 'UI',
                 0xAF: 'XID', 0xE3: 'TEST'}
_FRMR_S_NAMES = {0x01: 'RR', 0x05: 'RNR', 0x09: 'REJ', 0x0D: 'SREJ'}
_FRMR_BITS = (('w', 'W: control field unknown or not implemented'), ('x', 'X: I field not allowed in this frame'),
              ('y', 'Y: I field too long'), ('z', 'Z: invalid N(R)'))


def frmr_info_of(info):
    """ FRMR information field of any length: 3 octets = modulo 8, 5 = modulo 128 (the length tells it; the port
    decodes every frame modulo 8 and does not know the link yet). None if neither fits. """
    info = bytes(info or b'')
    return decode_frmr_info(info, 128 if len(info) == 5 else 8)


def describe_frmr(frmr: dict) -> str:
    """ one line for monitor and log: rejected frame, V(S)/V(R) of the sender, W/X/Y/Z in words """
    if not frmr:
        return 'FRMR'
    ctl = bytes(frmr.get('rejected_ctl') or b'\x00')
    first = ctl[0]
    if first & 0x03 == 0x03:
        name = _FRMR_U_NAMES.get(first & 0xEF, f'U 0x{first & 0xEF:02X}')
    elif first & 0x01:
        name = _FRMR_S_NAMES.get(first & 0x0F, 'S')
    else:
        name = 'I'
    bits = [text for key, text in _FRMR_BITS if frmr.get(key)]
    return (f"FRMR (rejected {name}, ctl {ctl.hex().upper()}, V(S) {frmr['vs']}, V(R) {frmr['vr']}"
            f"{', ' + '; '.join(bits) if bits else ''})")


def decode_FRMR(ifield):
    """ monitor text of a FRMR information field (3 or 5 octets). Before: only 3 octets (modulo 8), read as
    control/PID/data; 5 octets of a modulo-128 FRMR gave 'Invalid I-Field length' (live report 21.12.) """
    frmr = frmr_info_of(ifield)
    if frmr is None:
        logger.debug(f"FRMR with an information field of {len(bytes(ifield or b''))} octets")
        return f'\nFRMR, information field of {len(bytes(ifield or b""))} octets\n'.encode('ASCII', 'ignore')
    return f'\n{describe_frmr(frmr)}\n'.encode('ASCII', 'ignore')


class Call:
    def __init__(self, call_str=''):
        self.call = ''
        self.call_str = call_str
        self.hex_str = b''
        """Address > CRRSSID1    Digi > HRRSSID1"""
        self.s_bit = False   # Stop Bit      Bit 8
        self.c_bit = False   # C bzw H Bit   Bit 1
        self.ssid = 0        # SSID          Bit 4 - 7
        self.r_bits = '11'   # Bit 2 - 3 not used. Free to use for any application .?..
        """
        if self.call_str:
            self.call, self.ssid = call_tuple_fm_call_str(self.call_str)
        """

    def dec_call(self, inp: b''):
        self.call = ''
        for c in inp[:-1]:
            self.call += chr(int(c) >> 1)
        self.call = self.call.replace(' ', '').upper()
        """Address > CRRSSID1    Digi > HRRSSID1"""
        bi = bin(inp[-1])[2:].zfill(8)
        self.s_bit = bool(int(bi[7], 2))    # Stop Bit      Bit 8
        self.c_bit = bool(int(bi[0], 2))    # C bzw H Bit   Bit 1
        self.ssid = int(bi[3:7], 2)         # SSID          Bit 4 - 7
        self.r_bits = bi[1:3]               # Bit 2 - 3 not used. Free to use for any application .?..
        self.call_str = get_call_str(self.call, self.ssid)

    def enc_call(self):
        """
        out_str += encode_address_char(dest)
        out_str += encode_ssid(dest_ssid, dest_c)
        out_str += encode_address_char(call)
        """

        if self.call_str:
            self.call, self.ssid = call_tuple_fm_call_str(self.call_str)
        elif self.call:
            self.call_str = get_call_str(self.call, self.ssid)
        else:
            # CORE-114: no ERROR here - a heard foreign frame (empty sender, digi) gets here with every frame; the
            # catcher logs throttled (foreign) or as an error (own frame)
            logger.debug(f'AX.25 encoding: no call set (call={self.call!r}, call_str={self.call_str!r})')
            raise AX25EncodingERROR(reason='no call set')
        if not isinstance(self.call, str) or not self.validate(sending=True):
            # before the bytes are built: a bad SSID (-1, '5', None) raised ValueError/TypeError below (CORE-114)
            logger.debug(f'AX.25 encoding: call not sendable (call={self.call!r}, ssid={self.ssid!r})')
            raise AX25EncodingERROR(reason='call not sendable')
        out = ''
        # Address
        ascii_str = "{:<6}".format(self.call.upper())
        t = bytearray(ascii_str.encode('ASCII'))
        for i in t:
            out += hex(i << 1)[2:]
        # SSID and BITs
        ssid_in = bin(self.ssid << 1)[2:].zfill(8)
        if self.c_bit:
            ssid_in = '1' + ssid_in[1:]  # Set C or H Bit. H Bit if msg was geDigit
        if self.s_bit:
            ssid_in = ssid_in[:-1] + '1'  # Set Stop Bit on last DIGI
        ssid_in = ssid_in[:1] + self.r_bits + ssid_in[3:]  # Set R R Bits True.
        out += format_hex2bin(ssid_in)
        self.hex_str = out.encode()

    def validate(self, sending: bool = False) -> bool:
        """ Call 1-6 characters when sending (0-6 when receiving: an empty or a short address of a foreign station
        stays in the monitor), SSID a whole number 0-15, upper case letters and digits only.
        CORE-114: before, the chained compares '2 > len > 6' and '0 > ssid > 15' were never true - a 7 character
        call went out as a shifted 17 byte frame, SSID 16 or 99 overflowed into the R/C bits. """
        low = 1 if sending else 0
        if not low <= len(self.call) <= 6:
            logger.debug(f'Call validator: call length - {self.call!r}')
            return False
        if isinstance(self.ssid, bool) or not isinstance(self.ssid, int) or not 0 <= self.ssid <= 15:
            logger.debug(f'Call validator: SSID - {self.ssid!r}')
            return False
        for c in self.call:
            if not any((c.isupper(), c.isdigit())):
                logger.debug(f'Call validator: call format - {self.call!r}')
                return False
        return True


class CByte:
    """
    ctl_str = ''       # Monitor Out
    type = ''          # Control Field Type ( U, I, S )
    flag = ''          # Control Field Flag ( RR, REJ, SABM ... )
    pf = False         # P/F Bit
    cmd = False        # Command or Report ( C Bits in Address Field )
    nr = -1            # N(R)
    ns = -1            # N(S)
    pid = False        # Next Byte PID Field Trigger
    info = False       # Info Field Trigger
    hex = 0x00         # Input as Hex
    """
    def __init__(self):
        self.mon_str = ''            # Monitor Out
        self.type = ''               # Control Field Type ( U, I, S )
        self.flag = ''               # Control Field Flag ( RR, REJ, SABM ... )
        self.pf = False              # P/F Bit
        self.cmd = False             # Command or Report ( C Bits in Address Field )
        self.nr = -1                 # N(R)
        self.ns = -1                 # N(S)
        self.pid = False             # Next Byte PID Field Trigger
        self.info = False            # Info Field Trigger
        self.hex = 0xff              # Input as Hex
        self.modulo = 8              # 8 or 128 (EAX.25): I and S frames get two control octets at 128
        self.pac_types = {
            0x3f: self.SABMcByte,
            0x53: self.DISCcByte,
            0x1f: self.DMcByte,
            0x73: self.UAcByte,
            0x13: self.UIcByte,
            0x97: self.FRMRcByte
        }

    def enc_cbyte(self):    # Just if not standard Packets (pac_types)
        # if self.hex not in self.pac_types.keys():
        if self.modulo == 128 and self.flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ'):
            self._enc_cbyte128()
            return
        ret = ''.zfill(8)
        if self.pf:
            ret = ret[:3] + '1' + ret[4:]
        # I Block
        if self.flag == 'I':
            ret = bin(max(min(self.nr, 7), 0))[2:].zfill(3) + ret[3:]           # N(R)
            ret = ret[:4] + bin(max(min(self.ns, 7), 0))[2:].zfill(3) + '0'     # N(S)
        # S Block
        elif self.flag in ['RR', 'RNR', 'REJ', 'SREJ']:
            ret = ret[:-2] + '01'
            ret = bin(max(min(self.nr, 7), 0))[2:].zfill(3) + ret[3:]
            if self.flag == 'RR':
                ret = ret[:4] + '00' + ret[-2:]
            elif self.flag == 'RNR':
                ret = ret[:4] + '01' + ret[-2:]
            elif self.flag == 'REJ':
                ret = ret[:4] + '10' + ret[-2:]
            elif self.flag == 'SREJ':
                ret = ret[:4] + '11' + ret[-2:]
        # U Block   should have static hex ( self.pac_types ) but for special reasons.
        elif self.flag in ['SABM', 'SABME', 'DISC', 'DM', 'UA', 'FRMR', 'UI', 'TEST', 'XID']:
            ret = ret[:-2] + '11'
            if self.flag == 'SABM':
                ret = '001' + ret[3] + '11' + ret[-2:]
            elif self.flag == 'SABME':     # EAX.25 connect request (0x6F / 0x7F)
                ret = '011' + ret[3] + '11' + ret[-2:]
            elif self.flag == 'DISC':
                ret = '010' + ret[3] + '00' + ret[-2:]
            elif self.flag == 'DM':
                ret = '000' + ret[3] + '11' + ret[-2:]
            elif self.flag == 'UA':
                ret = '011' + ret[3] + '00' + ret[-2:]
            elif self.flag == 'UI':
                ret = '000' + ret[3] + '00' + ret[-2:]
            elif self.flag == 'FRMR':
                ret = '100' + ret[3] + '01' + ret[-2:]
            elif self.flag == 'TEST':  # TODO Not completely implemented yet
                ret = '111' + ret[3] + '00' + ret[-2:]
                self.info = True
            elif self.flag == 'XID':  # TODO Not implemented yet
                ret = '101' + ret[3] + '11' + ret[-2:]
                self.info = True
        self.hex = hex(int(ret, 2))

    def dec_cbyte(self, in_byte):
        if int(in_byte) in self.pac_types.keys():
            self.pac_types[int(in_byte)]()
        else:
            self.hex = hex(int(in_byte))
            bi = bin(int(in_byte))[2:]
            bi = bi.zfill(8)
            pf = bool(int(bi[3], 2))  # P/F
            self.pf = pf
            if bi[-1] == '0':  # I-Block   Informationsübertragung
                nr = int(bi[:3], 2)
                ns = int(bi[4:7], 2)
                self.mon_str = 'I' + str(nr) + str(ns) + bl2str(pf)
                self.type, self.flag = 'I', 'I'
                self.nr, self.ns = nr, ns
                self.pid, self.info = True, True
            elif bi[-2:] == '01':  # S-Block
                self.nr = int(bi[:3], 2)
                self.type = 'S'
                ss_bits = bi[4:6]
                if ss_bits == '00':  # Empfangsbereit RR
                    self.mon_str = 'RR' + str(self.nr) + bl2str(pf)  # P/F Bit add +/-
                    self.flag = 'RR'
                elif ss_bits == '01':  # Nicht empfangsbereit RNR
                    self.mon_str = 'RNR' + bl2str(pf)  # P/F Bit add +/-
                    self.flag = 'RNR'
                elif ss_bits == '10':  # Wiederholungsaufforderung REJ
                    self.mon_str = 'REJ' + str(self.nr) + bl2str(pf)  # P/F Bit add +/-
                    self.flag = 'REJ'
                else:  # ss_bits == '11':                                  # Selective Reject SREJ
                    self.mon_str = 'SREJ' + str(self.nr) + bl2str(pf)  # P/F Bit add +/-
                    self.flag = 'SREJ'

            elif bi[-2:] == '11':  # U-Block
                self.type = 'U'
                mmm = bi[0:3]
                mm = bi[4:6]
                if mmm == '001' and mm == '11':
                    self.mon_str = "SABM" + bl2str(pf)  # Verbindungsanforderung
                    self.flag = 'SABM'
                elif mmm == '011' and mm == '11':
                    self.mon_str = "SABME" + bl2str(pf)  # Verbindungsanforderung EAX25 (Modulo 128 C Field)
                    self.flag = 'SABME'
                elif mmm == '010' and mm == '00':
                    self.mon_str = "DISC" + bl2str(pf)  # Verbindungsabbruch
                    self.flag = 'DISC'
                elif mmm == '000' and mm == '11':
                    self.mon_str = "DM" + bl2str(pf)  # Verbindungsrückweisung
                    self.flag = 'DM'
                elif mmm == '011' and mm == '00':
                    self.mon_str = "UA" + bl2str(pf)  # Unnummerierte Bestätigung
                    self.flag = 'UA'
                elif mmm == '100' and mm == '01':
                    self.mon_str = "FRMR" + bl2str(pf)  # Rückweisung eines Blocks
                    self.flag = 'FRMR'
                    self.info = True
                elif mmm == '000' and mm == '00':
                    self.mon_str = "UI" + bl2str(pf)  # Unnummerierte Information UI
                    self.flag = 'UI'
                    self.pid, self.info = True, True
                elif mmm == '111' and mm == '00':
                    self.mon_str = 'TEST' + bl2str(pf)  # TEST Frame
                    self.flag = 'TEST'
                    self.info = True
                elif mmm == '101' and mm == '11':
                    self.mon_str = 'XID' + bl2str(pf)  # XID Frame
                    self.flag = 'XID'
                    self.info = True                    # parameter field (ax25_xid), P4; before: dropped
                else:
                    raise AX25DecodingERROR(reason=f'unknown U frame control byte {hex(in_byte)}')

    def _enc_cbyte128(self):
        """ modulo 128 (AX.25 2.2 fig. 4.2b/4.3b), first octet sent first:
        I: [N(S) 0] [N(R) P]    S: [0000 SS 01] [N(R) P/F]    N(S)/N(R) 0..127.
        self.hex holds both octets ('0x' + 4 hex digits), encode_ax25frame() writes them in that order. """
        nr = max(min(int(self.nr), 127), 0)
        b1 = (nr << 1) | (0x01 if self.pf else 0)
        if self.flag == 'I':
            ns = max(min(int(self.ns), 127), 0)
            b0 = ns << 1
        else:
            b0 = (('RR', 'RNR', 'REJ', 'SREJ').index(self.flag) << 2) | 0x01
        self.hex = f'0x{(b0 << 8) | b1:04x}'
        self._set_mon_str128()

    def dec_cbyte128(self, b0: int, b1: int):
        """ Two control octets of an I or S frame of a modulo-128 connection. The caller decides that
        the frame is I/S (b0 bit 0 = 0 or bits 1..0 = 01); U frames keep dec_cbyte(). The reserved bits
        7..4 of an S frame's first octet are ignored (HDLC: set to 0, not checked by the receiver). """
        b0, b1 = int(b0), int(b1)
        self.modulo = 128
        self.hex = f'0x{(b0 << 8) | b1:04x}'
        self.pf = bool(b1 & 0x01)
        self.nr = b1 >> 1
        if not b0 & 0x01:
            self.type, self.flag = 'I', 'I'
            self.ns = b0 >> 1
            self.pid, self.info = True, True
        elif b0 & 0x03 == 0x01:
            self.type = 'S'
            self.flag = ('RR', 'RNR', 'REJ', 'SREJ')[(b0 >> 2) & 0x03]
            self.ns = -1
            self.pid, self.info = False, False
        else:
            raise AX25DecodingERROR(reason=f'U frame control byte {hex(b0)} given as modulo 128')
        self._set_mon_str128()

    def _set_mon_str128(self):
        """ 'I<N(R)>,<N(S)>+' / 'RR<N(R)>-': with a comma, N(S) and N(R) can have three digits """
        if self.flag == 'I':
            self.mon_str = f'I{self.nr},{self.ns}' + bl2str(self.pf)
        else:
            self.mon_str = f'{self.flag}{self.nr}' + bl2str(self.pf)

    def validate_c(self):
        if self.hex == 0xff:
            logger.debug('C_Byte validator: 0xff')
            return False
        return True

    def IcByte(self):
        self.type = 'I'
        self.flag = 'I'
        # self.pf = False
        self.cmd = True
        self.pid = True
        self.info = True
        self.mon_str = self.flag + str(self.nr) + str(self.ns) + bl2str(self.pf)

    def RRcByte(self):
        self.type = 'S'
        self.flag = 'RR'
        # self.pf = False
        # self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + str(self.nr) + bl2str(self.pf)

    def RNRcByte(self):
        self.type = 'S'
        self.flag = 'RNR'
        # self.pf = False
        # self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + bl2str(self.pf)

    def REJcByte(self):
        self.type = 'S'
        self.flag = 'REJ'
        # self.pf = False
        # self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + str(self.nr) + bl2str(self.pf)

    def SREJcByte(self):    # EAX.25 ??
        self.type = 'S'
        self.flag = 'SREJ'
        # self.pf = False
        # self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + str(self.nr) + bl2str(self.pf)

    def SABMcByte(self):
        self.hex = hex(0x3f)
        self.type = 'U'
        self.flag = 'SABM'
        self.pf = True
        self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + bl2str(self.pf)

    def SABMEcByte(self):
        """ EAX.25 (modulo 128) connect request; not in pac_types: 0x7F decodes via dec_cbyte() """
        self.hex = hex(0x7f)
        self.type = 'U'
        self.flag = 'SABME'
        self.pf = True
        self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + bl2str(self.pf)

    def DISCcByte(self):
        self.hex = hex(0x53)
        self.type = 'U'
        self.flag = 'DISC'
        self.pf = True
        self.cmd = True
        self.pid = False
        self.info = False
        self.mon_str = self.flag + bl2str(self.pf)

    def DMcByte(self):
        self.hex = hex(0x1f)
        self.type = 'U'
        self.flag = 'DM'
        self.pf = True
        self.cmd = False
        self.pid = False
        self.info = False
        self.mon_str = self.flag + bl2str(self.pf)

    def UAcByte(self):
        self.hex = hex(0x73)
        self.type = 'U'
        self.flag = 'UA'
        self.pf = True
        self.cmd = False
        self.pid = False
        self.info = False
        self.mon_str = self.flag + bl2str(self.pf)

    def UIcByte(self):   # !! UI+ ???
        self.hex = hex(0x13)
        self.type = 'U'
        self.flag = 'UI'
        self.pf = True
        self.cmd = False
        self.pid = True
        self.info = True
        self.mon_str = self.flag + bl2str(self.pf)

    def XIDcByte(self):
        """ XID command or response with an information field (ax25_xid.encode_xid_info), PLAN_PROTOKOLL P4.
            Set pf and cmd first: the octet is 0xAF, 0xBF with P/F. """
        self.hex = hex(0xBF if self.pf else 0xAF)
        self.type = 'U'
        self.flag = 'XID'
        self.pid = False
        self.info = True
        self.mon_str = self.flag + bl2str(self.pf)

    def FRMRcByte(self):
        self.hex = hex(0x97)
        self.type = 'U'
        self.flag = 'FRMR'
        self.pf = True      # 0x97 = F set (KOORDINATION B3: the corpus FRMR came out as 0x87 at the digi)
        self.cmd = False
        self.pid = False
        self.info = True
        self.mon_str = self.flag + bl2str(self.pf)


class PIDByte:

    def __init__(self):
        self.hex = 0x00
        self.flag = ''
        self.escape = False
        self.pac_types = {
            0xF0: self.text,
            0xCF: self.netrom,
            0xCC: self.ip,
            0xCD: self.arpa,
            0xCE: self.flexnet,
            0x01: self.x25plp,
            0x06: self.tcip_comp,
            0x07: self.tcip_uncomp,
            0x08: self.segm_fragment,
            0xC3: self.textnet_datag,
            0xC4: self.linkqual_protoc,
            0xCA: self.appletalk,
            0xCB: self.appletalk_arp,
            0xFF: self.esc,
        }
        # self.text()     # Standard PID Text 0xf0

    def decode(self, in_byte: b''):
        if int(in_byte) in self.pac_types.keys():
            self.pac_types[int(in_byte)]()
        else:
            logger.debug("decode in_pid_byte hex: {}".format(hex(in_byte)))
            #in_byte = int(in_byte, 16)

            bi = bin(in_byte)[2:].zfill(8)
            if bi[2:4] in ('01', '10'):     # AX.25 2.2: yy01yyyy / yy10yyyy = AX.25 layer 3
                self.ax25_l3(in_byte)
            else:
                self.hex  = in_byte
                self.flag = 'Unknown PID'

    def validate_pid(self):
        if self.hex == 0x00:
            logger.debug(f'PID_Byte validator: {self.hex}')
            return False
        return True

    def text(self):
        self.hex = 0xF0
        self.flag = 'Text (NO L3)'

    def netrom(self):
        self.hex = 0xCF
        self.flag = 'NET/ROM (L3/4)'

    def ip(self):
        self.hex = 0xCC
        self.flag = 'IP (L3)'

    def arpa(self):
        self.hex = 0xCD
        self.flag = 'ARPA Address res(L3)'

    def flexnet(self):
        self.hex = 0xCE
        self.flag = 'FlexNet'

    def x25plp(self):
        self.hex = 0x01
        self.flag = 'X.25 PLP'

    def tcip_comp(self):
        self.hex = 0x06
        self.flag = 'Compressed TCP/IP'

    def tcip_uncomp(self):
        self.hex = 0x07
        self.flag = 'Uncompressed TCP/IP'

    def segm_fragment(self):
        self.hex = 0x08
        self.flag = 'Segmentation fragment'

    def textnet_datag(self):
        self.hex = 0xC3
        self.flag = 'TEXTNET datagram'

    def linkqual_protoc(self):
        self.hex = 0xC4
        self.flag = 'Link Quality Protocol'

    def appletalk(self):
        self.hex = 0xCA
        self.flag = 'Appletalk'

    def appletalk_arp(self):
        self.hex = 0xCB
        self.flag = 'Appletalk ARP'

    def ax25_l3(self, in_hex):
        self.hex = in_hex
        self.flag = 'AX.25 (L3)'

    def esc(self):
        self.hex = 0xFF
        self.flag = 'Escape. Next Byte has more L3 Infos'
        self.escape = True


RBIT_EAX  = 0x40    # SSID octet of the SOURCE: cleared = frame of a modulo-128 connection (PE1CHL, EXTENDED.txt)
RBIT_DAMA = 0x20    # SSID octet of the SOURCE: cleared = sent by a DAMA master (PE1CHL, TNN)
# whole frame (address with 8 digis, control, PID, info): TNC finding A2 (TNC>AX25-30). The info field may be longer
# than our N1 of 256 (Dire Wolf and others allow up to 2048), so only this marks a frame as broken
FRAME_INFO_MAX = 2048
FRAME_MIN = 15                                  # destination, source, control
FRAME_MAX = 7 * 10 + 2 + 1 + FRAME_INFO_MAX     # 10 addresses, control modulo 128, PID
_KNOWN_PIDS  = frozenset(PIDByte().pac_types.keys())


def decode_eax_view(raw: bytes, ctl_index: int):
    """
    Passive modulo-128 reading of an I or S frame (AX.25 2.2 fig. 4.2b/4.3b): two control octets,
    first octet sent first. Only for the monitor and the MH list: the L2 path keeps decoding modulo 8
    (an own connection is always modulo 8). Returns a dict or None if the bytes do not fit
    modulo 128 (U frame, too short, reserved bits of an S frame set, implausible PID). Never raises.
    I frame PID check: read as modulo 128 only if the modulo-128 PID (3rd octet) is a known PID or
    the modulo-8 PID (2nd octet) is not; a plain modulo-8 frame (e.g. PID 0xF0 + text) stays None.
    """
    try:
        raw = bytes(raw)
        if len(raw) < ctl_index + 2:
            return None
        b0, b1 = raw[ctl_index], raw[ctl_index + 1]
        if b0 & 0x03 == 0x03:                   # U frame: one control octet at modulo 128 too
            return None
        ctl = CByte()
        ctl.dec_cbyte128(b0, b1)
        view = dict(modulo=128, type=ctl.type, flag=ctl.flag, pf=ctl.pf, nr=ctl.nr, ns=ctl.ns,
                    ctl_hex=ctl.hex, mon_str=ctl.mon_str,
                    pid_hex='0x0', pid_flag='', payload=b'', payload_len=0, netrom_cfg={})
        if ctl.type == 'I':                     # I frame: N(S) 0 | N(R) P
            if len(raw) < ctl_index + 3:
                return None
            if raw[ctl_index + 2] not in _KNOWN_PIDS and b1 in _KNOWN_PIDS:
                return None
            pid = PIDByte()
            pid.decode(raw[ctl_index + 2])
            payload = raw[ctl_index + 3:]
            view.update(pid_hex=hex(pid.hex), pid_flag=str(pid.flag),
                        payload=payload, payload_len=len(payload))
            if pid.hex == 0xCF:
                try:
                    view['netrom_cfg'] = NetRom_decode_I(ax25_payload=bytearray(payload))
                except Exception:   # noqa: shown as binary, like the modulo-8 path
                    view['netrom_cfg'] = {}
            return view
        # S frame: 0000 SS01 | N(R) P/F; reserved bits set or trailing bytes -> not modulo 128
        if b0 & 0xF0 or len(raw) != ctl_index + 2:
            return None
        return view
    except Exception as ex:     # noqa: a monitor helper must never break the RX path
        logger.debug(f'EAX view: {ex}')
    return None


def mod8_i_frame_on_eax(raw: bytes, ctl_index: int, nr_ok=None) -> bool:
    """
    A modulo-8 I frame on a modulo-128 link (spec foreign_protocols_ax25.md L10, live TEST02 23.12.): TNN 1.79 polls
    in its timer recovery with its oldest unacknowledged I frame (P = 1) but builds that frame with one control octet
    and sets bit 0x40 of the source SSID (the modulo-8 mark); the N(S) bits above bit 2 run into the N(R) field.
    Read modulo 128 it is an I frame with a wrong N(S), a wrong N(R) and an unknown PID.
    True only if all of it fits: I frame, source marked modulo 8, the octet after the control octet a known PID and
    the octet where modulo 128 has its PID not. A real modulo-128 I frame always has its PID there.
    Second sign (Testwache AX-L10G1): the data of the polled frame may itself start with a known PID octet (YAPP,
    DIDADIT blocks: 0xCF, 0x08). Then, if nr_ok(nr) is given, the frame still counts when its N(R) read modulo 128
    (the PID octet >> 1) is not a valid N(R) of the link: a real frame with that N(R) is an N(R) error anyway.
    Never raises.
    """
    try:
        raw = bytes(raw)
        if ctl_index < 14 or len(raw) < ctl_index + 3:
            return False
        b0, b1, b2 = raw[ctl_index], raw[ctl_index + 1], raw[ctl_index + 2]
        if b0 & 0x01 or not raw[13] & RBIT_EAX:
            return False
        if b1 not in _KNOWN_PIDS:
            return False
        if b2 not in _KNOWN_PIDS:
            return True
        return nr_ok is not None and not nr_ok(b1 >> 1)
    except Exception as ex:     # noqa: called on the RX path
        logger.debug(f'modulo-8 I frame check: {ex}')
        return False


class AX25Frame:
    def __init__(self, conf=None):
        if conf is None:
            conf = {}
        self.addr_uid       = conf.get('uid', '')                 # Unique ID/Address String
        self.from_call      = Call(conf.get('from_call_str'))
        self.to_call        = Call(conf.get('to_call_str', ''))
        self.via_calls      = []
        for via_call_str in conf.get('via_calls', []):
            c_bit = False
            if '*' in via_call_str:
                via_call_str = via_call_str.replace('*', '')
                c_bit = True
            call_obj = Call(via_call_str)
            call_obj.c_bit = bool(c_bit)
            self.via_calls.append(call_obj)
        self.digi_call      = conf.get('digi_call', '')          # Own DIGI Call to set C-BIT
        self.axip_add       = conf.get('axip_add', ('', 0))       # For AXIP Handling

        self.payload        = bytearray()                                  # Payload
        self.data_len       = 0

        self.rx_time        = datetime.datetime.now()
        self.ctl_byte       = CByte()
        self.pid_byte       = PIDByte()
        self.is_digipeated  = True                           # Is running through all Digi's ?
        self.data_bytes     = bytearray()                                # AX25-Frame decoded Raw-Data
        self._validate_err  = ''                                         # reason of the last failed _validate()
        self._netrom_cfg    = {}
        # 8, or 128 for a frame of an EAX.25 connection: set by the caller (the connection knows it,
        # the frame does not; EXTENDED.txt, Dire Wolf lm_data_indication). Default 8 = as before.
        self.modulo         = 8
        self.frmr_info      = None                                       # decode_frmr_info() of a received FRMR
        self.frmr_raw       = b''                                        # its information field (3 / 5 octets)
        # reserved bits of the source SSID (passive, monitor/MH only): see _set_rbit_hints()
        self.eax_hint       = False
        self.dama_hint      = False
        self.eax_view       = None

    def _set_rbit_hints(self):
        """ PE1CHL: source SSID bit 0x40 cleared = modulo-128 frame, bit 0x20 cleared = DAMA master.
        Only information for stations that monitor; nothing in L2 depends on it.
        Both bits cleared ('00') counts as unknown: old TNC firmware, trackers and some KISS software
        send the reserved bits as 0 (SSID octet 0x60 masked to 0x00), so '00' gives no hint at all.
        Linux EAX is '01', a DAMA master '10'. """
        r_bits = str(self.from_call.r_bits or '11').zfill(2)
        self.eax_hint  = r_bits == '01'
        self.dama_hint = r_bits == '10'
        self.eax_view  = None
        if self.eax_hint and self.ctl_byte.type in ('I', 'S'):
            self.eax_view = decode_eax_view(self.data_bytes, 14 + 7 * len(self.via_calls))

    def get_frame_conf(self):
        conf = self._get_frame_conf()
        # keys only when a reserved bit is cleared: frames with both bits set give the same dict as before
        if self.eax_hint:
            conf['eax'] = copy.deepcopy(self.eax_view)
        if self.dama_hint:
            conf['dama'] = True
        if self.modulo == 128:
            conf['modulo'] = 128
        return conf

    def _get_frame_conf(self):
        # every value is built fresh here (str/int/bool/bytes/tuple, new lists); only the decoded NET/ROM
        # dict is shared with the frame and copied deep. Before: deepcopy of the whole dict, the largest
        # cost per received frame (load test S7, port group: twice per reception)
        return dict(
            uid=str(self.addr_uid),
            axip_add=(str(self.axip_add[0]), int(self.axip_add[1])),
            from_call=str(self.from_call.call),
            from_call_str=str(self.from_call.call_str),
            from_call_ssid=int(self.from_call.ssid),
            to_call=str(self.to_call.call),
            to_call_str=str(self.to_call.call_str),
            to_call_ssid=int(self.to_call.ssid),
            # Via
            via_calls_str=[str(x.call_str) for x in self.via_calls],
            via_calls_str_c_bit=[(str(x.call_str), bool(x.c_bit)) for x in self.via_calls],

            # CTL
            ctl_type=str(self.ctl_byte.type),
            ctl_flag=str(self.ctl_byte.flag),
            ctl_hex=str(self.ctl_byte.hex),
            ctl_mon_str=str(self.ctl_byte.mon_str),
            ctl_pf=bool(self.ctl_byte.pf),
            ctl_cmd=bool(self.ctl_byte.cmd),
            ctl_nr=int(self.ctl_byte.nr),
            ctl_ns=int(self.ctl_byte.ns),
            ctl_pid=bool(self.ctl_byte.pid),
            ctl_info=bool(self.ctl_byte.info),

            pid_hex=hex(self.pid_byte.hex),
            pid_flag=str(self.pid_byte.flag),
            pid_esc=bool(self.pid_byte.escape),

            digi_call=str(self.digi_call),
            is_digipeated=bool(self.is_digipeated),

            payload=bytes(self.payload),
            payload_len=int(self.data_len),
            ax25_raw=bytes(self.data_bytes),

            netrom_cfg=copy.deepcopy(self._netrom_cfg),

            rx_time=self.rx_time,
        )

    def _build_uid(self, dec=True):

        self.addr_uid = '{}:{}'.format(
            self.from_call.call_str,
            self.to_call.call_str
        )
        for ca in self.via_calls:
            self.addr_uid += f':{ca.call_str}'
        if not dec:
            self.addr_uid = reverse_uid(self.addr_uid)
        """
        self.addr_uid = build_ax25uid(
            from_call_str=self.from_call.call_str,
            to_call_str=self.to_call.call_str,
            via_calls=self.via_calls,
            dec=dec
        )
        """


    def _set_stop_bit(self):
        if not self.via_calls:
            self.to_call.s_bit = False
            self.from_call.s_bit = True
        else:
            self.to_call.s_bit = False
            self.from_call.s_bit = False
            for el in self.via_calls:
                el.s_bit = False
            self.via_calls[-1].s_bit = True

    def _set_check_h_bits(self, dec=True):
        """
        Dec: Check if Packet runs through all Digi's
        Enc: Set all ViaCalls C-Bits to 0
        """
        if dec:
            for ca in self.via_calls:
                if not ca.c_bit:
                    self.is_digipeated = False
                    break
        else:
            for ca in self.via_calls:
                ca.c_bit = False

    def _digi_set_h_bits(self):
        if self.digi_call:
            tr = True
            for ca in self.via_calls:
                ca.c_bit = bool(tr)
                if ca.call_str == self.digi_call:
                    tr = False

    def decode_ax25frame(self, raw_data=b'', modulo=8):
        """ modulo: 8 (default, everything up to now) or 128 for a frame of an own EAX.25 connection:
        I and S frames then have two control octets, U frames one (AX.25 2.2 4.2). """
        if modulo not in (8, 128):
            raise AX25DecodingERROR(self, f'modulo {modulo}')
        self.modulo = modulo
        self.ctl_byte.modulo = modulo
        if not raw_data:
            raise AX25DecodingERROR(self, 'no data')
        if len(raw_data) < 15:
            raise AX25DecodingERROR(self, 'too short')
        self.data_bytes = raw_data

        try:
            self.to_call.dec_call(self.data_bytes[:7])
            # print("ToCall > {}".format(self.hexstr[:7]))
        except IndexError:
            raise AX25DecodingERROR(self, 'to call truncated')
        try:
            self.from_call.dec_call(self.data_bytes[7:14])
            # print("FromCall > {}".format(self.hexstr[7:14]))
        except IndexError:
            raise AX25DecodingERROR(self, 'from call truncated')
        n = 2
        if not self.from_call.s_bit:
            while True:
                tmp = Call()
                try:
                    tmp.dec_call(self.data_bytes[7 * n: 7 + 7 * n])
                    # print("Via Call N:{} > {}".format(n, self.hexstr[7 * n: 14 * n]))
                except IndexError:
                    raise AX25DecodingERROR(self, 'via call truncated')
                self.via_calls.append(tmp)
                n += 1
                if tmp.s_bit:
                    break

        index = 7 * n
        # DG83-3 (KOORDINATION>CORE-337): the bytes behind the address field as heard. A digi repeats them
        # byte for byte (only the address is new, H bits): it does not know the modulus of a foreign link, and a
        # modulo 128 S frame read as modulo 8 lost its second control octet (EAX through the digi hung)
        self.rx_tail = bytes(raw_data[index:])
        # Dec C-Byte
        try:
            if modulo == 128 and self.data_bytes[index] & 0x03 != 0x03:
                self.ctl_byte.dec_cbyte128(self.data_bytes[index], self.data_bytes[index + 1])
                index += 1
            else:
                self.ctl_byte.dec_cbyte(self.data_bytes[index])
        except AX25DecodingERROR as e:
            raise AX25DecodingERROR(self, f'{e.reason or "control field"} '
                                          f'({self.from_call.call_str}>{self.to_call.call_str})')
        except IndexError:
            raise AX25DecodingERROR(self, f'control field missing ({self.from_call.call_str}>{self.to_call.call_str})')

        # Get Command Bits
        if self.to_call.c_bit and not self.from_call.c_bit:
            self.ctl_byte.cmd = True
        elif not self.to_call.c_bit and self.from_call.c_bit:
            self.ctl_byte.cmd = False
        # Get PID if available
        if self.ctl_byte.pid:
            index += 1
            try:
                self.pid_byte.decode(self.data_bytes[index])
            except IndexError:
                raise AX25DecodingERROR(self, 'PID missing')
        if self.ctl_byte.info:
            index += 1
            if self.ctl_byte.flag == 'FRMR':
                self.frmr_raw = bytes(self.data_bytes[index:])
                # the length tells the modulus (3 / 5 octets): the port decodes modulo 8 before it knows the link
                self.frmr_info = (decode_frmr_info(self.data_bytes[index:], modulo)
                                  or frmr_info_of(self.data_bytes[index:]))
                self.payload = decode_FRMR(self.data_bytes[index:])
            else:
                self.payload = self.data_bytes[index:]
            self.data_len = len(self.payload)
        # Check if all Digi s have repeated the packet
        self._set_check_h_bits(dec=True)
        # Build address UID
        self._build_uid(dec=True)
        if not self._validate():
            raise AX25DecodingERROR(self, f'invalid {self._validate_err}')

        self._decode_netrom()
        self._set_rbit_hints()


    def _decode_netrom(self):
        """netrom_cfg for the monitor (RX and TX). Never raises: a frame that cannot be
        decoded is shown as binary, it is still sent/processed."""
        self._netrom_cfg = {}
        if self.pid_byte.hex != 0xCF:
            return
        if self.ctl_byte.flag == 'I':
            try:
                self._netrom_cfg = NetRom_decode_I(ax25_payload=self.payload)
            except NetRomDecodingERROR as e:
                e.log()
            except Exception as e:
                self._netrom_decode_failed('I', e)
            return
        if self.ctl_byte.flag == 'UI':
            try:
                self._netrom_cfg = NetRom_decode_UI(
                    dict(
                        from_call_str=self.from_call.call_str,
                        payload=self.payload
                    )
                )
            except NetRomDecodingERROR:
                return
            except Exception as e:
                self._netrom_decode_failed('UI', e)
            return

    def _netrom_decode_failed(self, kind: str, ex: Exception):
        """ An unexpected error in the NET/ROM decoder (not a NetRomDecodingERROR): the frame is still shown
            as binary, but the error must be visible (it was built and dropped before, i.e. silently lost). """
        try:
            call = self.from_call.call_str
        except AttributeError:
            call = '?'
        log_throttled(logger, logging.WARNING, ('netrom_decode', kind, type(ex).__name__),
                      f'NET/ROM decode ({kind}) failed fm={call} len={len(self.payload or b"")}: {ex!r}',
                      exc_info=True)

    def encode_ax25frame(self, digi=False):
        # print(f'encode >>>>>> {self.digi_call}')

        self.data_bytes = b''
        # Set Command/Report Bits
        if self.ctl_byte.cmd:
            self.to_call.c_bit = True
            self.from_call.c_bit = False
        else:
            self.to_call.c_bit = False
            self.from_call.c_bit = True
        # Set Stop Bit
        self._set_stop_bit()
        # EAX.25: bit 0x40 of the source SSID cleared in every frame of a modulo-128 connection, only a
        # hint for monitoring stations (PE1CHL EXTENDED.txt p. 3; Linux does the same, U frames included).
        # Modulo 8 leaves the bits alone: digipeated foreign frames keep theirs.
        if self.modulo == 128:
            self.from_call.r_bits = '0' + str(self.from_call.r_bits or '11').zfill(2)[1]
        # DAMA master (PLAN_PROTOKOLL P11b): bit 0x20 of the source SSID cleared in our frames on a master port
        # (TNN, PE1CHL); set by the port per frame, digipeated foreign frames never have it
        if getattr(self, 'dama_master', False):
            self.from_call.r_bits = str(self.from_call.r_bits or '11').zfill(2)[0] + '0'
        self.ctl_byte.modulo = self.modulo
        # Encode Address Fields
        try:
            self.to_call.enc_call()
        except AX25EncodingERROR:
            raise
        try:
            self.from_call.enc_call()
        except AX25EncodingERROR:
            raise

        self.data_bytes += self.to_call.hex_str
        self.data_bytes += self.from_call.hex_str
        # Via Stations
        # Set all H-Bits to 0
        if not digi:
            # TODO Crap
            self._set_check_h_bits(dec=False)
        for station in self.via_calls:
            try:
                station.enc_call()
            except AX25EncodingERROR:
                raise
            self.data_bytes += station.hex_str
        self._digi_set_h_bits()
        # C Byte
        self.ctl_byte.enc_cbyte()
        ctl_hex = self.ctl_byte.hex
        if isinstance(ctl_hex, str) and len(ctl_hex) == 6:     # modulo 128: two octets, keep a leading 00
            self.data_bytes += ctl_hex[2:].encode()
        else:
            self.data_bytes += format_hexstr(ctl_hex).encode()
        # PID
        if self.ctl_byte.pid:
            self.data_bytes += format_hexstr(self.pid_byte.hex).encode()

        try:
            # !!!!!!! Käfer !!!! ????
            self.data_bytes = bytes.fromhex(self.data_bytes.decode())
        except ValueError:
            logger.error(f"AX.25 encoding: address/control hex invalid "
                         f"({self.from_call.call_str}>{self.to_call.call_str}, ctl={self.ctl_byte.hex!r}, "
                         f"pid={self.pid_byte.hex!r})", exc_info=True)
            logger.debug(f"AX.25 encoding: hex={self.data_bytes!r} from={vars(self.from_call)} to={vars(self.to_call)}")
            raise AX25EncodingERROR(self)

        # Data
        if self.ctl_byte.info:
            payload = self.payload
            if self.ctl_byte.flag == 'FRMR' and getattr(self, 'frmr_raw', b''):
                # a received FRMR (digipeated): its information field as it came; payload is the monitor text
                # (decode_FRMR). Before, the digi sent the text in place of the 3/5 octets (KOORDINATION B3)
                payload = self.frmr_raw
            self.data_len = len(payload)
            self.data_bytes += payload
        if not self._validate(sending=True):
            logger.debug(f'AX.25 encoding: frame invalid: {self._validate_err} '
                         f'({self.from_call.call_str}>{self.to_call.call_str})')
            raise AX25EncodingERROR(self, reason='frame invalid')
        # Build address UID
        self._build_uid(dec=False)
        # NET/ROM content of own frames for the monitor (TX was shown as <BIN> before)
        self._decode_netrom()
        self._set_rbit_hints()     # digipeated foreign frames keep their reserved bits
        # Replace Kiss Flags with Kiss ESC ( C0 > DB DC )
        # self.hexstr = arschloch_kiss_frame(self.hexstr)

    def _validate(self, sending: bool = False):
        """
        :return: bool (sending: the calls by the rules for our own frames, Call.validate)
        """
        # the reason is kept in self._validate_err; decode/encode log or raise it once
        self._validate_err = ''
        if not FRAME_MIN <= len(self.data_bytes) <= FRAME_MAX:
            # before: '256 < len < 15', never true (TNC finding A2): any length went out and came in
            self._validate_err = f'length {len(self.data_bytes)}'
            return False
        if not self.from_call.validate(sending):
            self._validate_err = 'from call'
            return False
        if not self.to_call.validate(sending):
            self._validate_err = 'to call'
            return False
        for ca in self.via_calls:
            if not ca.validate(sending):
                self._validate_err = 'via call'
                return False
        if not self.ctl_byte.validate_c():
            self._validate_err = 'control byte'
            return False
        if self.ctl_byte.pid:
            if not self.pid_byte.validate_pid():
                logger.debug('Validate: PID byte 0x00 (accepted)')
                # return False
        return True

    #############
    # DIGI Stuff
    def digi_check_and_encode(self, call: str, h_bit_enc=False):
        """
        Check if Call is in Via Calls and is digipeated from previous Stations
        :param h_bit_enc: bool: Set H-Bit of call and encode Packet for digipeating
        :param call: str: Call we're looking for
        :return: bool:
        With h_bit_enc, H is also set on earlier digis that have not repeated (N4 of the digi review). The
        callers only get here with all earlier digis repeated (is_digipeated_pre_digi), so it does not happen.
        Our call twice or more in a row ('MD1NOD,MD1NOD', TNN puts its node call so, capture 22.12.): H on all of
        these entries at once, one transmission. Before only the first one got H: nobody repeated the second one
        (we do not hear our own transmission), the link never came up, and a copy heard back (echo, port group)
        was repeated again.
        """
        if h_bit_enc:
            self._set_check_h_bits(dec=False)
        for ind, ca in enumerate(self.via_calls):
            """ C-Bit = H-Bit in Digi Address Space """
            if (not ca.c_bit and not ca.call_str == call) and h_bit_enc:
                ca.c_bit = True
            if not ca.c_bit and ca.call_str == call:
                if h_bit_enc:
                    ca.c_bit = True
                    for nxt in self.via_calls[ind + 1:]:
                        if nxt.call_str != call:
                            break
                        nxt.c_bit = True
                    self.encode_ax25frame(digi=True)    # TODO !!! Double encoding ??
                    tail = self.__dict__.get('rx_tail')
                    if tail is not None:
                        # DG83-3: a heard frame goes on as heard behind its (new) address field
                        self.data_bytes = bytes(self.data_bytes[:7 * (2 + len(self.via_calls))]) + tail
                return True
        return False

    def short_via_calls(self, call: str):
        """ Drop the digis before our own entry: the first entry that is exactly call and has only
        repeated digis before it (before: substring match and the last hit - 'MD1DI' also took 'MD1DIG') """
        for ind, el in enumerate(self.via_calls):
            if el.call_str == call:
                if ind:
                    self.via_calls = self.via_calls[ind:]
                return
            if not el.c_bit:
                return


def via_calls_fm_str(inp_str: str):
    ret = []
    inp_str = inp_str.replace('\r', '').replace('\n', '')
    tmp = inp_str.split(' ')

    for call in tmp:
        call = call.replace(' ', '')
        if call:
            call_obj = Call()
            call_obj.call_str = call.upper()
            try:
                call_obj.enc_call()
            except AX25EncodingERROR:
                return False
            else:
                ret.append(call_obj)
    return ret
