"""
MeshCore companion device driver for MeshLink (same methods as link.LibDriver).

No extra package: TCP via socket, serial via pyserial (already a PoPT dependency, imported on first use).
The protocol is in meshcore_proto.py.

Threads of one open device (MeshCoreDevice):
* reader  – reads the byte stream, splits frames. Pushes (>= 0x80) wake the worker, answers (< 0x80) go to the
            one waiting command. Never calls the port or blocks on a command.
* worker  – fetches waiting messages (SYNC_NEXT_MESSAGE until NO_MORE) after a MSG_WAITING push, and every
            SYNC_POLL_SEC as a fallback, and hands them to MeshLink.on_receive as packet dicts.
* MeshLink's link thread sends (command() is serialised by a lock: one command at a time, as the protocol says).

What PoPT maps:
* AX.25 envelope  <-> channel datagram (0x3E / 0x1B), data type DATA_TYPE_POPT, first byte a sequence number
                      (the firmware drops identical packets, e.g. the same beacon twice).
* chat text       <-> channel text (0x03 / 0x08, 0x11). The sender name is the free text before ": " –
                      MeshCore does not verify it. A pseudo node id '!' + crc32(name) keeps senders apart.
* direct messages of MeshCore are counted and ignored (no Converse bridge for MeshCore in this version).
Datagrams carry no sender: they get UNKNOWN_NODE; the AX.25 source call inside tells who sent it.
"""
import socket
import threading
import time
import zlib

from ax25.ax25_ports.mesh import meshcore_proto as mp
from ax25.ax25_ports.mesh.config import BROADCAST_ID, CONN_SERIAL, PORTNUM_PRIVATE, PORTNUM_TEXT, UNKNOWN_NODE
from ax25.ax25_ports.mesh.thread_guard import ThreadGuard
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
import logging

COMMAND_TIMEOUT = 5.0
SYNC_POLL_SEC = 30.0
SYNC_MAX_ROUND = 32             # messages fetched per round (device queue holds 16)
READ_TIMEOUT = 0.2
SERIAL_BAUD = 115200


class MeshCoreError(Exception):
    pass


class MeshCoreTimeout(MeshCoreError):
    pass


def node_of_name(name: str) -> str:
    """ Pseudo node id of a sender name (MeshCore channel messages carry no node id). """
    if not name:
        return UNKNOWN_NODE
    return f'!{zlib.crc32(name.encode("utf-8")) & 0xFFFFFFFF:08x}'


# ------------------------------------------------------------------ transports
class SocketTransport:
    def __init__(self, host: str, port: int, timeout: float):
        self._sock = socket.create_connection((host, int(port)), timeout=timeout)
        self._sock.settimeout(READ_TIMEOUT)

    def read(self) -> bytes:
        """ b'' = nothing yet; raises EOFError when the peer closed. """
        try:
            data = self._sock.recv(512)
        except socket.timeout:
            return b''
        if not data:
            raise EOFError('connection closed by the device')
        return data

    def write(self, data: bytes):
        self._sock.sendall(data)

    def close(self):
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()


class SerialTransport:
    def __init__(self, device: str, timeout: float):
        import serial               # pyserial, imported on first use
        self._ser = serial.Serial(device, SERIAL_BAUD, timeout=READ_TIMEOUT, write_timeout=timeout)

    def read(self) -> bytes:
        return self._ser.read(max(1, self._ser.in_waiting or 1))

    def write(self, data: bytes):
        self._ser.write(data)

    def close(self):
        self._ser.close()


# ------------------------------------------------------------------ device
class MeshCoreDevice:
    """ One open companion device (the 'interface' MeshLink holds). """

    def __init__(self, transport, name: str = '', clock=time.monotonic, command_timeout: float = COMMAND_TIMEOUT,
                 sync_poll: float = SYNC_POLL_SEC):
        self._transport = transport
        self._name = name
        self._clock = clock
        self._timeout = command_timeout
        self._sync_poll = sync_poll
        self._reader = mp.FrameReader()
        self._cmd_lock = threading.Lock()       # one command at a time
        self._answer_lock = threading.Lock()
        self._answer = None
        self._answer_evt = threading.Event()
        self._waiting = False
        self._waiting_code = -1
        self._wake = threading.Event()
        self._closed = threading.Event()
        self.lost = threading.Event()
        self._lost_lock = threading.Lock()
        self.on_message = None                  # fn(dict) set by the driver
        self.on_lost = None                     # fn() set by the driver
        self.node_name = ''
        self.fw_ver = 0
        self.stats = dict(frames=0, pushes=0, stray=0, garbage=0, direct_ignored=0, bad=0, sync=0)
        self._threads = []
        self._guard = ThreadGuard('MeshCore', self._set_lost, self.stats)

    def start_reader(self):
        thread = threading.Thread(target=self._read_loop, name='meshcore_rx', daemon=True)
        self._threads.append(thread)
        thread.start()

    def start_worker(self):
        thread = threading.Thread(target=self._sync_loop, name='meshcore_sync', daemon=True)
        self._threads.append(thread)
        thread.start()
        self._wake.set()                        # fetch what queued up while nobody listened

    def handshake(self, app_name: str = mp.APP_NAME):
        info = mp.parse_device_info(self.command(mp.cmd_device_query()))
        self.fw_ver = info['fw_ver']
        self.node_name = mp.parse_self_info(self.command(mp.cmd_app_start(app_name)))['name']

    def close(self):
        self._closed.set()
        self._wake.set()
        self._answer_evt.set()
        try:
            self._transport.close()
        except Exception as ex:
            logger.debug(f'MeshCore: close: {ex!r}')
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join(1.0)

    # ------------------------------------------------------------------ commands (link / worker thread)
    def command(self, body: bytes) -> bytes:
        """ Sends one command and returns its answer. Raises MeshCoreTimeout / MeshCoreError. """
        frame = mp.encode_frame(body)
        with self._cmd_lock:
            if self._closed.is_set() or self.lost.is_set():
                raise MeshCoreError('device closed')
            with self._answer_lock:
                self._answer = None
                self._answer_evt.clear()
                self._waiting = True
                self._waiting_code = body[0]
            try:
                self._transport.write(frame)
                if not self._answer_evt.wait(self._timeout) or self._answer is None:
                    if self._closed.is_set() or self.lost.is_set():
                        raise MeshCoreError('device closed')
                    self._set_lost()
                    raise MeshCoreTimeout(f'no answer to command 0x{body[0]:02x}')
                return self._answer
            except OSError as ex:
                self._set_lost()
                raise MeshCoreError(f'write failed: {ex}') from ex
            finally:
                with self._answer_lock:
                    self._waiting = False

    # ------------------------------------------------------------------ reader thread
    def _read_loop(self):
        while not self._closed.is_set():
            try:
                data = self._transport.read()
            except Exception as ex:
                if not self._closed.is_set():
                    logger.debug(f'MeshCore: read error {ex!r}')
                    self._set_lost()
                return
            if not data:
                continue
            try:
                bodies = self._reader.feed(data)
            except Exception as ex:                 # frame reader bug: go on reading
                if self._guard.failed('frame reader', ex):
                    return
                continue
            for body in bodies:
                try:
                    self._on_frame(body)
                except Exception as ex:             # one odd frame must not end the reader (Cleanup M5)
                    if self._guard.failed('frame', ex):
                        return
                else:
                    self._guard.ok('frame')
            self.stats['garbage'] = self._reader.garbage

    def _on_frame(self, body: bytes):
        self.stats['frames'] += 1
        if mp.is_push(body):
            self.stats['pushes'] += 1
            if body[0] == mp.PUSH_MSG_WAITING:
                self._wake.set()
            return                              # 0x88 raw log etc.: not used
        with self._answer_lock:
            # a message (0x07/0x08/0x10/0x11/0x1B) answers only SYNC, never a send command (review R18 N2)
            message_for_send = body[0] in mp.MESSAGE_CODES and self._waiting_code != mp.CMD_SYNC_NEXT_MESSAGE
            if self._waiting and self._answer is None and not message_for_send:
                self._answer = body
                self._answer_evt.set()
                return
        if body[0] in mp.MESSAGE_CODES:         # not expected without SYNC; accept it anyway
            self._deliver(body)
        else:
            self.stats['stray'] += 1

    # ------------------------------------------------------------------ worker thread
    def _sync_loop(self):
        while not self._closed.is_set():
            self._wake.wait(self._sync_poll)
            self._wake.clear()
            if self._closed.is_set():
                return
            try:
                self.sync_round()
            except MeshCoreError as ex:             # closed, or timeout/write error (they set lost)
                logger.debug(f'MeshCore: sync stopped: {ex!r}')
                return
            except Exception as ex:                 # Cleanup M5: the next round tries again
                if self._guard.failed('sync', ex):
                    return
            else:
                self._guard.ok('sync')

    def sync_round(self) -> int:
        """ Fetches waiting messages until NO_MORE (at most SYNC_MAX_ROUND). Returns the count. """
        count = 0
        while count < SYNC_MAX_ROUND and not self._closed.is_set():
            body = self.command(mp.cmd_sync_next())
            if not body or body[0] == mp.RESP_NO_MORE_MESSAGES:
                break
            count += 1
            self._deliver(body)
        else:
            self._wake.set()                    # more waiting: next round right away
        self.stats['sync'] += count
        return count

    def _deliver(self, body: bytes):
        try:
            msg = mp.parse_message(body)
        except mp.MeshCoreProtoError as ex:
            self.stats['bad'] += 1
            logger.debug(f'MeshCore: bad message: {ex}')
            return
        if msg is None:
            self.stats['stray'] += 1
            return
        if msg['kind'] == 'direct_text':
            self.stats['direct_ignored'] += 1
            return
        callback = self.on_message
        if callback is not None:
            try:
                callback(msg)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('meshcore_handler', id(self)),         # per message (LOGS M4)
                              f'MeshCore: message handler failed: {type(ex).__name__}', exc_info=True)

    def _set_lost(self):
        with self._lost_lock:           # reader and writer may both see the loss: on_lost only once (R20b)
            if self.lost.is_set():
                return
            self.lost.set()
        self._answer_evt.set()
        self._wake.set()
        callback = self.on_lost
        if callback is not None and not self._closed.is_set():
            callback()


# ------------------------------------------------------------------ driver
class MeshCoreDriver:
    """ MeshLink driver for one MeshCore port (one driver object per port). """

    def __init__(self, data_type: int = mp.DATA_TYPE_POPT, transport_factory=None, clock=time.time,
                 command_timeout: float = COMMAND_TIMEOUT, sync_poll: float = SYNC_POLL_SEC):
        self._data_type = data_type
        self._transport_factory = transport_factory or self._open_transport
        self._clock = clock                 # wall clock: MeshCore message timestamps
        self._command_timeout = command_timeout
        self._sync_poll = sync_poll
        self._dev = None
        self._on_receive = None
        self._on_lost = None
        self._seq = 0
        self._lock = threading.Lock()
        self.stats = dict(tx_refused=0, rx_other_type=0, tx_error=0)

    @staticmethod
    def _open_transport(target: dict, timeout: float):
        if target.get('conn') == CONN_SERIAL:
            return SerialTransport(target['device'], timeout)
        return SocketTransport(target['host'], target['port'], timeout)

    def open(self, target: dict, timeout: float):
        transport = self._transport_factory(target, timeout)
        dev = MeshCoreDevice(transport, command_timeout=self._command_timeout, sync_poll=self._sync_poll)
        dev.start_reader()
        try:
            dev.handshake()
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
        self._on_receive, self._on_lost = on_receive, on_lost
        if dev is None:
            return
        dev.on_message = lambda msg, _dev=dev: self._message(_dev, msg)
        dev.on_lost = lambda _dev=dev: on_lost(interface=_dev)
        if dev.lost.is_set():           # lost between handshake and here: on_lost was not set yet
            on_lost(interface=dev)
            return
        dev.start_worker()

    def unsubscribe(self):
        dev = self._dev
        if dev is not None:
            dev.on_message = None
            dev.on_lost = None
        self._on_receive = self._on_lost = None

    @staticmethod
    def my_node_id(iface) -> str:
        return node_of_name(iface.node_name)

    def device_status(self) -> dict:
        dev = self._dev
        result = dict(self.stats)
        if dev is not None:
            result.update(dev.stats, node_name=dev.node_name, fw_ver=dev.fw_ver)
        return result

    # ------------------------------------------------------------------ RX (reader / worker thread)
    def _message(self, dev, msg: dict):
        callback = self._on_receive
        if callback is None:
            return
        packet = dict(channel=msg['channel'], toId=BROADCAST_ID, rxSnr=msg.get('snr'))
        hops = mp.hops_of(msg['path_len'])
        if hops >= 0:
            packet.update(hopStart=hops, hopLimit=0)
        if msg['kind'] == 'channel_data':
            if msg['data_type'] != self._data_type or len(msg['payload']) < 2:
                self.stats['rx_other_type'] += 1
                return
            packet.update(fromId=UNKNOWN_NODE, decoded=dict(portnum=PORTNUM_PRIVATE, payload=msg['payload'][1:]))
        else:
            node = node_of_name(msg['sender'])
            packet.update(fromId=node, decoded=dict(portnum=PORTNUM_TEXT, payload=msg['text'].encode('utf-8')))
        callback(packet, interface=dev)

    # ------------------------------------------------------------------ TX (link thread)
    def send(self, iface, payload: bytes, portnum: int, dest: str, channel: int, hop_limit: int, want_ack: bool):
        """ Hop limit and ACK do not exist for MeshCore channel messages. Raises only if the device is gone. """
        if dest not in ('', BROADCAST_ID):
            self.stats['tx_refused'] += 1        # direct messages are not supported (see module doc)
            return
        if portnum == PORTNUM_TEXT:
            body = mp.cmd_send_channel_text(channel, bytes(payload).decode('utf-8', 'replace'), int(self._clock()))
        else:
            self._seq = (self._seq + 1) & 0xFF
            body = mp.cmd_send_channel_data(channel, bytes((self._seq,)) + bytes(payload), self._data_type)
        ok, error = mp.result_of(iface.command(body))
        if not ok:
            self.stats['tx_error'] += 1
            log_throttled(logger, logging.WARNING, ('meshcore_tx', id(self), error),
                          f'MeshCore: device refused a packet ({error})'
                          + (': channel not configured on the device' if error == 'not_found' else ''))
