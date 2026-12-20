import cli  # noqa: F401  (import order: avoids circular imports)
"""
Close of the APRS-IS connection (KOORDINATION>APRS-16): the consumer thread waits in aprslib's
select() and must end quickly on ais_close(). Loopback server only (127.0.0.1), never APRS-IS.
"""
import socket
import threading
import time
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, make_aprs_main
from ax25aprs.aprs_is_override import APRS_IS

TEST_PORTS = range(10093, 10103)


class SilentServer:
    """ Accepts one connection on 127.0.0.1 and never sends anything """

    def __init__(self):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for port in TEST_PORTS:
            try:
                self.srv.bind(('127.0.0.1', port))
                break
            except OSError:
                continue
        else:
            raise unittest.SkipTest('no free test port')
        self.port = port
        self.srv.listen(1)
        self.conn = None
        self._t = threading.Thread(target=self._accept, daemon=True)
        self._t.start()

    def _accept(self):
        try:
            self.conn, _ = self.srv.accept()
        except OSError:
            pass

    def close(self):
        for s in (self.conn, self.srv):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass


class TestAisCloseWakesConsumer(unittest.TestCase):

    def setUp(self):
        self.server = SilentServer()
        self.addCleanup(self.server.close)
        self.store = CfgStore()
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)

    def _connected_main(self):
        main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        ais = APRS_IS(callsign='MD9OWN', passwd='-1', host='127.0.0.1', port=self.server.port,
                      skip_login=True)
        # connected socket without the login dialog (the server never answers)
        ais.sock = socket.create_connection(('127.0.0.1', self.server.port), 2)
        ais._connected = True
        main._ais = ais
        main._ais_active = True
        return main

    def test_consumer_ends_within_a_second(self):
        main = self._connected_main()
        th = threading.Thread(target=main.ais_rx_task, daemon=True)
        th.start()
        deadline = time.time() + 2
        while not main.loop_is_running and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.2)                       # consumer is now inside select()
        self.assertTrue(th.is_alive())
        t0 = time.monotonic()
        main.ais_close()
        th.join(5)
        self.assertFalse(th.is_alive(), 'ais_rx_task still waits after ais_close()')
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertFalse(main.loop_is_running)

    def test_close_without_connection(self):
        main, _ = make_aprs_main(FakeHandler(stat_calls={0: ['MD9OWN']}))
        main._ais = None
        main.ais_close()                      # nothing to do, no error

    def test_close_twice(self):
        main = self._connected_main()
        main.ais_close()
        main.ais_close()                      # socket already shut down and closed: no error


if __name__ == '__main__':
    unittest.main()
