"""
Fault proxy for UDP and TCP on 127.0.0.1 (TESTWACHE R83, test tool only: no root, no tc/netem, nothing changed on
the system). Between a client and a server of the test process; the proxy listens on 127.0.0.1 with a port
the system chooses (port 0).

    with UdpFaultProxy(('127.0.0.1', server_port), seed=7, loss=0.5) as px:
        sock.sendto(data, px.address)            # the client talks to px.address instead of the server
        ...
        px.dropped                               # [(direction, packet number)] - the same for the same seed
    with TcpFaultProxy(('127.0.0.1', server_port), seed=7, delay=0.05, split=3) as px: ...

UDP (per datagram, each direction 'up' (client -> server) and 'down' its own random.Random('<seed>:<dir>')):
    loss      share of datagrams dropped
    delay     fixed delay in s, jitter: + uniform(0, jitter)
    reorder   share of datagrams held back and sent after the next one (swapped)
    dup       share of datagrams sent twice
    gone(t)   "peer gone": for t seconds everything is dropped (both directions), counted in gone_dropped
TCP (per read chunk; a stream keeps its order):
    delay / jitter per chunk, split: chunks cut into pieces of at most split bytes (sent one by one, framing tests)
    gone(t)   every open connection is closed at once, new ones are accepted and closed at once for t seconds
Stop: close() / leaving the with block ends every thread (joined, at most 2 s each); threads are named
'faultproxy-...' so a test can check that none is left.
"""
import heapq
import random
import select
import socket
import threading
import time

LOCAL = '127.0.0.1'
POLL_S = 0.02
BUF = 65536


def _check_local(addr):
    host = addr[0]
    if host not in ('127.0.0.1', 'localhost'):
        raise ValueError('faultproxy: only 127.0.0.1, not %r' % (host,))
    return (LOCAL, int(addr[1]))


class _Base(object):
    kind = 'base'

    def __init__(self, target, seed=0, delay=0.0, jitter=0.0):
        self.target = _check_local(target)
        self.seed = int(seed)
        self.delay = float(delay)
        self.jitter = float(jitter)
        self._rng = {d: random.Random('%d:%s' % (self.seed, d)) for d in ('up', 'down')}
        self._stop = threading.Event()
        self._threads = []
        self._lock = threading.Lock()
        self._gone_until = 0.0
        self.gone_dropped = 0
        self.address = None

    def _spawn(self, fn, *args, name=''):
        t = threading.Thread(target=fn, args=args, name='faultproxy-%s-%s' % (self.kind, name), daemon=True)
        self._threads.append(t)
        t.start()
        return t

    def _wait(self, direction):
        extra = self._rng[direction].uniform(0, self.jitter) if self.jitter else 0.0
        return self.delay + extra

    def gone(self, seconds):
        """ peer gone for seconds from now """
        with self._lock:
            self._gone_until = time.monotonic() + float(seconds)
        self._on_gone()

    def _on_gone(self):
        pass

    def is_gone(self):
        return time.monotonic() < self._gone_until

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        self._stop.set()
        self._close_sockets()
        me = threading.current_thread()
        for t in self._threads:
            if t is not me:
                t.join(2.0)
        self._threads = [t for t in self._threads if t.is_alive()]

    def _close_sockets(self):
        pass

    def alive_threads(self):
        return [t for t in self._threads if t.is_alive()]


# ======================================================================================================== UDP
class UdpFaultProxy(_Base):
    kind = 'udp'

    def __init__(self, target, seed=0, loss=0.0, delay=0.0, jitter=0.0, reorder=0.0, dup=0.0):
        _Base.__init__(self, target, seed, delay, jitter)
        self.loss, self.reorder, self.dup = float(loss), float(reorder), float(dup)
        self.count = {'up': 0, 'down': 0}
        self.dropped = []               # (direction, number)
        self.duplicated = []
        self.swapped = []
        self.sent = []                  # (direction, number) in the order they left the proxy
        self._held = {'up': None, 'down': None}
        self._queue = []                # heap (due, seq, direction, number, data)
        self._seq = 0
        self._client = None
        self.front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.front.bind((LOCAL, 0))
        self.back = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.back.bind((LOCAL, 0))
        self.address = self.front.getsockname()
        self._spawn(self._run, name='pump')

    def _close_sockets(self):
        for s in (self.front, self.back):
            try:
                s.close()
            except OSError:
                pass

    def _decide(self, direction, number, data):
        """ one random draw per datagram and direction, always in the same order (reproducible per seed) """
        rng = self._rng[direction]
        r_loss, r_dup, r_reorder = rng.random(), rng.random(), rng.random()
        wait = self._wait(direction)
        if self.is_gone():
            self.gone_dropped += 1
            self.dropped.append((direction, number))
            return
        if r_loss < self.loss:
            self.dropped.append((direction, number))
            return
        copies = 2 if r_dup < self.dup else 1
        if copies == 2:
            self.duplicated.append((direction, number))
        item = (direction, number, data, copies)
        held = self._held[direction]
        if held is None and r_reorder < self.reorder:
            self._held[direction] = item
            return
        self._push(wait, item)
        if held is not None:
            self._held[direction] = None
            self.swapped.append((direction, held[1]))
            self._push(wait, held)

    def _push(self, wait, item):
        due = time.monotonic() + wait
        for _ in range(item[3]):
            self._seq += 1
            heapq.heappush(self._queue, (due, self._seq, item[0], item[1], item[2]))

    def _deliver(self):
        now = time.monotonic()
        while self._queue and self._queue[0][0] <= now:
            _due, _seq, direction, number, data = heapq.heappop(self._queue)
            try:
                if direction == 'up':
                    self.back.sendto(data, self.target)
                elif self._client is not None:
                    self.front.sendto(data, self._client)
                self.sent.append((direction, number))
            except OSError:
                pass

    def _run(self):
        while not self._stop.is_set():
            timeout = POLL_S
            if self._queue:
                timeout = max(0.0, min(POLL_S, self._queue[0][0] - time.monotonic()))
            try:
                ready, _w, _x = select.select([self.front, self.back], [], [], timeout)
            except (OSError, ValueError):
                break
            for sock in ready:
                try:
                    data, addr = sock.recvfrom(BUF)
                except OSError:
                    continue
                if sock is self.front:
                    self._client = addr
                    direction = 'up'
                else:
                    direction = 'down'
                number = self.count[direction]
                self.count[direction] += 1
                self._decide(direction, number, data)
            self._deliver()


# ======================================================================================================== TCP
class TcpFaultProxy(_Base):
    kind = 'tcp'

    def __init__(self, target, seed=0, delay=0.0, jitter=0.0, split=0):
        _Base.__init__(self, target, seed, delay, jitter)
        self.split = int(split or 0)
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((LOCAL, 0))
        self.listener.listen(8)
        self.address = self.listener.getsockname()
        self._conns = []                # [client socket, server socket]
        self.accepted = 0
        self.refused = 0
        self.chunks = {'up': 0, 'down': 0}
        self._spawn(self._accept, name='accept')

    def _close_sockets(self):
        try:
            self.listener.close()
        except OSError:
            pass
        self._close_conns()

    def _close_conns(self):
        with self._lock:
            conns, self._conns = self._conns, []
        for pair in conns:
            for s in pair:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    s.close()
                except OSError:
                    pass

    def _on_gone(self):
        self._close_conns()

    def _accept(self):
        while not self._stop.is_set():
            try:
                ready, _w, _x = select.select([self.listener], [], [], POLL_S)
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                client, _addr = self.listener.accept()
            except OSError:
                continue
            if self.is_gone():
                self.refused += 1
                client.close()
                continue
            try:
                server = socket.create_connection(self.target, timeout=2.0)
            except OSError:
                client.close()
                continue
            self.accepted += 1
            with self._lock:
                self._conns.append([client, server])
            n = self.accepted
            self._spawn(self._pump, client, server, 'up', name='up%d' % n)
            self._spawn(self._pump, server, client, 'down', name='down%d' % n)

    def _sleep(self, seconds):
        end = time.monotonic() + seconds
        while not self._stop.is_set():
            left = end - time.monotonic()
            if left <= 0:
                return True
            time.sleep(min(POLL_S, left))
        return False

    def _pump(self, src, dst, direction):
        while not self._stop.is_set():
            try:
                ready, _w, _x = select.select([src], [], [], POLL_S)
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                data = src.recv(BUF)
            except OSError:
                break
            if not data:
                break
            self.chunks[direction] += 1
            wait = self._wait(direction)
            if wait and not self._sleep(wait):
                break
            pieces = [data] if not self.split else [data[i:i + self.split] for i in range(0, len(data), self.split)]
            try:
                for piece in pieces:
                    dst.sendall(piece)
                    if self.split:
                        time.sleep(0.001)
            except OSError:
                break
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
