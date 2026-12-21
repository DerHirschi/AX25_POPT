import cli  # noqa: F401  (import order: avoids circular imports)
"""
APRS-IS login in the thread ais_rx_task (DEV-Core P2, KOORDINATION): building APRSmain does not touch the
network, login errors and reconnects run in the thread, a close during the login ends it at once and no new
login follows. Loopback servers only (127.0.0.1), never APRS-IS; invented calls.
"""
import socket
import threading
import time
import unittest

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, make_aprs_main
from ax25aprs.aprs_is_override import APRS_IS

TEST_PORTS = range(10093, 10103)
CALL = 'MD9OWN'


class FakeISServer:
    """ One connection on 127.0.0.1. mode: 'ok' banner + login answer, then silence;
    'silent' never sends (no banner); 'drop' closes at once """

    def __init__(self, mode='ok'):
        self.mode = mode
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
        self.srv.listen(2)
        self.conns = []
        self.login_lines = []
        self._t = threading.Thread(target=self._serve, daemon=True)
        self._t.start()

    def _serve(self):
        try:
            while True:
                conn, _ = self.srv.accept()
                self.conns.append(conn)
                if self.mode == 'drop':
                    conn.close()
                    continue
                if self.mode == 'ok':
                    conn.sendall(b'# test server\r\n')
                    line = conn.recv(512).decode('latin-1')
                    self.login_lines.append(line)
                    conn.sendall(f'# logresp {CALL} unverified, server T2TEST\r\n'.encode())
        except OSError:
            pass

    def close(self):
        for s in self.conns + [self.srv]:
            try:
                s.close()
            except OSError:
                pass


class TestLoginInThread(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore()
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.addCleanup(self._p.__exit__, None, None, None)

    def main_for(self, server=None, host='127.0.0.1'):
        self.store.ais.update(ais_active=True, ais_call=CALL, ais_pass='-1', ais_filter='',
                              ais_host=(host, server.port if server else 10093))
        t0 = time.monotonic()
        main, handler = make_aprs_main(FakeHandler(stat_calls={0: [CALL]}))
        self.build_s = time.monotonic() - t0
        self.addCleanup(main.ais_close)
        return main, handler

    def start(self, main):
        th = threading.Thread(target=main.ais_rx_task, daemon=True)
        th.start()
        return th

    def wait(self, cond, timeout=3.0):
        deadline = time.monotonic() + timeout
        while not cond() and time.monotonic() < deadline:
            time.sleep(0.01)
        return cond()

    def test_build_does_not_touch_the_network(self):
        # TEST-NET-1 (RFC 5737): a connect there would hang; building must not try it
        main, _ = self.main_for(host='192.0.2.1')
        self.assertLess(self.build_s, 1.0)
        self.assertIsNone(main._ais)
        self.assertFalse(main.loop_is_running)

    def test_login_then_consumer_in_the_thread(self):
        server = FakeISServer('ok')
        self.addCleanup(server.close)
        main, _ = self.main_for(server)
        self.assertIsNone(main._ais)
        th = self.start(main)
        self.assertTrue(self.wait(lambda: main.loop_is_running), 'consumer not started after login')
        self.assertTrue(server.login_lines[0].startswith(f'user {CALL} pass -1'))
        t0 = time.monotonic()
        main.ais_close()
        th.join(3)
        self.assertFalse(th.is_alive())
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_login_error_stays_in_the_thread_and_watchdog_restarts_it(self):
        server = FakeISServer('drop')
        self.addCleanup(server.close)
        main, handler = self.main_for(server)
        th = self.start(main)
        th.join(6)
        self.assertFalse(th.is_alive())
        self.assertIsNone(main._ais)
        self.assertFalse(main._login_running)
        before = handler.init_aprs_calls
        main._watchdog_task(run_now=True)                 # reconnect: a new thread, no login here
        self.assertEqual(handler.init_aprs_calls, before + 1)
        self.assertIsNone(main._ais)

    def test_close_during_login_ends_it_and_no_new_login(self):
        server = FakeISServer('silent')                    # no banner: the thread waits in the login
        self.addCleanup(server.close)
        main, handler = self.main_for(server)
        th = self.start(main)
        self.assertTrue(self.wait(lambda: main._login_running and getattr(main._ais, 'sock', None) is not None))
        before = handler.init_aprs_calls
        main._watchdog_task(run_now=True)                 # login on its way: no second thread
        self.assertEqual(handler.init_aprs_calls, before)
        t0 = time.monotonic()
        main.ais_close()
        th.join(3)
        self.assertFalse(th.is_alive(), 'login still waits after ais_close()')
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertFalse(main.loop_is_running)
        main._watchdog_task(run_now=True)                 # closed for good
        self.assertEqual(handler.init_aprs_calls, before)
        self.start(main).join(1)                           # a late thread does nothing
        self.assertFalse(main.loop_is_running)

    def test_connect_timeout_short(self):
        self.assertLessEqual(APRS_IS.CONNECT_TIMEOUT, 5)


if __name__ == '__main__':
    unittest.main()
