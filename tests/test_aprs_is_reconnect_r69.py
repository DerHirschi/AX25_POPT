"""R69 live log (coordination 26.12., Windows, Py 3.8): after 'save APRS settings' APRS-IS stayed dead. Saving always
closed the connection; the consumer thread (aprslib 0.7.2) did not end after our shutdown() on Windows - recv()
raises there (WSAESHUTDOWN) where Linux returns b'', and aprslib logs a recv() error and reads on, for ever - so
every new login failed at the thread manager ('already running'), each minute until the end.
Here: a fake APRS-IS server on 127.0.0.1 (login, then silence: the consumer blocks), a socket wrapper whose recv()
fails after shutdown() as on Windows; reinit without a change keeps the connection; the watchdog waits for the old
thread. Nothing leaves the host; calls MD<n>xxx, passcode -1 (receive only), ports from 10093 up."""
import cli  # noqa: F401  (test convention: import cli first)
import logging
import socket
import threading
import time
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ais_cfg, make_aprs_main
from ax25aprs.aprs_is_override import APRS_IS


def _free_tcp(low=10093):
    for port in range(low, 49151):
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError:
                continue
            return port
    raise RuntimeError('no free port')


class SilentServer:
    """ an APRS-IS stand-in: banner, logresp, then nothing (the client's consumer waits in select) """

    def __init__(self):
        self.port = _free_tcp()
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', self.port))
        self.sock.listen(1)
        self.conns = []
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        self.conns.append(conn)
        conn.sendall(b'# fake aprs-is\r\n')
        line = conn.recv(512)
        call = line.split(b' ')[1] if line.startswith(b'user ') else b'MD1ABC'
        conn.sendall(b'# logresp ' + call + b' unverified, server FAKE\r\n')

    def close(self):
        for conn in self.conns:
            conn.close()
        self.sock.close()


class WindowsSock:
    """ the client's socket, but recv() after shutdown() raises as on Windows (WSAESHUTDOWN 10058) """

    def __init__(self, sock):
        self._sock = sock
        self.shut = False

    def shutdown(self, how):
        self.shut = True
        self._sock.shutdown(how)

    def recv(self, n):
        if self.shut:
            raise OSError(10058, 'A request to send or receive data was disallowed (WSAESHUTDOWN)')
        return self._sock.recv(n)

    def __getattr__(self, name):
        return getattr(self._sock, name)


class TestConsumerEndsAfterShutdown(unittest.TestCase):
    def setUp(self):
        self.server = SilentServer()
        self.addCleanup(self.server.close)
        self.ais = APRS_IS(callsign='MD1ABC', passwd='-1', host='127.0.0.1', port=self.server.port, skip_login=False)
        self.ais.logger.setLevel(logging.CRITICAL)      # aprslib's own error lines
        self.ais.connect()
        self.addCleanup(self.ais.close)

    def consume(self):
        ended = []

        def run():
            try:
                self.ais.consumer(lambda pack: None, blocking=True, immortal=False, raw=True)
            except Exception as ex:     # noqa: BLE001 - ConnectionDrop is the expected end
                ended.append(type(ex).__name__)
        th = threading.Thread(target=run, daemon=True)
        th.start()
        time.sleep(0.3)
        self.assertTrue(th.is_alive())          # blocks: the server is silent
        return th, ended

    def test_windows_recv_error_ends_the_consumer(self):
        self.ais.sock = WindowsSock(self.ais.sock)
        th, ended = self.consume()
        self.ais.sock.shutdown(socket.SHUT_RDWR)       # what _close_connection does
        th.join(3)
        self.assertFalse(th.is_alive(), 'consumer still reading after shutdown (Windows recv error)')
        self.assertEqual(ended, ['ConnectionDrop'])

    def test_linux_empty_recv_still_ends(self):
        th, ended = self.consume()
        self.ais.sock.shutdown(socket.SHUT_RDWR)
        th.join(3)
        self.assertFalse(th.is_alive())
        self.assertEqual(ended, ['ConnectionDrop'])


class TestReinitAndWatchdog(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(ais=ais_cfg(ais_active=False))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.handler = FakeHandler()
        self.handler.init_aprs_ais = mock.Mock(return_value=True)
        self.handler.reinit_aprs_beacon_task = mock.Mock()
        self.main, _ = make_aprs_main(self.handler)

    def connected(self):
        """ as after a good login: consumer runs, the login key is the config's """
        self.store.ais.update(ais_active=True, ais_call='MD1ABC', ais_pass='-1', ais_host=('192.0.2.1', 14580))
        self.main._ais_active = True
        self.main.loop_is_running = True
        self.main._ais_login_key = self.main._ais_key()
        return mock.patch.object(self.main, '_connected', return_value=True)

    def test_save_without_is_change_keeps_the_connection(self):
        with self.connected(), mock.patch.object(self.main, '_watchdog_task') as wd:
            self.main.reinit()
        wd.assert_not_called()

    def test_save_with_is_change_logs_in_again(self):
        with self.connected(), mock.patch.object(self.main, '_watchdog_task') as wd:
            self.store.ais['ais_filter'] = 'r/51/7/50'
            self.main.reinit()
        wd.assert_called_once_with(run_now=True)

    def test_watchdog_waits_for_the_old_thread(self):
        stop = threading.Event()
        old = threading.Thread(target=stop.wait, daemon=True)
        old.start()
        self.addCleanup(stop.set)
        self.main._ais_active, self.main.loop_is_running, self.main._rx_thread = True, False, old
        with mock.patch('ax25aprs.aprs_station.OLD_THREAD_JOIN_S', 0.1), \
                self.assertLogs('PoPT', logging.WARNING) as logs:
            self.main._watchdog_task(run_now=True)
        self.handler.init_aprs_ais.assert_not_called()          # no 'already running' start
        self.assertTrue(any('old APRS-IS thread' in m for m in logs.output))
        stop.set()
        old.join(2)
        self.main._watchdog_task(run_now=True)
        self.handler.init_aprs_ais.assert_called_once_with(aprs_obj=self.main)


if __name__ == '__main__':
    unittest.main()
