"""
Pipe tool S6 (planung/PIPE/STUFEN_R39.md): the run time of one pipe, between the PipeManager (config, life cycle),
the PipeLoop (backends, queues; core/pipe/loop.py) and the AX.25 endpoints of DEV-AX25 (ax25_util/pipe_endpoint.py).

make_backend(cfg, port_id, reconnect)   backend of a pipe config (file, tcp-server, tcp-client, serial)
UiPipe                                  one backend/channel, one UiPipeEndpoint per port (port -1: every port)
ConnPipe                                one backend/channel, one ConnPipeEndpoint on one connection

Port -1 with several ports: one backend for all of them. RX of every port goes to it; a TX slice goes out on the
port whose loop takes it first (as the old file pipe, which read and emptied the file on one port).
Texts (c_text, send_at_init) are UTF-8 like in the old pipe. Tk-free, Python >= 3.8.
"""
import ipaddress
import logging
from functools import partial

from cfg.default_config import PIPE_TCP_DEFAULT_ADDR
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.pipe_cfg import LIMITS, LINE_MODES

TXT_ENCODING = 'UTF-8'
# fields not yet in cfg/pipe_cfg.LIMITS (DEV-Config adds them): limits until then
_LIMITS_EXTRA = {'pipe_parm_rx_max_kib': (1, 1024 * 1024)}
RX_MAX_KIB_DEFAULT = 10 * 1024
LINK_UP_STATE = 5       # ax25_L3_StateTab: S5Ready and up (REJ sent, waiting for final) = the link is connected


def _txt(cfg: dict, key: str) -> bytes:
    value = cfg.get(key, '') or ''
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return str(value).encode(TXT_ENCODING, 'ignore')


def _addr(cfg: dict, default=('', 0)) -> tuple:
    addr = cfg.get('pipe_be_address') or default
    try:
        return str(addr[0] or ''), int(addr[1])
    except (TypeError, ValueError, IndexError):
        return '', 0


def _int(cfg: dict, key: str, default: int) -> int:
    try:
        return int(cfg.get(key, default))
    except (TypeError, ValueError):
        return default


def clamped(cfg: dict, key: str, default: int) -> int:
    """ a number of cfg within cfg/pipe_cfg.LIMITS (S8: the one source for the schema, run time and GUI) """
    low, high = LIMITS.get(key, _LIMITS_EXTRA.get(key, (default, default)))
    return max(low, min(high, _int(cfg, key, default)))


def queue_limit(cfg: dict) -> int:
    """ bytes per direction and pipe (pipe_be_queue_kib, 4-1024 KiB, default 64) """
    return clamped(cfg, 'pipe_be_queue_kib', 64) * 1024


def line_mode(cfg: dict) -> str:
    """ 'raw' (bytes unchanged) or 'text' (CR <-> LF at the AX.25 edge); anything else is 'raw' """
    mode = cfg.get('pipe_parm_line_mode', 'raw')
    return mode if mode in LINE_MODES else 'raw'


def is_loopback(host) -> bool:
    """ 127.0.0.0/8, ::1 and 'localhost' """
    try:
        return ipaddress.ip_address(str(host).strip()).is_loopback
    except ValueError:
        return str(host).strip().lower() == 'localhost'


def loopback_client(cfg: dict) -> bool:
    """ SECURITY>CORE-3 SOLL-4: a tcp-client towards loopback. The service behind it sees every caller on air as
        a local user (127.0.0.1); PoPT's own services (telnet, web, APRS server, TNC emulator) trust loopback. """
    return str(cfg.get('pipe_parm_backend', '') or '') == 'tcp-client' and is_loopback(_addr(cfg)[0])


def warn_loopback_client(cfg: dict, key: str = ''):
    if loopback_client(cfg):
        host, port = _addr(cfg)
        log_throttled(logger, logging.WARNING, ('pipe_loopback_client', key, host, port),
                      f"Pipe {key}: tcp-client to {host}:{port} - the service there sees every caller on air as a "
                      f"local user. Do not point it at a service that trusts loopback (PoPT telnet, web, APRS "
                      f"server, TNC emulator); switch the port allowlist on for a connected pipe.")


def pipe_dir_id(cfg: dict) -> str:
    """ folder name of the pipe under data/pipe/: the config key '<port>-<own call>' (pipe_manager.cfg_key) """
    call = str((cfg or {}).get('pipe_parm_own_call', '') or '')
    try:
        port = int((cfg or {}).get('pipe_parm_port', -1))
    except (TypeError, ValueError):
        port = -1
    return f'{port}-{call}' if call else ''


def make_backend(cfg: dict, port_id: int = -1, reconnect: bool = True):
    """ the backend of cfg; ValueError for an unknown backend name (validate() keeps those out) """
    backend = str(cfg.get('pipe_parm_backend', 'file') or 'file')
    send_at_init = _txt(cfg, 'pipe_be_send_at_init')
    c_text = _txt(cfg, 'pipe_parm_c_text')
    flush = bool(cfg.get('pipe_be_flush_rx_at_init', False))
    if backend == 'file':
        from core.pipe.backends.file_dev import FileBackend
        poll = clamped(cfg, 'pipe_parm_pipe_loop_timer', 10)
        return FileBackend(tx_path=str(cfg.get('pipe_parm_pipe_tx', '') or ''),
                           rx_path=str(cfg.get('pipe_parm_pipe_rx', '') or ''), poll_s=poll,
                           rx_max_bytes=clamped(cfg, 'pipe_parm_rx_max_kib', RX_MAX_KIB_DEFAULT) * 1024,
                           pipe_id=pipe_dir_id(cfg))
    if backend == 'tcp-server':
        from core.pipe.backends.tcp_server import TcpServerBackend
        host, port = _addr(cfg, PIPE_TCP_DEFAULT_ADDR)
        return TcpServerBackend(host or PIPE_TCP_DEFAULT_ADDR[0], port or PIPE_TCP_DEFAULT_ADDR[1], port_id=port_id,
                                send_at_init=send_at_init, c_text=c_text)
    if backend == 'tcp-client':
        from core.pipe.backends.tcp_client import TcpClientBackend
        warn_loopback_client(cfg, f"{cfg.get('pipe_parm_port', '')}-{cfg.get('pipe_parm_own_call', '')}")
        host, port = _addr(cfg)
        return TcpClientBackend(host, port, send_at_init=send_at_init, c_text=c_text, flush_rx_at_init=flush,
                                reconnect=reconnect)
    if backend == 'serial':
        from core.pipe.backends.serial_dev import SerialBackend
        device, baud = _addr(cfg)
        return SerialBackend(device, baud, send_at_init=send_at_init, c_text=c_text, flush_rx_at_init=flush,
                             reconnect=reconnect)
    raise ValueError(f'unknown pipe backend {backend!r}')


def file_c_text(cfg: dict, channel):
    """ the file backend has no 'connected' moment: c_text goes to air at start, as in the old pipe """
    if str(cfg.get('pipe_parm_backend', 'file') or 'file') == 'file':
        text = _txt(cfg, 'pipe_parm_c_text')
        if text and channel.conv_to_ax25 is not None:
            text = channel.conv_to_ax25.convert(text)
        if text:
            channel.to_ax25.put(text)


class UiPipe:
    """ a stored ('ui') or not stored ('temp') UI pipe: one channel, endpoints per port """
    def __init__(self, key: str, cfg: dict, loop, channel):
        self.key, self.cfg, self.loop, self.channel = key, dict(cfg), loop, channel
        self.endpoints = {}                 # port_id -> (port, UiPipeEndpoint)

    def new_endpoint(self):
        from ax25.ax25_util.pipe_endpoint import UiPipeEndpoint
        cfg = self.cfg
        address = str(cfg.get('pipe_parm_address_str', '') or '').split()
        cmd_pf = cfg.get('pipe_parm_cmd_pf', (False, False)) or (False, False)
        return UiPipeEndpoint(self.channel, partial(self.loop.put, self.channel),
                              own_call=str(cfg.get('pipe_parm_own_call', '')), dest=address[0] if address else '',
                              via=tuple(address[1:]), pid=clamped(cfg, 'pipe_parm_pid', 0xF0),
                              cmd_pf=(bool(cmd_pf[0]), bool(cmd_pf[1])), paclen=clamped(cfg, 'pipe_parm_PacLen', 128),
                              maxframe=clamped(cfg, 'pipe_parm_MaxFrame', 3),
                              max_pac_delay_s=float(clamped(cfg, 'pipe_parm_MaxPacDelay', 30)))

    def counters(self) -> dict:
        out = dict(rx_frames=0, tx_frames=0, dropped_frames=0)
        for _port, ep in self.endpoints.values():
            st = ep.status()
            out['rx_frames'] += st.get('rx', 0)
            out['tx_frames'] += st.get('tx', 0)
            out['dropped_frames'] += st.get('dropped', 0)
        return out


class ConnPipe:
    """ the pipe of one connection (cfg 'proto') """
    def __init__(self, key: str, cfg: dict, channel, endpoint, conn):
        self.key, self.cfg, self.channel, self.endpoint = key, dict(cfg), channel, endpoint
        self.conn_uid = str(getattr(conn, 'uid', '') or '')
        self.port_id = _int({'p': getattr(getattr(conn, 'own_port', None), 'port_id', -1)}, 'p', -1)
        self.closing = False
        self.conn = conn
        self.started = False        # backend handed to the loop (opened) only once the link is accepted

    def link_up(self) -> bool:
        """ the link is accepted (state 5 or above: after the allowlist and the UA); a first frame without connect
            (XID, RR, I) builds the connection object but never gets here (SECURITY>CORE-3 MUSS-1) """
        try:
            return int(self.conn.l3_state_id) >= LINK_UP_STATE
        except Exception:       # no state machine yet (constructor) or the link object is gone
            return False
