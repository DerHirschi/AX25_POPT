"""
TESTWACHE-207: AXIP mock-up peer - a minimal AX.25 2.0 terminal (modulo 8) in the test process, on one UDP socket
on 127.0.0.1, for the hard case of the CLI state tests: full duplex, no TXD, no T2 (every I frame is answered at
once with RR), the user types while the other side still sends. AXIP datagram = AX.25 frame + CRC-X25 (LSB first),
as ax25/ax25_ports/ax25Port_AXIP.py.

Kept to the AX.25 rules (no impossible frames): no I frame before the UA, N(S)/N(R) in sequence, window k (default
7, below the modulo), P/F: a command with P=1 gets its response with F=1 at once; the mock-up itself polls only
when T1 runs out (a retry), never while the other side sends (the T2/RR+P trap of BPQ, doc t2-timing). A frame out
of sequence gets one REJ. Retries (T1) are counted (`retries`): on loopback there should be none.

    stack = MockStack()                    # binds 127.0.0.1:0, stack.port
    link = stack.link('MD1ABC', 'MD2XYZ', ('127.0.0.1', udp_of_peer))
    link.connect(); link.send(b'MH\\r'); link.wait_for(rb'...', 20); link.disc()
"""
import re
import select
import socket
import threading
import time

PID_TEXT = 0xF0
SABM, UA, DISC, DM, FRMR = 0x2F, 0x63, 0x43, 0x0F, 0x87
RR, RNR, REJ = 0x01, 0x05, 0x09


def crc_x25(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def _addr(call: str, last: bool, c_bit: bool) -> bytes:
    base, _s, ssid = call.upper().partition('-')
    out = bytes((ord(ch) << 1) for ch in base.ljust(6)[:6])
    return out + bytes([0x60 | (int(ssid or 0) << 1) | (0x80 if c_bit else 0) | (1 if last else 0)])


def _call(a7: bytes) -> str:
    call = bytes(x >> 1 for x in a7[:6]).decode('ascii', 'replace').strip()
    ssid = (a7[6] >> 1) & 0x0F
    return call + ('-%d' % ssid if ssid else '')


def parse(raw: bytes):
    """ (dst, src, is_command, ctl, info) of an AXIP datagram (CRC checked), None if not readable / via digis """
    if len(raw) < 17:
        return None
    frame, crc = raw[:-2], raw[-2] | (raw[-1] << 8)
    if crc_x25(frame) != crc:
        return None
    if not frame[13] & 1:
        return None                     # with digis: not for the mock-up
    dst, src = _call(frame[0:7]), _call(frame[7:14])
    cmd = bool(frame[6] & 0x80) and not frame[13] & 0x80
    return dst, src, cmd, frame[14], frame[15:]


class MockLink:
    def __init__(self, stack, own: str, dest: str, addr, k: int = 7, paclen: int = 128, t1: float = 3.0):
        self.stack, self.own, self.dest, self.addr = stack, own.upper(), dest.upper(), addr
        self.k, self.paclen, self.t1 = k, paclen, t1
        self.cv = threading.Condition()
        self.state = 'closed'           # closed | setup | up | disc
        self.vs = self.vr = self.va = 0
        self.unack = {}                 # ns -> info
        self.txq = []                   # info blocks waiting for the window
        self.rx = bytearray()
        self.rej_sent = False
        self.t1_at = None
        self.retries = 0
        self.frames_in = self.frames_out = 0
        self.events = []                # ('UA'|'DM'|'DISC'|'FRMR', time)

    # -- frames
    def _tx(self, ctl: int, command: bool, info: bytes = None):
        frame = _addr(self.dest, False, command) + _addr(self.own, True, not command) + bytes([ctl])
        if info is not None:
            frame += bytes([PID_TEXT]) + info
        crc = crc_x25(frame)
        self.stack.sock.sendto(frame + bytes([crc & 0xFF, crc >> 8]), self.addr)
        self.frames_out += 1

    def _i(self, ns: int, info: bytes, poll=False):
        self._tx((self.vr << 5) | (0x10 if poll else 0) | (ns << 1), True, info)

    def _pump(self):
        """ (lock held) I frames out while the window allows """
        while self.state == 'up' and self.txq and len(self.unack) < self.k:
            info = self.txq.pop(0)
            ns = self.vs
            self.unack[ns] = info
            self.vs = (self.vs + 1) % 8
            self._i(ns, info)
            if self.t1_at is None:
                self.t1_at = time.monotonic() + self.t1

    def _ack(self, nr: int):
        while self.va != nr and self.va in self.unack:
            del self.unack[self.va]
            self.va = (self.va + 1) % 8
        self.va = nr
        self.t1_at = (time.monotonic() + self.t1) if self.unack else None

    def handle(self, cmd: bool, ctl: int, info: bytes):
        with self.cv:
            self.frames_in += 1
            pf = bool(ctl & 0x10)
            if ctl & 1 == 0:                                    # I frame
                if self.state != 'up':
                    if cmd and pf:
                        self._tx(DM | 0x10, False)
                    return
                ns, nr = (ctl >> 1) & 7, ctl >> 5
                self._ack(nr)
                if ns == self.vr:
                    self.vr = (self.vr + 1) % 8
                    self.rx.extend(info[1:])                    # info[0] = PID
                    self.rej_sent = False
                    self._tx((self.vr << 5) | RR | (0x10 if pf else 0), False)
                elif not self.rej_sent:
                    self.rej_sent = True
                    self._tx((self.vr << 5) | REJ | (0x10 if pf else 0), False)
                elif pf:
                    self._tx((self.vr << 5) | RR | 0x10, False)
                self._pump()
            elif ctl & 3 == 1:                                  # S frame
                if self.state != 'up':
                    return
                nr, typ = ctl >> 5, ctl & 0x0F
                self._ack(nr)
                if typ == REJ:
                    resend = sorted(self.unack, key=lambda n: (n - self.va) % 8)
                    for ns in resend:
                        self._i(ns, self.unack[ns])
                if cmd and pf:
                    self._tx((self.vr << 5) | RR | 0x10, False)
                if typ != RNR:
                    self._pump()
            else:                                               # U frame
                u = ctl & ~0x10
                if u == UA:
                    self.events.append(('UA', time.monotonic()))
                    if self.state == 'setup':
                        self.state = 'up'
                        self._pump()
                    elif self.state == 'disc':
                        self.state = 'closed'
                elif u == DM:
                    self.events.append(('DM', time.monotonic()))
                    self.state = 'closed'
                elif u == DISC:
                    self.events.append(('DISC', time.monotonic()))
                    self._tx(UA | (0x10 if pf else 0), False)
                    self.state = 'closed'
                elif u == SABM:
                    # the other side resets the link: accept (UA), sequence numbers from 0
                    self.events.append(('SABM', time.monotonic()))
                    self.vs = self.vr = self.va = 0
                    self.unack.clear()
                    self._tx(UA | (0x10 if pf else 0), False)
                    self.state = 'up'
                elif u == FRMR:
                    self.events.append(('FRMR', time.monotonic()))
            self.cv.notify_all()

    def tick(self):
        with self.cv:
            if self.t1_at is None or time.monotonic() < self.t1_at:
                return
            self.retries += 1
            if self.state == 'setup':
                self._tx(SABM | 0x10, True)
            elif self.state == 'disc':
                self._tx(DISC | 0x10, True)
            elif self.state == 'up' and self.unack:
                # T1: poll the other side (RR P=1); its F answer has N(R), REJ logic resends the rest
                self._tx((self.vr << 5) | RR | 0x10, True)
                first = sorted(self.unack, key=lambda n: (n - self.va) % 8)[0]
                self._i(first, self.unack[first])
            if self.retries > 20:
                self.state = 'closed'
                self.t1_at = None
                self.cv.notify_all()
                return
            self.t1_at = time.monotonic() + self.t1

    def raw(self, ctl: int, command: bool = True, info: bytes = None):
        """ one frame as given, whatever the state (tests of frames after the end: AX.25 wants DM, no link) """
        with self.cv:
            self._tx(ctl, command, info)

    def wait_event(self, kind: str, after: float, t: float = 10.0) -> bool:
        """ a frame of kind ('UA', 'DM', 'DISC', 'SABM', 'FRMR') came after the monotonic time after """
        with self.cv:
            return bool(self.cv.wait_for(lambda: any(k == kind and at >= after for k, at in self.events), t))

    # -- user side
    def connect(self, t: float = 20.0) -> bool:
        with self.cv:
            self.state = 'setup'
            self.vs = self.vr = self.va = 0
            self._tx(SABM | 0x10, True)
            self.t1_at = time.monotonic() + self.t1
            ok = self.cv.wait_for(lambda: self.state != 'setup', t)
            self.t1_at = None if not self.unack else self.t1_at
            return bool(ok) and self.state == 'up'

    def send(self, data: bytes):
        """ data in frames of at most paclen bytes, as fast as the window allows (no TXD, no wait) """
        with self.cv:
            for i in range(0, len(data), self.paclen):
                self.txq.append(bytes(data[i:i + self.paclen]))
            self._pump()

    def disc(self, t: float = 15.0) -> bool:
        with self.cv:
            if self.state == 'closed':
                return True
            self.state = 'disc'
            self.txq.clear()
            self._tx(DISC | 0x10, True)
            self.t1_at = time.monotonic() + self.t1
            return bool(self.cv.wait_for(lambda: self.state == 'closed', t))

    def wait_for(self, regex: bytes, since: int = 0, t: float = 20.0):
        """ re match in the RX text after since, None at the end of t """
        rx_ = re.compile(regex, re.S)
        end = time.monotonic() + t
        with self.cv:
            while True:
                m = rx_.search(bytes(self.rx), since)
                if m:
                    return m
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(min(left, 0.2))

    def text(self, since: int = 0) -> bytes:
        with self.cv:
            return bytes(self.rx[since:])

    def idle(self) -> bool:
        with self.cv:
            return not self.txq and not self.unack


class MockStack(threading.Thread):
    """ one UDP socket on 127.0.0.1, the links by (own call, dest call) """

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.port = self.sock.getsockname()[1]
        self.links = {}
        self.unknown = 0
        self.stop_ev = threading.Event()
        self.start()

    def link(self, own: str, dest: str, addr, **kw) -> MockLink:
        lk = MockLink(self, own, dest, addr, **kw)
        self.links[(lk.own, lk.dest)] = lk
        return lk

    def run(self):
        while not self.stop_ev.is_set():
            r, _w, _x = select.select([self.sock], [], [], 0.05)
            if r:
                try:
                    raw, src = self.sock.recvfrom(2048)
                except OSError:
                    continue
                p = parse(raw)
                if p is None:
                    self.unknown += 1
                    continue
                dst, src_call, cmd, ctl, info = p
                lk = self.links.get((dst.upper(), src_call.upper()))
                if lk is None:
                    self.unknown += 1
                    # a SABM to an unknown own call: DM (as any station without that link)
                    continue
                lk.handle(cmd, ctl, info)
            for lk in list(self.links.values()):
                lk.tick()

    def close(self):
        self.stop_ev.set()
        self.join(5)
        self.sock.close()
