"""
KISS mode of the TNC2 emulator (spec §6): entered with ESC @K, left with the KISS command 0xFF
(C0 FF C0). Uses PoPT's KISS codec (ax25/ax25_l2/ax25Kiss.py): stream framing, KISS/SMACK decoding
(SMACK is switched on by the first valid SMACK frame of the client) and encoding.

KissHandler only translates; what happens with the frames is decided by the port:
    on_frame(raw_ax25: bytes)       data frame of the client (channel 0)
    on_param(name, value)           KISS parameter command, name as the TF command: T P W @D (tail: 'TAIL')
    on_exit()                       command 0xFF: back to the start mode
"""
from ax25.ax25_l2.ax25Kiss import Kiss, KissDeframer, FEND, FESC_TFEND, FESC_TFESC, FESC
from cfg.logger_config import logger

# KISS command (low nibble) -> TF parameter (spec §6: handled like the TF commands, radio_params)
KISS_PARAMS = {1: 'T', 2: 'P', 3: 'W', 4: 'TAIL', 5: '@D'}


def _codec(port_id: int) -> Kiss:
    return Kiss(dict(parm_kiss_is_on=True, parm_set_kiss_param=False, parm_kiss_send_init=False,
                     parm_kiss_send_close=False, parm_PortNr=port_id, parm_kiss_channel=0,
                     parm_kiss_fcs_mode='off', parm_kiss_init_cmd=[], parm_kiss_end_cmd=[],
                     parm_kiss_log_init=False))     # DIREWOLF-74: nothing is sent, no 'KISS init' at INFO


class KissHandler:
    def __init__(self, on_frame, on_param=None, on_exit=None, port_id: int = -1):
        self.on_frame = on_frame
        self.on_param = on_param
        self.on_exit = on_exit
        self.port_id = port_id
        self.frames_in = 0
        self.frames_out = 0
        self.reset()

    def reset(self):
        """ New KISS session: stream state cleared, SMACK off again. """
        self._deframer = KissDeframer()
        self._kiss = _codec(self.port_id)

    @property
    def smack(self) -> bool:
        return bool(self._kiss._is_smack)

    def feed(self, data: bytes):
        for frame in self._deframer.feed(bytes(data)):
            body = frame.strip(FEND)
            plain = body.replace(FESC_TFEND, FEND).replace(FESC_TFESC, FESC)   # unescaped
            if not plain:
                continue
            cmd = plain[0]
            if cmd == 0xFF:
                if self.on_exit is not None:
                    self.on_exit()
                return                  # the rest belongs to the next mode (TF: restart)
            low = cmd & 0x0F
            if low in KISS_PARAMS:
                if self.on_param is not None and len(plain) >= 2:
                    # Fehlerjagd R42 B4: the value unescaped (TXDELAY 0xC0 comes as DB DC: 219 before)
                    self.on_param(KISS_PARAMS[low], plain[1])
                continue
            try:
                raw, _channel = self._kiss.decode_tnc_multi_ch(frame)
            except Exception as ex:
                logger.debug(f'Port {self.port_id}: TNC2-EMU KISS: frame not decoded: {ex!r}')
                continue
            if raw:
                self.frames_in += 1
                self.on_frame(bytes(raw))
        self._deframer.pop_text()       # text in KISS mode is ignored (TF does the same)

    def encode(self, raw_ax25: bytes) -> bytes:
        self.frames_out += 1
        return bytes(self._kiss.encode_tnc(bytearray(raw_ax25), 0))


class RawFeed:
    """
    KISS bridge, radio -> client: frames received on the radio port (monitor dicts with 'ax25_raw',
    'tx' False). Any thread puts, the port thread takes. Bounded: the oldest frames are dropped.
    """

    def __init__(self, radio_port: int, maxlen: int = 512):
        from collections import deque
        import threading
        self.radio_port = int(radio_port)
        self._frames = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self.enabled = False            # set by the port thread: KISS mode 'bridge' active

    def on_frame(self, conf: dict):
        try:
            if not self.enabled or conf.get('tx') or int(conf.get('port', -1)) != self.radio_port:
                return
            raw = conf.get('ax25_raw')
            if raw:
                with self._lock:
                    self._frames.append(bytes(raw))
        except Exception as ex:
            logger.error(f'TNC2-EMU KISS bridge: {ex!r}')

    def take_all(self) -> list:
        with self._lock:
            frames = list(self._frames)
            self._frames.clear()
        return frames

    def clear(self):
        with self._lock:
            self._frames.clear()
