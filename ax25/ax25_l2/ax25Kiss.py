"""
KISS / SMACK codec of the KISS ports (KISS-TCP, serial, AXIP, AX25 kernel) and the TNC2 emulator.
Idea from: https://github.com/ampledata/kiss
Specs: doc-other/specs/KISS-AX25.pdf (KISS), doc-other/specs/SMACK.DOC (SMACK 1.0).
Multi channel TNCs (KISS channels 1-15) have their own port type (ax25Port_MultiCH_TNC).
"""
from ax25.ax25_l2.ax25dec_enc import bytearray2hexstr
import logging

from cfg.constant import TNC_KISS_CMD, TNC_KISS_CMD_END
from cfg.logger_config import logger
from cfg.log_helpers import fmt_hex, log_throttled
from ax25 import crc_x25, crc16_arc

# SMACK CRC (SMACK 1.0, DL5UE/DK5SG; doc-other/specs/SMACK.DOC): CRC16 x^16+x^15+x^2+1, reflected, initial value 0,
# over the command byte and the data, appended low byte first (= CRC-16/ARC, check 0xBB3D)
# K10: PoPT used CRC-CCITT (0x1021, init 0xFFFF) before, which no SMACK TNC computes.
crc16_smack = crc16_arc
from ax25.ax25_l2.kiss_const import SMACK_MODES  # noqa: F401,E402 (old name kept)


##############################################
# KISS
DATA_FRAME_0  = b'\x00'     # Channel 0
#DATA_FRAME_1  = b'\x10'     # Channel 1
#DATA_FRAME_2  = b'\x20'     # Channel 2
#DATA_FRAME_3  = b'\x30'     # Channel 3
#DATA_FRAME_4  = b'\x40'     # Channel 4
#DATA_FRAME_5  = b'\x50'     # Channel 5
#DATA_FRAME_6  = b'\x60'     # Channel 6
#DATA_FRAME_7  = b'\x70'     # Channel 7
KISS_CHANNEL_TAB = {
    0: b'\x00',
    1: b'\x10',
    2: b'\x20',
    3: b'\x30',
    4: b'\x40',
    5: b'\x50',
    6: b'\x60',
    7: b'\x70',
}
##############################################
# SMACK
SMACK_FRAME_0 = b'\x80'       # SMACK Channel 0
# SMACK_FRAME_1 = b'\x90'       # SMACK Channel 1
# SMACK_FRAME_2 = b'\xa0'       # SMACK Channel 2
# SMACK_FRAME_3 = b'\xb0'       # SMACK Channel 3
# SMACK_FRAME_4 = b'\xc0'       # SMACK Channel 4
# SMACK_FRAME_5 = b'\xd0'       # SMACK Channel 5
# SMACK_FRAME_6 = b'\xe0'       # SMACK Channel 6
# SMACK_FRAME_7 = b'\xf0'       # SMACK Channel 7
##############################################
# TNC-EMU / RX-CMDs
TNC_EMU_DC1_CMD         = b'\x11'           # <- DC1 (prevents XOFF lockup)
TNC_EMU_CAN_CMD         = b'\x18'           # <- CAN (clears out the garbage)
TNC_EMU_ESC_CMD         = b'\x1b'           # <- ESC (command mode)
TNC_EMU_KISS_CMD        = b'@K\r'           # <- change to KISS-MODE
TNC_EMU_KISS_CMD_03     = b'\xff\x03'       # <- change to KISS-MODE ???
TNC_EMU_KISS_END_CMD    = b'\xff\x00'       # <- ends KISS-MODE ???
TNC_EMU_KISS_END_CMD_C0 = b'\xc0\xff\xc0'   # <- ends KISS-MODE
##############################################
# ESC & END Flags
FEND  = b'\xC0'
FESC  = b'\xDB'
TFEND = b'\xDC'
TFESC = b'\xDD'

FESC_TFEND = b''.join([FESC, TFEND])    # "FEND is sent as FESC, TFEND"  /  0xC0 is sent as 0xDB 0xDC
FESC_TFESC = b''.join([FESC, TFESC])    # "FESC is sent as FESC, TFESC"  /  0xDB is sent as 0xDB 0xDD
##############################################
# KISS Data Frame CH 0
KISS_DATA_FRAME             = lambda inp, channel: FEND + KISS_CHANNEL_TAB[channel] + inp + FEND
# KISS_DATA_FRAME_0           = lambda inp: FEND + DATA_FRAME_0 + inp + FEND
#############################
KISS_TXD   = lambda tnc_ch: FEND + int(tnc_ch * 16 + 1).to_bytes(1, 'big')
KISS_PERS  = lambda tnc_ch: FEND + int(tnc_ch * 16 + 2).to_bytes(1, 'big')
KISS_SLOT  = lambda tnc_ch: FEND + int(tnc_ch * 16 + 3).to_bytes(1, 'big')
KISS_TAIL  = lambda tnc_ch: FEND + int(tnc_ch * 16 + 4).to_bytes(1, 'big')
KISS_DUPL  = lambda tnc_ch: FEND + int(tnc_ch * 16 + 5).to_bytes(1, 'big')
KISS_TXD_K  = b'\xC0\x01'
KISS_PERS_K = b'\xC0\x02'
KISS_SLOT_K = b'\xC0\x03'
KISS_TAIL_K = b'\xC0\x04'
KISS_DUPL_K = b'\xC0\x05'
# R42 U2c: the command prompt a KISS TNC answers to text outside a frame (Dire Wolf on KISS TCP answers the TNC init
# string with it, on each connect). Known and harmless: DEBUG, not 'no KISS frame'
TNC_TEXT_PROMPT = b'cmd:'


def is_text_prompt(inp) -> bool:
    """ only the TNC command prompt ('cmd:') and line ends: the answer to an init string, nothing else """
    data = bytes(inp or b'')
    return TNC_TEXT_PROMPT in data and not data.replace(TNC_TEXT_PROMPT, b'').strip(b'\r\n \x00')


##############################################
# Linux ax25Kernel-DEV Data Frame CH 0
AX25KERNEL_DATA_FRAME_0     = lambda inp: DATA_FRAME_0 + inp




class Kiss:
    def __init__(self, port_cfg: dict):
        self.protocol_name =    'KISS'

        self.is_enabled         = port_cfg.get('parm_kiss_is_on',      True)
        self.set_param          = port_cfg.get('parm_set_kiss_param',  True)
        self._send_init_cmd     = port_cfg.get('parm_kiss_send_init',  True)
        self._send_end_cmd      = port_cfg.get('parm_kiss_send_close', True)

        self._port_id           = port_cfg.get('parm_PortNr', -1)
        self.no_kiss_frames     = 0     # L14: data that is no KISS frame (device not in KISS mode?), for the port
        # TNC Modes (KISS(+x-25 crc), SMACK)
        #self._multi_ch          = port_cfg.get('parm_kiss_multi_ch', False)
        self._tnc_ch            = port_cfg.get('parm_kiss_channel', 0)

        self._fcs_mode          = port_cfg.get('parm_kiss_fcs_mode', 'off') # 'on', 'off', 'auto'
        #
        self._no_crc_count      = 0
        self._crc_ok_count      = 0         # 'auto': consecutive matching CRCs (K4)
        # SMACK (G3): 'auto' = send with CRC after the first valid SMACK frame (SMACK 1.0, as before),
        # 'on' = the host sends with CRC from the start (starts SMACK at a waiting TNC), 'off' = never send with CRC
        self._smack_mode        = self._smack_mode_cfg(port_cfg)
        self._is_smack          = self._smack_mode == 'on'
        # TNC EMU Ctrl
        self._is_tnc_emu        = False
        self._is_tnc_emu_esc    = False
        self._is_tnc_emu_kiss   = False
        # CFG Flags
        start_cmd = port_cfg.get('parm_kiss_init_cmd',  [(TNC_KISS_CMD, True)])
        end_cmd   = port_cfg.get('parm_kiss_end_cmd', [(TNC_KISS_CMD_END, False)])
        if type(start_cmd) is not list:
            """ Convert old CFG """
            cr = b'\r' in start_cmd
            if cr:
                cmd = start_cmd[:-1]
            else:
                cmd = start_cmd
            start_cmd = [(cmd, cr)]
        if type(end_cmd) is not list:
            """ Convert old CFG """
            cr = b'\r' in end_cmd
            if cr:
                cmd = end_cmd[:-1]
            else:
                cmd = end_cmd
            end_cmd = [(cmd, cr)]

        start_cmd = self._drop_hostmode_start(start_cmd, port_cfg.get('parm_PortNr', -1))
        self._START_TNC_KISS = self._build_tnc_cmds(start_cmd)
        self._END_TNC_KISS   = self._build_tnc_cmds(end_cmd)

        # SET TNC-Parameter (KISS_TXD() & co. already start with FEND - one FEND per frame, no empty frame before)
        # G3: values are clamped to one byte (M5, WARNING instead of ValueError) and FEND/FESC are escaped (S1)
        from ax25.ax25_ports.port_limits import KISS_DEFAULTS as KD
        self._txd_frame    = self._param_frame(KISS_TXD,  port_cfg, 'parm_kiss_TXD', KD['parm_kiss_TXD'])
        self._pers_frame   = self._param_frame(KISS_PERS, port_cfg, 'parm_kiss_Pers', KD['parm_kiss_Pers'])
        self._slot_frame   = self._param_frame(KISS_SLOT, port_cfg, 'parm_kiss_Slot', KD['parm_kiss_Slot'])
        self._tail_frame   = self._param_frame(KISS_TAIL, port_cfg, 'parm_kiss_Tail', KD['parm_kiss_Tail'])
        self._duplex_frame = self._param_frame(KISS_DUPL, port_cfg, 'parm_kiss_F_Duplex', KD['parm_kiss_F_Duplex'])

        # one INFO line (TXD/Pers/... are in the port init line), TNC commands at DEBUG
        fcs_note = ' (Direwolf default)' if port_cfg.get('parm_kiss_fcs_mode', 'auto') == 'off' else ''
        # DIREWOLF-74: a codec only (the TNC2 emulator, built new at each client) sends nothing - DEBUG there
        log = logger.info if port_cfg.get('parm_kiss_log_init', True) else logger.debug
        log(f"Port {self._port_id}: KISS init, enabled={self.is_enabled}, tnc_ch={self._tnc_ch}, "
            f"fcs={self._fcs_mode.upper()}{fcs_note}, smack={self._smack_mode}, set_params={self.set_param}")
        logger.debug(f"Port {self._port_id}: KISS start_cmd={self._START_TNC_KISS} end_cmd={self._END_TNC_KISS}")

    def reset_link(self):
        """ X3b: a new device link (restart): SMACK starts again as configured (S10) """
        self._is_smack = self._smack_mode == 'on'

    ######################################################################
    def _smack_mode_cfg(self, port_cfg: dict) -> str:
        mode = str(port_cfg.get('parm_kiss_smack', 'auto')).strip().lower()
        if mode not in SMACK_MODES:
            logger.warning(f"Port {self._port_id}: KISS parm_kiss_smack={mode!r} unknown, using 'auto'")
            return 'auto'
        return mode

    def _param_value(self, port_cfg: dict, key: str, default: int) -> int:
        """ One KISS parameter as int within PORT_LIMITS (one byte). Out of range or not a number:
            WARNING and clamp / default, the port still starts (M5) """
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        low, high = PORT_LIMITS.get(key, (0, 255))
        raw = port_cfg.get(key, default)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            logger.warning(f"Port {self._port_id}: KISS {key}={raw!r} is not a number, using {default}")
            return default
        if value < low or value > high:
            clamped = min(high, max(low, value))
            logger.warning(f"Port {self._port_id}: KISS {key}={value} out of range {low}-{high}, using {clamped}")
            return clamped
        return value

    def _param_frame(self, head, port_cfg: dict, key: str, default: int) -> bytes:
        """ FEND, command byte, escaped value, FEND (S1: 0xC0 and 0xDB must not go out raw) """
        return head(self._tnc_ch) + self._escape(bytes([self._param_value(port_cfg, key, default)])) + FEND

    ######################################################################
    @staticmethod
    def _drop_hostmode_start(cmd_list: list, port_id):
        """ H1: 'JHOST1' switches a TheFirmware TNC into WA8DED host mode, it reads every following KISS frame
            as host mode block afterwards (permanent desync). It never belongs into a KISS start sequence. """
        res = []
        for cmd, cr in cmd_list:
            if b'JHOST1' in bytes(cmd):
                logger.warning(f"Port {port_id}: KISS start command {bytes(cmd)} skipped: JHOST1 switches the TNC "
                               f"into WA8DED host mode, not into KISS")
                continue
            res.append((cmd, cr))
        return res

    @staticmethod
    def _build_tnc_cmds(cmd_list: list):
        """ The CR flag gives the one CR of a command (spec foreign_protocols_kiss.md K7). The default command
            TNC_KISS_CMD already ends in CR and is stored that way in configs: it got a second CR
            (1B 40 4B 0D 0D, spec check S3); a CR on an empty line sends a line on air in terminal mode. """
        res = bytearray()
        for cmd, cr in cmd_list:
            cmd = bytes(cmd)
            if cr and not cmd.endswith(b'\r'):
                cmd += b'\r'
            res += cmd
        return res

    ######################################################################
    def set_all_parameter(self):
        if not self.set_param:
            logger.debug("Kiss: KISS parameters off (parm_set_kiss_param)")
            return b''
        return b''.join([
            self._txd_frame,
            self._pers_frame,
            self._slot_frame,
            self._tail_frame,
            self._duplex_frame,
        ])

    def access_frames(self, pers: int, slot: int) -> bytes:
        """ persistence and slot time only (DAMA slave, PLAN_PROTOKOLL P7d: 255/0 while a master is active,
            the port values again afterwards). b'' when the port does not set TNC parameters. """
        if not self.set_param:
            return b''
        return b''.join([
            KISS_PERS(self._tnc_ch) + self._escape(bytes([max(0, min(255, int(pers)))])) + FEND,
            KISS_SLOT(self._tnc_ch) + self._escape(bytes([max(0, min(255, int(slot)))])) + FEND,
        ])

    def set_all_parameter_ax25kernel(self):
        if not self.set_param:
            logger.debug("Kiss: KISS parameters off (parm_set_kiss_param)")
            return []
        # the kernel (mkiss) escapes itself: raw bytes without FEND here (G3 S1)
        return [self._unescape(frame[1:-1]) for frame in (
            self._txd_frame,
            self._pers_frame,
            self._slot_frame,
            self._tail_frame,
            self._duplex_frame,
        )]

    ######################################################################
    def _dec_tnc_emu_parameter(self, inp: bytes):
        if not all((self._is_tnc_emu, self._is_tnc_emu_kiss)):
            # Fehlerjagd R42 A3: on a normal KISS port this is a TNC echoing our parameter frames (some do it
            # for each frame sent): two unthrottled WARNINGs + INFO each time before. Nothing to do: DEBUG,
            # one throttled line per port.
            log_throttled(logger, logging.DEBUG, ('kiss_param_echo', self._port_id),
                          f"Port {self._port_id}: KISS parameter frame from the TNC ignored (echo?)")
            logger.debug(f"Port {self._port_id}: KISS parameter frame > {bytes(inp[:16]).hex()}")
            return

        if inp.startswith(KISS_TXD_K):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) TXD > {inp}")
            try:
                logger.info(f"Kiss: TNC-CMD received (TNC-EMU) TXD: {inp[2]}")
            except (SyntaxError, IndexError):
                pass
        elif inp.startswith(KISS_PERS_K):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) PERS > {inp}")
            try:
                logger.info(f"Kiss: TNC-CMD received (TNC-EMU) PERS: {inp[2]}")
            except (SyntaxError, IndexError):
                pass
        elif inp.startswith(KISS_SLOT_K):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) SLOT > {inp}")
            try:
                logger.info(f"Kiss: TNC-CMD received (TNC-EMU) SLOT: {inp[2]}")
            except (SyntaxError, IndexError):
                pass
        elif inp.startswith(KISS_TAIL_K):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) TAIL > {inp}")
            try:
                logger.info(f"Kiss: TNC-CMD received (TNC-EMU) TAIL: {inp[2]}")
            except (SyntaxError, IndexError):
                pass
        elif inp.startswith(KISS_DUPL_K):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) F-Duplex > {inp}")
            try:
                logger.info(f"Kiss: TNC-CMD received (TNC-EMU) F-Duplex: {inp[2]}")
            except (SyntaxError, IndexError):
                pass

    ######################################################################
    def unknown_kiss_frame(self, inp: bytes):
        if not self.is_enabled:
            return inp
        if inp.startswith(FEND + DATA_FRAME_0):
            return False
        if not inp.startswith(FEND) and is_text_prompt(inp):
            logger.debug(f"Kiss: TNC command prompt ignored > {bytes(inp[:80])}")
            return True
        if not inp.startswith(FEND) and len(inp) > 3:
            # U2c B2: one WARNING per minute (a talking TNC or a wrong device sends a lot), bytes only at DEBUG
            self.no_kiss_frames += 1
            log_throttled(logger, logging.WARNING, ('kiss_no_frame', id(self)),
                          f"Kiss: no KISS frame ({len(inp)} bytes) - device not in KISS mode or wrong device?")
            logger.debug(f"Kiss: NO KISS Frame > {inp[:400]}")
            return True
        if inp.startswith(TNC_EMU_DC1_CMD):
            # SECURITY Härte R40 SOLL-2: a client can send this endlessly: throttled, its bytes only at DEBUG
            log_throttled(logger, logging.INFO, ('kiss_tnc_cmd', id(self), 'DC1'),
                          "Kiss: TNC-CMD received (TNC-EMU) DC1 (prevents XOFF lockup)")
            logger.debug(f"Kiss: TNC-CMD DC1 > {inp[:64]}")
            self._is_tnc_emu      = True
            self._is_tnc_emu_esc  = False
            self._is_tnc_emu_kiss = False
            return True
        if inp.startswith(TNC_EMU_CAN_CMD):
            log_throttled(logger, logging.INFO, ('kiss_tnc_cmd', id(self), 'CAN'),
                          "Kiss: TNC-CMD received (TNC-EMU) CAN (clears out the garbage)")
            logger.debug(f"Kiss: TNC-CMD CAN > {inp[:64]}")
            self._is_tnc_emu      = True
            self._is_tnc_emu_esc  = False
            self._is_tnc_emu_kiss = False
            return True
        if inp.startswith(TNC_EMU_ESC_CMD):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) ESC (command mode)> {inp}")
            self._is_tnc_emu      = True
            self._is_tnc_emu_esc  = True
            self._is_tnc_emu_kiss = False
            return True
        if any((inp.startswith(TNC_EMU_KISS_END_CMD), inp.startswith(TNC_EMU_KISS_END_CMD_C0))):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) KISS-MODE-END> {inp}")
            self._is_tnc_emu      = True
            self._is_tnc_emu_esc  = False
            self._is_tnc_emu_kiss = False
            return True
        if any((inp.startswith(TNC_EMU_KISS_CMD), inp.startswith(TNC_EMU_KISS_CMD_03))):
            logger.info(f"Kiss: TNC-CMD received (TNC-EMU) KISS-MODE-START> {inp}")
            if not self._is_tnc_emu_esc and not inp.startswith(TNC_EMU_KISS_CMD_03):
                logger.warning(f"Kiss: TNC-CMD received (TNC-EMU) KISS-MODE-START missing TNC-ESC-CMD> {inp}")
            self._is_tnc_emu      = True
            self._is_tnc_emu_esc  = False
            self._is_tnc_emu_kiss = True
            return True
        if inp.startswith(FEND + DATA_FRAME_0 + FEND):
            logger.warning(f"Kiss: Empty KISS Frame > {inp}")
            return True
        if any((
                inp.startswith(KISS_TXD_K),
                inp.startswith(KISS_PERS_K),
                inp.startswith(KISS_SLOT_K),
                inp.startswith(KISS_TAIL_K),
                inp.startswith(KISS_DUPL_K),
        )) and inp.endswith(FEND):
            self._dec_tnc_emu_parameter(inp)
            return True
        if inp.startswith(FEND) and inp.endswith(FEND) and len(inp) > 2:
            # if inp.startswith(FEND + DATA_FRAME_1):
            if int(inp[1] / 16) in range(1, 8):
                # N4: the parameter channel (_tnc_ch) stays, a foreign channel's frame does not change it
                # K1 (log check R27): one line per port, channel and minute, no raw frame in the main log
                ch = int(inp[1] / 16)
                log_throttled(logger, logging.WARNING, ('kiss_foreign_ch', self._port_id, ch),
                              f"Port {self._port_id}: KISS frame for TNC channel {ch} on a single channel port, "
                              f"ignored ({len(inp)} bytes)")
                logger.debug(f"Port {self._port_id}: KISS frame TNC channel {ch}: {bytes(inp[:40]).hex()}")
                return True
            # if inp.startswith(FEND + SMACK_FRAME_0):
            if int(inp[1] / 16) in range(8, 16):
                # K5: not decodable (bad SMACK CRC, parameter echo): no mode switch here, only a valid
                # SMACK frame switches (decode_tnc_multi_ch)
                # K1 (log check R27): throttled per port and command byte, raw frame only shortened at DEBUG
                log_throttled(logger, logging.WARNING, ('kiss_undecodable', self._port_id, inp[1]),
                              f"Port {self._port_id}: KISS frame not decodable, command byte 0x{inp[1]:02x}, "
                              f"ignored ({len(inp)} bytes)")
                logger.debug(f"Port {self._port_id}: KISS frame not decodable: {bytes(inp[:40]).hex()}")
                return True
            log_throttled(logger, logging.WARNING, ('kiss_unknown_frame', self._port_id),
                          f"Port {self._port_id}: unknown KISS frame, command byte 0x{inp[1]:02x}, "
                          f"ignored ({len(inp)} bytes)")
            logger.debug(f"Port {self._port_id}: unknown KISS frame: {bytes(inp[:40]).hex()}")
            return True
        return False

    #############################################################
    # CRC
    @staticmethod
    def _get_crc(de_kissed_frame: bytes):
        crc = de_kissed_frame[-2:]
        crc = int(bytearray2hexstr(crc[::-1]), 16)
        pack = de_kissed_frame[:-2]
        calc_crc = crc_x25(pack)
        return pack, crc, calc_crc

    @staticmethod
    def _get_smack_crc(de_kissed_frame: bytes):
        """ de_kissed_frame: command byte + data + CRC (low, high), already un-escaped """
        if len(de_kissed_frame) < 3:
            return de_kissed_frame, 0, -1

        crc_received = int.from_bytes(de_kissed_frame[-2:], 'little')
        pack = de_kissed_frame[:-2]
        calc_crc = crc16_smack(bytes(pack))
        return pack, crc_received, calc_crc

    @staticmethod
    def _unescape(data: bytes):
        return data.replace(FESC_TFEND, FEND).replace(FESC_TFESC, FESC)

    @staticmethod
    def _escape(data: bytes):
        return data.replace(FESC, FESC_TFESC).replace(FEND, FESC_TFEND)

    #############################################################
    # KISS it
    def decode_tnc_multi_ch(self, inp: bytes):
        """
        Code from: https://github.com/ampledata/kiss
        Escape special codes, per KISS spec.
        "If the FEND or FESC codes appear in the data to be transferred, they
        need to be escaped. The FEND code is then sent as FESC, TFEND and the
        FESC is then sent as FESC, TFESC."
        - http://en.wikipedia.org/wiki/KISS_(TNC)#Description
        """
        if not self.is_enabled:
            return inp, 0       # callers unpack (frame, channel) - a bare frame raised ValueError
        if len(inp) < 3:
            return None, None
        if not inp.endswith(FEND):
            return None, None
        if not inp.startswith(FEND):
            return None, None
        # K2: several FENDs in a row are allowed between frames ("C0 C0 00 ..."); they delimit empty frames
        body = bytes(inp).strip(FEND)
        if not body:
            return None, None
        cmd = body[0]
        if cmd == FESC[0]:
            # escaped command byte: SMACK channel 4 (0xC0) needs FESC TFEND
            cmd = self._unescape(body[:2])[0]
        if cmd & 0x0F:
            # No KISS-Data Frame: parameter echo, G8BPQ multi-drop ack ($xC) / poll ($xE) (K11, not supported)
            if (cmd & 0x0F) in (0x0C, 0x0E):
                logger.debug(f"De-Kiss: G8BPQ multi-drop frame 0x{cmd:02x} not supported, ignored")
            else:
                logger.debug(f"De-Kiss: No KISS/SMACK-Data Frame: 0x{cmd:02x} > {inp.hex()}")
            return None, None

        if not cmd & 0x80:
            # KISS
            tnc_ch = cmd >> 4
            # Escape KISS
            return self._do_kiss_crc_in_packet(self._unescape(body)), tnc_ch

        # SMACK: bit 7 of the command byte = data frame with CRC, channel in bits 4-6.
        # The CRC is checked after un-escaping (SMACK 1.0, chapter 4).
        tnc_ch = (cmd >> 4) & 0x07
        frame  = self._do_smack_crc_in_packet(self._unescape(body))
        if frame is not None and not self._is_smack and self._smack_mode == 'auto':
            # SMACK 1.0: the host sends with CRC as soon as it received the first valid CRC frame,
            # only a reset ends that (K2/K8: only a *valid* SMACK frame switches)
            logger.info(f"Port {self._port_id}: SMACK frame received, sending with CRC from now on")
            self._is_smack = True
        return frame, tnc_ch

    def de_kiss_ax25kernel(self, inp: bytes):
        """
        Code from: https://github.com/ampledata/kiss
        Escape special codes, per KISS spec.
        "If the FEND or FESC codes appear in the data to be transferred, they
        need to be escaped. The FEND code is then sent as FESC, TFEND and the
        FESC is then sent as FESC, TFESC."
        - http://en.wikipedia.org/wiki/KISS_(TNC)#Description
        """
        if not self.is_enabled:
            return inp
        if len(inp) < 2:
            return None
        if inp[0] & 0x8F:
            # not a data frame (command byte) or no KISS channel 0-7
            return None
        if inp[0] >> 4:
            logger.warning(f"De-Kiss ax25Kernel: Receiving packet on TNC Channel: {inp[0] >> 4} ")
        # K9: the kernel (mkiss) does the KISS escaping itself and delivers <KISS byte><AX.25 frame>;
        # _do_kiss_crc_in_packet() strips the KISS byte (before: it got inp[1:] and stripped one more byte)
        return self._do_kiss_crc_in_packet(bytes(inp))

    def _do_kiss_crc_in_packet(self, org_pack: bytes):
        if self._fcs_mode == 'off':
            return org_pack[1:]

        pack, recv_crc, calc_crc = self._get_crc(org_pack)
        if recv_crc == calc_crc:
            if self._fcs_mode == 'auto':
                # K4: a single matching CRC can be chance (1:65536) - switch for good after 3 in a row only
                self._crc_ok_count += 1
                self._no_crc_count  = 0
                if self._crc_ok_count >= 3:
                    logger.info(f"KISS CRC OK → using KISS | Port {self._port_id}")
                    self._fcs_mode = 'on'
            return pack[1:]

        if self._fcs_mode == 'auto':
            logger.info("KISS CRC failed → no valid mode")
            self._crc_ok_count = 0
            self._no_crc_count += 1
            if self._no_crc_count > 3:
                self._fcs_mode = 'off'
            return org_pack[1:]

        logger.warning(f"KISS CRC failed | Port {self._port_id}")
        return org_pack[1:]

    def _do_smack_crc_in_packet(self, org_pack: bytes):
        # SMACK
        pack, crc, calc_crc = self._get_smack_crc(org_pack)
        if crc == calc_crc:
            return pack[1:]

        logger.debug(f"Port {self._port_id}: SMACK CRC mismatch, frame={crc} calc={calc_crc}, "
                     f"len {len(org_pack)}, hex {fmt_hex(org_pack)}")
        return None

    ######################################################
    def encode_tnc(self, inp: bytearray, tnc_channel=0):
        if not self.is_enabled:
            return inp

        if self._is_smack:
            # SMACK 1.0: CRC16 over command byte + data, low byte first, then the usual KISS escaping
            # (K8/K10: before, CRC-CCITT of the data only, .to_bytes() on bytes -> AttributeError, no escaping)
            cmd = bytes([0x80 | ((tnc_channel & 0x07) << 4)])
            block = cmd + bytes(inp)
            return FEND + self._escape(block + crc16_smack(block).to_bytes(2, 'little')) + FEND

        if self._fcs_mode == 'on':
            # K3: crc_x25() returns int; the CRC covers the command byte like on receive (_get_crc)
            inp = bytes(inp) + crc_x25(KISS_CHANNEL_TAB[tnc_channel] + bytes(inp)).to_bytes(2, 'little')

        return KISS_DATA_FRAME(self._escape(bytes(inp)), tnc_channel)

    def kiss_ax25kernel(self, inp: bytearray):
        """
        Code from: https://github.com/ampledata/kiss
        Recover special codes, per KISS spec.
        "If the FESC_TFESC or FESC_TFEND escaped codes appear in the data received,
        they need to be recovered to the original codes. The FESC_TFESC code is
        replaced by FESC code and FESC_TFEND is replaced by FEND code."
        - http://en.wikipedia.org/wiki/KISS_(TNC)#Description
        """
        if not self.is_enabled:
            return inp

        if self._fcs_mode == 'on':
            # K3: crc_x25() returns int
            inp = bytes(inp) + crc_x25(DATA_FRAME_0 + bytes(inp)).to_bytes(2, 'little')
        # K9: no escaping - the kernel KISS driver (mkiss) escapes itself
        return AX25KERNEL_DATA_FRAME_0(bytes(inp))


    #############################################################################
    def device_end(self):
        if not self._send_end_cmd:
            logger.debug("Kiss: KISS end command off (parm_kiss_send_close)")
            return b''
        # return b''.join([self.FEND, self.RETURN, self.FEND])
        return self._END_TNC_KISS

    def device_start(self):
        if not self._send_init_cmd:
            logger.debug("Kiss: KISS init command off (parm_kiss_send_init)")
            return b''
        return self._START_TNC_KISS


class KissDeframer:
    """
    Stream framing for KISS byte streams (TCP, serial) - finding K1/K2/K6.
    A socket read or serial read is no frame boundary: one read may hold several frames, half a frame,
    or several FENDs in a row. feed() collects the bytes and returns the complete frames, each as
    FEND + body + FEND (still escaped, input for Kiss.decode_tnc_multi_ch()).
    Like the Linux mkiss driver every FEND ends a frame and starts the next one; empty frames
    (FEND FEND) are dropped. Bytes before the first FEND (TNC banner, echo of start commands) are
    collected as text (pop_text()).
    Review X3: since every FEND opens a frame, later plain text of the TNC (ESC commands, prompts)
    would come out as pseudo frame - "0..." or "P..." reads as data on channel 3/5. A body is only a
    frame if it is a KISS command of the right length or a data/SMACK frame that starts with an
    AX.25 address field; everything else is text.
    """
    MAX_FRAME = 4096        # longer without FEND: garbage, drop and wait for the next FEND
    MAX_TEXT  = 256

    def __init__(self):
        self._buf       = bytearray()
        self._in_frame  = False
        self._text      = bytearray()
        self.dropped    = 0

    def reset(self):
        self._buf.clear()
        self._text.clear()
        self._in_frame  = False

    def feed(self, data: bytes) -> list:
        frames = []
        if not data:
            return frames
        buf = self._buf
        buf += data
        while buf:
            if not self._in_frame:
                i = buf.find(0xC0)
                if i < 0:
                    self._add_text(buf)
                    buf.clear()
                    break
                if i:
                    self._add_text(buf[:i])
                del buf[:i + 1]
                self._in_frame = True
                continue
            j = buf.find(0xC0)
            if j < 0:
                if len(buf) > self.MAX_FRAME:
                    self.dropped += 1
                    buf.clear()
                    self._in_frame = False
                break
            if j:
                body = bytes(buf[:j])
                if self.is_kiss_body(body):
                    frames.append(FEND + body + FEND)
                else:
                    self._add_text(body)
            # the closing FEND opens the next frame
            del buf[:j + 1]
        return frames

    @staticmethod
    def is_kiss_body(body: bytes) -> bool:
        """ body = bytes between two FENDs, still escaped """
        head = body[:40].replace(FESC_TFEND, FEND).replace(FESC_TFESC, FESC)
        cmd = head[0]
        if cmd == 0xFF:
            return len(body) == 1                       # return from KISS
        low = cmd & 0x0F
        if low in (1, 2, 3, 4, 5):
            return len(head) == 2                       # parameter: command + one value byte
        if low in (0x06, 0x0C, 0x0E):
            return True                                 # set hardware, G8BPQ ack/poll (decoder ignores them)
        if low:
            return False
        # data (KISS 0x00-0x70) or SMACK (0x80-0xF0): at least address field (14) + control byte,
        # the address octets are shifted ASCII (bit 0 = 0) up to the last byte of the source address
        addr = head[1:]
        if len(addr) < 15:
            return False
        return not any(b & 0x01 for b in addr[:13])

    def _add_text(self, data):
        room = self.MAX_TEXT - len(self._text)
        if room > 0:
            self._text += data[:room]

    def pop_text(self) -> bytes:
        text = bytes(self._text)
        self._text.clear()
        return text
