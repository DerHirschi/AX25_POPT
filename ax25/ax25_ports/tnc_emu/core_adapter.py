"""
PoPT side of the TNC2 emulator (spec §1, §7): channels 1..n become AX25Conn service connections on
the bound radio port.

Threads: the emulator session lives in the port thread of the TNC2-EMU port. Events of the AX.25
connections (received data, link state) come from the L2 thread of the radio port; they are only
put into a queue here and handled by process_events() in the port thread. Nothing in this module
blocks or raises into the L2 thread.

Incoming connects (spec §7.5) must be answered at once (UA or DM). The port thread publishes how
many links the session can still take (update_slots); claim_incoming() takes one of these slots
under a small lock, without calling the session.

Interface to AX25Conn (hook, see doc/specs/tnc_emu_spec.txt §7.7):
    conn.set_app_bind(binder) -> bool       binder.on_rx(conn, data), binder.on_event(conn, kind, info)
    conn.app_params(n2=, maxframe=, irtt_ms=, t2_s=, t3_s=)
    conn.send_data(data, gui_echo=False), conn.conn_disco(), conn.l3_state_id, conn.n2,
    conn.tx_buf_rawData.length, conn.tx_buf_unACK, conn.parm_PacLen
"""
import queue
import threading

from cfg.logger_config import logger, LOG_BOOK
from .adapter import CoreAdapter, LinkInfo
from .tf_text import (
    LINE_IGNORED, EV_CONNECTED, EV_DISCONNECTED, EV_BUSY, EV_FAILURE, EV_RESET_FM, EV_RESET_TO,
    EV_FRMR_FM, EV_FRMR_TO, EVENTS_LINK_DOWN,
)

TX_LIMIT = 8192                 # bytes per channel waiting to be sent or acknowledged (spec §7.3)
EVENT_QUEUE_MAX = 10000
# review R19f TNC-S3: RX data may use the queue only up to here; the rest stays free for link events,
# so the session still learns that a link it could not follow was cut
RX_QUEUE_MAX = EVENT_QUEUE_MAX - 500

# event kinds of the AX25Conn hook
K_CONNECTED = 'connected'
K_DISCONNECTED = 'disconnected'
K_RESET = 'reset'
K_FRMR = 'frmr'

_registry_lock = threading.Lock()
_registry = {}                  # radio port id -> [PoptCoreAdapter]


def tf_link_state(state_id: int) -> int:
    """ PoPT L3 state (ax25_L3_StateTab) -> TF link state 0..15 (spec §8.5). """
    state_id = int(state_id or 0)
    if state_id <= 1:
        return 0
    return min(state_id - 1, 15)


def _info_get(info, key: str, default=None):
    if isinstance(info, dict):
        return info.get(key, default)
    if key == 'dir' and isinstance(info, str):
        return info
    return default


def tf_event(kind: str, info):
    """ Hook event -> TF status event (None = not shown). """
    direction = _info_get(info, 'dir', 'fm')
    if kind == K_CONNECTED:
        return EV_CONNECTED
    if kind == K_DISCONNECTED:
        reason = _info_get(info, 'reason', '')
        if reason == 'busy':
            return EV_BUSY
        if reason == 'failed':
            return EV_FAILURE
        return EV_DISCONNECTED
    if kind == K_RESET:
        return EV_RESET_TO if direction == 'to' else EV_RESET_FM
    if kind == K_FRMR:
        return EV_FRMR_TO if direction == 'to' else EV_FRMR_FM
    return None


def claim_incoming(port_id: int, own_call: str, from_call: str, digis=()):
    """
    Called by the radio port (L2 thread) for a SABM to a station with CLI type 'TNC'.
    Returns a binder (accept, attach it to the new AX25Conn) or None (send DM).
    """
    with _registry_lock:
        adapters = list(_registry.get(int(port_id), ()))
    for adapter in adapters:
        if adapter.serves(own_call):
            return adapter.claim_incoming(own_call, from_call, digis)
    return None


class ChannelBinder:
    """ The app binding of one AX25Conn (conn.app_bind). Methods called in the L2 thread. """

    def __init__(self, adapter, call: str, digis, own_call: str, channel: int = 0):
        self.adapter = adapter
        self.call = call
        self.digis = list(digis or [])
        self.own_call = own_call
        self.channel = channel
        self.conn = None
        self.rejected = False           # the session gave the link no channel after all
        self.overflow = False           # RX data lost (queue full): the link was cut (TNC-S3)

    def attach(self, conn) -> bool:
        """ Bind to the connection; an incoming connection is already up (its event came too early). """
        try:
            if not conn.set_app_bind(self):
                return False
            self.conn = conn
            if self.rejected:
                PoptCoreAdapter._hard_disco(conn)
                return True
            if conn.l3_state_id >= 5:
                self.adapter.put(('event', self, K_CONNECTED, {}))
            return True
        except Exception as ex:
            logger.error(f'TNC2-EMU: attach failed: {ex!r}')
            return False

    def attach_failed(self):
        """ The radio port could not bind the connection (review R19f TNC-S2): the claimed slot and
        the queued 'incoming' must not leave a channel for a link that does not exist. """
        self.rejected = True
        self.adapter.put(('gone', self))

    def on_rx(self, conn, data):
        """ L2 thread. L2 has acknowledged the data already: if it cannot be queued, the stream is
        broken - cut the link and say so instead of dropping silently (review R19f TNC-S3). """
        if self.overflow:
            return
        if self.adapter.put(('rx', self, bytes(data)), limit=RX_QUEUE_MAX):
            return
        self.overflow = True
        logger.error(f'TNC2-EMU port {self.adapter.radio_port}: RX queue full, link {self.own_call} - {self.call} '
                     f'cut (client does not read)')
        LOG_BOOK.info(f'TNC2-EMU port {self.adapter.radio_port}: link {self.own_call} - {self.call} cut, '
                      f'RX data could not be passed on')
        PoptCoreAdapter._hard_disco(conn)

    def on_event(self, conn, kind, info=None):
        self.adapter.put(('event', self, str(kind), info))


class PoptCoreAdapter(CoreAdapter):
    def __init__(self, popt_handler, radio_port: int, mycalls=(), tx_limit: int = TX_LIMIT):
        self.popt = popt_handler
        self.radio_port = int(radio_port)
        self.mycalls = {str(c).upper() for c in mycalls}
        self.tx_limit = tx_limit
        self.binders = {}               # channel -> ChannelBinder (port thread only)
        self._events = queue.Queue(maxsize=EVENT_QUEUE_MAX)
        self._slot_lock = threading.Lock()
        self._slots = 0
        self.dropped_events = 0

    # ------------------------------------------------------------------ registry
    def register(self):
        with _registry_lock:
            _registry.setdefault(self.radio_port, []).append(self)

    def unregister(self):
        with _registry_lock:
            adapters = _registry.get(self.radio_port, [])
            if self in adapters:
                adapters.remove(self)
            if not adapters:
                _registry.pop(self.radio_port, None)

    def serves(self, call: str) -> bool:
        return str(call).upper() in self.mycalls

    # ------------------------------------------------------------------ L2 thread side
    def put(self, item, limit: int = 0) -> bool:
        """ limit: refuse above this queue size (RX data, keeps room for link events). """
        if limit and self._events.qsize() >= limit:
            self.dropped_events += 1
            return False
        try:
            self._events.put_nowait(item)
        except queue.Full:
            self.dropped_events += 1
            return False
        return True

    def claim_incoming(self, own_call: str, from_call: str, digis=()):
        with self._slot_lock:
            if self._slots <= 0:
                self.put(('refused', str(from_call), list(digis or [])))
                return None
            self._slots -= 1
        binder = ChannelBinder(self, str(from_call), digis, str(own_call))
        self.put(('incoming', binder))
        return binder

    # ------------------------------------------------------------------ port thread side
    def update_slots(self, session):
        free = session.free_links()
        with self._slot_lock:
            self._slots = free

    def process_events(self, session, limit: int = 500):
        """ Hand the queued events to the session (port thread). """
        for _ in range(limit):
            try:
                item = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle(session, item)
            except Exception as ex:
                logger.error(f'TNC2-EMU: event {item[0]} failed: {ex!r}')
        self.update_slots(session)

    def _handle(self, session, item):
        what = item[0]
        if what == 'refused':
            _, call, digis = item
            session.note_connect_request(call, digis)
            LOG_BOOK.info(f'TNC2-EMU port {self.radio_port}: connect from {call} refused (busy)')
            return
        if what == 'incoming':
            binder = item[1]
            if binder.rejected:
                return                  # attach failed before the session saw the link (TNC-S2)
            channel = session.incoming_connect(binder.own_call, binder.call, binder.digis)
            if not channel:
                binder.rejected = True
                self._hard_disco(binder.conn)
                return
            binder.channel = channel
            self.binders[channel] = binder
            return
        binder = item[1]
        channel = binder.channel
        if not channel or self.binders.get(channel) is not binder:
            return                      # channel already given up (D after link down, QRES)
        if what == 'rx':
            session.on_rx_data(channel, item[2])
            return
        if what == 'gone':
            session.on_link_event(channel, EV_FAILURE, binder.call, binder.digis, b'')
            self.binders.pop(channel, None)
            binder.channel = 0
            return
        if what == 'event':
            _, _, kind, info = item
            event = tf_event(kind, info)
            if event is None:
                return
            frmr = _info_get(info, 'frmr', b'') or b''
            session.on_link_event(channel, event, binder.call, binder.digis, bytes(frmr))
            if event in EVENTS_LINK_DOWN:
                self.binders.pop(channel, None)
                binder.channel = 0

    # ------------------------------------------------------------------ CoreAdapter
    def _conn(self, channel):
        binder = self.binders.get(channel)
        return binder.conn if binder is not None else None

    @staticmethod
    def _hard_disco(conn):
        if conn is None:
            return
        try:
            conn.conn_disco()
            if conn.l3_state_id:
                conn.conn_disco()
        except Exception as ex:
            logger.error(f'TNC2-EMU: disconnect failed: {ex!r}')

    @staticmethod
    def _apply_params(conn, params: dict):
        kwargs = {}
        if params.get('n2') is not None:
            kwargs['n2'] = int(params['n2'])
        if params.get('maxframe') is not None:
            kwargs['maxframe'] = int(params['maxframe'])
        if params.get('irtt') is not None:
            kwargs['irtt_ms'] = int(params['irtt']) * 10            # TF: 10 ms steps
        if params.get('t2') is not None:
            kwargs['t2_s'] = int(params['t2']) / 100.0
        if params.get('t3') is not None:
            kwargs['t3_s'] = int(params['t3']) / 100.0
        if kwargs:
            conn.app_params(**kwargs)

    def connect(self, channel, own_call, dest, digis, params):
        binder = self.binders.get(channel)
        if binder is not None and binder.conn is not None and binder.conn.l3_state_id:
            # [PoPT] same station on the same channel: the running link stays (no re-route, spec §12)
            return ''
        cm = self.popt.connection_manager
        try:
            conn, text = cm.new_outgoing_connection(
                dest_call=dest, own_call=own_call, via_calls=list(digis), port_id=self.radio_port,
                exclusive=True, is_service=True)
        except Exception as ex:
            logger.error(f'TNC2-EMU: connect {own_call} > {dest} failed: {ex!r}')
            return LINE_IGNORED
        if not conn:
            logger.warning(f'TNC2-EMU: connect {own_call} > {dest} refused: {str(text).strip()}')
            return LINE_IGNORED
        binder = ChannelBinder(self, dest, digis, own_call, channel)
        if not binder.attach(conn):
            self._hard_disco(conn)
            return LINE_IGNORED
        self.binders[channel] = binder
        try:
            self._apply_params(conn, params)
        except Exception as ex:
            logger.error(f'TNC2-EMU: link parameters not set: {ex!r}')
        return ''

    def disconnect(self, channel):
        conn = self._conn(channel)
        if conn is not None:
            try:
                conn.conn_disco()       # a second call disconnects at once (as TF 'D')
            except Exception as ex:
                logger.error(f'TNC2-EMU: disconnect failed: {ex!r}')

    def _waiting(self, conn) -> int:
        paclen = int(getattr(conn, 'parm_PacLen', 160) or 160)
        return int(conn.tx_buf_rawData.length) + len(conn.tx_buf_unACK) * paclen

    def send(self, channel, data):
        conn = self._conn(channel)
        if conn is None:
            return True                 # link already gone: dropped like TF
        if self._waiting(conn) + len(data) > self.tx_limit:
            return False
        return bool(conn.send_data(bytes(data), gui_echo=False))

    def send_ui(self, own_call, dest, digis, data):
        port = self.popt.port_manager.ax25_ports.get(self.radio_port)
        if port is None:
            return False
        add_str = ' '.join([dest] + list(digis))
        try:
            return port.send_UI_frame(own_call=own_call, add_str=add_str, text=bytes(data)[:256]) is not False
        except Exception as ex:
            logger.error(f'TNC2-EMU: UI frame failed: {ex!r}')
            return False

    def set_link_params(self, channel, params):
        conn = self._conn(channel)
        if conn is not None:
            self._apply_params(conn, params)

    def link_info(self, channel):
        conn = self._conn(channel)
        if conn is None:
            return LinkInfo()
        paclen = int(getattr(conn, 'parm_PacLen', 160) or 160)
        raw = int(conn.tx_buf_rawData.length)
        return LinkInfo(state=tf_link_state(conn.l3_state_id), to_send=(raw + paclen - 1) // paclen,
                        unacked=len(conn.tx_buf_unACK), tries=int(conn.n2))

    def reset(self):
        for binder in list(self.binders.values()):
            self._hard_disco(binder.conn)
            binder.channel = 0
        self.binders.clear()
