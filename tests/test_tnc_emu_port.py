"""DEV-TNC T6: TNC2-EMU port type (virtual AX25Port around session, transport and core adapter)."""
import socket
import time
import unittest
from unittest.mock import MagicMock

import cli  # noqa: F401  import order (circular imports in PoPT)
from ax25.ax25_ports.tnc_emu import core_adapter
from ax25.ax25_ports.tnc_emu.config import (
    normalize_tnc2emu_cfg, validate_tnc2emu_cfg, getNew_tnc2emu_cfg, PORT_TYPE,
)
from ax25.ax25_ports.tnc_emu.hostmode import HostReader, build_block
from cfg.default_config import getNew_port_cfg
from cfg.popt_config import POPT_CFG

PORT_ID = 9
RADIO = 1


def setup_port_cfg(emu=None):
    cfg = getNew_port_cfg()
    emu_cfg = dict(transport='tcp', tcp_bind='127.0.0.1', tcp_port=0, radio_port=RADIO,
                   mycalls=['MD1ABC'], start_mode='host', channels=4)
    emu_cfg.update(emu or {})
    cfg.update(parm_PortNr=PORT_ID, parm_PortName='TF', parm_PortTyp=PORT_TYPE, parm_PortParm=('', 0),
               parm_StationCalls=[], parm_tnc2emu=emu_cfg)
    POPT_CFG.set_port_CFG_fm_id(PORT_ID, cfg)


def make_handler():
    from UserDB.UserDBmain import UserDB
    handler = MagicMock()
    handler.is_running = True
    handler.userDB = UserDB()
    handler.get_routing_engine = lambda: None
    return handler


class TestConfig(unittest.TestCase):
    def test_localhost_is_stored_as_loopback(self):
        """ review R20a NIT: 'localhost' is never resolved """
        self.assertEqual(normalize_tnc2emu_cfg(dict(tcp_bind=' LocalHost '))['tcp_bind'], '127.0.0.1')
        self.assertEqual(normalize_tnc2emu_cfg(dict(tcp_bind=''))['tcp_bind'], '127.0.0.1')
        self.assertEqual(normalize_tnc2emu_cfg(dict(tcp_bind='::1'))['tcp_bind'], '::1')

    def test_defaults(self):
        cfg = normalize_tnc2emu_cfg(None)
        self.assertEqual(cfg, getNew_tnc2emu_cfg())
        self.assertEqual((cfg['transport'], cfg['tcp_bind'], cfg['channels'], cfg['start_mode']),
                         ('tcp', '127.0.0.1', 10, 'terminal'))

    def test_clamp_and_clean(self):
        cfg = normalize_tnc2emu_cfg(dict(transport='usb', channels=99, tcp_port='x', ser_format='9Z9',
                                         mycalls='md1abc, MD1ABC-1 md1abc', start_mode='HOST',
                                         tf_defaults={'t': '40', 'q': 1, 'M': 'IU', 'Y': 'x'}))
        self.assertEqual(cfg['transport'], 'tcp')
        self.assertEqual(cfg['channels'], 27)
        self.assertEqual(cfg['tcp_port'], 10093)
        self.assertEqual(cfg['ser_format'], '8N1')
        self.assertEqual(cfg['mycalls'], ['MD1ABC', 'MD1ABC-1'])
        self.assertEqual(cfg['start_mode'], 'host')
        self.assertEqual(cfg['tf_defaults'], {'T': 40, 'M': 'IU'})

    def test_validate(self):
        cfg = normalize_tnc2emu_cfg(dict(radio_port=RADIO, mycalls=['MD1ABC']))
        self.assertEqual(validate_tnc2emu_cfg(cfg, port_ids=[RADIO], own_port_id=PORT_ID), [])
        cfg['tcp_bind'] = '0.0.0.0'
        cfg['radio_port'] = PORT_ID
        cfg['mycalls'] = []
        keys = [k for k, _ in validate_tnc2emu_cfg(cfg, port_ids=[RADIO], own_port_id=PORT_ID)]
        self.assertEqual(keys, ['tcp_bind', 'radio_port', 'mycalls'])
        self.assertEqual(validate_tnc2emu_cfg(dict(cfg, tcp_bind='127.0.0.1', radio_port=RADIO, mycalls=['X']),
                                              port_ids=[RADIO], own_port_id=PORT_ID,
                                              whitelist_active=True), [])


class TestPort(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        self.cls = TNC2EMUPort
        setup_port_cfg()
        self.handler = make_handler()
        self.port = TNC2EMUPort(PORT_ID, self.handler)
        self.sock = None

    def tearDown(self):
        if self.sock is not None:
            self.sock.close()
        self.port.close_device()

    def connect(self):
        self.sock = socket.create_connection(self.port.transport.local_address, timeout=2)
        self.loop(lambda: self.port.transport.connected)

    def loop(self, cond, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end and not cond():
            self.port._rx()

    def test_started(self):
        self.assertTrue(self.port.device_is_running)
        self.assertTrue(self.port.is_virtual_port)
        self.assertIn(self.port.adapter, core_adapter._registry[RADIO])
        self.handler.add_monitor_listener.assert_called_once_with(self.port._on_monitor_frame)

    def test_hostmode_over_tcp(self):
        self.connect()
        self.sock.sendall(build_block(0, True, b'V') + build_block(0, True, b'I MD1ABC') + build_block(0, True, b'G'))
        reader = HostReader()
        answers = []
        self.sock.settimeout(0.05)

        def got_three():
            try:
                answers.extend(reader.feed(self.sock.recv(4096)))
            except socket.timeout:
                pass
            return len(answers) >= 3

        self.loop(got_three)
        self.assertEqual(answers[0][:2], (0, 1))
        self.assertIn(b'TNC2-EMU', answers[0][2])
        self.assertEqual(answers[1:], [(0, 0, b''), (0, 0, b'')])

    def test_terminal_signon_on_client(self):
        self.port.close_device()
        setup_port_cfg({'start_mode': 'terminal'})
        self.port = self.cls(PORT_ID, make_handler())
        self.connect()
        self.sock.settimeout(0.05)
        data = b''
        end = time.monotonic() + 2
        while b'\r\n' not in data and time.monotonic() < end:
            self.port._rx()
            try:
                data += self.sock.recv(4096)
            except socket.timeout:
                pass
        self.assertTrue(data.startswith(b'PoPT TNC2-Emulator (TF 2.7 kompatibel) '))

    def test_browser_post_runs_no_command(self):
        """ review R19f 4.3 end to end: terminal mode, POST with a long path and ESC lines in the body """
        self.port.close_device()
        setup_port_cfg({'start_mode': 'terminal'})
        self.port = self.cls(PORT_ID, make_handler())
        calls = []
        self.port.adapter.connect = lambda *a, **k: calls.append(('connect', a))
        self.port.adapter.send = lambda *a, **k: calls.append(('send', a))
        self.port.adapter.send_ui = lambda *a, **k: calls.append(('ui', a))
        self.connect()
        self.sock.sendall(b'POST /' + b'a' * 300 + b' HTTP/1.1\r\nHost: 127.0.0.1:10093\r\nOrigin: null\r\n'
                          b'Content-Length: 40\r\n\r\n\r\x1bI MD1ABC\r\x1bS1\r\x1bC MD9XYZ\rhello\r')
        self.loop(lambda: not self.port.transport.connected)
        self.assertFalse(self.port.transport.connected)
        self.assertEqual(self.port.transport.http_refused, 1)
        self.assertEqual(calls, [])
        self.assertEqual(self.port.session.cmds.selected, 0)        # no S1 ran

    def test_close_tears_down(self):
        adapter = self.port.adapter
        self.port.close_device()
        self.assertFalse(self.port.device_is_running)
        self.assertNotIn(adapter, core_adapter._registry.get(RADIO, []))
        self.handler.remove_monitor_listener.assert_called_once()
        self.port.close_device()                    # second call: nothing more
        self.assertEqual(self.handler.remove_monitor_listener.call_count, 1)

    def test_no_outgoing_connections_or_frames(self):
        self.assertFalse(self.port._new_connection(None))
        self.assertTrue(self.port._rx_new_conn_handler(None))
        self.assertIsNone(self.port._tx_device(None))


class TestPortFails(unittest.TestCase):
    def test_no_radio_port(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        setup_port_cfg({'radio_port': -1})
        port = TNC2EMUPort(PORT_ID, make_handler())
        self.assertFalse(port.device_is_running)
        self.assertIsNone(port.transport)

    def test_mesh_port_is_no_radio_port(self):
        """ review R20a SOLL-2, also for a hand-edited config """
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        mesh = getNew_port_cfg()
        mesh.update(parm_PortNr=RADIO, parm_PortTyp='MESHTASTIC')
        POPT_CFG.set_port_CFG_fm_id(RADIO, mesh)
        try:
            setup_port_cfg()
            port = TNC2EMUPort(PORT_ID, make_handler())
            self.assertFalse(port.device_is_running)
            self.assertIsNone(port.transport)
        finally:
            POPT_CFG.del_port_CFG_fm_id(RADIO)

    def test_transport_fails(self):
        from ax25.ax25_ports.ax25Port_TNC2EMU import TNC2EMUPort
        setup_port_cfg({'tcp_bind': '0.0.0.0'})         # no whitelist: refused
        port = TNC2EMUPort(PORT_ID, make_handler())
        self.assertFalse(port.device_is_running)
        self.assertIsNone(port.transport)


if __name__ == '__main__':
    unittest.main()
