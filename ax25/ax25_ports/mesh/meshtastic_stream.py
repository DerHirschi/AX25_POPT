"""
Meshtastic device driver for MeshLink without the meshtastic library (MS2): own client API code
(meshtastic_proto.py) over TCP (socket) or serial (pyserial, already a PoPT dependency, imported on first use).
Same methods as link.LibDriver, so MeshLink and the port do not change.

Threads of one open device (MeshtasticDevice):
* reader  - reads the stream, splits frames (Deframer), parses FromRadio. Packets go to MeshLink.on_receive as
            dicts in the library's key names; my_info gives the own node number; config_complete_id ends the
            start-up; rebooted means the device restarted (link: reconnect). Never blocks on the port.
* keeper  - sends a heartbeat when nothing was written for HEARTBEAT_SEC (the interface description: needed to
            keep serial connections alive; harmless over TCP).
* MeshLink's link thread writes packets (one write lock, whole frames only).

Start-up (client API docs): ToRadio.want_config_id(nonce) -> the device sends its node DB and config ->
FromRadio.config_complete_id(nonce). PoPT reads only my_info from that dump; node infos are counted, not kept
(no positions, no keys, names give no rights anyway).
"""
import logging
import random
import threading
import time

from ax25.ax25_ports.mesh import meshtastic_proto as mt
from ax25.ax25_ports.mesh import protowire as pw
from ax25.ax25_ports.mesh.config import CONN_SERIAL
from ax25.ax25_ports.mesh.meshcore_driver import SocketTransport, SerialTransport
from ax25.ax25_ports.mesh.thread_guard import ThreadGuard
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

CONFIG_TIMEOUT = 30.0           # the node DB dump of a busy mesh takes a while over serial
HEARTBEAT_SEC = 60.0            # not given by the sources; checked at the device (MS2 test with the user)
QUEUE_LOW = 2                   # free entries in the device's TX queue below which PoPT counts 'queue_low'


class MeshtasticError(Exception):
    pass


class MeshtasticDevice:
    """ One open Meshtastic node (the 'interface' MeshLink holds). """

    def __init__(self, transport, clock=time.monotonic, rng=None, heartbeat: float = HEARTBEAT_SEC):
        self._transport = transport
        self._clock = clock
        self._rng = rng or random.SystemRandom()
        self._heartbeat = heartbeat
        self._deframer = mt.Deframer()
        self._write_lock = threading.Lock()
        self._closed = threading.Event()
        self._configured = threading.Event()
        self._nonce = 0
        self._last_write = clock()
        self._threads = []
        self.lost = threading.Event()
        self._lost_lock = threading.Lock()
        self.on_packet = None                   # fn(dict) set by the driver
        self.on_lost = None                     # fn() set by the driver
        self.my_num = 0
        self.stats = dict(frames=0, packets=0, encrypted=0, node_infos=0, bad=0, other=0, rebooted=0,
                          heartbeats=0, queue_low=0, queue_refused=0, resync=0, debug_bytes=0)
        self.queue_free = -1
        self._guard = ThreadGuard('Meshtastic stream', self._set_lost, self.stats)

    # ------------------------------------------------------------------ life cycle
    def start(self, timeout: float = CONFIG_TIMEOUT):
        """ Reader thread, want_config, wait for the end of the config dump, then the keeper thread. """
        self._start_thread(self._read_loop, 'mesh_stream_rx')
        self._nonce = self._rng.randrange(1, 0xFFFFFFFF)
        self.write(mt.to_want_config(self._nonce))
        if not self._configured.wait(timeout):
            raise MeshtasticError('no config from the device (not a Meshtastic node, or busy)')
        if self.lost.is_set():
            raise MeshtasticError('device lost during start-up')
        if not self.my_num:
            raise MeshtasticError('device sent no node number')
        self._start_thread(self._keep_loop, 'mesh_stream_hb')

    def _start_thread(self, target, name):
        thread = threading.Thread(target=target, name=name, daemon=True)
        self._threads.append(thread)
        thread.start()

    def close(self):
        if not self._closed.is_set() and not self.lost.is_set():
            try:
                self.write(mt.to_disconnect())
            except MeshtasticError:
                pass
        self._closed.set()
        self._configured.set()
        try:
            self._transport.close()
        except Exception as ex:
            logger.debug(f'Meshtastic stream: close: {ex!r}')
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(1.0)

    # ------------------------------------------------------------------ write (link / keeper thread)
    def write(self, message: bytes):
        data = mt.frame(message)
        with self._write_lock:
            if self._closed.is_set() or self.lost.is_set():
                raise MeshtasticError('device closed')
            try:
                self._transport.write(data)
            except OSError as ex:
                self._set_lost()
                raise MeshtasticError(f'write failed: {ex}') from ex
            self._last_write = self._clock()

    def new_packet_id(self) -> int:
        return self._rng.randrange(1, 0xFFFFFFFF)

    # ------------------------------------------------------------------ reader thread
    def _read_loop(self):
        while not self._closed.is_set():
            try:
                data = self._transport.read()
            except Exception as ex:
                if not self._closed.is_set():
                    logger.debug(f'Meshtastic stream: read error {ex!r}')
                    self._set_lost()
                return
            if not data:
                continue
            try:
                messages = self._deframer.feed(data)
            except Exception as ex:                 # deframer bug: the buffered bytes are lost, go on reading
                if self._guard.failed('deframer', ex):
                    return
                continue
            for message in messages:
                try:
                    self._on_message(message)
                except Exception as ex:             # one odd frame must not end the reader (Cleanup M4)
                    if self._guard.failed('frame', ex):
                        return
                else:
                    self._guard.ok('frame')
            self._deframer.take_debug()             # device debug console: not shown, not logged
            self.stats['resync'] = self._deframer.stats['resync']
            self.stats['debug_bytes'] = self._deframer.stats['debug_bytes']

    def _on_message(self, message: bytes):
        self.stats['frames'] += 1
        try:
            kind, value = mt.parse_from_radio(message)
        except pw.ProtoError as ex:
            self.stats['bad'] += 1
            logger.debug(f'Meshtastic stream: bad FromRadio: {ex}')
            return
        if kind == 'packet':
            self._on_packet(value)
        elif kind == 'my_info':
            self.my_num = value['my_node_num']
        elif kind == 'node_info':
            self.stats['node_infos'] += 1
        elif kind == 'config_complete_id':
            if value == self._nonce:
                self._configured.set()
        elif kind == 'queue_status':
            self.queue_free = value['free']
            if value['res'] != 0:
                self.stats['queue_refused'] += 1
            if value['free'] < QUEUE_LOW:
                self.stats['queue_low'] += 1
        elif kind == 'rebooted':
            self.stats['rebooted'] += 1
            logger.info('Meshtastic stream: device rebooted, reconnecting')
            self._set_lost()
        else:
            self.stats['other'] += 1

    def _on_packet(self, packet: dict):
        if 'decoded' not in packet:
            self.stats['encrypted'] += 1        # for other nodes / channels without key
            return
        self.stats['packets'] += 1
        callback = self.on_packet
        if callback is not None and self._configured.is_set():
            try:
                callback(packet)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('mesh_stream_handler', id(self)),      # per packet (LOGS M4)
                              f'Meshtastic stream: packet handler failed: {type(ex).__name__}', exc_info=True)

    # ------------------------------------------------------------------ keeper thread
    def _keep_loop(self):
        step = max(0.05, min(1.0, self._heartbeat / 4))
        while not self._closed.wait(step):
            if self.lost.is_set():
                return
            try:
                if self._clock() - self._last_write >= self._heartbeat:
                    self.write(mt.to_heartbeat())
                    self.stats['heartbeats'] += 1
                    self._guard.ok('heartbeat')     # only a written heartbeat resets the count (Cleanup review)
            except MeshtasticError:
                return                              # closed or write failed (lost is set by write())
            except Exception as ex:                 # Cleanup L5: no silent end of the heartbeat
                if self._guard.failed('heartbeat', ex):
                    return

    def _set_lost(self):
        with self._lost_lock:           # reader and writer may both see the loss: on_lost only once (R20b)
            if self.lost.is_set():
                return
            self.lost.set()
        self._configured.set()
        callback = self.on_lost
        if callback is not None and not self._closed.is_set():
            callback()


class MeshtasticStreamDriver:
    """ MeshLink driver for one Meshtastic port without the library (one driver object per port). """

    def __init__(self, transport_factory=None, clock=time.monotonic, rng=None, config_timeout: float = 0.0,
                 heartbeat: float = HEARTBEAT_SEC):
        self._transport_factory = transport_factory or self._open_transport
        self._clock = clock
        self._rng = rng
        self._config_timeout = config_timeout
        self._heartbeat = heartbeat
        self._dev = None
        self._on_receive = None
        self.stats = dict(tx_error=0)

    @staticmethod
    def _open_transport(target: dict, timeout: float):
        if target.get('conn') == CONN_SERIAL:
            return SerialTransport(target['device'], timeout)
        return SocketTransport(target['host'], target['port'], timeout)

    def open(self, target: dict, timeout: float):
        transport = self._transport_factory(target, timeout)
        dev = MeshtasticDevice(transport, clock=self._clock, rng=self._rng, heartbeat=self._heartbeat)
        try:
            dev.start(self._config_timeout or max(float(timeout), CONFIG_TIMEOUT))
        except Exception:
            dev.close()
            raise
        self._dev = dev
        return dev

    @staticmethod
    def close(iface):
        iface.close()

    def subscribe(self, on_receive, on_lost):
        dev = self._dev
        self._on_receive = on_receive
        if dev is None:
            return
        dev.on_packet = lambda packet, _dev=dev: on_receive(packet, interface=_dev)
        dev.on_lost = lambda _dev=dev: on_lost(interface=_dev)
        if dev.lost.is_set():
            on_lost(interface=dev)

    def unsubscribe(self):
        dev = self._dev
        if dev is not None:
            dev.on_packet = None
            dev.on_lost = None
        self._on_receive = None

    @staticmethod
    def my_node_id(iface) -> str:
        return mt.node_id(iface.my_num) if iface.my_num else ''

    def device_status(self) -> dict:
        dev = self._dev
        result = dict(self.stats)
        if dev is not None:
            result.update(dev.stats, queue_free=dev.queue_free)
        return result

    # ------------------------------------------------------------------ TX (link thread)
    def send(self, iface, payload: bytes, portnum: int, dest: str, channel: int, hop_limit: int, want_ack: bool):
        """ Raises MeshtasticError if the device is gone (MeshLink reconnects). """
        try:
            message = mt.to_packet(payload, portnum, dest, channel, hop_limit, want_ack, iface.new_packet_id())
        except ValueError as ex:                # too long / bad destination: a bug upstream, not the device
            self.stats['tx_error'] += 1
            logger.warning(f'Meshtastic stream: packet refused: {ex}')
            return
        iface.write(message)
