"""
Telnet port with the parts of rounds 22-24 (KOORDINATION>TELNET-21, part 2):
- PRIO 34 disconnect_all: telnet sessions end with the step, port blocked for new logins
- 66fa3110 service channels: a telnet guest over a local link lands on the right channel and
  keeps the fixed level (L3)
- web server start: no silent port collision with a telnet listener
Example values only RFC 5737 / ports 10093+n / MD calls.
"""
import http.server
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.popt_config import POPT_CFG
from tests.test_telnet_port import setup_popt_cfg, make_handler, FakeServer, FakeSession, NODE, USER

PORT_ID = 7


class _PortCase(unittest.TestCase):
    def setUp(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        setup_popt_cfg(PORT_ID)
        self.handler = make_handler()
        self.port = TelnetPort(PORT_ID, self.handler, server_factory=FakeServer)
        self.port.set_block_incoming_conn(0)

    def run_port(self, seconds=0.3):
        end = time.time() + seconds
        while time.time() < end:
            buf = self.port._rx()
            if buf and buf.raw_data:
                self.port._process_rx_buf(buf)
            self.port._task_Port()
            self.port._tx_handler()
            if self.port._disco_requests:              # as AX25Port._port_loop does
                self.port._disco_drain()
            for conn in list(self.port.connections.values()):
                conn.rx_tx_buf_guiData.buffer_read_all()
            time.sleep(0.002)

    def run_until(self, cond, timeout=5.0) -> bool:
        end = time.time() + timeout
        while not cond() and time.time() < end:
            self.run_port(0.02)
        return bool(cond())

    def login(self, call=USER, mode='password'):
        session = FakeSession(call)
        session.mode = mode
        self.assertTrue(self.port.reserve_call(call))
        self.port.submit_session(session)
        self.run_until(lambda: f'{call}:{NODE}' in self.port.connections)
        return session


class TestDisconnectAll(_PortCase):
    """ PRIO 34 (CORE>TELNET-6): the shutdown step ends telnet sessions through port.connections. """

    def step(self):
        from core.shutdown_disconnect import DisconnectAllStep
        return DisconnectAllStep(lambda: {PORT_ID: self.port}, get_cfg=lambda: {'disconnect_timeout': 3})

    # HAERTETEST_TELNET M-3 (DEV-AX25): AX25Port._disco_now looks for conn.uid in port.connections, but
    # incoming links are stored under the frame's addr_uid (reverse of conn.uid): nothing happens and
    # the step waits for its time limit. Remove the marker with the fix.
    @unittest.expectedFailure
    def test_soft_disconnect_ends_sessions(self):
        users = [self.login(USER), self.login('MD9XYZ', mode='guest')]
        step = self.step()
        step.begin(PORT_ID)
        self.assertTrue(self.run_until(lambda: not self.port.connections), step.pending(PORT_ID))
        self.assertTrue(self.run_until(lambda: all(s.end_by for s in users)))
        self.assertEqual(self.port.session_count(), 0)
        self.assertTrue(self.port.reserve_call(USER))              # calls released

    def test_new_login_while_blocked_is_refused(self):
        step = self.step()
        step.begin(PORT_ID)
        session = FakeSession('MD9XYZ')
        session.mode = 'guest'
        self.assertTrue(self.port.reserve_call('MD9XYZ'))
        self.port.submit_session(session)
        self.assertTrue(self.run_until(lambda: session.end_by))
        self.assertEqual(self.port.connections, {})

    @unittest.expectedFailure      # M-3, see above
    def test_force_after_limit(self):
        self.login(USER)
        step = self.step()
        step.begin(PORT_ID)
        step.force(PORT_ID)
        self.assertTrue(self.run_until(lambda: not self.port.connections, 2.0))


class TestServiceChannelLocalLink(_PortCase):
    """ 66fa3110: the target of a local link gets a service channel if its CLI is BOX/NODE; the
    telnet guest keeps its fixed level there (set before the CLI is built). """

    def test_guest_to_box_on_service_channel(self):
        from core.routing import local_link
        from UserDB.rights_manager import TELNET_GUEST_LEVEL
        self.login('MD9XYZ', mode='guest')
        conn = self.port.connections[f'MD9XYZ:{NODE}']
        stats = dict(POPT_CFG.get_stat_CFGs())
        stats['MD2BOX'] = dict(stats[NODE], stat_parm_Call='MD2BOX', stat_parm_cli='BOX')
        orig = POPT_CFG.get_stat_CFG_fm_call
        inserted = []
        self.handler.connection_manager.insert_new_connection_PH = \
            lambda new_conn, ind=1, is_service=False: inserted.append((new_conn, is_service))
        with patch.object(POPT_CFG, 'get_stat_CFGs', return_value=stats), \
                patch.object(POPT_CFG, 'get_stat_CFG_fm_call',
                             side_effect=lambda c: dict(stats['MD2BOX']) if c == 'MD2BOX' else orig(c)):
            engine = SimpleNamespace(node_call=NODE, alias='', popt=self.handler)
            uplink, err = local_link.connect(engine, conn, 'MD2BOX')
        self.assertEqual(err, '')
        target = uplink._wire
        self.assertEqual(target.fixed_rights_level, TELNET_GUEST_LEVEL)
        self.assertEqual([(c is target, svc) for c, svc in inserted], [(True, True)])
        self.assertTrue(target.cli.is_unproven_guest())


class TestWebPortCollision(unittest.TestCase):
    """ Web server and telnet listener on the same TCP port: whoever comes second fails with a clear
    log line instead of sharing the port silently (both use SO_REUSEADDR). """

    def test_telnet_first_then_web(self):
        from tests.test_telnet_port import FakePort, FakeUserDB
        from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
        from ax25.ax25_ports.telnet.telnet_server import TelnetServer
        port = FakePort()
        log = MagicMock()
        server = TelnetServer(port, user_db=FakeUserDB(), access_log=log,
                              security=TelnetSecurity(9, port.telnet_cfg, get_security=lambda: None,
                                                      probe=fallback_probe))
        server.start()
        try:
            addr = server.local_addr
            with self.assertRaises(OSError):
                http.server.HTTPServer(addr, http.server.BaseHTTPRequestHandler)
        finally:
            server.stop()

    def test_web_first_then_telnet(self):
        from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
        web = http.server.HTTPServer(('127.0.0.1', 0), http.server.BaseHTTPRequestHandler)
        try:
            tcp_port = web.server_address[1]
            telnet = {'station': NODE}
            setup_popt_cfg(PORT_ID, telnet=telnet)
            cfg = POPT_CFG.get_port_CFG_fm_id(PORT_ID)
            cfg['parm_PortParm'] = ('127.0.0.1', tcp_port)
            POPT_CFG.set_port_CFG_fm_id(PORT_ID, cfg)
            with self.assertLogs('PoPT', level='ERROR') as logs:
                port = TelnetPort(PORT_ID, make_handler())
            self.assertIsNone(port.server)
            self.assertFalse(port.device_is_running)
            self.assertTrue(any('cannot listen' in line for line in logs.output), logs.output)
        finally:
            web.server_close()
            setup_popt_cfg(PORT_ID)
