"""
B1 (audit N8/13, R82): the APRS-IS login names PoPT ('vers PoPT <VER>', aprslib said 'vers aprslib 0.7.2'), and
the watchdog waits longer after every reconnect that brought no line from the server (60, 120, 240, 480, 960 s,
back to 60 s with the first line). A fake APRS-IS server on 127.0.0.1 (port from 10093), passcode -1 (receive
only), calls MD<n>xxx; nothing leaves the host.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from unittest import mock

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ais_cfg, make_aprs_main
from test_aprs_is_reconnect_r69 import SilentServer
from ax25aprs.aprs_is_override import APRS_IS
from cfg.constant import VER


class Login(unittest.TestCase):
    def test_login_line_names_popt(self):
        srv = SilentServer()
        self.addCleanup(srv.close)
        got = []
        real_sendall = APRS_IS._sendall

        def spy(this, data):
            got.append(data)
            return real_sendall(this, data)
        with mock.patch.object(APRS_IS, '_sendall', spy):
            ais = APRS_IS(callsign='MD1ABC', passwd='-1', host='127.0.0.1', port=srv.port, skip_login=False)
            ais.set_filter('r/10/20/50')
            try:
                ais.connect()
            finally:
                ais.close()
        login = [g for g in got if g.startswith('user ')]
        self.assertEqual(login, [f'user MD1ABC pass -1 vers PoPT {VER} filter r/10/20/50\r\n'])
        self.assertNotIn('aprslib', login[0])


class LoginLineClean(unittest.TestCase):
    """ SECURITY>APRS-14 KANN 1: a CR/LF in the config never makes a second line; the filter is cut at 512 """

    def test_control_characters_and_length(self):
        srv = SilentServer()
        self.addCleanup(srv.close)
        got = []
        real_sendall = APRS_IS._sendall
        with mock.patch.object(APRS_IS, '_sendall', lambda this, data: got.append(data) or real_sendall(this, data)):
            ais = APRS_IS(callsign='MD1ABC', passwd='-1', host='127.0.0.1', port=srv.port, skip_login=False)
            ais.set_filter('r/10/20/50\r\n#evil ' + 'x' * 600)
            try:
                ais.connect()
            except Exception:       # noqa: BLE001 - the fake answers with the cleaned call; only the line counts
                pass
            finally:
                ais.close()
        line = [g for g in got if g.startswith('user ')][0]
        self.assertEqual(line.count('\r\n'), 1)
        self.assertTrue(line.endswith('\r\n'))
        self.assertLessEqual(len(line.split(' filter ', 1)[1]) - 2, 512)


class Backoff(unittest.TestCase):
    def setUp(self):
        self.store = CfgStore(ais=ais_cfg(ais_call='MD9OWN', ais_active=True, ais_host=('192.0.2.1', 10093)))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.main, self.handler = make_aprs_main(FakeHandler())
        self.main._ais_active = True
        self.main._ais_stopped = False
        self.main._login_running = False
        self.main.loop_is_running = False
        self.handler.init_aprs_ais = mock.Mock(return_value=True)
        self.now = 1000.0
        clock = mock.patch('ax25aprs.aprs_station.time.monotonic', side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def waits(self, n):
        out = []
        for _ in range(n):
            self.main._watchdog_task(run_now=True)
            out.append(self.main._watchdog_last - self.now)
        return out

    def test_doubles_up_to_the_cap(self):
        self.assertEqual(self.waits(7), [120, 240, 480, 960, 960, 960, 960])
        self.assertEqual(self.handler.init_aprs_ais.call_count, 7)

    def test_a_line_from_the_server_resets(self):
        self.waits(3)
        self.main.callback({'raw': 'MD1ABC>APRS:>hi', 'from': 'MD1ABC', 'format': 'status'})
        self.assertEqual(self.main._watchdog_last - self.now, 60)
        self.assertEqual(self.waits(1), [120])


if __name__ == '__main__':
    unittest.main()
