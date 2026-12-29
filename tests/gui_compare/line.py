"""
A slow line for the remote GUI (PRIO 176): a TCP relay on loopback that hands every chunk on after DELAY_S, in
each direction (100 ms like a slow internet link). Threads only, standard library.
"""
import heapq
import socket
import threading
import time

DELAY_S = 0.1


class _Pipe(threading.Thread):
    def __init__(self, src, dst, delay):
        super().__init__(daemon=True)
        self.src, self.dst, self.delay = src, dst, delay
        self.queue, self.cv = [], threading.Condition()
        threading.Thread(target=self._send, daemon=True).start()

    def run(self):
        n = 0
        while True:
            try:
                data = self.src.recv(65536)
            except OSError:
                data = b''
            with self.cv:
                n += 1
                heapq.heappush(self.queue, (time.monotonic() + self.delay, n, data))
                self.cv.notify()
            if not data:
                return

    def _send(self):
        while True:
            with self.cv:
                while not self.queue:
                    self.cv.wait()
                due, _n, data = self.queue[0]
                wait = due - time.monotonic() if self.delay > 0 else 0
                if wait > 0:
                    self.cv.wait(wait)
                    continue
                heapq.heappop(self.queue)
            try:
                if data:
                    self.dst.sendall(data)
                else:
                    self.dst.shutdown(socket.SHUT_WR)
                    return
            except OSError:
                return


class SlowLine:
    """ listens on 127.0.0.1:<port> (0 = any), relays to target with delay each way """

    def __init__(self, target: tuple, delay: float = DELAY_S):
        self.target, self.delay = target, delay
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                near, _ = self.sock.accept()
            except OSError:
                return
            try:
                far = socket.create_connection(self.target, timeout=5)
            except OSError:
                near.close()
                continue
            far.settimeout(None)
            _Pipe(near, far, self.delay).start()
            _Pipe(far, near, self.delay).start()
