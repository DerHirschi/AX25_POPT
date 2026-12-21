"""
Monitor of the TNC2 emulator (spec §9): PoPT frame dicts (AX25Frame.get_frame_conf() + 'port', 'tx')
of the bound radio port become TF monitor headers.

Header: "fm SRC to DST[ via D1 D2*] ctl TYPE[NR[NS]]SIGN[ pid PP][ [DAMA]]"
  SIGN: version 2 with P/F: '+' command, '-' response; without P/F: '^' command, 'v' response;
        version 1: '!' with P/F, else nothing.
Own implementation of the documented TF behaviour.
"""
import threading
from collections import deque

from cfg.logger_config import logger

MONITOR_QUEUE = 512             # frames waiting for the port thread (oldest dropped)

TF_U_TYPES = ('UI', 'DM', 'SABM', 'DISC', 'UA', 'FRMR', 'SABME')     # SABME: [PoPT] EAX.25, TF 2.7 shows ?6F/?7F
TF_S_TYPES = ('RR', 'RNR', 'REJ')


def _c_bits(raw: bytes):
    """ C bits of destination and source address (None if the raw frame is too short). """
    if not raw or len(raw) < 14:
        return None
    return bool(raw[6] & 0x80), bool(raw[13] & 0x80)


def _sign(conf: dict) -> str:
    pf = bool(conf.get('ctl_pf'))
    bits = _c_bits(conf.get('ax25_raw', b''))
    if bits is not None and bits[0] == bits[1]:
        return '!' if pf else ''                    # AX.25 version 1
    cmd = bool(conf.get('ctl_cmd'))
    if pf:
        return '+' if cmd else '-'
    return '^' if cmd else 'v'


def _ctl_text(conf: dict) -> str:
    flag = str(conf.get('ctl_flag', ''))
    nr = int(conf.get('ctl_nr', 0) or 0)
    ns = int(conf.get('ctl_ns', 0) or 0)
    if flag == 'I':
        text = f'I{nr}{ns}'
    elif flag in TF_S_TYPES:
        text = f'{flag}{nr}'
    elif flag in TF_U_TYPES:
        text = flag
    else:
        hex_text = str(conf.get('ctl_hex', '') or '').replace('0x', '').upper()
        text = f'?{hex_text.zfill(2)[-2:]}'
    text += _sign(conf)
    if flag == 'FRMR':
        info = bytes(conf.get('payload', b'') or b'')[:3]
        if info:
            text += ' ' + ''.join(f'{b:02X}' for b in info)
    return text


def frame_kind(conf: dict) -> str:
    """ Monitor filter class: 'I', 'U' (UI) or 'S' (all other). """
    flag = conf.get('ctl_flag', '')
    if flag == 'I':
        return 'I'
    if flag == 'UI':
        return 'U'
    return 'S'


def frame_calls(conf: dict) -> list:
    return [conf.get('from_call_str', ''), conf.get('to_call_str', '')] + list(conf.get('via_calls_str', []))


def tf_header(conf: dict) -> str:
    text = f"fm {conf.get('from_call_str', '')} to {conf.get('to_call_str', '')}"
    digis = list(conf.get('via_calls_str_c_bit', []))
    if digis:
        last = -1
        for i, (_, repeated) in enumerate(digis):
            if repeated:
                last = i
        text += ' via ' + ' '.join(call + ('*' if i == last else '') for i, (call, _) in enumerate(digis))
    text += ' ctl ' + _ctl_text(conf)
    if conf.get('ctl_flag') in ('I', 'UI'):
        pid = str(conf.get('pid_hex', '0xf0')).replace('0x', '').upper().zfill(2)[-2:]
        text += f' pid {pid}'
    if conf.get('dama'):
        text += ' [DAMA]'
    return text


def frame_info(conf: dict):
    """ Info bytes of I and UI frames (None for all other or empty). """
    if conf.get('ctl_flag') not in ('I', 'UI'):
        return None
    payload = bytes(conf.get('payload', b'') or b'')
    return payload or None


class MonitorFeed:
    """
    Gets every frame dict PoPT monitors (any thread, never blocks) and hands the ones of the radio
    port to the session in the port thread.
    """

    def __init__(self, radio_port: int, maxlen: int = MONITOR_QUEUE):
        self.radio_port = int(radio_port)
        self._frames = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self.enabled = True             # port thread: False while no client / KISS (no work for nothing)

    def on_frame(self, conf: dict):
        try:
            if not self.enabled or int(conf.get('port', -1)) != self.radio_port:
                return
            with self._lock:
                self._frames.append(conf)
        except Exception as ex:
            logger.error(f'TNC2-EMU monitor: {ex!r}')

    def process(self, session, limit: int = 200):
        self.enabled = session.monitor_wanted()
        if not self.enabled:
            with self._lock:
                self._frames.clear()
            return
        for _ in range(limit):
            with self._lock:
                if not self._frames:
                    return
                conf = self._frames.popleft()
            try:
                session.on_monitor(frame_kind(conf), frame_calls(conf), tf_header(conf), frame_info(conf))
            except Exception as ex:
                logger.error(f'TNC2-EMU monitor: frame not shown: {ex!r}')
