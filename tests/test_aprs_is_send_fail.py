import cli  # noqa: F401  (import order: avoids circular imports)
"""
Fehlerjagd r42 (APRS-IS reconnect after a network failure). A local socket pair stands in for the server (no port, no network), never APRS-IS.

1. A send on a dead connection (ais_tx: IGate RF->IS, messages) made aprslib close() the socket under the
   running consumer. close() does not wake a select() in another thread on Linux (see GUI>APRS-14): the
   consumer thread stayed blocked, loop_is_running was cleared by hand, and the next login ran beside it.
   Now the send shuts the socket down: the consumer wakes, ends and closes it itself.
2. A consumer that ends late closed self._ais - by then possibly the connection of the next login - and
   cleared loop_is_running of that new consumer. Now it closes its own connection only.
"""
import threading
import time
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, make_aprs_main
from ax25aprs.aprs_is_override import APRS_IS
import socket


class _Base(unittest.TestCase):
    def setUp(self):
        self.peers = []
        self.addCleanup(lambda: [p.close() for p in self.peers])
        self.store = CfgStore()
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)
        self.main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        self.main._ais_active = True
        self.addCleanup(self.main.ais_close)

    def _ais(self):
        ais = APRS_IS(callsign='MD9OWN', passwd='-1', host='192.0.2.1', port=10093, skip_login=True)
        ais.sock, peer = socket.socketpair()   # the peer never answers, like a silent server
        self.peers.append(peer)
        ais._connected = True
        return ais

    def _start_consumer(self):
        th = threading.Thread(target=self.main.ais_rx_task, daemon=True)
        th.start()
        deadline = time.time() + 2
        while not self.main.loop_is_running and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.2)                       # consumer is now inside select()
        self.assertTrue(th.is_alive())
        return th


class TestSendOnDeadConnection(_Base):
    def test_consumer_wakes_and_ends(self):
        ais = self._ais()
        self.main._ais = ais
        th = self._start_consumer()
        with mock.patch('aprslib.inet.IS._sendall', side_effect=BrokenPipeError(32, 'Broken pipe')):
            self.assertFalse(self.main.ais_tx('MD9OWN>APZPOP:>test'))
        th.join(2)
        self.assertFalse(th.is_alive(), 'consumer still blocked after a failed send')
        self.assertFalse(self.main.loop_is_running)
        self.assertEqual(ais.sock.fileno(), -1)          # closed by the consumer itself

    def test_failed_send_without_consumer_closes(self):
        ais = self._ais()
        self.main._ais = ais
        with mock.patch('aprslib.inet.IS._sendall', side_effect=ConnectionResetError(104, 'reset')):
            self.assertFalse(self.main.ais_tx('MD9OWN>APZPOP:>test'))
        self.assertEqual(ais.sock.fileno(), -1)
        self.assertIsNone(self.main._ais)


class TestLateConsumerEnd(_Base):
    def test_old_consumer_leaves_the_new_connection_alone(self):
        old = self._ais()
        self.main._ais = old
        th = self._start_consumer()
        new = self._ais()
        self.main._ais = new                  # the next login was faster than the old consumer's end
        old.sock.shutdown(socket.SHUT_RDWR)   # the old connection drops
        th.join(2)
        self.assertFalse(th.is_alive())
        self.assertTrue(new._connected, 'the old consumer closed the new connection')
        self.assertNotEqual(new.sock.fileno(), -1)
        self.assertEqual(old.sock.fileno(), -1)
        new.close()


if __name__ == '__main__':
    unittest.main()
