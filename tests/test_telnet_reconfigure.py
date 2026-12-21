"""
T2 (KOORDINATION>CORE-1, CORE>TELNET-3/-5): TelnetPort.reconfigure(new_cfg) -> 'live' | 'reopen' | 'new_object'.

The core contract (tests/port_reconfigure_contract.py) plus the Telnet cases: what is taken over live, what needs a
restart, and that a running server and its sessions keep working with the new values.
Example values only: calls MD..., ports 10093+n, IPs RFC 5737.
"""
import copy
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.popt_config import POPT_CFG
from tests.port_reconfigure_contract import ReconfigureContract
from tests.test_telnet_port import setup_popt_cfg, make_handler, FakeServer, FakeUserDB, Client, NODE

PORT_ID = 7


def make_port(server_factory=FakeServer):
    from ax25.ax25_ports.ax25Port_Telnet import TelnetPort
    setup_popt_cfg(PORT_ID)
    return TelnetPort(PORT_ID, make_handler(), server_factory=server_factory)


def with_telnet(cfg: dict, **changes) -> dict:
    cfg = copy.deepcopy(cfg)
    telnet = dict(cfg.get('parm_telnet', {}))
    telnet.update(changes)
    cfg['parm_telnet'] = telnet
    return cfg


class TestTelnetReconfigureContract(ReconfigureContract, unittest.TestCase):
    port_id = PORT_ID

    def make_port(self):
        return make_port()

    def live_change(self, cfg):
        return with_telnet(cfg, banner='Welcome to MD1NOD', max_attempts=5)

    def restart_change(self, cfg):
        cfg['parm_PortParm'] = ('127.0.0.1', 10094)
        return cfg


class _FakeServerWithParts(FakeServer):
    """ FakeServer plus the parts reconfigure() adjusts (FailLock limits, access log retention). """

    def __init__(self, port):
        super().__init__(port)
        self.faillock_args = None
        self.retention = None
        self.security = SimpleNamespace(faillock=SimpleNamespace(
            configure=lambda *args: setattr(self, 'faillock_args', args)))
        self.access_log = SimpleNamespace(set_retention=lambda days: setattr(self, 'retention', days))


class TestTelnetReconfigure(unittest.TestCase):
    def setUp(self):
        self.port = make_port(_FakeServerWithParts)
        self.cfg = copy.deepcopy(self.port._port_cfg)

    def tearDown(self):
        setup_popt_cfg(PORT_ID)

    def test_live_values_and_followers(self):
        new = with_telnet(self.cfg, guest_login=True, idle_timeout=600, fail_lock_count=9,
                          fail_lock_window=300, fail_lock_time=900, log_retention=30)
        new['parm_PortName'] = 'TN2'
        self.assertEqual(self.port.reconfigure(new), 'live')
        self.assertTrue(self.port.telnet_cfg['guest_login'])
        self.assertEqual(self.port.telnet_cfg['idle_timeout'], 600)
        self.assertEqual(self.port.server.faillock_args, (9, 300, 900))
        self.assertEqual(self.port.server.retention, 30)
        self.assertEqual(self.port.portname, 'TN2')
        self.assertEqual(self.port._port_cfg, new)
        self.assertEqual(self.port.reconfigure(copy.deepcopy(new)), 'live')     # same again: no change
        self.assertEqual(self.port._port_cfg, new)

    def test_values_are_normalized(self):
        new = with_telnet(self.cfg, max_attempts=99, login_timeout=1)
        self.assertEqual(self.port.reconfigure(new), 'live')
        self.assertEqual(self.port.telnet_cfg['max_attempts'], 10)       # clamped like at start
        self.assertEqual(self.port.telnet_cfg['login_timeout'], 10)

    def test_restart_cases_change_nothing(self):
        before = (copy.deepcopy(self.port._port_cfg), self.port.telnet_cfg)
        for key, value, answer in (('parm_PortParm', ('127.0.0.1', 10094), 'reopen'),
                                   ('parm_PacLen', 128, 'reopen'),                 # fixed link value
                                   ('parm_kiss_channel', 3, 'reopen'),             # unknown to telnet
                                   ('parm_PortTyp', 'AXIP', 'new_object')):
            new = with_telnet(self.cfg, banner='never')
            new[key] = value
            self.assertEqual(self.port.reconfigure(new), answer, key)
            self.assertEqual((self.port._port_cfg, self.port.telnet_cfg), before, key)

    def test_station_change_live(self):
        """ Another NODE station: live; node_station() reads the station list from POPT_CFG at each login. """
        from cfg.default_config import getNew_station_cfg
        stat = getNew_station_cfg()
        stat.update(stat_parm_Call='MD3NOD', stat_parm_cli='NODE')
        POPT_CFG.set_stat_CFG_fm_conf(stat)
        new = with_telnet(self.cfg, station='MD3NOD')
        new['parm_StationCalls'] = ['MD3NOD']
        POPT_CFG.set_port_CFG_fm_id(PORT_ID, new)                    # the settings window saved it
        self.assertEqual(self.port.reconfigure(new), 'live')
        self.assertEqual(self.port.node_station(), 'MD3NOD')


class TestReconfigureWithRunningServer(unittest.TestCase):
    """ Real TelnetServer: a session that is logged in stays; the next connection gets the new banner. """

    def setUp(self):
        from ax25.ax25_ports.telnet.access_log import TelnetAccessLog
        from ax25.ax25_ports.telnet.security_hook import TelnetSecurity, fallback_probe
        from ax25.ax25_ports.telnet.telnet_server import TelnetServer
        self.dir = tempfile.mkdtemp(prefix='popt_tn_reconf_')
        self.log = TelnetAccessLog(self.dir)

        def factory(port):
            return TelnetServer(port, user_db=FakeUserDB(), access_log=self.log,
                                security=TelnetSecurity(PORT_ID, port.telnet_cfg, get_security=lambda: None,
                                                        probe=fallback_probe))
        self.port = make_port(factory)
        self.clients = []

    def tearDown(self):
        for c in self.clients:
            c.close()
        if self.port.server is not None:
            self.port.server.stop()
        self.log.stop()
        shutil.rmtree(self.dir, ignore_errors=True)
        setup_popt_cfg(PORT_ID)

    def client(self):
        c = Client(self.port.server.local_addr)
        self.clients.append(c)
        return c

    def test_new_banner_for_new_connections_old_session_stays(self):
        first = self.client()
        self.assertIsNotNone(first.read_until(b'Call: '))
        new = with_telnet(self.port._port_cfg, banner='MD1NOD test node', fail_lock_count=7)
        t0 = time.monotonic()
        self.assertEqual(self.port.reconfigure(new), 'live')
        self.assertLess(time.monotonic() - t0, 0.2)
        self.assertEqual(self.port.server.security.faillock.count, 7)
        second = self.client()
        data = second.read_until(b'Call: ')
        self.assertIsNotNone(data)
        self.assertIn(b'MD1NOD test node', data)
        first.send(b'\r\n')                                       # the first connection still answers
        self.assertIsNotNone(first.read_until(b'Call: '))
        self.assertEqual(NODE, self.port.node_station())


if __name__ == '__main__':
    unittest.main()
