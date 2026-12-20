"""
    PoPT - AX25 L2
    AX.25 Packet enc-/decoding
    TODO: Cleanup/optimising
"""
import copy
import datetime

from ax25.ax25Error import AX25EncodingERROR, AX25DecodingERROR, logger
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

def decode_FRMR(ifield):
    if len(ifield) != 3:
        logger.warning(f"FRMR received with invalid I-field length {len(ifield)}")
        return '\nInvalid I-Field length\n'.encode('ASCII', 'ignore')

    control_byte = ifield[0]
    pid_byte = ifield[1]
    data_bytes = ifield[2:]

    # Decode Control byte
    control_bits = bin(control_byte)[2:].zfill(8)
    ns = int(control_bits[0:3], 2)
    nr = int(control_bits[3:6], 2)
    pf_bit = int(control_bits[6], 2)

    # Decode PID byte
    pid = pid_byte

    # Decode Data bytes
    data = []
    for byte in data_bytes:
        data.append(chr(byte))
    tmp = "\nDecoded FRMR Frame:\n" +  \
          f"Control: NS={ns}, NR={nr}, PF={pf_bit}\n" + \
          f"PID: {pid}\n" + \
          f"Data: {''.join(data)}\n"

    logger.warning(f"FRMR received: NS={ns} NR={nr} PF={pf_bit} PID={pid} data={''.join(data)!r}")
    return tmp.encode('ASCII', 'ignore')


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
            logger.error(f'AX.25 encoding: no call set (call={self.call!r}, call_str={self.call_str!r})')
            raise AX25EncodingERROR()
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

    def validate(self):
        """
        :return: bool
        """
        if 2 > len(self.call) > 6:    # Calls like CQ or ID
            # print(f'Call validator: Call length - {self.call}')
            logger.debug(f'Call validator: call length - {self.call}')
            return False
        """
        if not self.call.isascii():
            logger.error('Call validator: Call.isascii()')
            return False
        """
        if 0 > self.ssid > 15:
            # print(f'Call validator: SSID - {self.ssid}')
            logger.debug(f'Call validator: SSID - {self.ssid}')
            return False
        for c in self.call:
            if not any((c.isupper(), c.isdigit())):
                # print(f'Call validator: CAll-Format - {self.call} -')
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
        elif self.flag in ['SABM', 'DISC', 'DM', 'UA', 'FRMR', 'UI', 'TEST', 'XID']:
            ret = ret[:-2] + '11'
            if self.flag == 'SABM':
                ret = '001' + ret[3] + '11' + ret[-2:]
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
                else:
                    raise AX25DecodingERROR(reason=f'unknown U frame control byte {hex(in_byte)}')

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

    def FRMRcByte(self):
        self.hex = hex(0x97)
        self.type = 'U'
        self.flag = 'FRMR'
        # self.pf = True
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
            if bi[2:5] in ['01', '10']:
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
_EAX_S_FLAGS = ('RR', 'RNR', 'REJ', 'SREJ')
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
        pf = bool(b1 & 0x01)
        nr = b1 >> 1
        view = dict(modulo=128, pf=pf, nr=nr, ns=-1, ctl_hex=f'0x{b0:02x}{b1:02x}',
                    pid_hex='0x0', pid_flag='', payload=b'', payload_len=0, netrom_cfg={})
        if not b0 & 0x01:                       # I frame: N(S) 0 | N(R) P
            if len(raw) < ctl_index + 3:
                return None
            if raw[ctl_index + 2] not in _KNOWN_PIDS and b1 in _KNOWN_PIDS:
                return None
            pid = PIDByte()
            pid.decode(raw[ctl_index + 2])
            payload = raw[ctl_index + 3:]
            view.update(type='I', flag='I', ns=b0 >> 1, pid_hex=hex(pid.hex), pid_flag=str(pid.flag),
                        payload=payload, payload_len=len(payload),
                        mon_str=f'I{nr},{b0 >> 1}' + bl2str(pf))
            if pid.hex == 0xCF:
                try:
                    view['netrom_cfg'] = NetRom_decode_I(ax25_payload=bytearray(payload))
                except Exception:   # noqa: shown as binary, like the modulo-8 path
                    view['netrom_cfg'] = {}
            return view
        if b0 & 0x03 == 0x01:                   # S frame: 0000 SS01 | N(R) P/F
            if b0 & 0xF0 or len(raw) != ctl_index + 2:
                return None
            flag = _EAX_S_FLAGS[(b0 >> 2) & 0x03]
            view.update(type='S', flag=flag, mon_str=f'{flag}{nr}' + bl2str(pf))
            return view
    except Exception as ex:     # noqa: a monitor helper must never break the RX path
        logger.debug(f'EAX view: {ex}')
    return None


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
        return conf

    def _get_frame_conf(self):

        return copy.deepcopy(dict(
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

            netrom_cfg=self._netrom_cfg,

            rx_time=self.rx_time,
        ))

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

    def decode_ax25frame(self, raw_data=b''):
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
        # Dec C-Byte
        try:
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
            except Exception as e:
                NetRomDecodingERROR(ax25_frame_conf=self.get_frame_conf(), e_text=f"{e}")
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
                NetRomDecodingERROR(ax25_frame_conf=self.get_frame_conf(), e_text=f"{e}")
            return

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
        # Encode Address Fields
        try:
            self.to_call.enc_call()
        except AX25EncodingERROR:
            raise AX25EncodingERROR()
        try:
            self.from_call.enc_call()
        except AX25EncodingERROR:
            raise AX25EncodingERROR()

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
                raise AX25EncodingERROR()
            self.data_bytes += station.hex_str
        self._digi_set_h_bits()
        # C Byte
        self.ctl_byte.enc_cbyte()
        self.data_bytes += format_hexstr(self.ctl_byte.hex).encode()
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
            self.data_len = len(self.payload)
            self.data_bytes += self.payload
        if not self._validate():
            logger.error(f'AX.25 encoding: frame invalid: {self._validate_err} '
                         f'({self.from_call.call_str}>{self.to_call.call_str})')
            raise AX25EncodingERROR
        # Build address UID
        self._build_uid(dec=False)
        # NET/ROM content of own frames for the monitor (TX was shown as <BIN> before)
        self._decode_netrom()
        self._set_rbit_hints()     # digipeated foreign frames keep their reserved bits
        # Replace Kiss Flags with Kiss ESC ( C0 > DB DC )
        # self.hexstr = arschloch_kiss_frame(self.hexstr)

    def _validate(self):
        """
        :return: bool
        """
        # the reason is kept in self._validate_err; decode/encode log or raise it once
        self._validate_err = ''
        if 256 < len(self.data_bytes) < 15:
            self._validate_err = f'length {len(self.data_bytes)}'
            return False
        if not self.from_call.validate():
            self._validate_err = 'from call'
            return False
        if not self.to_call.validate():
            self._validate_err = 'to call'
            return False
        for ca in self.via_calls:
            if not ca.validate():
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
        """
        if h_bit_enc:
            self._set_check_h_bits(dec=False)
        for ca in self.via_calls:
            """ C-Bit = H-Bit in Digi Address Space """
            if (not ca.c_bit and not ca.call_str == call) and h_bit_enc:
                ca.c_bit = True
            if not ca.c_bit and ca.call_str == call:
                if h_bit_enc:
                    ca.c_bit = True
                    self.encode_ax25frame(digi=True)    # TODO !!! Double encoding ??
                return True
        return False

    def short_via_calls(self, call: str):
        ind = 0
        search_ind = 0
        for el in self.via_calls:
            if call in el.call_str:
                search_ind = int(ind)
                ind += 1
            else:
                ind += 1
        if search_ind:
            self.via_calls = self.via_calls[search_ind:]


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
