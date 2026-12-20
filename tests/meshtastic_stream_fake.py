"""
Fake Meshtastic node speaking the stream client API (0x94 0xC3 frames, ToRadio/FromRadio, see
ax25/ax25_ports/mesh/meshtastic_proto.py). Node numbers and names are invented examples; nothing is sent anywhere.

FakeMeshtasticNode.transport() gives a transport for MeshtasticStreamDriver(transport_factory=...);
FakeMeshtasticNode.serve_tcp() serves the same fake on 127.0.0.1 (test ports 10097..10120).
"""
import queue
import socket
import threading

from ax25.ax25_ports.mesh import meshtastic_proto as mt
from ax25.ax25_ports.mesh import protowire as pw

MY_NUM = 0x0000a001
PEER_NUM = 0x0000c003


# ---------------------------------------------------------------------- FromRadio builders (test side only)
def from_my_info(num: int) -> bytes:
    return pw.field_bytes(3, pw.field_varint(1, num))


def from_node_info(num: int, long_name: str) -> bytes:
    user = pw.field_string(1, f'!{num:08x}') + pw.field_string(2, long_name)
    return pw.field_bytes(4, pw.field_varint(1, num) + pw.field_bytes(2, user)
                          + pw.field_bytes(3, pw.field_varint(1, 1)))   # 3 position: must be skipped


def from_config_complete(nonce: int) -> bytes:
    return pw.field_varint(7, nonce)


def from_rebooted() -> bytes:
    return pw.field_bool(8, True)


def from_queue_status(res: int, free: int, packet_id: int = 0) -> bytes:
    return pw.field_bytes(11, pw.field_varint(1, res) + pw.field_varint(2, free) + pw.field_varint(3, 16)
                          + pw.field_varint(4, packet_id))


def from_packet(payload: bytes, portnum: int, src: int = PEER_NUM, dest: int = mt.BROADCAST_NUM, channel: int = 0,
                hop_start: int = 3, hop_limit: int = 2, encrypted: bool = False, packet_id: int = 7) -> bytes:
    inner = pw.field_fixed32(1, src) + pw.field_fixed32(2, dest) + (pw.field_varint(3, channel) if channel else b'')
    if encrypted:
        inner += pw.field_bytes(5, b'\x01\x02\x03')
    else:
        inner += pw.field_bytes(4, pw.field_varint(1, portnum) + pw.field_bytes(2, payload))
    inner += (pw.field_fixed32(6, packet_id) + pw.field_float(8, 5.25) + pw.field_varint(9, hop_limit)
              + pw.field_varint(12, -97) + pw.field_varint(15, hop_start))
    return pw.field_bytes(2, inner)


class FakeMeshtasticNode:
    def __init__(self, my_num: int = MY_NUM, nodes: int = 3):
        self.my_num = my_num
        self.nodes = nodes
        self.sent = []                  # (payload, portnum, dest num, channel, hop_limit, want_ack, id)
        self.received = []              # ToRadio kinds in order: want_config / packet / heartbeat / disconnect
        self.silent = False             # no config answer (timeout test)
        self.debug_noise = True         # boot log text between frames, as a serial node prints it
        self.queue_res = 0
        self.closed = threading.Event()
        self._out = queue.Queue()
        self._deframer = mt.Deframer()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ test side
    def transport(self):
        return _Transport(self)

    def put(self, message: bytes):
        self._out.put(mt.frame(message))

    def inject(self, payload: bytes, portnum: int, **kw):
        self.put(from_packet(payload, portnum, **kw))

    def garbage(self, data: bytes):
        self._out.put(data)

    def reboot(self):
        self.put(from_rebooted())

    def drop_connection(self):
        self.closed.set()
        self._out.put(None)

    # ------------------------------------------------------------------ device side
    def _write(self, data: bytes):
        if self.closed.is_set():
            raise OSError('closed')
        with self._lock:
            messages = self._deframer.feed(data)
        assert not self._deframer.take_debug(), 'host sent bytes outside frames'
        for message in messages:
            self._to_radio(message)

    def _to_radio(self, message: bytes):
        ((field, _wt, value),) = list(pw.fields(message))       # ToRadio: exactly one field (oneof)
        if field == mt.TO_WANT_CONFIG_ID:
            self.received.append('want_config')
            if self.silent:
                return
            if self.debug_noise:
                self.garbage(b'INFO | ??:??:?? 1 [Main] boot log line\r\n')
            self.put(from_my_info(self.my_num))
            for index in range(self.nodes):
                self.put(from_node_info(self.my_num + index, f'MD{index + 1}ABC test'))
            self.put(pw.field_bytes(5, b''))                       # 5 config: ignored by PoPT
            self.put(from_config_complete(value))
        elif field == mt.TO_PACKET:
            self.received.append('packet')
            packet = mt.parse_mesh_packet(value)
            self.sent.append((packet['decoded']['payload'], packet['decoded']['portnum'], packet['to'],
                              packet['channel'], packet.get('hopLimit', 0), packet.get('wantAck', False),
                              packet['id']))
            self.put(from_queue_status(self.queue_res, 15, packet['id']))
        elif field == mt.TO_HEARTBEAT:
            self.received.append('heartbeat')
        elif field == mt.TO_DISCONNECT:
            self.received.append('disconnect')
        else:
            self.received.append(f'field{field}')

    def _read(self, timeout: float) -> bytes:
        try:
            data = self._out.get(timeout=timeout)
        except queue.Empty:
            return b''
        if data is None:
            raise EOFError('fake node closed')
        return data

    # ------------------------------------------------------------------ TCP
    def serve_tcp(self, first_port: int = 10097, last_port: int = 10120):
        """ Accepts one client on the first free 127.0.0.1 port of the range. Returns (server socket, port). """
        for port in range(first_port, last_port + 1):
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                server.bind(('127.0.0.1', port))
                break
            except OSError:
                server.close()
        else:
            raise OSError(f'no free test port in {first_port}..{last_port}')
        server.listen(1)

        def run():
            try:
                conn, _addr = server.accept()
            except OSError:
                return
            conn.settimeout(0.1)

            def pump_out():
                while not self.closed.is_set():
                    try:
                        data = self._read(0.1)
                    except EOFError:
                        break
                    if data:
                        try:
                            conn.sendall(data)
                        except OSError:
                            break
                conn.close()
            threading.Thread(target=pump_out, daemon=True).start()
            while not self.closed.is_set():
                try:
                    data = conn.recv(512)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
                try:
                    self._write(data)
                except OSError:
                    break
        threading.Thread(target=run, daemon=True).start()
        return server, port


class _Transport:
    def __init__(self, fake: FakeMeshtasticNode):
        self._fake = fake

    def read(self) -> bytes:
        return self._fake._read(0.05)

    def write(self, data: bytes):
        self._fake._write(data)

    def close(self):
        self._fake.closed.set()
        self._fake._out.put(None)
