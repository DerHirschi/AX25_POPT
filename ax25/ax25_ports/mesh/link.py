"""
Mesh link layer: the only place that talks to the device, through a driver (LibDriver: optional meshtastic
library; meshcore_driver.MeshCoreDriver: own MeshCore code).

    port thread  ── send() ──▶ [TX queue, bounded] ──▶ link thread ──▶ device (sendData)
    port thread  ◀─ receive() ─ [RX queue, bounded] ◀── library reader thread (pubsub callback)

Rules (lessons of the old branch origin/meshtastic-dev, see planung/MESHTASTIC/ANALYSE_MESHTASTIC_DEV.md §3.1):
* The port thread never calls the library: send() and receive() only touch thread safe queues and never
  block. A full queue drops the packet and counts it.
* Connect, reconnect and every library call run in the link thread. Each start() creates a NEW thread object;
  reconnects happen inside its loop with exponential backoff (no restart of a finished thread, no recursion).
* A lost connection (library event, send error) closes the interface and reconnects; the port stays alive.
* The library's pubsub is global: packets of other interfaces (a second mesh port) are filtered out.
* No print(), no unbounded buffers. Host and device path appear only masked in INFO lines.

The library is imported lazily (LibDriver). Tests use a fake driver with the same four methods
(open, close, subscribe/unsubscribe, send, my_node_id) – the library is never needed for the tests.
"""
import importlib.util
import inspect
import logging
import collections
import queue
import sys
import threading
import time

from ax25.ax25_ports.mesh.config import (
    BROADCAST_ID, BROADCAST_NUM, CONN_SERIAL, PORTNUM_PRIVATE, PORTNUM_TEXT, portnum_of,
)
from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger

# link states
STOPPED = 'stopped'
CONNECTING = 'connecting'
CONNECTED = 'connected'
BACKOFF = 'backoff'

TX_POLL_SEC = 0.2
STABLE_SEC = 60.0               # a connection this long resets the reconnect backoff
STOP_JOIN_SEC = 3.0


LIB_REQUIREMENT = 'meshtastic>=2.3'
INSTALL_GUIDE = 'doc/anleitungen/meshtastic_install.txt'


def install_command() -> str:
    """ The pip command for the Python that runs PoPT (venv or system), e.g. for the error line. """
    return f'"{sys.executable or "python3"}" -m pip install "{LIB_REQUIREMENT}"'


def library_available() -> tuple:
    """ (True, '') if the optional packages can be imported, else (False, reason). Imports nothing. """
    for name in ('meshtastic', 'pubsub'):
        try:
            if importlib.util.find_spec(name) is None:
                return False, f"python package '{name}' not installed"
        except (ImportError, ValueError) as ex:
            return False, f"python package '{name}': {ex}"
    return True, ''


def node_id_of(value) -> str:
    """ Library node number or id -> '!0000abcd'; '' if unusable. """
    if isinstance(value, str):
        return value if value.startswith('!') or value == BROADCAST_ID else ''
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 0xFFFFFFFF:
        return f'!{value:08x}'
    return ''


class MeshPacket:
    """ One decoded mesh packet, reduced to what PoPT uses (no positions, no keys, no MAC). """
    __slots__ = ('portnum', 'payload', 'from_id', 'to_id', 'channel', 'hops', 'broadcast',
                 'rx_snr', 'rx_rssi', 'packet_id', 'rx_time')

    def __init__(self, portnum: int, payload: bytes, from_id: str, to_id: str, channel: int = 0, hops: int = -1,
                 broadcast: bool = True, rx_snr=None, rx_rssi=None, packet_id: int = 0, rx_time: float = 0.0):
        self.portnum = portnum
        self.payload = payload
        self.from_id = from_id
        self.to_id = to_id
        self.channel = channel
        self.hops = hops
        self.broadcast = broadcast
        self.rx_snr = rx_snr
        self.rx_rssi = rx_rssi
        self.packet_id = packet_id
        self.rx_time = rx_time

    def __repr__(self):
        return (f'MeshPacket(portnum={self.portnum}, from={self.from_id}, to={self.to_id}, ch={self.channel}, '
                f'hops={self.hops}, len={len(self.payload)})')


def _int(value, default=-1) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_packet(packet, rx_time: float = 0.0):
    """ Library packet dict -> MeshPacket; None for packets PoPT cannot read (encrypted for others, garbage). """
    if not isinstance(packet, dict):
        return None
    decoded = packet.get('decoded')
    if not isinstance(decoded, dict):
        return None
    portnum = portnum_of(decoded.get('portnum'))
    payload = decoded.get('payload', b'')
    if isinstance(payload, str):
        payload = payload.encode('utf-8', 'replace')
    if not isinstance(payload, (bytes, bytearray)):
        return None
    from_id = node_id_of(packet.get('fromId')) or node_id_of(packet.get('from'))
    if not from_id:
        return None
    to_id = node_id_of(packet.get('toId')) or node_id_of(packet.get('to')) or BROADCAST_ID
    broadcast = to_id in (BROADCAST_ID, node_id_of(BROADCAST_NUM))
    hop_start, hop_limit = _int(packet.get('hopStart')), _int(packet.get('hopLimit'))
    hops = hop_start - hop_limit if hop_start >= 0 and 0 <= hop_limit <= hop_start else -1
    return MeshPacket(portnum, bytes(payload), from_id, to_id, channel=max(0, _int(packet.get('channel'), 0)),
                      hops=hops, broadcast=broadcast, rx_snr=packet.get('rxSnr'), rx_rssi=packet.get('rxRssi'),
                      packet_id=_int(packet.get('id'), 0), rx_time=rx_time)


class LibDriver:
    """ Adapter to the meshtastic library (imported on first use, never at PoPT start). """

    def __init__(self):
        self._subs = []

    def open(self, target: dict, timeout: float):
        if target.get('conn') == CONN_SERIAL:
            from meshtastic.serial_interface import SerialInterface
            return SerialInterface(devPath=target['device'])
        from meshtastic.tcp_interface import TCPInterface
        kwargs = dict(hostname=target['host'], portNumber=int(target['port']))
        try:
            if 'timeout' in inspect.signature(TCPInterface.__init__).parameters:
                kwargs['timeout'] = int(timeout)
        except (TypeError, ValueError):
            pass
        return TCPInterface(**kwargs)

    @staticmethod
    def close(iface):
        iface.close()

    def subscribe(self, on_receive, on_lost):
        from pubsub import pub
        pub.subscribe(on_receive, 'meshtastic.receive')
        pub.subscribe(on_lost, 'meshtastic.connection.lost')
        self._subs = [(on_receive, 'meshtastic.receive'), (on_lost, 'meshtastic.connection.lost')]

    def unsubscribe(self):
        if not self._subs:
            return
        from pubsub import pub
        for listener, topic in self._subs:
            try:
                pub.unsubscribe(listener, topic)
            except Exception as ex:      # topic unknown after a library reload: nothing to undo
                logger.debug(f'Meshtastic: unsubscribe {topic}: {ex!r}')
        self._subs = []

    @staticmethod
    def my_node_id(iface) -> str:
        try:
            info = iface.getMyNodeInfo() or {}
            node = node_id_of((info.get('user') or {}).get('id')) or node_id_of(info.get('num'))
            if node:
                return node
        except Exception as ex:
            logger.debug(f'Meshtastic: getMyNodeInfo: {ex!r}')
        return node_id_of(getattr(getattr(iface, 'myInfo', None), 'my_node_num', None))

    @staticmethod
    def send(iface, payload: bytes, portnum: int, dest: str, channel: int, hop_limit: int, want_ack: bool):
        kwargs = dict(destinationId=dest, portNum=portnum, wantAck=want_ack, channelIndex=channel,
                      hopLimit=hop_limit)
        try:
            iface.sendData(payload, **kwargs)
        except TypeError:           # older library without hopLimit
            kwargs.pop('hopLimit')
            iface.sendData(payload, **kwargs)


def _audit(port_id, what: str, label: str, down_s: float = None):
    """ B28 A4: the audit window's ring (port_events, throttled); never raises in the link thread """
    try:
        from ax25.ax25_ports import port_events      # lazy: the module stays importable alone
        kind = port_events.MESH_LOST if what == 'lost' else port_events.MESH_BACK
        port_events.record_limited(port_id, kind, text=label, down_s=down_s)
    except Exception:       # noqa: BLE001 - an audit note must never stop the link
        logger.debug(f'Port {port_id}: mesh audit note failed', exc_info=True)


class MeshLink:
    """ Connection to one mesh device (Meshtastic library or MeshCore driver), owned by one port. """

    def __init__(self, port_id: int, target: dict, cfg: dict, driver=None, clock=time.monotonic,
                 want_portnums=(PORTNUM_PRIVATE, PORTNUM_TEXT), label: str = 'Meshtastic'):
        self.port_id = port_id
        self._label = label                 # backend name in log lines
        self._target = dict(target or {})
        self._driver = driver if driver is not None else LibDriver()
        self._clock = clock
        self._want = frozenset(want_portnums)
        self._tx_gap = float(cfg.get('tx_gap', 2.0))
        # packets per hour (0 = no budget: only for tests; port configs always carry one, see config.MESH_LIMITS)
        self._budget = max(0, int(cfg.get('tx_budget_hour', 0) or 0))
        self._sent_times = collections.deque()     # link thread only
        self._backoff_min = float(cfg.get('reconnect_min', 2.0))
        self._backoff_max = max(self._backoff_min, float(cfg.get('reconnect_max', 60.0)))
        self._connect_timeout = float(cfg.get('connect_timeout', 30.0))
        self._tx_q = queue.Queue(maxsize=int(cfg.get('tx_queue', 16)))
        self._rx_q = queue.Queue(maxsize=int(cfg.get('rx_queue', 64)))
        self._lock = threading.Lock()       # state, counters, _iface
        self._iface = None
        self._thread = None
        self._stop_evt = threading.Event()
        self._lost_evt = threading.Event()
        self._state = STOPPED
        self._my_id = ''
        self._last_error = ''
        self._last_tx = 0.0
        self._next_try = 0.0
        self._last_backoff = 0.0
        self._lost_at = None                # clock() of the last loss, for the audit line 'back after' (B28 A4)
        self._stats = dict(rx=0, tx=0, rx_drop=0, tx_drop=0, rx_foreign=0, tx_error=0, connects=0, connect_fail=0,
                           tx_budget=0)

    # ------------------------------------------------------------------ control (any thread)
    def start(self):
        """ Starts a new link thread (connect in the background, never blocks the caller). """
        old = self._thread
        if old is not None and old.is_alive():
            return
        self._stop_evt = threading.Event()
        self._lost_evt.clear()
        self._set_state(CONNECTING)
        thread = threading.Thread(target=self._run, args=(self._stop_evt,), name=f'mesh_link-{self.port_id}',
                                  daemon=True)
        self._thread = thread
        thread.start()

    def stop(self, timeout: float = STOP_JOIN_SEC):
        """ Stops the link thread and closes the interface. Safe to call more than once, from any thread. """
        self._stop_evt.set()
        self._lost_evt.set()
        self._close_iface()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
            if thread.is_alive():
                # a library call hangs (e.g. connect to a dead host): the daemon thread ends with it
                logger.warning(f'Port {self.port_id}: {self._label}: link thread did not stop within {timeout:.0f} s')
        self._set_state(STOPPED)

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_connected(self) -> bool:
        return self._state == CONNECTED

    @property
    def my_node_id(self) -> str:
        return self._my_id

    def status(self) -> dict:
        with self._lock:
            result = dict(self._stats)
            result.update(state=self._state, my_id=self._my_id, last_error=self._last_error,
                          last_backoff=self._last_backoff,
                          tx_queued=self._tx_q.qsize(), rx_queued=self._rx_q.qsize())
        return result

    # ------------------------------------------------------------------ port thread API (never blocks)
    def send(self, payload: bytes, portnum: int, dest: str = BROADCAST_ID, channel: int = 0, hop_limit: int = 3,
             want_ack: bool = False) -> bool:
        """ Queues one packet for the device. False: not connected or queue full (packet dropped, counted). """
        if self._state != CONNECTED:
            self._count('tx_drop')
            return False
        try:
            self._tx_q.put_nowait((bytes(payload), int(portnum), str(dest or BROADCAST_ID), int(channel),
                                   int(hop_limit), bool(want_ack)))
        except queue.Full:
            self._count('tx_drop')
            log_throttled(logger, logging.WARNING, ('mesh_tx_full', self.port_id),
                          f'Port {self.port_id}: {self._label}: TX queue full, packet dropped')
            return False
        return True

    def receive(self, timeout: float = 0.0):
        """ Next received MeshPacket or None; waits up to timeout seconds (port thread: short, N7). """
        try:
            if timeout > 0:
                return self._rx_q.get(timeout=timeout)
            return self._rx_q.get_nowait()
        except queue.Empty:
            return None

    # ------------------------------------------------------------------ library callbacks (reader thread)
    def on_receive(self, packet, interface=None):
        # names 'packet'/'interface' are the pubsub message data of the library
        if interface is not self._iface or self._iface is None:
            self._count('rx_foreign')       # another mesh port or a stale interface
            return
        mesh_packet = normalize_packet(packet, rx_time=self._clock())
        if mesh_packet is None or mesh_packet.portnum not in self._want:
            return
        try:
            self._rx_q.put_nowait(mesh_packet)
            self._count('rx')
        except queue.Full:
            self._count('rx_drop')
            log_throttled(logger, logging.WARNING, ('mesh_rx_full', self.port_id),
                          f'Port {self.port_id}: {self._label}: RX queue full, packet dropped')

    def on_lost(self, interface=None):
        if interface is not None and interface is not self._iface:
            return
        self._lost_evt.set()

    # ------------------------------------------------------------------ link thread
    def _run(self, stop_evt: threading.Event):
        backoff = self._backoff_min
        while not stop_evt.is_set():
            iface = self._connect(stop_evt)
            if iface is None:
                if stop_evt.is_set():
                    break
                self._set_state(BACKOFF)
                self._next_try = self._clock() + backoff
                stop_evt.wait(backoff)
                backoff = min(self._backoff_max, backoff * 2)
                continue
            connected_at = self._clock()
            self._serve(stop_evt)
            self._close_iface()
            if stop_evt.is_set():
                break
            lasted = self._clock() - connected_at
            # R18 S2: only a stable connection resets the backoff. A device that accepts and drops at once
            # (WiFi node with one TCP client: the phone app) must not be hammered every few seconds.
            stable = lasted >= STABLE_SEC
            if stable:
                backoff = self._backoff_min
            hint = '' if stable else f' (connection lasted {lasted:.0f} s - another client on the device?)'
            log_throttled(logger, logging.WARNING, ('mesh_lost', self.port_id),
                          f'Port {self.port_id}: {self._label}: connection lost, reconnect in {backoff:.0f} s{hint}')
            self._lost_at = self._clock()
            _audit(self.port_id, 'lost', self._label)
            self._set_state(BACKOFF)
            self._drain_tx()
            self._next_try = self._clock() + backoff
            self._last_backoff = backoff
            stop_evt.wait(backoff)
            if not stable:
                backoff = min(self._backoff_max, backoff * 2)
        self._set_state(STOPPED)

    def _connect(self, stop_evt: threading.Event):
        self._set_state(CONNECTING)
        self._lost_evt.clear()
        try:
            iface = self._driver.open(self._target, self._connect_timeout)
        except (Exception, SystemExit) as ex:      # older library versions call sys.exit() on errors (N1)
            with self._lock:
                self._stats['connect_fail'] += 1
                self._last_error = f'{type(ex).__name__}: {ex}'
            log_throttled(logger, logging.WARNING, ('mesh_connect', self.port_id),
                          f'Port {self.port_id}: {self._label}: cannot connect to {self._target_text()}: '
                          f'{type(ex).__name__}')
            logger.debug(f'Port {self.port_id}: {self._label}: connect error {ex!r}')
            return None
        if stop_evt.is_set():
            self._safe_close(iface)
            return None
        with self._lock:
            self._iface = iface
        try:
            self._driver.subscribe(self.on_receive, self.on_lost)
            my_id = self._driver.my_node_id(iface)
        except (Exception, SystemExit) as ex:
            # every reconnect may hit this (device gone again): one line with traceback per throttle window (LOGS M1)
            log_throttled(logger, logging.ERROR, ('mesh_setup', self.port_id),
                          f'Port {self.port_id}: {self._label}: setup after connect failed: {type(ex).__name__}',
                          exc_info=True)
            self._close_iface()
            return None
        with self._lock:
            self._my_id = my_id
            self._stats['connects'] += 1
            self._last_error = ''
        self._set_state(CONNECTED)
        if self._lost_at is not None:
            _audit(self.port_id, 'back', self._label, down_s=max(0.0, self._clock() - self._lost_at))
            self._lost_at = None
        log_throttled(logger, logging.INFO, ('mesh_connected', self.port_id),
                      f'Port {self.port_id}: {self._label}: connected to {self._target_text()}, node {my_id or "?"}')
        return iface

    def _serve(self, stop_evt: threading.Event):
        while not stop_evt.is_set() and not self._lost_evt.is_set():
            try:
                item = self._tx_q.get(timeout=TX_POLL_SEC)
            except queue.Empty:
                continue
            if self._wait_gap(stop_evt):
                self._count('tx_drop')
                return
            iface = self._iface
            if iface is None:
                self._count('tx_drop')
                return
            if self._over_budget():
                self._count('tx_budget')
                self._count('tx_drop')
                log_throttled(logger, logging.WARNING, ('mesh_tx_budget', self.port_id),
                              f'Port {self.port_id}: {self._label}: hourly budget of {self._budget} packets used up, '
                              f'packet dropped')
                continue
            payload, portnum, dest, channel, hop_limit, want_ack = item
            try:
                self._driver.send(iface, payload, portnum, dest, channel, hop_limit, want_ack)
            except (Exception, SystemExit) as ex:      # older library versions call sys.exit() (R19 NIT)
                self._count('tx_error')
                log_throttled(logger, logging.WARNING, ('mesh_lost', self.port_id),     # same key as 'lost' (LOGS M2)
                              f'Port {self.port_id}: {self._label}: send failed ({type(ex).__name__}), reconnect')
                logger.debug(f'Port {self.port_id}: {self._label}: send error {ex!r}')
                return
            self._last_tx = self._clock()
            if self._budget:
                self._sent_times.append(self._last_tx)
            self._count('tx')

    def _over_budget(self) -> bool:
        if not self._budget:
            return False
        limit = self._clock() - 3600.0
        while self._sent_times and self._sent_times[0] <= limit:
            self._sent_times.popleft()
        return len(self._sent_times) >= self._budget

    def _wait_gap(self, stop_evt: threading.Event) -> bool:
        """ Airtime gap before the next packet. True: stopped or connection lost meanwhile. """
        while True:
            if stop_evt.is_set() or self._lost_evt.is_set():
                return True
            wait = self._last_tx + self._tx_gap - self._clock()
            if wait <= 0:
                return False
            stop_evt.wait(min(wait, TX_POLL_SEC))

    def _drain_tx(self):
        """ Packets queued for a lost connection are stale (beacons, chat lines): drop and count them. """
        while True:
            try:
                self._tx_q.get_nowait()
            except queue.Empty:
                return
            self._count('tx_drop')

    def _close_iface(self):
        with self._lock:
            iface, self._iface = self._iface, None
        if iface is None:
            return
        try:
            self._driver.unsubscribe()
        except Exception as ex:
            logger.debug(f'Port {self.port_id}: {self._label}: unsubscribe: {ex!r}')
        self._safe_close(iface)

    def _safe_close(self, iface):
        try:
            self._driver.close(iface)
        except Exception as ex:
            logger.debug(f'Port {self.port_id}: {self._label}: close: {ex!r}')

    # ------------------------------------------------------------------ helpers
    def _set_state(self, state: str):
        with self._lock:
            self._state = state

    def _count(self, key: str, n: int = 1):
        with self._lock:
            self._stats[key] += n

    def _target_text(self) -> str:
        if self._target.get('conn') == CONN_SERIAL:
            return f"serial {mask_host(self._target.get('device', ''))}"
        return f"tcp {mask_host(self._target.get('host', ''))}:{self._target.get('port', '')}"
