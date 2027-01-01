"""
TESTWACHE-206: the AXIP line between two test instances as a UDP relay on 127.0.0.1 (test side only, the core is not
touched). Per pair two sockets: A sends to side_a (its peer address of B), the relay hands it on to B from side_b;
B sends to side_b, the relay hands it on to A from side_a. So each side sees one fixed address of the other.

    r = Relay()
    a_to_b, b_to_a = r.pair('A', a_udp, 'B', b_udp)   # A's address of B, B's address of A
    r.delay, r.jitter = 0.15, 0.05                     # seconds; order on the line is kept (FIFO per direction)
    r.drop = True                                      # the line is dead (timeout cases)
    r.i_frames('A>B', src, dst), r.first('B>A', ('DISC',)) - the raw line view (see there)
Standard library only.
"""
import random
import select
import socket
import threading
import time


class Relay:
    def __init__(self, delay=0.0, jitter=0.0, seed=206):
        self.delay, self.jitter = float(delay), float(jitter)
        self.drop = False
        self.drop_dir = None            # None: both ways; 'A>B': only that way
        self.dir_delay = {}             # 'A>B': extra seconds that way (a peer's TXD, the T2 trap)
        self.log = []
        self._lock = threading.Lock()
        self._rnd = random.Random(seed)
        self._socks = {}                # sock -> (label, out sock, target port)
        self._queue = []                # (due, n, out sock, target, data)
        self._last_due = {}
        self._n = 0
        self._stop = False
        self._cv = threading.Condition()
        threading.Thread(target=self._rx_loop, daemon=True).start()
        threading.Thread(target=self._tx_loop, daemon=True).start()

    @staticmethod
    def _sock():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(('127.0.0.1', 0))
        return s

    def pair(self, name_a, udp_a, name_b, udp_b):
        side_a, side_b = self._sock(), self._sock()
        with self._lock:
            self._socks[side_a] = (f'{name_a}>{name_b}', side_b, int(udp_b))
            self._socks[side_b] = (f'{name_b}>{name_a}', side_a, int(udp_a))
        return side_a.getsockname()[1], side_b.getsockname()[1]

    def _rx_loop(self):
        while not self._stop:
            with self._lock:
                socks = list(self._socks)
            if not socks:
                time.sleep(0.02)
                continue
            ready, _w, _x = select.select(socks, [], [], 0.05)
            for s in ready:
                try:
                    data, _src = s.recvfrom(65536)
                except OSError:
                    continue
                label, out, port = self._socks[s]
                now = time.monotonic()
                dead = self.drop and (self.drop_dir is None or self.drop_dir == label)
                rec = {'t_in': time.time(), 'label': label, 'data': data, 'dead': dead, 't_out': None}
                with self._lock:
                    self.log.append(rec)
                if dead:
                    continue
                d = self.delay + (self._rnd.uniform(-self.jitter, self.jitter) if self.jitter else 0.0)
                d += float(self.dir_delay.get(label, 0.0) or 0.0)
                due = max(now + max(0.0, d), self._last_due.get(label, 0.0))     # FIFO per direction
                self._last_due[label] = due
                with self._cv:
                    self._n += 1
                    self._queue.append((due, self._n, out, port, rec))
                    self._queue.sort()
                    self._cv.notify()

    def _tx_loop(self):
        while not self._stop:
            with self._cv:
                while not self._queue and not self._stop:
                    self._cv.wait(0.1)
                if self._stop:
                    return
                due, _n, out, port, rec = self._queue[0]
                wait = due - time.monotonic()
                if wait > 0:
                    self._cv.wait(min(wait, 0.05))
                    continue
                self._queue.pop(0)
            try:
                out.sendto(rec['data'], ('127.0.0.1', port))
                rec['t_out'] = time.time()
            except OSError:
                pass

    def close(self):
        self._stop = True
        with self._cv:
            self._cv.notify_all()
        for s in list(self._socks):
            try:
                s.close()
            except OSError:
                pass

    def frames(self, label: str, src: str = '', dst: str = '', since: float = 0.0) -> list:
        """ [(rec, frame)] of one way (src > dst calls) since a time, decoded (undecodable ones left out); after a
        SABME of that pair (either way) its I and S frames are decoded modulo 128, after a SABM modulo 8 """
        from axip_replay import decode_and_classify
        from ax25.ax25_l2.ax25dec_enc import AX25Frame
        from ax25.ax25_ports.ax25Port_AXIP import axip_unwrap
        with self._lock:
            log = list(self.log)
        back = label.split('>')[1] + '>' + label.split('>')[0]
        out, modulo = [], 8
        for rec in log:
            if rec['label'] not in (label, back):
                continue
            f = decode_and_classify(rec['data']).frame
            if f is None:               # an I or S frame of modulo 128 the port decoder (modulo 8) refuses
                pack = axip_unwrap(rec['data'])[0]
                if pack is not None:
                    g = AX25Frame()
                    try:
                        g.decode_ax25frame(pack, modulo=128)
                        f = g
                    except Exception:   # noqa: BLE001 - not decodable either way: left out
                        f = None
            if f is None:
                continue
            pair = {f.from_call.call_str, f.to_call.call_str}
            if src and dst and pair != {src, dst}:
                continue
            flag = f.ctl_byte.flag
            if flag in ('SABME', 'SABM'):
                modulo = 128 if flag == 'SABME' else 8
            elif modulo == 128 and flag in ('I', 'RR', 'RNR', 'REJ', 'SREJ'):
                g = AX25Frame()
                try:
                    g.decode_ax25frame(axip_unwrap(rec['data'])[0], modulo=128)
                    f = g
                except Exception:       # noqa: BLE001 - not a frame of modulo 128: as decoded
                    pass
            if rec['t_in'] < since:
                continue
            if rec['label'] != label:
                if flag in ('SABME', 'SABM') and (not src or f.to_call.call_str == src):
                    out.append((rec, f, modulo))        # the other side starts a new connection of the pair
                continue
            if src and f.from_call.call_str != src or dst and f.to_call.call_str != dst:
                continue
            out.append((rec, f, modulo))
        return out

    def first(self, label: str, flags, src: str = '', dst: str = '', since: float = 0.0):
        """ the time a frame of these flags (e.g. ('DISC',)) entered the line first, or None """
        for rec, f, _m in self.frames(label, src, dst, since):
            if f.ctl_byte.flag in flags:
                return rec['t_in']
        return None

    def i_frames(self, label: str, src: str = '', dst: str = '', since: float = 0.0) -> list:
        """ the raw line view: [(t_out, payload)] of the I frames one way that left the relay, in N(S) order as a
        receiver takes them - repeats (the same N(S) again) once only """
        out = []
        expect = None
        fresh = False
        for rec, f, modulo in self.frames(label, src, dst, since):
            if rec['dead'] or rec['t_out'] is None:
                continue
            flag = f.ctl_byte.flag
            if flag in ('SABM', 'SABME'):
                fresh = True            # maybe a new connection of the pair - or only a repeat of the SABM (T1)
                continue
            if flag != 'I':
                continue
            ns = int(f.ctl_byte.ns)
            if fresh:
                fresh = False
                if ns == 0 or expect is None:
                    out = []            # numbering starts again: a new connection, its stream starts here
                    expect = ns
            if expect is None:
                expect = ns
            if ns != expect:
                continue
            expect = (ns + 1) % modulo
            out.append((rec['t_out'], bytes(f.payload or b'')))
        return out

    def i_payloads(self, label: str, src: str = '', dst: str = '', since: float = 0.0) -> bytes:
        return b''.join(p for _t, p in self.i_frames(label, src, dst, since))

    def describe(self, label: str, src: str = '', dst: str = '', since: float = 0.0, both=True, max_n=80) -> list:
        """ a short list of the frames of the pair (diagnosis in a failure message) """
        out = []
        labels = [label] + ([label.split('>')[1] + '>' + label.split('>')[0]] if both else [])
        for lab in labels:
            s, d = (src, dst) if lab == label else (dst, src)
            for rec, f, modulo in self.frames(lab, s, d, since):
                if rec['label'] != lab:
                    continue
                c = f.ctl_byte
                pay = bytes(f.payload or b'') if c.flag in ('I', 'UI') else b''
                out.append((round(rec['t_in'] - since, 3), lab, c.flag, getattr(c, 'ns', -1), getattr(c, 'nr', -1),
                            int(bool(c.pf)), modulo, 'X' if rec['dead'] else ('' if rec['t_out'] else '-'),
                            pay[:24]))
        out.sort(key=lambda x: x[0])
        return out[:max_n]
