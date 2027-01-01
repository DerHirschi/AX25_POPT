"""
A raw AX.25 station over AXIP for the R83 Telnet charset hunt (KOORDINATION>TESTWACHE-234, follow-up): it shows
the exact bytes PoPT passes on, and sends exact bytes back. Written from AX.25 2.0 and the AXIP wrapping (frame +
CRC-16/X.25, low byte first), not from PoPT code. Modulo 8, no retransmission (loopback), window 4; answers back over the digi path of the SABM.
Loopback only; calls MD<n>xxx.
"""
import socket
import threading
import time

UI, SABM, UA, DISC, DM = 0x03, 0x2F, 0x63, 0x43, 0x0F
PF = 0x10
PID_TEXT = 0xF0


def crc_x25(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def enc_call(call: str, last: bool, c_bit: bool) -> bytes:
    base, _sep, ssid = call.upper().partition('-')
    out = bytes((ord(ch) << 1) for ch in base.ljust(6)[:6])
    return out + bytes([0x60 | (int(ssid or 0) << 1) | (0x80 if c_bit else 0) | (1 if last else 0)])


def dec_call(data: bytes) -> str:
    base = ''.join(chr(b >> 1) for b in data[:6]).strip()
    ssid = (data[6] >> 1) & 0x0F
    return base if not ssid else '%s-%d' % (base, ssid)


class AxipPeer:
    """ station `call` on UDP 127.0.0.1:port, talking to PoPT's AXIP port at 127.0.0.1:remote_port """

    def __init__(self, call, port, remote_port):
        self.call, self.remote = call, ('127.0.0.1', remote_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', port))
        self.sock.settimeout(0.2)
        self.lock = threading.Lock()
        self.rx = bytearray()           # info of all I frames received in order
        self.peer = None                # call of the other side of the link
        self.path = []                  # digis back to it (reverse of the SABM path)
        self.connected = False
        self.vs = self.vr = self.va = 0
        self.frames = []                # (kind, info) log
        self.wire = []                  # (direction, head of the frame) for failure messages
        self._stop = False
        self._thread = threading.Thread(target=self._loop, name='axip-peer', daemon=True)
        self._thread.start()

    # -- wire
    def _send(self, dest, ctl, info=b'', pid=None, command=True):
        path = list(self.path) if dest == self.peer else []
        frame = enc_call(dest, False, command) + enc_call(self.call, not path, not command)
        for n, digi in enumerate(path):
            frame += enc_call(digi, n == len(path) - 1, False)      # H bit clear: the digi still repeats
        frame += bytes([ctl])
        if pid is not None:
            frame += bytes([pid]) + info
        self.wire.append(('tx', frame[:16]))
        self.sock.sendto(frame + bytes([crc_x25(frame) & 0xFF, crc_x25(frame) >> 8]), self.remote)

    def beacon(self, dest='ID', text=b'raw station'):
        self._send(dest, UI, text, PID_TEXT)

    def _loop(self):
        while not self._stop:
            try:
                data, _addr = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if len(data) < 17 or crc_x25(data[:-2]) != (data[-2] | (data[-1] << 8)):
                continue
            self._rx(data[:-2])

    def _rx(self, frame):
        self.wire.append(('rx', frame[:20]))
        dest, src = dec_call(frame[0:7]), dec_call(frame[7:14])
        i, digis = 14, []
        while not frame[i - 1] & 1 and i + 7 <= len(frame):      # digis (the node itself digipeats)
            digis.append(dec_call(frame[i:i + 7]))
            i += 7
        if dest != self.call or i >= len(frame):
            return
        ctl = frame[i]
        command = bool(frame[6] & 0x80)
        pf = bool(ctl & PF)
        with self.lock:
            if ctl & 0x01 == 0:                                   # I frame
                ns, nr = (ctl >> 1) & 7, (ctl >> 5) & 7
                self.va = nr
                if ns == self.vr and self.connected:
                    self.rx += frame[i + 2:]
                    self.frames.append(('I', bytes(frame[i + 2:])))
                    self.vr = (self.vr + 1) % 8
                self._send(src, 0x01 | (self.vr << 5) | (PF if pf else 0), command=False)
            elif ctl & 0x03 == 0x01:                              # RR, RNR, REJ
                self.va = (ctl >> 5) & 7
                if command and pf:
                    self._send(src, 0x01 | (self.vr << 5) | PF, command=False)
            else:
                base = ctl & ~PF
                if base == SABM:
                    self.peer, self.connected, self.path = src, True, digis[::-1]
                    self.vs = self.vr = self.va = 0
                    self._send(src, UA | (PF if pf else 0), command=False)
                elif base == DISC:
                    self.connected = False
                    self._send(src, UA | (PF if pf else 0), command=False)

    # -- use
    def send(self, data: bytes, paclen=200, wait_s=20):
        """ data as I frames to the connected peer """
        end = time.monotonic() + wait_s
        for pos in range(0, len(data), paclen):
            while True:
                with self.lock:
                    if (self.vs - self.va) % 8 < 4:
                        ctl = (self.vr << 5) | (self.vs << 1)
                        self._send(self.peer, ctl, data[pos:pos + paclen], PID_TEXT)
                        self.vs = (self.vs + 1) % 8
                        break
                if time.monotonic() > end:
                    raise AssertionError('AXIP peer: no acknowledgement from %s' % self.peer)
                time.sleep(0.05)

    def wait_rx(self, count, start=0, wait_s=15) -> bytes:
        end = time.monotonic() + wait_s
        while True:
            with self.lock:
                got = bytes(self.rx[start:])
            if len(got) >= count or time.monotonic() > end:
                return got
            time.sleep(0.1)

    def close(self):
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass
