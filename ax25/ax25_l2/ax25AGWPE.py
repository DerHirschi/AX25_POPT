"""
AGWPE TCP interface (public protocol description; own code): frame building and decoding for the AGWPE port
(ax25/ax25_ports/ax25Port_AGWPE_TCP.py). Every frame is a 36 byte header (AGW port, kind, PID, two calls, data
length little endian at offset 28) and the data.

PRIO 39 G4:
* parm_agw_port: -1 (default, as before G4) sends on AGW port 0 and takes 'K' frames of every AGW port;
  0..n sends on this AGW port and takes only its 'K' frames (a soundmodem with several radio channels:
  one PoPT port per channel).
* parm_agw_flow (default off, F5) with parm_agw_outstanding: the port stops handing frames to the server
  while the server reports that many frames or more still waiting on the AGW port ('y'). A server that never
  answers 'y' switches the flow control off (one warning).
* 'G' (port list) and 'g' (port capabilities) are logged in one line each; a parm_agw_port the server does
  not offer gives a warning.
"""
import time

from cfg.logger_config import logger

AGW_HEADER = 36
AGW_PORT_ALL = -1                   # parm_agw_port default: TX on AGW port 0, RX from every AGW port
AGW_OUTSTANDING_DEFAULT = 8
AGW_Y_POLL_S = 0.1                  # flow control: ask again for the outstanding frames at most this often
AGW_Y_SILENT_S = 5.0                # ... and give up the flow control after this long without any answer
                                    # (only a server that never answered 'y' on this connection, R40-A1)
AGW_Y_HOLD_POLL_S = 1.0             # a server that answered before and is silent now: hold, ask this often
AGW_Y_HOLD_MAX_S = 60.0             # ... at most this long, then the connection counts as hung and is opened anew
                                    # (spec finding S6: no hold without a limit; still no burst)
_AGW_BAUD = {0: 1200, 1: 2400, 2: 4800, 3: 9600}


def _limits(key: str) -> tuple:
    # one source with the config schema (G6); imported here: ax25_ports imports this module
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    return PORT_LIMITS[key]


def agw_port_of(port_cfg: dict) -> int:
    """ parm_agw_port as int: -1 (all, as before) or a port within PORT_LIMITS; anything else -> -1 """
    try:
        value = int(port_cfg.get('parm_agw_port', AGW_PORT_ALL))
    except (TypeError, ValueError):
        return AGW_PORT_ALL
    low, high = _limits('parm_agw_port')
    return value if max(0, low) <= value <= high else AGW_PORT_ALL


def agw_outstanding_of(port_cfg: dict) -> int:
    try:
        value = int(port_cfg.get('parm_agw_outstanding', AGW_OUTSTANDING_DEFAULT))
    except (TypeError, ValueError):
        return AGW_OUTSTANDING_DEFAULT
    low, high = _limits('parm_agw_outstanding')
    return min(max(value, low), high)


def _calls(raw: bytes):
    return (raw[8:18].rstrip(b'\x00').decode('ascii', errors='ignore'),
            raw[18:28].rstrip(b'\x00').decode('ascii', errors='ignore'))


class AGWPEHandler:
    def __init__(self, port_cfg, log_tag: str = ''):
        port_cfg = port_cfg or {}
        self.protocol_name = 'AGWPE'
        self.is_enabled     = True
        self.set_param      = True
        self._log_tag       = log_tag
        self.agw_port       = agw_port_of(port_cfg)
        self._agwpe_channel = max(0, self.agw_port)        # TX (and query) port
        call_from = 'PoPT-V2'[:9].ljust(10, '\x00')  # null-terminated + padded
        self._call_from = call_from.encode()[:10]
        self._app_name  = self._call_from  # App Name
        # flow control ('y')
        self.flow            = bool(port_cfg.get('parm_agw_flow', False))
        self.outstanding_max = agw_outstanding_of(port_cfg)
        self.outstanding     = 0         # last count from 'y' plus own 'K' frames since
        self._y_asked        = 0.0       # monotonic time of the last 'y' query
        self._y_unanswered   = 0.0       # first query without an answer since (0: none open)
        self._y_answered     = False     # the server answered 'y' on this connection at least once
        self._y_hold_logged  = False     # 'server silent, holding' logged for this silence
        self.server_hung     = False     # held AGW_Y_HOLD_MAX_S without an answer: the port opens the connection anew
        # what the server told
        self.server_ports    = None      # list of port names from 'G'
        self.port_missing    = None      # L9: (parm_agw_port, ports offered) when the server lacks that port
        self.port_info       = None      # dict from 'g'
        self.rx_other_port   = 0         # 'K' frames of other AGW ports, dropped

    # ================================================================== building
    def _frame(self, kind: str, data: bytes = b'', port: int = None) -> bytes:
        header = bytearray(AGW_HEADER)
        header[0] = self._agwpe_channel if port is None else port
        header[4] = ord(kind)
        header[8:18] = self._app_name
        header[18:28] = self._call_from
        header[28:32] = len(data).to_bytes(4, 'little')
        return bytes(header) + bytes(data)

    def _R_frame(self):
        """ 'R': version of the server """
        return self._frame('R')

    def _G_frame(self):
        """ 'G': list of the server's radio ports """
        return self._frame('G')

    def _g_frame(self):
        """ 'g': capabilities of the TX port (baud, TX delay, persistence ...) - logged only """
        return self._frame('g')

    def _k_frame(self):
        """ 'k': switch on the raw AX.25 frames ('K') of all ports (N1: no login, despite older notes) """
        return self._frame('k')

    def _y_frame(self):
        """ 'y': how many frames still wait for the air on the TX port """
        return self._frame('y')

    def _K_frame(self, ax25_frame: bytes):
        """ 'K': raw AX.25 frame; the data starts with the KISS port byte 0 """
        logger.debug(f"AGWPE TX: Port={self._agwpe_channel}, Kind=K, Len={len(ax25_frame) + 1}")
        return self._frame('K', b'\x00' + bytes(ax25_frame))

    def encode_tnc(self, ax25_frame: bytes):
        if self.flow:
            self.outstanding += 1        # until the next 'y' answer tells the real count
        return self._K_frame(ax25_frame)

    # ================================================================== flow control
    def tx_ready(self) -> bool:
        """ False while flow control is on and the server holds parm_agw_outstanding frames or more """
        return not self.flow or self.outstanding < self.outstanding_max

    def y_query_due(self, now: float = None) -> bool:
        """ flow control blocked: time for the next 'y'? A server that never answered 'y' on this connection
            gives the flow control up after AGW_Y_SILENT_S (it would block the port for ever). A server that
            answered before and is silent now (hangs, e.g. stopped) is held: the port keeps the frames and asks
            every AGW_Y_HOLD_POLL_S, so no burst goes out when it runs again (R40-A1, DIREWOLF>TNC-9). After
            AGW_Y_HOLD_MAX_S of that the connection counts as hung (server_hung): the port closes it and opens it
            anew; the frames stay in PoPT, the flow control stays on (spec finding S6) """
        if self.tx_ready():
            return False
        now = time.monotonic() if now is None else now
        if self._y_unanswered and now - self._y_unanswered >= AGW_Y_SILENT_S:
            if not self._y_answered:
                logger.warning(self._log_tag + f"AGWPE: the server does not answer 'y' (outstanding frames) for "
                                               f"{AGW_Y_SILENT_S:.0f} s - flow control off for this connection")
                self.flow = False
                return False
            if now - self._y_unanswered >= AGW_Y_HOLD_MAX_S:
                if not self.server_hung:
                    self.server_hung = True
                    logger.warning(self._log_tag + f"AGWPE: the server is silent for {AGW_Y_HOLD_MAX_S:.0f} s "
                                                   f"('y' answered before) - connection opened anew")
                return False
            if not self._y_hold_logged:
                self._y_hold_logged = True
                logger.warning(self._log_tag + f"AGWPE: the server is silent for {AGW_Y_SILENT_S:.0f} s "
                                               f"('y' answered before) - holding the frames")
            return now - self._y_asked >= AGW_Y_HOLD_POLL_S
        return now - self._y_asked >= AGW_Y_POLL_S

    def y_query(self, now: float = None) -> bytes:
        now = time.monotonic() if now is None else now
        self._y_asked = now
        if not self._y_unanswered:
            self._y_unanswered = now
        return self._y_frame()

    def reset_link(self):
        """ new connection to the server (device restart, X3b): nothing outstanding, nothing asked """
        self.outstanding = 0
        self._y_asked = 0.0
        self._y_unanswered = 0.0
        self._y_answered = False
        self._y_hold_logged = False
        self.server_hung = False

    # ================================================================== decoding
    def decode_tnc(self, raw: bytes):
        """ one AGWPE frame -> AX.25 bytes of a 'K' frame of our AGW port, else None (answers are taken in) """
        if len(raw) < AGW_HEADER:
            return None
        data_len = int.from_bytes(raw[28:32], 'little')
        if len(raw) != AGW_HEADER + data_len:
            logger.warning(self._log_tag + f"AGWPE RX {chr(raw[4])!r}: length mismatch: "
                                           f"got {len(raw)}, expected {AGW_HEADER + data_len}")
            return None
        kind, data = raw[4], raw[AGW_HEADER:]
        try:
            if kind == 0x4B:    # 'K'
                return self._dec_K_frame(raw, data)
            if kind == 0x79:    # 'y'
                self._dec_y_frame(data)
            elif kind == 0x52:  # 'R'
                self._dec_R_frame(data)
            elif kind == 0x47:  # 'G'
                self._dec_G_frame(data)
            elif kind == 0x67:  # 'g'
                self._dec_g_frame(raw[0], data)
            elif kind == 0x6B:  # 'k'
                logger.debug(self._log_tag + "AGWPE k: raw frames on")
        except Exception as e:
            logger.error(self._log_tag + f"AGWPE {chr(kind)!r} decode error: {e!r}")
        return None

    def _dec_K_frame(self, raw: bytes, data: bytes):
        port = raw[0]
        if self.agw_port != AGW_PORT_ALL and port != self.agw_port:
            self.rx_other_port += 1
            return None
        if not data:
            return None
        call_from, call_to = _calls(raw)
        logger.debug(f"AGWPE RX K: {call_from} -> {call_to} | Port {port} | Len {len(data)} | tnc_ch: {data[0]}")
        return bytearray(data[1:])

    def _dec_y_frame(self, data: bytes):
        if len(data) >= 4:
            self.outstanding = int.from_bytes(data[:4], 'little')
            if self._y_hold_logged:
                logger.info(self._log_tag + "AGWPE: the server answers 'y' again")
            self._y_unanswered = 0.0
            self._y_answered = True
            self._y_hold_logged = False

    def _dec_R_frame(self, data: bytes):
        if len(data) >= 8:
            major, minor = int.from_bytes(data[0:4], 'little'), int.from_bytes(data[4:8], 'little')
            logger.info(self._log_tag + f"AGWPE server version {major}.{minor}")

    def _dec_G_frame(self, data: bytes):
        """ 'G': '<n>;<name 1>;<name 2>;...' """
        fields = data.rstrip(b'\x00').decode('ascii', errors='ignore').split(';')
        try:
            count = int(fields[0])
        except ValueError:
            count = len([f for f in fields[1:] if f])
        self.server_ports = [f for f in fields[1:] if f][:count] if count else []
        logger.info(self._log_tag + f"AGWPE server ports ({count}): " + ' | '.join(self.server_ports))
        self.port_missing = None
        if self.agw_port != AGW_PORT_ALL and self.agw_port >= count:
            self.port_missing = (self.agw_port, count)      # L9: shown in the monitor and the port settings
            logger.warning(self._log_tag + f"AGWPE: parm_agw_port {self.agw_port} is not offered by the server "
                                           f"({count} port(s), numbered from 0) - it will drop what PoPT sends")

    def _dec_g_frame(self, port: int, data: bytes):
        """ 'g': baud code, traffic level, TX delay, TX tail, persistence, slot time, MaxFrame, connections """
        if len(data) < 8:
            return
        self.port_info = dict(port=port, baud=_AGW_BAUD.get(data[0], data[0]), txdelay=data[2], txtail=data[3],
                              persist=data[4], slottime=data[5], maxframe=data[6], connections=data[7])
        logger.info(self._log_tag + "AGWPE port {port}: baud {baud}, TX delay {txdelay}, TX tail {txtail}, "
                                    "persistence {persist}, slot {slottime}, MaxFrame {maxframe}, "
                                    "connections {connections}".format(**self.port_info))

    #####################################################
    @staticmethod
    def start_cmd():
        return b''

    @staticmethod
    def end_cmd():
        return b''

    def device_start(self):
        cmds = [self._R_frame(), self._G_frame(), self._k_frame(), self._g_frame()]
        if self.flow:
            cmds.append(self.y_query())
        return cmds

    @staticmethod
    def set_kiss_param():
        return b''

    @staticmethod
    def set_all_parameter():
        return b''

    @staticmethod
    def device_end():
        return b''


class AGWPEDeframer:
    """
    Stream framing for the AGWPE TCP interface (finding K1, AGWPE part): a recv() is no frame boundary.
    Every AGWPE frame is a 36 byte header with the data length (little endian) at offset 28, then the data.
    feed() returns the complete frames. A data length beyond MAX_DATA means the stream is out of step:
    the buffer is dropped (an AGWPE stream has no resync mark).
    """
    HEADER   = 36
    MAX_DATA = 65536

    def __init__(self):
        self._buf    = bytearray()
        self.dropped = 0

    def reset(self):
        self._buf.clear()

    def feed(self, data: bytes) -> list:
        frames = []
        buf = self._buf
        buf += data
        while len(buf) >= self.HEADER:
            data_len = int.from_bytes(buf[28:32], 'little')
            if data_len > self.MAX_DATA:
                logger.warning(f"AGWPE RX: invalid data length {data_len}, stream out of step - buffer dropped")
                self.dropped += 1
                buf.clear()
                break
            total = self.HEADER + data_len
            if len(buf) < total:
                break
            frames.append(bytes(buf[:total]))
            del buf[:total]
        return frames
