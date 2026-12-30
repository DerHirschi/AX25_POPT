"""
B25 (R82, P39 G2): device keys of KISS serial, 6PACK and KISS TCP. Factory values = the fixed values before, so an
old config without the keys opens and closes the device exactly as before (counter-check of the coordination);
other values reach serial.Serial, the banner/close waits and the TCP send timeout. Invented device names only.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS, ax25Port_6PACK, port_limits
from ax25.ax25_ports.ax25Port_KISS import KISSSerial, KissTCP
from ax25.ax25_ports.serial_opt import serial_format_kwargs, serial_write_timeout, tnc_write_timeout
from cfg.default_config import getNew_port_cfg

B25_KEYS = ('parm_serial_bytesize', 'parm_serial_parity', 'parm_serial_stopbits', 'parm_serial_rtscts',
            'parm_serial_write_timeout', 'parm_tcp_send_timeout', 'parm_kiss_banner_wait', 'parm_kiss_close_wait')


class FakeSerial:
    calls = []

    def __init__(self, *args, **kwargs):
        FakeSerial.calls.append((args, kwargs))
        self.timeout = kwargs.get('timeout')

    def readall(self):
        return b''

    def write(self, data):
        pass

    def flush(self):
        pass

    def close(self):
        pass


def _serial_port(cfg):
    port = object.__new__(KISSSerial)
    port.port_id = 0
    port._logTag = 'Port 0: '
    port._port_param = ('/dev/fake', 9600)
    port._port_cfg = cfg
    port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [(b'\x1b@K', True)], 'parm_set_kiss_param': False})
    port.device = None
    port.device_is_running = False
    port._loop_is_running = True
    port._init_kiss_rx()
    port._txc_start = lambda: None
    return port


class _Case(unittest.TestCase):
    def setUp(self):
        FakeSerial.calls = []
        self.sleeps = []
        for target, name, new in ((ax25Port_KISS.serial, 'Serial', FakeSerial),
                                  (ax25Port_KISS.time, 'sleep', self.sleeps.append),
                                  (ax25Port_KISS, 'is_macos', lambda: False),
                                  (ax25Port_KISS, 'is_linux', lambda: True)):
            patcher = mock.patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open(self, cfg):
        port = _serial_port(cfg)
        port.init()
        return port, FakeSerial.calls[-1]


class TestKissSerialOpen(_Case):
    def test_old_config_as_before(self):
        """ counter-check: without the keys exactly the call of R81 (no format keywords, write timeout from baud) """
        _port, (args, kwargs) = self.open({})
        self.assertEqual(args, ('/dev/fake', 9600))
        self.assertEqual(set(kwargs), {'timeout', 'write_timeout'})
        self.assertEqual(kwargs['write_timeout'], tnc_write_timeout(9600))
        self.assertEqual(self.sleeps[0], 1.0)

    def test_factory_values_as_before(self):
        cfg = {k: getNew_port_cfg()[k] for k in B25_KEYS}
        _port, (_args, kwargs) = self.open(cfg)
        self.assertEqual(set(kwargs), {'timeout', 'write_timeout'})
        self.assertEqual(self.sleeps[0], 1.0)

    def test_other_values_reach_pyserial(self):
        cfg = dict(parm_serial_bytesize=7, parm_serial_parity='e', parm_serial_stopbits='2',
                   parm_serial_rtscts=True, parm_serial_write_timeout=9, parm_kiss_banner_wait=2500)
        _port, (_args, kwargs) = self.open(cfg)
        self.assertEqual((kwargs['bytesize'], kwargs['parity'], kwargs['stopbits'], kwargs['rtscts']),
                         (7, 'E', 2, True))
        self.assertEqual(kwargs['write_timeout'], 9.0)
        self.assertEqual(self.sleeps[0], 2.5)

    def test_bad_values_fall_back(self):
        cfg = dict(parm_serial_bytesize=9, parm_serial_parity='X', parm_serial_stopbits=3,
                   parm_serial_write_timeout='x', parm_kiss_banner_wait='x')
        _port, (_args, kwargs) = self.open(cfg)
        self.assertEqual(set(kwargs), {'timeout', 'write_timeout'})
        self.assertEqual(self.sleeps[0], 1.0)

    def test_close_wait(self):
        for cfg, expect in (({}, [1.0, 1.0]), (dict(parm_kiss_close_wait=600), [0.3, 0.3])):
            port, _call = self.open(cfg)
            port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [(b'\x1b@K', True)], 'parm_set_kiss_param': False,
                                      'parm_kiss_end_cmd': [(b'\xc0\xff\xc0', True)]})
            self.sleeps.clear()
            port._close_handle(final=True)
            self.assertEqual(self.sleeps[:2], expect, cfg)


class TestSixpack(unittest.TestCase):
    def test_old_config_8n1(self):
        port = object.__new__(ax25Port_6PACK.SixPackSerial)
        port._port_param = ('/dev/fake', 9600)
        port._port_cfg = {}
        calls = []
        with mock.patch.object(ax25Port_6PACK.serial, 'Serial', lambda *a, **k: calls.append((a, k))):
            port._open_serial()
            port._port_cfg = dict(parm_serial_parity='O', parm_serial_write_timeout=5)
            port._open_serial()
        s = ax25Port_6PACK.serial
        self.assertEqual(calls[0][1], dict(timeout=ax25Port_6PACK.SIXPACK_READ_TIMEOUT,
                                           write_timeout=tnc_write_timeout(9600), bytesize=s.EIGHTBITS,
                                           parity=s.PARITY_NONE, stopbits=s.STOPBITS_ONE))
        self.assertEqual((calls[1][1]['parity'], calls[1][1]['write_timeout']), ('O', 5.0))


class FakeSock:
    def __init__(self):
        self.timeouts, self.sent = [], []

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendall(self, data):
        self.sent.append(bytes(data))


class TestTcpSend(unittest.TestCase):
    def _port(self, cfg):
        port = object.__new__(KissTCP)
        port._port_cfg = cfg
        return port

    def test_factory_leaves_socket_alone(self):
        sock = FakeSock()
        self._port({})._send(sock, b'x')
        self._port(dict(parm_tcp_send_timeout=200))._send(sock, b'y')
        self.assertEqual((sock.timeouts, sock.sent), ([], [b'x', b'y']))

    def test_other_value_around_the_send(self):
        sock = FakeSock()
        self._port(dict(parm_tcp_send_timeout=1500))._send(sock, b'x')
        self.assertEqual(sock.timeouts, [1.5, port_limits.TCP_IO_TIMEOUT_S])


class TestKeys(unittest.TestCase):
    def test_defaults_and_schema(self):
        from cfg import cfg_schema as S
        cfg = getNew_port_cfg()
        for key in B25_KEYS:
            self.assertIn(key, cfg)
            self.assertTrue(S.validate(f'port_cfgs.1.{key}', cfg[key])[0], key)
        self.assertFalse(S.validate('port_cfgs.1.parm_serial_parity', 'X')[0])
        self.assertFalse(S.validate('port_cfgs.1.parm_tcp_send_timeout', 10)[0])

    def test_helpers(self):
        self.assertEqual(serial_format_kwargs(None), {})
        self.assertEqual(serial_write_timeout({'parm_serial_write_timeout': 500}, 9600), 120.0)
        self.assertEqual(port_limits.tcp_send_timeout({}), port_limits.TCP_IO_TIMEOUT_S)


if __name__ == '__main__':
    unittest.main()
