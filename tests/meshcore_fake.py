"""
Fake MeshCore companion device for tests (behaviour after firmware v1.19.0, see meshcore_proto.py).

FakeMeshCore.transport() gives a transport object for MeshCoreDriver(transport_factory=...);
FakeMeshCore.serve_tcp() serves the same fake on 127.0.0.1 for the socket transport.
Names are invented examples, nothing is sent anywhere.
"""
import queue
import socket
import struct
import threading

from ax25.ax25_ports.mesh import meshcore_proto as mp


def device_frame(body: bytes) -> bytes:
    return b'>' + struct.pack('<H', len(body)) + body


class FakeMeshCore:
    def __init__(self, name: str = 'MD1ABC node', channels: int = 8):
        self.name = name
        self.channels = channels
        self.offline = []               # message bodies waiting for SYNC (firmware queue)
        self.sent = []                  # ('text', chan, text) / ('data', chan, data_type, payload)
        self.commands = []              # command codes in order
        self.refuse = None              # error code for the next send commands (e.g. 3 = table_full)
        self.silent = False             # never answer (timeout test)
        self.noise_before_answer = True  # a raw log push (0x88) before every answer, as on a busy channel
        self.closed = threading.Event()
        self._out = queue.Queue()
        self._buf = bytearray()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ test side
    def transport(self):
        return _Transport(self)

    def push_message(self, body: bytes, notify: bool = True):
        with self._lock:
            self.offline.append(body)
            if len(self.offline) > 16:      # firmware drops the oldest
                self.offline.pop(0)
        if notify:
            self._out.put(device_frame(bytes((mp.PUSH_MSG_WAITING,))))

    def channel_data(self, payload: bytes, channel: int = 0, data_type: int = mp.DATA_TYPE_POPT, seq: int = 1):
        data = bytes((seq,)) + payload
        self.push_message(bytes((mp.RESP_CHANNEL_DATA, 40, 0, 0, channel, 1)) + struct.pack('<H', data_type)
                          + bytes((len(data),)) + data)

    def channel_text(self, sender: str, text: str, channel: int = 0, notify: bool = True):
        self.push_message(bytes((mp.RESP_CHANNEL_MSG_V3, 0xF8, 0, 0, channel, 2, 0)) + struct.pack('<I', 1)
                          + f'{sender}: {text}'.encode('utf-8'), notify)

    def direct_text(self):
        self.push_message(bytes((mp.RESP_CONTACT_MSG_V3,)) + bytes(16) + b'secret')

    def garbage(self, data: bytes):
        self._out.put(data)

    def drop_connection(self):
        self.closed.set()
        self._out.put(None)

    # ------------------------------------------------------------------ device side
    def _write(self, data: bytes):
        if self.closed.is_set():
            raise OSError('closed')
        self._buf.extend(data)
        while len(self._buf) >= 3:
            assert self._buf[0] == mp.FRAME_TO_DEVICE, 'host sent a bad frame start'
            length = struct.unpack('<H', bytes(self._buf[1:3]))[0]
            if len(self._buf) < 3 + length:
                return
            body = bytes(self._buf[3:3 + length])
            del self._buf[:3 + length]
            self._command(body)

    def _answer(self, body: bytes):
        if self.silent:
            return
        if self.noise_before_answer:
            self._out.put(device_frame(b'\x88\x10\xb0raw-air-bytes'))
        self._out.put(device_frame(body))

    def _command(self, body: bytes):
        code = body[0]
        self.commands.append(code)
        if code == mp.CMD_DEVICE_QUERY:
            self._answer(bytes((mp.RESP_DEVICE_INFO, 14, 50, self.channels)) + bytes(4) + bytes(12) + bytes(40)
                         + b'v1.19.0'.ljust(20, b'\0'))
        elif code == mp.CMD_APP_START:
            assert len(body) >= 8
            self._answer(bytes((mp.RESP_SELF_INFO, 1, 20, 22)) + bytes(54) + self.name.encode('utf-8'))
        elif code == mp.CMD_SYNC_NEXT_MESSAGE:
            with self._lock:
                body = self.offline.pop(0) if self.offline else bytes((mp.RESP_NO_MORE_MESSAGES,))
            self._answer(body)
        elif code in (mp.CMD_SEND_CHANNEL_TXT_MSG, mp.CMD_SEND_CHANNEL_DATA):
            channel = body[2] if code == mp.CMD_SEND_CHANNEL_TXT_MSG else body[1]
            if self.refuse:
                self._answer(bytes((mp.RESP_ERR, self.refuse)))
            elif channel >= self.channels:
                self._answer(bytes((mp.RESP_ERR, 2)))
            else:
                if code == mp.CMD_SEND_CHANNEL_TXT_MSG:
                    self.sent.append(('text', channel, body[7:].decode('utf-8')))
                else:
                    self.sent.append(('data', channel, struct.unpack('<H', body[3:5])[0], body[5:]))
                self._answer(bytes((mp.RESP_OK,)))
        else:
            self._answer(bytes((mp.RESP_ERR, 1)))

    def _read(self, timeout: float) -> bytes:
        try:
            data = self._out.get(timeout=timeout)
        except queue.Empty:
            return b''
        if data is None:
            raise EOFError('fake device closed')
        return data

    # ------------------------------------------------------------------ TCP
    def serve_tcp(self, first_port: int = 10097, last_port: int = 10120):
        """ Accepts one client on the first free 127.0.0.1 port of the range and bridges it to this fake.
        Returns (server socket, port). """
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
                self._write(data)
        threading.Thread(target=run, daemon=True).start()
        return server, port


class _Transport:
    def __init__(self, fake: FakeMeshCore):
        self._fake = fake

    def read(self) -> bytes:
        return self._fake._read(0.05)

    def write(self, data: bytes):
        self._fake._write(data)

    def close(self):
        self._fake.closed.set()
        self._fake._out.put(None)
