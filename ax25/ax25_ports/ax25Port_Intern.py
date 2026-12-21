"""
Port type INTERN (T11, KOORDINATION>TNC-13/14): two ports of this type form a pair, wired crosswise in memory
like a null modem cable. What port A sends, port B receives, and the other way round. No device, no socket,
nothing goes on air.

Use: TNC2-EMU 'internal (no radio)': B is the radio port of the emulator (the client station, e.g. TNC2, lives
there), A is the PoPT side. A PoPT station on A connects TNC2 and lands in the TF terminal of the program on
the emulator; the program connects PoPT stations the same way back.

Rules of the pair (user decision T11-1):
  - never routing, NODES, digi or beacons: UI frames are not passed on, the port digipeats nothing;
  - only local links: a new connection is taken only from a PoPT station, direct (no digi path). Node users
    from outside who 'C TNC2' over port A come with the node call in the digi path and get DM.
Config: parm_PortTyp 'INTERN', parm_intern_peer = port number of the other side (-1: none).
"""
import threading
from collections import deque

from ax25.ax25Error import AX25DeviceFAIL, log_device_fail
from cfg.logger_config import logger, LOG_BOOK
from cfg.popt_config import POPT_CFG
from .ax25Port import AX25Port
from .ax25Port_Classes import RxBuf

PORT_TYPE = 'INTERN'
RX_QUEUE_MAX = 500          # frames waiting on one side; beyond that the oldest are dropped (like a lost frame)
RX_WAIT_SEC = 0.05          # longest wait for a frame per port loop round


def intern_peer(port_cfg: dict) -> int:
    try:
        return int((port_cfg or {}).get('parm_intern_peer', -1))
    except (TypeError, ValueError):
        return -1


class InternPort(AX25Port):
    is_virtual_port = True          # not a radio port: no routing / NODES port, filtered from radio port lists
    port_kind = PORT_TYPE

    def __init__(self, port_id: int, popt_handler):
        super().__init__(port_id, popt_handler)
        self.peer_id = intern_peer(self._port_cfg)
        self._rx_queue = deque()
        self._rx_lock = threading.Lock()
        self._rx_event = threading.Event()
        self.rx_dropped = 0         # frames lost because this side's queue was full
        self.tx_lost = 0            # frames sent while the other side was not running
        self.ui_dropped = 0         # UI frames not passed on (beacons, NODES, APRS)
        try:
            self.init()
        except AX25DeviceFAIL:
            log_device_fail(self)

    # ------------------------------------------------------------------ device
    def init(self):
        if not self._loop_is_running:
            return
        if self.peer_id < 0 or self.peer_id == self.port_id:
            logger.error(f'Port {self.port_id}: INTERN: no other port of the pair configured (parm_intern_peer)')
            raise AX25DeviceFAIL
        peer_typ = (POPT_CFG.get_port_CFG_fm_id(self.peer_id) or {}).get('parm_PortTyp', '')
        if peer_typ != PORT_TYPE:
            logger.error(f'Port {self.port_id}: INTERN: port {self.peer_id} is no INTERN port ({peer_typ or "-"})')
            raise AX25DeviceFAIL
        self.device_is_running = True
        logger.info(f'Port {self.port_id}: INTERN pair with port {self.peer_id} (in memory, no radio)')

    def close_device(self):
        self._loop_is_running = False
        self.device_is_running = False
        self._rx_event.set()
        with self._rx_lock:
            self._rx_queue.clear()

    # ------------------------------------------------------------------ wire
    def intern_deliver(self, data: bytes) -> bool:
        """ Called by the other side (its port thread): one AX.25 frame for this side. """
        if not self.device_is_running:
            return False
        with self._rx_lock:
            if len(self._rx_queue) >= RX_QUEUE_MAX:
                self._rx_queue.popleft()
                self.rx_dropped += 1
            self._rx_queue.append(bytes(data))
        self._rx_event.set()
        return True

    def _peer_port(self):
        get = getattr(self._popt_handler, 'get_port_by_index', None)
        port = get(self.peer_id) if get is not None else None
        if port is self or not hasattr(port, 'intern_deliver'):
            return None
        return port

    def _rx(self):
        with self._rx_lock:
            data = self._rx_queue.popleft() if self._rx_queue else None
            if not self._rx_queue:
                self._rx_event.clear()
        if data is None:
            # nothing there: wait a little (no 1 ms busy loop), the other side sets the event
            self._rx_event.wait(RX_WAIT_SEC)
            return None
        buf = RxBuf()
        buf.raw_data = data
        return buf

    def _tx_device(self, frame, tnc_channel=0):
        if getattr(getattr(frame, 'ctl_byte', None), 'flag', '') == 'UI':
            # no beacons, NODES broadcasts or APRS between the two sides (T11-1)
            self.ui_dropped += 1
            return
        peer = self._peer_port()
        if peer is None or not peer.intern_deliver(frame.data_bytes):
            self.tx_lost += 1

    # ------------------------------------------------------------------ rules of the pair
    def _rx_UI_handler(self, ax25_frame):
        return None

    def _rx_routing_digi(self, ax25_frame) -> bool:
        return False

    def _rx_digi_handler(self, ax25_frame):
        return False

    @staticmethod
    def _is_popt_station(call_str: str) -> bool:
        """ Only stations that are entered (call with SSID; '-0' = no SSID), not every SSID of an own base call """
        def norm(call):
            call = str(call or '').upper().strip()
            return call[:-2] if call.endswith('-0') else call
        call_str = norm(call_str)
        return any(norm(call) == call_str for call in POPT_CFG.get_stat_CFGs())

    def _rx_new_conn_handler(self, ax25_frame, digi_call: str = ''):
        from_call = ax25_frame.from_call.call_str
        if ax25_frame.via_calls or not self._is_popt_station(from_call):
            LOG_BOOK.info(f"*** Connection rejected (INTERN port, only direct links of PoPT stations)! "
                          f"Port: {self.port_id}, Call: {from_call}")
            self.send_DM_frame(ax25_frame_cfg=ax25_frame.get_frame_conf())
            return True
        return super()._rx_new_conn_handler(ax25_frame, digi_call)
