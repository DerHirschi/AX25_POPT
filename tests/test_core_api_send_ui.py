"""
KOORDINATION>CORE-20 (M8, DEV-BBS): core_api.send_UI reported success even when nothing went out.
Now True only when a port that can send took the frame; send_UI_status names the reason.
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core import core_api as ca
from core.core_api import CoreAPI
from cfg.log_helpers import Throttle


class FakePort:
    def __init__(self, running=True, result=True):
        self.device_is_running = running
        self.result = result
        self.frames = []

    def send_UI_frame(self, **kw):
        self.frames.append(kw)
        return self.result


class FakePortManager:
    def __init__(self, ports):
        self.ports = ports

    def get_all_ports(self):
        return self.ports


class FakeMcast:
    def __init__(self, port_id=9, result=None):
        self.port_id = port_id
        self.result = result
        self.sent = []

    def get_mcast_port_id(self):
        return self.port_id

    def send_UI_to_all(self, conf):
        self.sent.append(conf)
        return self.result


CONF = {'port_id': 1, 'own_call': 'MD1ABC', 'add_str': 'BEACON', 'text': b'hello', 'pid': 0xF0}


def api(ports, mcast=None):
    a = CoreAPI.__new__(CoreAPI)
    a._port_manager = FakePortManager(ports)
    a._get_macast_server = lambda: mcast
    return a


class TestSendUI(unittest.TestCase):

    def setUp(self):
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)

    def test_sent(self):
        port = FakePort()
        a = api({1: port})
        self.assertIs(a.send_UI(dict(CONF)), True)
        self.assertEqual(port.frames[0]['own_call'], 'MD1ABC')
        self.assertEqual(a.send_UI_status(dict(CONF)), '')

    def test_reasons(self):
        cases = [
            ({}, {**CONF, 'text': b''}, 'bad_conf'),
            ({}, CONF, 'no_port'),
            ({1: FakePort(running=False)}, CONF, 'device_down'),
            ({1: FakePort(result=False)}, CONF, 'not_queued'),
        ]
        for ports, conf, reason in cases:
            with self.subTest(reason), mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60)):
                a = api(ports)
                with self.assertLogs(ca.logger, 'INFO') as cm:
                    self.assertEqual(a.send_UI_status(dict(conf)), reason)
                self.assertIn(f'not sent: {reason}', cm.output[0])
                self.assertIs(a.send_UI(dict(conf)), False)

    def test_device_down_sends_nothing(self):
        port = FakePort(running=False)
        with self.assertLogs(ca.logger, 'INFO'):
            api({1: port}).send_UI(dict(CONF))
        self.assertEqual(port.frames, [])

    def test_text_cut_to_256(self):
        port = FakePort()
        api({1: port}).send_UI({**CONF, 'text': b'x' * 300})
        self.assertEqual(len(port.frames[0]['text']), 256)

    def test_port_without_return_value_counts_as_sent(self):
        # ports/fakes that return None (older drivers): as before, not reported as a failure
        self.assertIs(api({1: FakePort(result=None)}).send_UI(dict(CONF)), True)

    def test_multicast(self):
        mc = FakeMcast(port_id=1)
        self.assertIs(api({}, mc).send_UI(dict(CONF)), True)
        self.assertEqual(len(mc.sent), 1)
        mc.result = False
        with self.assertLogs(ca.logger, 'INFO'):
            self.assertEqual(api({}, mc).send_UI_status(dict(CONF)), 'not_queued')

    def test_bbs_mail_beacon_counts_only_real_sends(self):
        """ the BBS mail beacon counts 'ok is not False': a refused frame is not counted any more """
        a = api({1: FakePort(running=False)})
        with self.assertLogs(ca.logger, 'INFO'):
            ok = a.send_UI(dict(CONF))
        self.assertEqual(1 if ok is not False else 0, 0)


if __name__ == '__main__':
    unittest.main()
