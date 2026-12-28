"""
TNC S2 (KOORDINATION>CORE-168, R78): the TCP connect of a KISS TCP / AGWPE TCP port (also Dire Wolf, a KISS TCP
port) waits parm_tcp_connect_timeout (default 3 s, 1-60) instead of a fixed 0.2 s; the reads after it keep
TCP_IO_TIMEOUT_S. A slow server (its connect takes 0.5 s) is reached now. The key in default_config, the limits,
the schema and the port dialog's device row (TCP types only). Fake servers on 127.0.0.1:10093+n, calls MD<n>xxx.
"""
import logging
import socket
import time
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port_AGWPE_TCP as agw_mod
from ax25.ax25_ports import ax25Port_KISS as kiss_mod
from ax25.ax25_ports import port_limits as L
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RUNNING
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from device_fakes import FakeAgwpe, FakeKissTnc, make_port, port_cfg
from gui.settings.port_settings import device_model as D
from gui.settings.port_settings import model as pset_model

SLOW_S = 0.5        # the connect of the slow server: more than the old fixed 0.2 s


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def slow_socket_module(delay, seen):
    """ the socket module for a driver, whose connect takes delay seconds: within the socket's timeout it
    connects, else socket.timeout after the timeout (as a server that answers late) """
    class SlowSocket(socket.socket):
        def settimeout(self, value):
            seen.append(value)
            super().settimeout(value)

        def connect(self, address):
            limit = self.gettimeout()
            if limit is not None and limit < delay:
                time.sleep(limit)
                raise socket.timeout('timed out')
            time.sleep(delay)
            super().connect(address)
    module = types.SimpleNamespace(**{k: getattr(socket, k) for k in dir(socket) if not k.startswith('__')})
    module.socket = SlowSocket
    return module


class TestTimeoutValue(unittest.TestCase):
    def test_read_within_limits(self):
        self.assertEqual(L.PORT_LIMITS['parm_tcp_connect_timeout'], (1, 60))
        for cfg, want in (({}, 3.0), (None, 3.0), ({'parm_tcp_connect_timeout': 10}, 10.0),
                          ({'parm_tcp_connect_timeout': '5'}, 5.0), ({'parm_tcp_connect_timeout': 0}, 1.0),
                          ({'parm_tcp_connect_timeout': 1000}, 60.0), ({'parm_tcp_connect_timeout': 'x'}, 3.0),
                          ({'parm_tcp_connect_timeout': float('nan')}, 3.0)):
            with self.subTest(cfg):
                self.assertEqual(L.tcp_connect_timeout(cfg), want)

    def test_one_default_everywhere(self):
        from cfg.default_config import getNew_port_cfg
        from cfg import cfg_schema
        self.assertEqual(getNew_port_cfg()['parm_tcp_connect_timeout'], L.TCP_CONNECT_TIMEOUT_S)
        self.assertEqual(D.DEFAULTS['parm_tcp_connect_timeout'], L.TCP_CONNECT_TIMEOUT_S)
        entry = cfg_schema.find('port_cfgs.0.parm_tcp_connect_timeout')
        self.assertIsNotNone(entry)
        self.assertEqual(tuple(entry['range']), L.PORT_LIMITS['parm_tcp_connect_timeout'])


class _Slow(unittest.TestCase):
    def server(self, cls):
        server = cls(140)
        self.addCleanup(server.close)
        return server

    def open(self, mod, cls, typ, address, **extra):
        seen = []
        with mock.patch.object(mod, 'socket', slow_socket_module(SLOW_S, seen)):
            port = make_port(cls, port_cfg(7, typ, address, parm_dev_reconnect=False, **extra))
        self.addCleanup(port.close_device)
        return port, seen


class TestSlowServer(_Slow):
    def test_kiss_tcp_reaches_a_slow_server(self):
        tnc = self.server(FakeKissTnc)
        port, seen = self.open(kiss_mod, KissTCP, 'KISSTCP', tnc.address)
        self.assertEqual(port.device_state, DEVICE_RUNNING)
        self.assertTrue(tnc.wait_client())
        self.assertEqual(seen[:2], [float(L.TCP_CONNECT_TIMEOUT_S), L.TCP_IO_TIMEOUT_S])
        self.assertEqual(port.device.gettimeout(), L.TCP_IO_TIMEOUT_S)     # the reads as before

    def test_agwpe_reaches_a_slow_server(self):
        agw = self.server(FakeAgwpe)
        port, seen = self.open(agw_mod, AGWPE_TCP, 'AGWPE-TCP', agw.address)
        self.assertEqual(port.device_state, DEVICE_RUNNING)
        self.assertTrue(agw.wait_client())
        self.assertEqual(seen[:2], [float(L.TCP_CONNECT_TIMEOUT_S), L.TCP_IO_TIMEOUT_S])

    def test_the_port_value_is_used(self):
        tnc = self.server(FakeKissTnc)
        port, seen = self.open(kiss_mod, KissTCP, 'KISSTCP', tnc.address, parm_tcp_connect_timeout=7)
        self.assertEqual(port.device_state, DEVICE_RUNNING)
        self.assertEqual(seen[0], 7.0)

    def test_too_slow_fails_after_the_timeout(self):
        tnc = self.server(FakeKissTnc)
        seen = []
        start = time.monotonic()
        with mock.patch.object(kiss_mod, 'socket', slow_socket_module(1.5, seen)):
            port = make_port(KissTCP, port_cfg(7, 'KISSTCP', tnc.address, parm_dev_reconnect=False,
                                               parm_tcp_connect_timeout=1))
        self.addCleanup(port.close_device)
        took = time.monotonic() - start
        self.assertFalse(port.device_is_running)
        self.assertGreaterEqual(took, 0.9)
        self.assertLess(took, 1.5)
        self.assertEqual(seen, [1.0])


class TestDialog(unittest.TestCase):
    """ the device row of the port dialog: the field only for TCP types """
    def test_groups(self):
        for choice in ('KISSTCP', 'AGWPE-TCP', 'DIREWOLF'):
            self.assertIn(D.GROUP_TCP, D.groups(choice), choice)
        for choice in ('KISSSER', '6PACK', 'AX25KERNEL', 'AXIP'):
            self.assertNotIn(D.GROUP_TCP, D.groups(choice), choice)
        self.assertIn('parm_tcp_connect_timeout', pset_model.keys_of_groups({D.GROUP_TCP}))

    def test_apply(self):
        cfg = {'parm_PortTyp': 'KISSTCP'}
        form = D.form_of(cfg)
        self.assertEqual(form['tcp_connect'], '3')
        new, errors = {}, []
        D.apply_to_cfg(new, cfg, form, errors, 'KISSTCP')
        self.assertEqual((new, errors), ({}, []))                        # unchanged: nothing written
        for text, error in (('0', 'tn_err_range'), ('61', 'tn_err_range'), ('x', 'tn_err_number')):
            new, errors = {}, []
            D.apply_to_cfg(new, cfg, dict(form, tcp_connect=text), errors, 'KISSTCP')
            self.assertEqual((new, [e[:2] for e in errors]), ({}, [('tcp_connect', error)]), text)
        new, errors = {}, []
        D.apply_to_cfg(new, cfg, dict(form, tcp_connect='10'), errors, 'KISSTCP')
        self.assertEqual((new.get('parm_tcp_connect_timeout'), errors), (10, []))
        new, errors = {}, []
        D.apply_to_cfg(new, cfg, dict(form, tcp_connect='10'), errors, 'KISSSER')
        self.assertNotIn('parm_tcp_connect_timeout', new)                # not shown: not written

    def test_strings(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU as tab
        for key in ('t2e_tcp_connect', 't2e_tcp_connect_tip'):
            self.assertEqual(len(tab[key]), 11, key)          # DE, EN by hand, the others English until translated


if __name__ == '__main__':
    unittest.main()
