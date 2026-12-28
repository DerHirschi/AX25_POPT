"""
KOORDINATION>WEB-51 (TESTWACHE-114 KANN): _Conn.request of the remote GUI client and a close() from another thread.
Before: request() checked conn.sock and then called conn.sock.settimeout - NetClient.close in between gave an
AttributeError and the events thread ended with a traceback. Now the socket is held locally and an AttributeError
of a connection closed under the request counts as 'closed': Lost, no traceback, the connection is gone.
"""
import http.client
import socket
import threading
import time
import unittest

from core.ui_port.net import client as C


class RacySock:
    """ a socket that works; settimeout notes the call """

    def __init__(self):
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)

    def close(self):
        pass


class RacyHttp:
    """ an HTTPConnection that another thread closes right after the check of request(): the first read of .sock
    gives the socket, every later one None (what http.client has after close()) """

    def __init__(self):
        self._sock = RacySock()
        self.reads = 0
        self.closed = False

    @property
    def sock(self):
        self.reads += 1
        return self._sock if self.reads == 1 else None

    def request(self, *_args, **_kwargs):
        raise AttributeError("'NoneType' object has no attribute 'sendall'")

    def close(self):
        self.closed = True


def make_conn(http_conn):
    conn = C._Conn('192.0.2.10', 10093, tls=False, pin=None)
    conn.http = http_conn
    return conn


class TestCloseRace(unittest.TestCase):

    def test_closed_between_check_and_use_is_lost(self):
        racy = RacyHttp()
        conn = make_conn(racy)
        with self.assertRaises(C.Lost):
            conn.request('GET', 'events')
        self.assertEqual(racy.reads, 1)                 # the socket read once, held
        self.assertEqual(racy._sock.timeouts, [C.REQUEST_TIMEOUT_S])
        self.assertIsNone(conn.http)
        self.assertTrue(racy.closed)

    def test_no_connection(self):
        conn = make_conn(None)
        with self.assertRaises(C.Lost):
            conn.request('GET', 'events')
        holder = http.client.HTTPConnection('192.0.2.10', 10093)       # never opened: sock None
        with self.assertRaises(C.Lost):
            make_conn(holder).request('GET', 'events')

    def test_close_from_another_thread_while_waiting(self):
        """ a real socket: the request waits for the answer, another thread closes - Lost, nothing else """
        ours, peer = socket.socketpair()
        self.addCleanup(peer.close)
        holder = http.client.HTTPConnection('192.0.2.10', 10093, timeout=2)
        holder.auto_open = 0
        holder.sock = ours
        conn = make_conn(holder)
        result = []

        def events():
            try:
                conn.request('GET', 'events?wait=1', timeout=1.0)
                result.append('answer')
            except C.Lost:
                result.append('lost')
            except BaseException as ex:     # noqa: BLE001 - the bug: anything else ends the events thread
                result.append(type(ex).__name__)

        thread = threading.Thread(target=events, daemon=True)
        thread.start()
        peer.recv(4096)                     # the request was sent: the events thread waits for the answer now
        time.sleep(0.05)
        conn.close()                        # NetClient.close in another thread
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, ['lost'])
        self.assertIsNone(conn.http)


if __name__ == '__main__':
    unittest.main()
